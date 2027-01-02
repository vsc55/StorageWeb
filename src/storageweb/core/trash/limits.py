"""Límites de tamaño y limpieza (tarea ``trash_cleanup``), el resumen de *Sistema → Papelera* y del Resumen, y el
aviso de una papelera casi llena."""
from __future__ import annotations

import time

from ...clock import iso_ago
from .. import audit
from ...db.types import Connection, DatabaseError
from ...db.repositories import trash as repo
from .. import people
from ...i18n import N_, _, ngettext, _l
from .. import alerts, backends, maintenance, quota, storage
from ..audit.details import detail_of
from . import listing, restoring
from .common import HOME, MB, MEASURE_SECONDS, NEAR_LIMIT, TASK_SECONDS, TrashError, _base, _deadline, _late, _log, section


def size_limit(cfg: dict, root: dict) -> int:
    """Bytes que puede ocupar la papelera de ``root`` (0 = sin límite): lo menor de ``trash.max_mb`` y
    ``trash.max_percent`` (de su cuota; sin cuota, del tamaño de su almacenamiento si se sabe)."""
    opts = section(cfg)
    limits = []
    if int(opts.get("max_mb") or 0):
        limits.append(int(opts["max_mb"]) * MB)
    percent = int(opts.get("max_percent") or 0)
    if percent:
        base = quota.limit_bytes(root)
        if not base:
            try:
                space = root["backend"].space("") or {}
            except Exception:  # noqa: BLE001 (sin saberlo, ese límite no se aplica)
                space = {}
            base = 0 if space.get("unlimited") else int(space.get("total") or 0)
        if base:
            limits.append(base * percent // 100)
    return min(limits) if limits else 0


def _enforce_size(conn: Connection, cfg: dict, root: dict, seconds: float | None = None) -> int:
    """Mientras la papelera de ``root`` pase de su límite, elimina lo más antiguo (por tandas; ``seconds``: como
    mucho, lo demás en la siguiente). Lo que ocupa, de ``trash_usage`` (sin recorrer). Devuelve cuántos."""
    limit = size_limit(cfg, root)
    if not limit:
        return 0
    location_uid, base = root.get("location_uid") or "", _base(root)
    place = repo.usage(conn, location_uid, base)
    total = int(place["size"] or 0) if place else 0
    deadline = _deadline(seconds)
    removed, after = 0, None
    while total > limit and not _late(deadline):
        batch = repo.oldest_batch(conn, location_uid, base, after)
        if not batch:
            break
        for item in batch:
            if total <= limit or _late(deadline):
                break
            after = (item["deleted_at"], item["id"])
            try:
                restoring.purge(conn, cfg, item, "system", "size", root=root, log=False)
            except TrashError:
                _log.warning("Could not purge %s from the trash", item["uid"], exc_info=True)
                continue
            total -= int(item["size"] or 0)
            removed += 1
    return removed


def keep_within(conn: Connection, cfg: dict, root: dict) -> None:
    """Algo acaba de entrar en la papelera de ``root``: si se pasa del límite, lo más antiguo se va. Aquí solo un momento;
    lo que quede, la limpieza de cada hora."""
    removed = _enforce_size(conn, cfg, root, seconds=MEASURE_SECONDS)
    if removed:
        audit.log(conn, "trash_cleaned", None, username="system", detail=detail_of(old_count=0, oversize_count=removed))


def summary(conn: Connection, cfg: dict) -> list[dict]:
    """Cada carpeta con algo en la papelera (para *Sistema → Papelera*): ``label``, ``count``, ``size``, ``oldest_at``,
    ``root_key`` (la de ``/trash?root_key=``), ``location_uid`` (su ubicación, o vacío en el disco), ``limit`` (bytes, 0 = sin
    límite) y ``percent`` del límite."""
    rows = []
    for place in repo.usages(conn):
        limit = size_limit(cfg, listing.place_root(conn, cfg, place))
        size = int(place["size"] or 0)
        rows.append({"label": listing.folder_label(cfg, place), "count": place["items"], "size": size,
                     "oldest_at": place["oldest_at"],
                     # La carpeta, como la pide la papelera (?root_key=): la personal de alguien o la compartida
                     "root_key": f"home:{place['owner_id']}" if place["root_key"] == HOME else place["root_key"],
                     "location_uid": place["location_uid"] or "",
                     "partial_items": int(place["partial_items"] or 0), "limit": limit,
                     "percent": round(size * 100 / limit) if limit else None})
    return rows


def overview(conn: Connection, cfg: dict) -> dict:
    """Para el Resumen de la administración, de los totales de cada sitio (sin recorrer nada ni tocar el
    almacenamiento): ``count``, ``size`` (y de eso, ``local_size`` en el disco del servidor), ``partial_items`` (alguno sin terminar de medir: «al menos»), ``folders`` (con
    algo), ``near`` (las que pasan de :data:`NEAR_LIMIT`) y ``enabled``."""
    places = repo.usages(conn)
    near = 0
    for place in places:
        limit = _cheap_limit(conn, cfg, place)
        if limit and int(place["size"] or 0) * 100 >= limit * NEAR_LIMIT:
            near += 1
    return {"count": sum(int(p["items"] or 0) for p in places), "size": sum(int(p["size"] or 0) for p in places),
            "local_size": sum(int(p["size"] or 0) for p in places if not p["location_uid"]),
            "partial_items": sum(int(p["partial_items"] or 0) for p in places), "folders": len(places), "near": near,
            "enabled": bool(section(cfg).get("enabled", True))}


def _cheap_limit(conn: Connection, cfg: dict, place) -> int:
    """El límite de la papelera de un sitio sin tocar su almacenamiento (los avisos se calculan en cada página de la
    administración): en una ubicación remota, solo ``max_mb`` y el % de la cuota (no el del tamaño, que habría que
    preguntar); en el disco, :func:`size_limit` (medir el disco es inmediato)."""
    if not place["location_uid"]:
        return size_limit(cfg, listing.place_root(conn, cfg, place))
    opts = section(cfg)
    limits = [int(opts["max_mb"]) * MB] if int(opts.get("max_mb") or 0) else []
    percent = int(opts.get("max_percent") or 0)
    if percent:
        if place["root_key"] == HOME:
            owner = people.get_by_id(conn, place["owner_id"]) if place["owner_id"] else None
            quota_mb = storage.home_quota_mb(owner, cfg) if owner is not None else 0
        else:
            share = next((s for s in cfg["storage"]["shares"] if s["uid"] == place["root_key"]), None)
            quota_mb = int(share.get("quota_mb") or 0) if share else 0
        if quota_mb:
            limits.append(quota_mb * MB * percent // 100)
    return min(limits) if limits else 0


@alerts.source("trash", order=72)
def _near_limit(ctx) -> list[dict]:
    """Una papelera que pasa del 90 % de su límite: la limpieza va a empezar a eliminar lo más antiguo."""
    opts = ctx.cfg.get("trash") or {}
    if not (opts.get("max_mb") or opts.get("max_percent")) or not ctx.cfg.get("database"):
        return []
    try:
        with ctx.database() as conn:
            near = []
            for place in repo.usages(conn):
                limit = _cheap_limit(conn, ctx.cfg, place)
                if limit and int(place["size"] or 0) * 100 >= limit * NEAR_LIMIT:
                    near.append(listing.folder_label(ctx.cfg, place))
    except (DatabaseError, backends.BackendError, OSError):
        return []
    if not near:
        return []
    return [alerts.alert("warn", "trash_near_limit",
                         ngettext("The trash of %(num)s folder is almost full", "The trash of %(num)s folders is almost full",
                                  len(near)),
                         _("When it passes its limit, the cleanup deletes the oldest for good: %(names)s.",
                           names=", ".join(sorted(near))), "trash", _("See the trash"))]


def cleanup(conn: Connection, cfg: dict, seconds: float | None = None, run=None) -> dict:
    """Lo que hace la tarea ``trash_cleanup``: por días y por tamaño, por tandas (``seconds``: como mucho; lo que
    quede, en la siguiente). Una sola entrada de auditoría con cuántos (la tarea). Devuelve ``{"days": n, "size": n}``."""
    found = {"days": 0, "size": 0}
    deadline = _deadline(seconds)
    root_of = listing.roots_cache(conn, cfg)
    days = int(section(cfg).get("keep_days") or 0)
    if days:
        before, after = iso_ago(days=days), None
        while not _late(deadline):
            batch = repo.older_than(conn, before, after)
            if not batch:
                break
            for item in batch:
                if _late(deadline) or (run is not None and run.cancel):
                    break
                after = (item["deleted_at"], item["id"])
                if run is not None:
                    run.step(item["name"])
                try:
                    restoring.purge(conn, cfg, item, "system", "days", root=root_of(item), log=False)
                    found["days"] += 1
                except TrashError:
                    _log.warning("Could not purge %s from the trash", item["uid"], exc_info=True)
    if section(cfg).get("max_mb") or section(cfg).get("max_percent"):
        for place in repo.usages(conn):
            if _late(deadline) or (run is not None and run.cancel):
                break
            left = deadline - time.monotonic() if deadline is not None else None
            found["size"] += _enforce_size(conn, cfg, listing.place_root(conn, cfg, place), seconds=left)
    return found


@maintenance.task("trash_cleanup", minutes=60, order=78, cancellable=True, icon="delete", topic="trash", details_page="trash",
                  audit_links={"old_count": "trash_cleaned", "oversize_count": "trash_cleaned"},
                  label=_l("Trash cleanup"),
                  hint=_l("Deletes for good what is past the days or the size of the trash."))
def _cleanup_task(conn: Connection, cfg: dict, run: maintenance.Run) -> None:
    """Cada hora una pasada de :data:`TASK_SECONDS`; a mano, hasta el final."""
    found = cleanup(conn, cfg, seconds=None if run.by_hand else TASK_SECONDS, run=run)
    if any(found.values()):
        audit.log(conn, "trash_cleaned", username=run.by, ip=run.ip,
                  detail=detail_of(old_count=found["days"], oversize_count=found["size"]))
    run.figure("old_count", found["days"], N_("Deleted for good for their age"), "fixed")
    run.figure("oversize_count", found["size"], N_("Deleted for good to stay under the size limit"), "fixed")


# Lo de cada raíz, de los totales de cada sitio (las métricas para Prometheus: nunca por persona)
totals_by_root = repo.totals_by_root
