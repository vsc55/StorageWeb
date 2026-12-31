"""Seguridad → Integridad: lo cambiado fuera de StorageWeb, lo que no coincide con su huella y los cambios masivos
(posible ransomware). La única puerta al repositorio ``integrity``.

- **Los casos** (``integrity_events``): ``modified`` (el índice vio un archivo cambiado sin que pasara por StorageWeb:
  ``core/finder/integrity._listed``), ``mismatch`` (la tarea *Verificar la integridad* lo leyó y su huella no coincide
  aunque el tamaño y la fecha sí) y ``mass`` (muchos cambios fuera de StorageWeb en poco tiempo en una carpeta). Cada
  uno queda abierto hasta que un administrador dice *Es correcto* (:func:`accept`).
- **Bloquear** (``integrity.block_enabled``): mientras un ``modified``, un ``created`` o un ``mismatch`` siga abierto, su archivo
  queda en cuarentena: nadie (tampoco un administrador) lo abre, descarga, mueve, copia, renombra ni borra, por
  ninguna vía (:func:`blocked`, :func:`refuse`), hasta que un administrador dice *Es correcto*.
- **Lo contado** (``integrity_activity``): por trozos de 10 minutos, lo cambiado fuera (modified, created, removed) y lo
  comprobado (verified, mismatch): la pestaña *Ahora* y el aviso de cambio masivo (:func:`check_mass`).
- **No vigilar** (``integrity.exclude``): patrones como los de *Ocultos para todos*, dentro de cada carpeta o con la
  carpeta delante (:func:`excluded`).

Todo esto necesita el índice de búsqueda (``finder.engine = index``): sin él no se ve nada que vigilar."""
from __future__ import annotations

import json
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from .. import patterns
from ..clock import iso_ago, now_iso, utcnow
from ..db.types import Connection
from ..db.repositories import integrity as repo
from ..i18n import _, _l, ngettext
from . import alerts, audit, storage
from .audit.details import detail_of
from .permissions import QUARANTINE, is_admin, permissions_for

KIND_LABELS = {"mass": _l("Mass change"), "mismatch": _l("Its fingerprint does not match"),
               "modified": _l("Changed outside StorageWeb"), "created": _l("Appeared outside StorageWeb"),
               "review": _l("Put in quarantine by an administrator"),
               "removed": _l("Disappeared outside StorageWeb")}          # de lo más grave a lo menos (repo.SEVERITY_ORDER)
# Su nombre corto, el de las fichas de la página (diseño T1): la página ya trata de lo de fuera de StorageWeb
KIND_SHORT_LABELS = {"mass": _l("Mass change"), "mismatch": _l("Its fingerprint does not match"),
                     "modified": _l("Modified outside"),
         "created": _l("Appeared outside"), "review": _l("Quarantined by hand"), "removed": _l("Disappeared outside")}
# Cuánto importa cada tipo (la columna Gravedad): bad = Grave, warn = Revisar, info = Info
KIND_TONES = {"mass": "bad", "mismatch": "bad", "modified": "warn", "created": "warn", "review": "warn", "removed": "info"}
# Qué significa cada tipo, en una línea (la cabecera de su grupo en la vista «Por tipo»)
KIND_HINTS = {"mass": _l("Many files at once: possible ransomware"),
              "mismatch": _l("Same size and date, different content"),
              "modified": _l("Another size or date, without going through StorageWeb"),
              "created": _l("A new file nobody uploaded through StorageWeb"),
              "review": _l("An administrator put its folder in quarantine: blocked until accepted"),
              "removed": _l("It is no longer there: someone deleted or took it out outside")}
OUTSIDE_KINDS = ("modified", "created", "removed")          # lo cambiado fuera de StorageWeb
ACTIVITY_DAYS = 90                                  # lo contado que se guarda (la pestaña Ahora)
CLOSED_DAYS = 365                                   # los casos aceptados que se guardan
BLOCKING_KINDS = repo.BLOCKING_KINDS

get = repo.get
count = repo.count
counts_by_kind = repo.counts_by_kind
open_in_places = repo.open_in_places      # los de una ubicación (su pestaña Búsqueda)
watch_figures = repo.watch_figures          # las cifras de la pestaña Ahora
open_roots = repo.open_roots


class QuarantinedError(Exception):
    """Ese archivo (o algo de dentro) está bloqueado por Integridad hasta que un administrador lo libere."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name
        self.message = _("«%(name)s» is blocked by Integrity: it changed outside StorageWeb or its content no longer "
                         "matches. An administrator has to release it.", name=name)


# --- los ajustes ---------------------------------------------------------------------------------------------------------

def settings_of(cfg: dict) -> dict:
    return cfg.get("integrity") or {}


def active(cfg: dict) -> bool:
    """Si hay algo que vigilar: con el índice de búsqueda (es el que lista y guarda las huellas)."""
    return cfg["finder"].get("engine") == "index"


def watching(cfg: dict) -> bool:
    return active(cfg) and bool(settings_of(cfg).get("watch_outside_enabled", True))


def verifying(cfg: dict) -> bool:
    return active(cfg) and bool(settings_of(cfg).get("verify_enabled", True))


def blocking(cfg: dict) -> bool:
    return active(cfg) and bool(settings_of(cfg).get("block_enabled", True))


def excluded(cfg: dict, root: dict, rel: str) -> bool:
    """Si ``rel`` de ``root`` no se vigila (``integrity.exclude``): el patrón vale dentro de la carpeta (``*.tmp``) o
    con la carpeta de StorageWeb delante, por su nombre o su nombre visible (``Proyectos/resultados/``)."""
    rules = settings_of(cfg).get("exclude") or ()
    if not rules or not rel:
        return False
    hidden = patterns.matcher(rules)
    return any(hidden(path, False) for path in {rel, f"{root['address']}/{rel}", f"{root.get('label') or ''}/{rel}"})


def bucket(at: float | str | datetime | None = None) -> str:
    """El trozo de 10 minutos de un momento (UTC): «2026-12-05T02:40»."""
    if at is None:
        moment = utcnow()
    elif isinstance(at, datetime):
        moment = at.astimezone(timezone.utc)
    elif isinstance(at, (int, float)):
        moment = datetime.fromtimestamp(at, timezone.utc)
    else:
        moment = datetime.fromisoformat(at)
    return moment.strftime("%Y-%m-%dT%H:") + f"{moment.minute // 10}0"


# --- apuntar -------------------------------------------------------------------------------------------------------------

def _iso(mtime: float | None) -> str | None:
    return datetime.fromtimestamp(mtime, timezone.utc).isoformat(timespec="seconds") if mtime else None


def add_activity(conn: Connection, place: str, kind: str, at: float | str | None = None, count: int = 1) -> None:
    repo.add_activity(conn, place, bucket(at), kind, count)


def record_outside(conn: Connection, cfg: dict, place: str, root: dict, rel: str, kind: str, before: dict | None,
                   after: dict | None, changed: float | None) -> None:
    """Algo cambió fuera de StorageWeb (``kind``: modified, created o removed): se cuenta y queda un caso abierto (uno
    por archivo: si ya lo había, se pone al día), con su auditoría. Lo cambiado o aparecido se bloquea mientras siga
    abierto; lo que desapareció, no (ya no hay nada que bloquear)."""
    add_activity(conn, place, kind, changed)
    now = now_iso()
    target = f"{root['address']}:/{rel}"
    family = ("removed",) if kind == "removed" else ("modified", "created")
    existing = next((row for each in family if (row := repo.open_for(conn, place, rel, each)) is not None), None)
    if existing is not None:
        repo.update_after(conn, existing["id"], now, _iso(changed), after or {})
        return
    repo.add_event(conn, kind, place, root["key"], root.get("label") or root["address"], rel, now, _iso(changed),
                   before, after)
    audit.log(conn, "integrity_changed", target, username="system", detail=_change_detail(kind, before, after))
    _note_blocked(conn, cfg, target, kind)


def _note_blocked(conn: Connection, cfg: dict, target: str, kind: str) -> None:
    """El archivo de un caso nuevo queda en cuarentena (si ese tipo bloquea y el bloqueo está encendido):
    ``integrity_blocked``, aparte del aviso de lo que pasó (``integrity_changed``/``integrity_mismatch``), para que
    los bloqueos y sus liberaciones (``integrity_accepted``, ``integrity_restored``) se sigan por su nombre."""
    if blocking(cfg) and kind in repo.BLOCKING_KINDS:
        audit.log(conn, "integrity_blocked", target, username="system", detail=detail_of(kind=kind))


RESTORABLE = ("modified", "mismatch")     # los casos que se cierran solos si el archivo vuelve a ser el de antes


def restored(conn: Connection, cfg: dict, place: str, rel: str, *, size: int | None = None, mtime: float | None = None,
             hash: str = "") -> int:
    """El archivo ``rel`` vuelve a ser el de antes del cambio (lo recuperaron de una copia, de git…): sus casos
    abiertos de :data:`RESTORABLE` se cierran solos (y deja de estar bloqueado). Con ``hash`` (su huella recién
    calculada), si es la que tenía antes; sin ella, si el tamaño y la fecha son los de antes (como decide el índice que
    un archivo no cambió). Devuelve cuántos cerró, con su auditoría ``integrity_restored``."""
    closed = []
    for kind in RESTORABLE:
        row = repo.open_for(conn, place, rel, kind)
        if row is None:
            continue
        if hash:
            same = bool(row["before_hash"]) and row["before_hash"] == hash
        else:
            same = (size is not None and row["before_size"] == size and row["before_mtime"] is not None
                    and mtime is not None and abs(float(row["before_mtime"]) - float(mtime)) <= 1)
        if same:
            closed.append(row)
    if closed:
        repo.close(conn, [r["id"] for r in closed], now_iso(), "system")
        for row in closed:
            audit.log(conn, "integrity_restored", storage.target_of(cfg, row["root_key"], rel), username="system",
                      detail=detail_of(kind=row["kind"]))
    return len(closed)


def _change_detail(kind: str, before: dict | None, after: dict | None) -> str:
    """El detalle de ``integrity_changed``: ``kind`` (modified, created o removed), los bytes de antes y de ahora
    (``size_before``, ``size_after``; el que hay) y las huellas SHA-256 enteras que se sepan, ``sha256_before`` y
    ``sha256_after``, para comprobarlas fuera."""
    before = {} if kind == "created" else before or {}
    after = {} if kind == "removed" else after or {}
    return detail_of(kind=kind, size_before=before.get("size"), size_after=after.get("size"),
                     sha256_before=before.get("hash"), sha256_after=after.get("hash"))


def has_open(conn: Connection, place: str, rel: str, kind: str) -> bool:
    """Si ``rel`` tiene un caso abierto de ese tipo."""
    return repo.open_for(conn, place, rel, kind) is not None


def has_restorable(conn: Connection, place: str, rel: str) -> bool:
    """Si ``rel`` tiene un caso abierto que se cerraría solo al volver a ser el de antes."""
    return any(repo.open_for(conn, place, rel, kind) is not None for kind in RESTORABLE)


def put_in_review(conn: Connection, cfg: dict, place: str, root: dict, dir_rel: str, files: list, user,
                  ip: str | None = None) -> int:
    """«Poner una carpeta en cuarentena»: cada uno de ``files`` (filas del índice: ``rel``, ``size``, ``mtime``,
    ``hash``…) que no esté excluido ni tenga ya un caso abierto pasa a un caso ``review``, bloqueado hasta que se acepte
    (como lo aparecido fuera). Para lo que se coló sin que se viera (otra copia de la carpeta, un respaldo devuelto a
    mano). Una línea en la auditoría para toda la carpeta (`integrity_quarantined`, con cuántos). Devuelve cuántos."""
    rels = [f["rel"] for f in files if not excluded(cfg, root, f["rel"])]
    taken = repo.open_rels(conn, place, rels)
    now, by = now_iso(), user["username"] if user else "system"
    added = 0
    for f in files:
        if f["rel"] in taken or f["rel"] not in rels:
            continue
        repo.add_event(conn, "review", place, root["key"], root.get("label") or root["address"], f["rel"], now, None,
                       {"size": f["size"], "mtime": f["mtime"], "hash": f["hash"] if f["hash_kind"] == "sha256" else "",
                        "verified_at": f["verified_at"]}, None, detail=by)
        added += 1
    target = f"{root['address']}:/{dir_rel}" if dir_rel else f"{root['address']}:/"
    audit.log(conn, "integrity_quarantined", target, username=by, ip=ip, detail=detail_of(count=added))
    return added


def open_files(conn: Connection) -> list:
    """Los casos abiertos de un archivo: ``(id, kind, place, root, rel)``."""
    return repo.open_files(conn)


def gone(conn: Connection, cfg: dict, rows: list) -> int:
    """Los casos de ``rows`` (de :func:`open_files`) cuyo archivo ya no está: se cierran (no queda nada que bloquear),
    con su auditoría ``integrity_gone``. Si estaba movido y el índice lo encuentra en otro sitio, el caso se vuelve a
    abrir allí (``repo.moved``)."""
    if not rows:
        return 0
    repo.close_gone(conn, [r["id"] for r in rows], now_iso())
    for row in rows:
        audit.log(conn, "integrity_gone", storage.target_of(cfg, row["root_key"], row["rel"]), username="system",
                  detail=detail_of(kind=row["kind"]))
    return len(rows)


def restorable(conn: Connection) -> list:
    """Los archivos con un caso abierto que se cerraría solo si vuelve a ser el de antes: ``(place, rel)``."""
    return repo.open_of_kinds(conn, RESTORABLE)


def record_mismatch(conn: Connection, cfg: dict, place: str, root: dict, rel: str, before: dict, after: dict) -> None:
    """La verificación leyó ``rel`` y su huella no coincide (el tamaño y la fecha sí): un caso abierto."""
    add_activity(conn, place, "mismatch")
    if repo.open_for(conn, place, rel, "mismatch") is not None:
        return
    repo.add_event(conn, "mismatch", place, root["key"], root.get("label") or root["address"], rel, now_iso(),
                   _iso(after.get("mtime")), before, after)
    audit.log(conn, "integrity_mismatch", f"{root['address']}:/{rel}", username="system",
              detail=detail_of(sha256_before=before.get("hash"), sha256_after=after.get("hash")))
    _note_blocked(conn, cfg, f"{root['address']}:/{rel}", "mismatch")


def check_mass(conn: Connection, cfg: dict, roots: dict[str, dict], changed: dict[str, list[dict]]) -> list[int]:
    """Después de una vuelta del índice: por carpeta, si lo cambiado fuera de StorageWeb en los últimos
    ``integrity.mass_minutes`` (por trozos de 10 minutos, de lo contado) llega a ``integrity.mass_files``, un aviso de
    cambio masivo (uno por carpeta mientras siga abierto). Uno ya aceptado («No es un problema») no vuelve a saltar por
    lo mismo: solo cuenta lo de después de él (si siguen cambiando muchos, sí, otro). ``changed``: lo de esta vuelta,
    por sitio (para enseñar unos nombres y las extensiones nuevas). Devuelve los avisos nuevos."""
    st = settings_of(cfg)
    if not st.get("mass_alert_enabled", True) or not watching(cfg):
        return []
    limit, minutes = int(st.get("mass_files") or 200), int(st.get("mass_minutes") or 10)
    since = bucket(utcnow() - timedelta(days=1))
    per_place: dict[str, list[tuple[str, int]]] = {}
    for row in repo.activity_since(conn, since, OUTSIDE_KINDS):
        per_place.setdefault(row["place"], []).append((row["bucket"], row["count"]))
    out = []
    for place, rows in per_place.items():
        root = roots.get(place)
        if root is None:
            continue
        last = repo.last_mass(conn, place, iso_ago(days=1))
        if last is not None and last["state"] == "open":
            continue                            # ya avisado: uno por carpeta mientras siga abierto
        # Aceptado: solo lo de después. Guarda lo que había en cada trozo cuando saltó (``counts``) y se descuenta, así
        # que lo nuevo cuenta aunque caiga en el mismo trozo de 10 minutos
        seen: dict | None = None
        if last is not None:
            try:
                seen = json.loads(last["detail"] or "{}").get("counts")
            except ValueError:
                seen = None
        # Uno sin ``counts`` (de antes de guardarlos): lo de los trozos hasta el suyo no cuenta
        before = bucket(last["seen_at"]) if last is not None and seen is None else ""
        seen = seen or {}
        all_totals: Counter = Counter()          # todo lo contado (lo que guarda el aviso, si salta)
        for key, n in rows:
            all_totals[key] += n
        totals = Counter({key: n for key, n in all_totals.items() if key > before})
        for key in list(totals):
            totals[key] = max(0, totals[key] - int(seen.get(key, 0)))
        keys = sorted(totals)
        best, best_from, best_to = 0, "", ""
        for i, start in enumerate(keys):        # la ventana de «minutes» que más tiene
            end = (datetime.fromisoformat(start) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")
            total = sum(totals[k] for k in keys[i:] if k < end)
            if total > best:
                best, best_from, best_to = total, start, end
        if best < limit:
            continue
        items = changed.get(place) or []
        exts = Counter(i["ext"] for i in items if i["kind"] == "created" and i.get("ext"))
        detail = json.dumps({"from": best_from, "to": best_to, "exts": dict(exts.most_common(5)),
                             "sample": [i["rel"] for i in items[:20]], "counts": dict(all_totals)}, ensure_ascii=False)
        event_id = repo.add_event(conn, "mass", place, root["key"], root.get("label") or root["address"], "",
                                  now_iso(), best_from, count=best, detail=detail)
        audit.log(conn, "integrity_mass_changed", f"{root['address']}:/", username="system",
                  detail=detail_of(count=best, since=best_from, until=best_to))
        out.append(event_id)
    return out


def cleanup(conn: Connection, cfg: dict | None = None) -> None:
    """Borra lo contado y los casos aceptados más viejos que ``integrity.activity_keep_days`` y ``closed_keep_days`` (0 =
    nunca)."""
    opts = (cfg or {}).get("integrity") or {}
    activity, closed = int(opts.get("activity_keep_days", ACTIVITY_DAYS)), int(opts.get("closed_keep_days", CLOSED_DAYS))
    if activity:
        repo.delete_activity_before(conn, bucket(utcnow() - timedelta(days=activity)))
    if closed:
        repo.delete_closed_before(conn, iso_ago(days=closed))


# --- revisar -------------------------------------------------------------------------------------------------------------

def page(conn: Connection, state: str = "open", kind: str = "", root_key: str = "", limit: int = 50,
         offset: int = 0) -> list[dict]:
    """Los casos, listos para la página (con ``detail`` de un aviso masivo ya leído)."""
    out = []
    for row in repo.page(conn, state=state, kind=kind, root_key=root_key, limit=limit, offset=offset):
        item = dict(row)
        try:
            item["info"] = json.loads(item["detail"]) if item["detail"] else {}
        except ValueError:
            item["info"] = {}
        out.append(item)
    return out


def accept(conn: Connection, cfg: dict, ids: list[int], user, ip: str | None = None) -> list[dict]:
    """«Es correcto»: esos casos se cierran (y su archivo deja de estar bloqueado). Devuelve los cerrados (el que los
    pide pone al día la huella de los ``mismatch``: es la nueva)."""
    rows = [dict(r) for r in (repo.get(conn, i) for i in ids) if r is not None and r["state"] == "open"]
    if not rows:
        return []
    repo.close(conn, [r["id"] for r in rows], now_iso(), user["username"] if user else None)
    for row in rows:
        target = storage.target_of(cfg, row["root_key"], row["rel"] if row["kind"] != "mass" else "")
        audit.log(conn, "integrity_accepted", target, username=user["username"] if user else "system", ip=ip,
                  detail=detail_of(kind=row["kind"]))
    conn.commit()
    return rows


def open_ids(conn: Connection, root_key: str = "", kind: str = "") -> list[int]:
    return repo.open_ids(conn, root_key, kind)


def case_paths(conn: Connection, state: str = "open", kind: str = "", root_key: str = "") -> list:
    """Dónde está cada caso de un archivo, para el árbol de la vista *Carpetas*."""
    return repo.case_paths(conn, state=state, kind=kind, root_key=root_key)


def in_folder(conn: Connection, place: str, rel: str, state: str = "open", kind: str = "", root_key: str = "") -> list:
    """Los casos de los archivos que están justo en ``rel`` (vista *Carpetas*), como diccionarios."""
    return [dict(r) for r in repo.in_folder(conn, place, rel, state=state, kind=kind, root_key=root_key)]


def open_ids_under(conn: Connection, place: str, rel: str) -> list[int]:
    """Los casos abiertos de una carpeta y de todo lo de dentro (*Liberar una carpeta…*)."""
    return repo.open_ids_under(conn, place, rel)


def moved(conn: Connection, place: str, rel: str, new_rel: str) -> None:
    repo.moved(conn, place, rel, new_rel)


# --- bloquear ------------------------------------------------------------------------------------------------------------

def _place(root: dict) -> str:
    from .finder.index import place_of  # noqa: PLC0415 (finder importa core)
    return place_of(root)


def blocked(conn: Connection, cfg: dict, root: dict, rels) -> set[str]:
    """De ``rels`` de ``root``, las bloqueadas (con ``integrity.block_enabled``)."""
    rels = [r for r in rels if r]
    if not rels or not blocking(cfg) or root["backend"].type == "unavailable":
        return set()
    return repo.blocked_at(conn, _place(root), rels)


def can_analyze(cfg: dict, user) -> bool:
    """Si ``user`` puede descargar lo que está en cuarentena para analizarlo: un administrador con el permiso
    ``download_quarantined``, que no da serlo (se da con un rol en uno de sus grupos: el de serie *Analista de cuarentena*)."""
    return user is not None and is_admin(user) and QUARANTINE in permissions_for(user, cfg)


def refuse(conn: Connection, cfg: dict, user, root: dict, rel: str, is_dir: bool = False, *, attempt: str = "",
           via: str = "", ip: str | None = None) -> None:
    """:class:`QuarantinedError` si ``rel`` (con ``is_dir``, o algo de dentro) está bloqueado: en cuarentena, para todos
    (también un administrador: lo libera con *Es correcto*, no lo saca a mano). Con ``attempt`` (qué se
    intentó: ``move``) y ``via`` (``core/vias``; sin ella, un trabajo), el intento queda en la auditoría
    (:func:`note_refused`); sin él, lo apunta quien llama (``guards.require_unblocked``, que antes mira si es un
    analista)."""
    if not rel or not blocking(cfg):
        return
    if root["backend"].type == "unavailable":
        return
    place = _place(root)
    if repo.blocked_at(conn, place, [rel]) or (is_dir and repo.blocked_under(conn, place, rel)):
        if attempt:
            note_refused(conn, f"{root['address']}:/{rel}", user["username"] if user else None, attempt, via, ip)
        raise QuarantinedError(rel.rsplit("/", 1)[-1])


REFUSED_SECONDS = 600       # un mismo intento (persona, archivo, vía) se apunta como mucho una vez en este tiempo
_REFUSED: dict[tuple[str, str, str], float] = {}
_REFUSED_LOCK = threading.Lock()


def note_refused(conn: Connection, target: str, username: str | None, attempt: str, via: str = "", ip: str | None = None) -> bool:
    """Un intento de usar algo en cuarentena, denegado: ``integrity_refused`` en la auditoría (``target``:
    ``<raíz>:/<ruta>``; ``attempt``: qué, ``action=`` en el detalle: ``download``, ``GET``, ``move``…; ``via``: por dónde,
    core/vias; un trabajo no la lleva). Un cliente que sincroniza lo reintentaría sin parar: una vez cada :data:`REFUSED_SECONDS` por
    persona (o IP, sin sesión), archivo y vía (en la memoria de este proceso). Devuelve si lo apuntó."""
    detail = detail_of(action=attempt, via=via)
    key = (username or ip or "", target, detail)
    now = time.monotonic()
    with _REFUSED_LOCK:
        if now - _REFUSED.get(key, float("-inf")) < REFUSED_SECONDS:
            return False
        if len(_REFUSED) >= 5000:
            for old in [k for k, at in _REFUSED.items() if now - at >= REFUSED_SECONDS]:
                del _REFUSED[old]
        _REFUSED[key] = now
    audit.log(conn, "integrity_refused", target, username=username, ip=ip, detail=detail)
    return True


# --- la página -----------------------------------------------------------------------------------------------------------

def activity(conn: Connection, days: int | None, kinds: tuple[str, ...] = (*OUTSIDE_KINDS, "verified", "mismatch")) -> list:
    """Lo contado los últimos ``days`` días (``None``: todo lo que se guarda): ``(place, bucket, kind, count)``."""
    return repo.activity_since(conn, bucket(utcnow() - timedelta(days=days)) if days else "", kinds)


def outside_since(conn: Connection, days: int) -> int:
    return sum(row["count"] for row in activity(conn, days, OUTSIDE_KINDS))


# --- avisos del Resumen --------------------------------------------------------------------------------------------------

@alerts.source("integrity", order=30)
def _integrity_alerts(ctx):
    """Los avisos del *Resumen* de lo que Integridad tiene abierto, un aviso por tipo. Sin el índice no hay
    vigilancia, y tampoco avisos."""
    if ctx.cfg.get("finder", {}).get("engine") != "index":
        return []
    with ctx.database() as conn:
        found = repo.counts_by_kind(conn)
        mass = repo.page(conn, state="open", kind="mass", limit=1)
    out = []
    if mass:
        row = mass[0]
        out.append(alerts.alert("bad", "integrity_mass_changed",
                                _("Possible encryption of files (ransomware) in «%(name)s»", name=row["root_label"]),
                                ngettext("%(num)s file changed outside StorageWeb in a few minutes.",
                                         "%(num)s files changed outside StorageWeb in a few minutes.", row["count"]),
                                "integrity", _("See what happened")))
    if found.get("mismatch"):
        out.append(alerts.alert("bad", "integrity_mismatch",
                                ngettext("%(num)s file whose content no longer matches its fingerprint",
                                         "%(num)s files whose content no longer matches their fingerprint",
                                         found["mismatch"]),
                                _("Same size and date, different content: a fault of the disk or a manipulation."),
                                "integrity", _("Review")))
    outside = found.get("modified", 0) + found.get("created", 0) + found.get("removed", 0)
    if outside:
        out.append(alerts.alert("warn", "integrity_modified",
                                ngettext("%(num)s file changed outside StorageWeb",
                                         "%(num)s files changed outside StorageWeb", outside),
                                _("They changed, appeared or disappeared on the storage without going through "
                                  "StorageWeb."),
                                "integrity", _("Review")))
    if found.get("review"):
        # Las carpetas que un administrador puso en cuarentena (la pestaña *Por revisar* en naranja)
        out.append(alerts.alert("info", "integrity_review",
                                ngettext("%(num)s file quarantined by hand", "%(num)s files quarantined by hand", found["review"]),
                                _("An administrator put their folder in quarantine: they stay blocked until they are "
                                  "accepted."),
                                "integrity", _("Review"), mark=True))
    return out
