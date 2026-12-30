"""Comprobar que lo apuntado está y recuperar lo que hay sin apuntar (tarea ``trash_check``), y terminar de medir lo
que al borrarlo no dio tiempo (tarea ``trash_measure``)."""
from __future__ import annotations

import time

from ...i18n import N_, _l
from ...clock import iso_ago, now_iso
from .. import audit
from ...db.types import Connection, IntegrityError
from ...db.repositories import trash as repo
from .. import people
from ...text import fold
from .. import backends, maintenance, quota, storage
from ..audit.details import detail_of
from ..safe_paths import TRASH_DIR
from . import listing
from .common import (_SHARD, _UID, ADOPT_AFTER_SECONDS, CHECK_HOURS, CHECK_CURSOR_KEY, HOME, MEASURE_SECONDS, MEASURE_CURSOR_KEY,
                     MEASURE_TASK_SECONDS, PREFIXES, TASK_SECONDS, _base, _deadline, _folder, _in_trash, _late, _log,
                     counts_quota, kind_of)


def _known_roots(conn: Connection, cfg: dict) -> list[dict]:
    """Los sitios donde puede haber papelera: los de la tabla, las compartidas y las carpetas personales."""
    seen: dict[tuple[str, str], dict] = {}

    def add(root: dict) -> None:
        seen.setdefault((root.get("location_uid") or "", _base(root)), root)

    for place in repo.usages(conn):
        add(listing.place_root(conn, cfg, place))
    for share in cfg["storage"]["shares"]:
        add(storage.share_root(cfg, share, read_only=share["read_only"], quota_mb=share.get("quota_mb", 0)))
    home_location = cfg["storage"].get("home_location", "")
    for user in people.list_all(conn):
        try:
            add({**storage.make_root(cfg, HOME, user["username"], home_location, storage.home_path_for(user, cfg),
                                     key=HOME),
                 "owner": user})
        except (ValueError, KeyError):
            continue
    return list(seen.values())


def _place_key(root: dict) -> str:
    return f"{root.get('location_uid') or ''}\x00{_base(root)}"


def check(conn: Connection, cfg: dict, seconds: float | None = None, start: tuple[str, str] | None = None,
          run: maintenance.Run | None = None) -> dict:
    """Lo que hace la tarea ``trash_check``: lo apuntado que ya no está sale de la papelera (``missing``) y lo que
    hay en ``.sw-trash/`` sin apuntar se recupera (``adopted``; si estaba eliminado, se termina de borrar:
    ``leftover``). Un almacenamiento que no responde o una carpeta que no está no se tocan.

    Va sitio a sitio y trozo a trozo de ``.sw-trash`` (los dos primeros caracteres del uid: una carpeta y un trozo de
    la base de datos por el índice, nunca todo de golpe). ``seconds``: como mucho; ``found["cursor"]`` dice por dónde
    seguir (``start`` en la siguiente), ``None`` = vuelta terminada. En el disco se mira además que dentro siga lo
    borrado; en un almacenamiento remoto basta con su carpeta (una petición por elemento sería demasiado).

    ``run`` (:class:`maintenance.Run`): un paso por trozo (``total`` = sitios × trozos), lo que se mira ahora y
    ``cancel`` (para como el límite de tiempo: ``cursor`` dice dónde). ``checked`` cuenta lo apuntado que se miró,
    ``places`` los sitios con papelera y ``skipped`` los que no respondían (con papelera apuntada)."""
    found = {"checked": 0, "missing": 0, "adopted": 0, "leftover": 0, "places": 0, "skipped": 0, "cursor": None}
    deadline = _deadline(seconds)
    roots = sorted(_known_roots(conn, cfg), key=_place_key)
    if run is not None:
        run.total = len(roots) * len(PREFIXES)
    for root in roots:
        key = _place_key(root)
        if start and key < start[0]:
            _skip(run)
            continue
        if run is not None:
            run.current_item = str(root.get("quota_key") or root.get("label") or root["address"])
        backend = root["backend"]
        location_uid, base = root.get("location_uid") or "", _base(root)
        try:
            if not backend.root_exists():
                # Desmontada, sin conexión…: mejor no concluir nada (no cuenta si no hay nada apuntado: una
                # carpeta personal que aún no se ha creado)
                found["skipped"] += 1 if repo.has_rows(conn, location_uid, base) else 0
                _skip(run)
                continue
            top = backend.listdir(TRASH_DIR) if backend.is_dir(TRASH_DIR) else []
            local = backend.local_path("") is not None
        except (backends.BackendError, OSError):
            found["skipped"] += 1
            _skip(run)
            continue
        names = {e.name for e in top if e.is_dir}
        if not names and not repo.has_rows(conn, location_uid, base):
            _skip(run)
            continue                        # nada apuntado ni nada en el disco
        found["places"] += 1
        for n, prefix in enumerate(PREFIXES):
            if start and key == start[0] and prefix < start[1]:
                _skip(run, 1)
                continue
            if _late(deadline) or (run is not None and run.cancel):
                found["cursor"] = (key, prefix)
                return found
            try:
                _check_part(conn, root, prefix, names, local, found)
            except backends.UnreachableError as exc:
                _log.warning("Could not check the trash of %s: %s", root.get("quota_key"), exc.detail)
                if isinstance(exc, backends.TooSlowError):       # solo este trozo: los demás pueden caber
                    _skip(run, 1)
                    continue
                found["skipped"] += 1                # ha dejado de contestar: lo que queda, la vez siguiente
                _skip(run, len(PREFIXES) - n)
                break
            except (backends.BackendError, OSError, IntegrityError):
                conn.rollback()
                _log.warning("Could not check the trash of %s", root.get("quota_key"), exc_info=True)
            _skip(run, 1)
    days = int((cfg.get("maintenance") or {}).get("audit_keep_days") or 0)
    if days:
        repo.delete_history_before(conn, iso_ago(days=days))
    return found


def _skip(run, steps: int = len(PREFIXES)) -> None:
    """``steps`` trozos más hechos (o saltados: un sitio sin nada, que no responde o de antes de ``start``)."""
    if run is not None:
        run.step(done=steps)


def _check_part(conn: Connection, root: dict, prefix: str, names: set[str], on_disk: bool, found: dict) -> None:
    """Un trozo de :func:`check`: lo apuntado con uid ``prefix…`` frente a ``.sw-trash/<prefix>/`` (``names``: lo de
    primer nivel de ``.sw-trash``, para no listar un trozo que no está).

    Contra los borrados y restauraciones que pasan a la vez: primero las filas y después el disco (borrar mueve y
    luego apunta: una fila leída antes tiene ya su carpeta), cada caso se vuelve a mirar justo antes de decidir, lo
    recién llegado no se adopta (:data:`ADOPT_AFTER_SECONDS`) y lo que se dio por desaparecido y vuelve a estar se recupera
    (nunca se borra)."""
    backend = root["backend"]
    location_uid, base = root.get("location_uid") or "", _base(root)
    known = {row["uid"]: row for row in repo.uid_range(conn, location_uid, base, prefix)}
    present: dict[str, object] = {}
    shard = backends.join_rel(TRASH_DIR, prefix)
    if (prefix in names or known) and _SHARD.match(prefix) and backend.is_dir(shard):
        for e in backend.listdir(shard):
            if e.is_dir and _UID.match(e.name) and e.name.startswith(prefix):
                present[f"{prefix}/{e.name}"] = e.mtime
    for row in known.values():
        if row["state"] != repo.TRASH:
            continue
        found["checked"] += 1
        there = row["stored_rel"] in present
        if not there or (on_disk and backend.stat(_in_trash(row)) is None):
            _missing(conn, root, backend, row, on_disk, found)
    for stored_rel, mtime in sorted(present.items()):
        uid = stored_rel.rsplit("/", 1)[-1]
        row = repo.get_by_uid(conn, uid)            # leída otra vez: un borrado que acaba de terminar
        try:
            if row is not None and row["state"] == repo.TRASH:
                continue
            if row is not None and row["purge_reason"] == "missing":
                repo.unpurge(conn, row["id"])          # se dio por desaparecido y está: vuelve a la papelera
                audit.log(conn, "trash_adopted", f"{root['address']}:/{row['rel']}", username="system", detail=detail_of(uid=uid))
                found["adopted"] += 1
            elif row is not None:              # se quedó a medias al eliminarlo
                backend.delete(backends.join_rel(TRASH_DIR, stored_rel))
                found["leftover"] += 1
            elif not _recent(mtime):
                found["adopted"] += _adopt(conn, root, stored_rel)
        except (backends.BackendError, OSError):
            _log.warning("Could not check %s in the trash", uid, exc_info=True)


def _missing(conn: Connection, root: dict, backend, row, on_disk: bool, found: dict) -> None:
    """``row`` no estaba al listar: se vuelve a mirar (fila y carpeta) y, si de verdad no está, sale de la papelera."""
    fresh = repo.get_by_uid(conn, row["uid"])
    if fresh is None or fresh["state"] != repo.TRASH:
        return                                  # restaurada o eliminada mientras tanto
    if backend.stat(_folder(fresh)) is not None and (not on_disk or backend.stat(_in_trash(fresh)) is not None):
        return
    repo.mark_purged(conn, fresh["id"], "system", "missing")
    audit.log(conn, "trash_missing", f"{root['address']}:/{fresh['rel']}", username="system", detail=detail_of(uid=fresh["uid"]))
    found["missing"] += 1


def _recent(mtime) -> bool:
    """Si algo de ``.sw-trash`` se tocó hace menos de :data:`ADOPT_AFTER_SECONDS` (``mtime`` en segundos o ``datetime``)."""
    if mtime is None:
        return False
    stamp = mtime.timestamp() if hasattr(mtime, "timestamp") else float(mtime)
    return time.time() - stamp < ADOPT_AFTER_SECONDS


def _adopt(conn: Connection, root: dict, stored_rel: str) -> int:
    """Una carpeta ``.sw-trash/<stored_rel>`` (``ab/<uid>``) sin fila: si tiene dentro
    exactamente lo borrado y nada se tocó hace poco (un borrado a medias), vuelve a la papelera (como borrado ahora,
    en la raíz de la carpeta: no se sabe de dónde era)."""
    backend = root["backend"]
    uid = stored_rel.rsplit("/", 1)[-1]
    children = [e for e in backend.listdir(backends.join_rel(TRASH_DIR, stored_rel)) if backends.is_safe_name(e.name)]
    if len(children) != 1 or _recent(children[0].mtime):
        return 0
    child = children[0]
    owner = root.get("owner")
    size, size_complete = quota.measure(backend, backends.join_rel(TRASH_DIR, stored_rel, child.name), seconds=MEASURE_SECONDS)
    try:
        repo.create(conn, uid=uid, root_key=root["key"], owner_id=owner["id"] if owner else None,
                    owner=owner["username"] if owner else None, location_uid=root.get("location_uid") or "", base=_base(root),
                    rel=child.name, name=child.name, is_dir=child.is_dir, size=size, deleted_by=None,
                    deleted_by_id=None, via="check", stored_rel=stored_rel, ext=kind_of(child.name, child.is_dir),
                    name_fold=fold(child.name), size_complete=size_complete)
    except IntegrityError:
        conn.rollback()
        return 0                                # lo acaba de apuntar su borrado
    audit.log(conn, "trash_adopted", f"{root['address']}:/{child.name}", username="system", detail=detail_of(uid=uid))
    return 1


@maintenance.task("trash_check", minutes=60, order=79, cancellable=True, icon="search", topic="trash", details_page="trash",
                  audit_links={"missing": "trash_missing", "adopted": "trash_adopted"},
                  label=_l("Check the trash"),
                  hint=_l("Takes out of the trash what is no longer on the storage, and brings back the orphan items found in .sw-trash."))
def _check_task(conn: Connection, cfg: dict, run: maintenance.Run | None = None) -> None:
    """Cada hora una pasada de :data:`TASK_SECONDS`, siguiendo donde se quedó la anterior, hasta completar la vuelta;
    luego, la siguiente vuelta a las :data:`CHECK_HOURS` horas. A mano (``run.by_hand``), la vuelta entera de una
    vez, sin límite de tiempo (si se cancela, la programada sigue como iba)."""
    run = run or maintenance.Run("trash_check")
    if run.by_hand:
        found = check(conn, cfg, run=run)
        if found["cursor"] is None:
            maintenance.put_state(conn, CHECK_CURSOR_KEY, {"cursor": None, "done": now_iso()})
        _check_outcome(run, found)
        return
    progress = maintenance.state(conn).get(CHECK_CURSOR_KEY) or {}
    cursor = progress.get("cursor")
    if not cursor and progress.get("done") and progress["done"] >= iso_ago(hours=CHECK_HOURS):
        return
    found = check(conn, cfg, seconds=TASK_SECONDS, start=tuple(cursor) if cursor else None, run=run)
    maintenance.put_state(conn, CHECK_CURSOR_KEY, {"cursor": found["cursor"],
                                                   "done": progress.get("done") if found["cursor"] else now_iso()})
    _check_outcome(run, found)


def _check_outcome(run: maintenance.Run, found: dict) -> None:
    """Lo que encontró, para la página, la ventana de la tarea y la auditoría."""
    run.figure("checked", found["checked"], N_("Items checked"))
    run.figure("places", found["places"], N_("Trash folders"))
    run.figure("missing", found["missing"], N_("No longer on the storage (taken out of the trash)"), "fixed")
    run.figure("adopted", found["adopted"], N_("Orphans brought back"), "fixed")
    run.figure("leftover", found["leftover"], N_("Leftovers deleted"), "fixed")
    run.figure("skipped", found["skipped"], N_("Places that did not answer"), "bad")
    if found["cursor"] is not None:
        run.note(N_("Part of the round: it goes on in the next run."))


# --------------------------------------------------------------------------- terminar de medir

def measure_pending(conn: Connection, cfg: dict, seconds: float | None = None, after: int = 0,
                    run: maintenance.Run | None = None) -> tuple[int, int]:
    """Lo que hace la tarea ``trash_measure``: terminar de medir lo borrado que al borrarlo no dio tiempo, desde el id
    ``after`` (cada pasada sigue donde se quedó: lo que no se puede medir no atasca lo demás). Cada uno como mucho lo
    que le quede a la pasada (sin ``seconds``, :data:`MEASURE_TASK_SECONDS`); si ni así, se queda la medida mayor,
    todavía «al menos». Devuelve ``(cuántos se midieron, el último id visto: 0 = vuelta terminada)``."""
    deadline = _deadline(seconds)
    done, last = 0, after
    root_of = listing.roots_cache(conn, cfg)
    rows = repo.unmeasured(conn, after=after)
    for row in rows:
        if _late(deadline) or (run is not None and run.cancel):
            return done, last
        last = row["id"]
        root = root_of(row)
        if run is not None:
            run.step(row["name"], done=0)
        budget = MEASURE_TASK_SECONDS if deadline is None else max(deadline - time.monotonic(), 1.0)
        try:
            size, size_complete = quota.measure(root["backend"], _in_trash(row), seconds=min(budget, MEASURE_TASK_SECONDS),
                                           max_entries=None)
        except (backends.BackendError, OSError):
            continue
        repo.set_size(conn, row["id"], max(size, int(row["size"] or 0)), size_complete)
        if not counts_quota(cfg):
            quota.invalidate(root)          # se liberó más de lo que se apuntó al borrar
        done += 1
        if run is not None:
            run.step()
    return done, (last if len(rows) == repo.UNMEASURED_BATCH else 0)


@maintenance.task("trash_measure", minutes=60, order=80, cancellable=True, icon="compass", topic="trash", details_page="trash",
                  label=_l("Measure the trash"),
                  hint=_l("Finishes measuring the large folders that were deleted."))
def _measure_task(conn: Connection, cfg: dict, run: maintenance.Run | None = None) -> None:
    """Cada hora una pasada de :data:`TASK_SECONDS` desde donde se quedó; a mano, desde el principio hasta el final."""
    run = run or maintenance.Run("trash_measure")
    after = 0 if run.by_hand else int((maintenance.state(conn).get(MEASURE_CURSOR_KEY) or {}).get("after") or 0)
    measured = 0
    while True:
        done, last = measure_pending(conn, cfg, seconds=None if run.by_hand else TASK_SECONDS, after=after, run=run)
        measured += done
        if not run.by_hand or not last or run.cancel:
            break
        after = last
    if not run.by_hand:
        maintenance.put_state(conn, MEASURE_CURSOR_KEY, {"after": last})
    run.figure("measured", measured, N_("Deleted folders measured"))
