"""Comprobar que lo apuntado está y recuperar lo que hay sin apuntar (tarea ``trash_check``), y terminar de medir lo
que al borrarlo no dio tiempo (tarea ``trash_measure``)."""
from __future__ import annotations

import sqlite3
import time
from sqlite3 import Connection

from ...clock import iso_ago, now_iso
from ...db.repositories import audit
from ...db.repositories import trash as repo
from ...db.repositories import users as users_repo
from ...text import fold
from .. import backends, maintenance, quota, storage
from ..security import TRASH_DIR
from . import listing
from .common import (_SHARD, _UID, ADOPT_AFTER, CHECK_HOURS, CHECK_STATE, HOME, MEASURE_SECONDS, MEASURE_STATE,
                     MEASURE_TASK_SECONDS, PREFIXES, TASK_SECONDS, _base, _deadline, _folder, _in_trash, _late, _log,
                     counts_quota, kind_of)


def _known_roots(conn: Connection, cfg: dict) -> list[dict]:
    """Los sitios donde puede haber papelera: los de la tabla, las compartidas y las carpetas personales."""
    seen: dict[tuple[str, str], dict] = {}

    def add(root: dict) -> None:
        seen.setdefault((root.get("location") or "", _base(root)), root)

    for place in repo.places(conn):
        add(listing.place_root(conn, cfg, place))
    for share in cfg["storage"]["shares"]:
        add(storage.make_root(cfg, share["name"], share["label"], share.get("location", ""), share["path"],
                              read_only=share["read_only"], quota_mb=share.get("quota_mb", 0)))
    home_location = cfg["storage"].get("home_location", "")
    for user in users_repo.list_all(conn):
        try:
            add({**storage.make_root(cfg, HOME, user["username"], home_location, storage.home_path_for(user, cfg)),
                 "owner": user})
        except (ValueError, KeyError):
            continue
    return list(seen.values())


def _place_key(root: dict) -> str:
    return f"{root.get('location') or ''}\x00{_base(root)}"


def check(conn: Connection, cfg: dict, seconds: float | None = None, start: tuple[str, str] | None = None) -> dict:
    """Lo que hace la tarea ``trash_check``: lo apuntado que ya no está sale de la papelera (``missing``) y lo que
    hay en ``.sw-trash/`` sin apuntar se recupera (``adopted``; si estaba eliminado, se termina de borrar:
    ``leftover``). Un almacenamiento que no responde o una carpeta que no está no se tocan.

    Va sitio a sitio y trozo a trozo de ``.sw-trash`` (los dos primeros caracteres del uid: una carpeta y un trozo de
    la base de datos por el índice, nunca todo de golpe). ``seconds``: como mucho; ``found["cursor"]`` dice por dónde
    seguir (``start`` en la siguiente), ``None`` = vuelta terminada. En el disco se mira además que dentro siga lo
    borrado; en un almacenamiento remoto basta con su carpeta (una petición por elemento sería demasiado)."""
    found = {"missing": 0, "adopted": 0, "leftover": 0, "cursor": None}
    deadline = _deadline(seconds)
    for root in sorted(_known_roots(conn, cfg), key=_place_key):
        key = _place_key(root)
        if start and key < start[0]:
            continue
        backend = root["backend"]
        location, base = root.get("location") or "", _base(root)
        try:
            if not backend.root_exists():
                continue                    # desmontada, sin conexión…: mejor no concluir nada
            top = backend.listdir(TRASH_DIR) if backend.is_dir(TRASH_DIR) else []
            local = backend.local_path("") is not None
        except (backends.BackendError, OSError):
            continue
        names = {e.name for e in top if e.is_dir}
        if not names and not repo.has_rows(conn, location, base):
            continue                        # nada apuntado ni nada en el disco
        for prefix in PREFIXES:
            if start and key == start[0] and prefix < start[1]:
                continue
            if _late(deadline):
                found["cursor"] = (key, prefix)
                return found
            try:
                _check_part(conn, root, prefix, names, local, found)
            except (backends.BackendError, OSError, sqlite3.IntegrityError):
                _log.warning("Could not check the trash of %s", root.get("where"), exc_info=True)
    days = int((cfg.get("maintenance") or {}).get("audit_retention_days") or 0)
    if days:
        repo.purge_history(conn, iso_ago(days=days))
    return found


def _check_part(conn: Connection, root: dict, prefix: str, names: set[str], local: bool, found: dict) -> None:
    """Un trozo de :func:`check`: lo apuntado con uid ``prefix…`` frente a ``.sw-trash/<prefix>/`` y lo de antes de
    repartirlo (``.sw-trash/<uid>``, en ``names``: lo de primer nivel, que ya no se crea).

    Contra los borrados y restauraciones que pasan a la vez: primero las filas y después el disco (borrar mueve y
    luego apunta: una fila leída antes tiene ya su carpeta), cada caso se vuelve a mirar justo antes de decidir, lo
    recién llegado no se adopta (:data:`ADOPT_AFTER`) y lo que se dio por desaparecido y vuelve a estar se recupera
    (nunca se borra)."""
    backend = root["backend"]
    location, base = root.get("location") or "", _base(root)
    known = {row["uid"]: row for row in repo.uid_range(conn, location, base, prefix)}
    present = {n: None for n in names if _UID.match(n) and n.startswith(prefix)}      # lo de antes: «<uid>»
    shard = backends.join_rel(TRASH_DIR, prefix)
    if (prefix in names or known) and _SHARD.match(prefix) and backend.is_dir(shard):
        for e in backend.listdir(shard):
            if e.is_dir and _UID.match(e.name) and e.name.startswith(prefix):
                present[f"{prefix}/{e.name}"] = e.mtime
    for row in known.values():
        if row["state"] != repo.TRASH:
            continue
        there = (row["folder"] or row["uid"]) in present
        if not there or (local and backend.stat(_in_trash(row)) is None):
            _missing(conn, backend, row, local, found)
    for where, mtime in sorted(present.items()):
        uid = where.rsplit("/", 1)[-1]
        row = repo.get_by_uid(conn, uid)            # leída otra vez: un borrado que acaba de terminar
        try:
            if row is not None and row["state"] == repo.TRASH:
                continue
            if row is not None and row["purge_reason"] == "missing":
                repo.unpurge(conn, row["id"])          # se dio por desaparecido y está: vuelve a la papelera
                audit.log(conn, "trash_adopted", f"{row['root']}:/{row['rel']}", username="system", detail=uid)
                found["adopted"] += 1
            elif row is not None:              # se quedó a medias al eliminarlo
                backend.delete(backends.join_rel(TRASH_DIR, where))
                found["leftover"] += 1
            elif not _recent(mtime):
                found["adopted"] += _adopt(conn, root, where)
        except (backends.BackendError, OSError):
            _log.warning("Could not check %s in the trash", uid, exc_info=True)


def _missing(conn: Connection, backend, row, local: bool, found: dict) -> None:
    """``row`` no estaba al listar: se vuelve a mirar (fila y carpeta) y, si de verdad no está, sale de la papelera."""
    fresh = repo.get_by_uid(conn, row["uid"])
    if fresh is None or fresh["state"] != repo.TRASH:
        return                                  # restaurada o eliminada mientras tanto
    if backend.stat(_folder(fresh)) is not None and (not local or backend.stat(_in_trash(fresh)) is not None):
        return
    repo.mark_purged(conn, fresh["id"], "system", "missing")
    audit.log(conn, "trash_missing", f"{fresh['root']}:/{fresh['rel']}", username="system", detail=fresh["uid"])
    found["missing"] += 1


def _recent(mtime) -> bool:
    """Si algo de ``.sw-trash`` se tocó hace menos de :data:`ADOPT_AFTER` (``mtime`` en segundos o ``datetime``)."""
    if mtime is None:
        return False
    stamp = mtime.timestamp() if hasattr(mtime, "timestamp") else float(mtime)
    return time.time() - stamp < ADOPT_AFTER


def _adopt(conn: Connection, root: dict, where: str) -> int:
    """Una carpeta ``.sw-trash/<where>`` (``ab/<uid>`` o, lo de antes, ``<uid>``) sin fila: si tiene dentro
    exactamente lo borrado y nada se tocó hace poco (un borrado a medias), vuelve a la papelera (como borrado ahora,
    en la raíz de la carpeta: no se sabe de dónde era)."""
    backend = root["backend"]
    uid = where.rsplit("/", 1)[-1]
    children = [e for e in backend.listdir(backends.join_rel(TRASH_DIR, where)) if backends.is_safe_name(e.name)]
    if len(children) != 1 or _recent(children[0].mtime):
        return 0
    child = children[0]
    owner = root.get("owner")
    size, complete = quota.measure(backend, backends.join_rel(TRASH_DIR, where, child.name), seconds=MEASURE_SECONDS)
    try:
        repo.create(conn, uid=uid, root=root["name"], owner_id=owner["id"] if owner else None,
                    owner=owner["username"] if owner else None, location=root.get("location") or "", base=_base(root),
                    rel=child.name, name=child.name, is_dir=child.is_dir, size=size, deleted_by=None,
                    deleted_by_id=None, via="check", folder=where, ext=kind_of(child.name, child.is_dir),
                    fold=fold(child.name), size_complete=complete)
    except sqlite3.IntegrityError:
        conn.rollback()
        return 0                                # lo acaba de apuntar su borrado
    audit.log(conn, "trash_adopted", f"{root['name']}:/{child.name}", username="system", detail=uid)
    return 1


@maintenance.task("trash_check", every=lambda cfg: 1, order=79)
def _check_task(conn: Connection, cfg: dict) -> None:
    """Cada hora una pasada de :data:`TASK_SECONDS`, siguiendo donde se quedó la anterior, hasta completar la vuelta;
    luego, la siguiente vuelta a las :data:`CHECK_HOURS` horas."""
    progress = maintenance.state(conn).get(CHECK_STATE) or {}
    cursor = progress.get("cursor")
    if not cursor and progress.get("done") and progress["done"] >= iso_ago(hours=CHECK_HOURS):
        return
    found = check(conn, cfg, seconds=TASK_SECONDS, start=tuple(cursor) if cursor else None)
    maintenance.put_state(conn, CHECK_STATE, {"cursor": found["cursor"],
                                              "done": progress.get("done") if found["cursor"] else now_iso()})


# --------------------------------------------------------------------------- terminar de medir

def measure_pending(conn: Connection, cfg: dict, seconds: float | None = None, after: int = 0) -> tuple[int, int]:
    """Lo que hace la tarea ``trash_measure``: terminar de medir lo borrado que al borrarlo no dio tiempo, desde el id
    ``after`` (cada pasada sigue donde se quedó: lo que no se puede medir no atasca lo demás). Cada uno como mucho lo
    que le quede a la pasada (sin ``seconds``, :data:`MEASURE_TASK_SECONDS`); si ni así, se queda la medida mayor,
    todavía «al menos». Devuelve ``(cuántos se midieron, el último id visto: 0 = vuelta terminada)``."""
    deadline = _deadline(seconds)
    done, last = 0, after
    root_of = listing.roots_cache(conn, cfg)
    rows = repo.unmeasured(conn, after=after)
    for row in rows:
        if _late(deadline):
            return done, last
        last = row["id"]
        root = root_of(row)
        budget = MEASURE_TASK_SECONDS if deadline is None else max(deadline - time.monotonic(), 1.0)
        try:
            size, complete = quota.measure(root["backend"], _in_trash(row), seconds=min(budget, MEASURE_TASK_SECONDS),
                                           max_entries=None)
        except (backends.BackendError, OSError):
            continue
        repo.set_size(conn, row["id"], max(size, int(row["size"] or 0)), complete)
        if not counts_quota(cfg):
            quota.invalidate(root)          # se liberó más de lo que se apuntó al borrar
        done += 1
    return done, (last if len(rows) == repo.UNMEASURED_BATCH else 0)


@maintenance.task("trash_measure", every=lambda cfg: 1, order=80)
def _measure_task(conn: Connection, cfg: dict) -> None:
    after = int((maintenance.state(conn).get(MEASURE_STATE) or {}).get("after") or 0)
    _done, last = measure_pending(conn, cfg, seconds=TASK_SECONDS, after=after)
    maintenance.put_state(conn, MEASURE_STATE, {"after": last})
