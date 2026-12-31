"""API v1: la papelera de cada persona (lo que ve en *Papelera*: lo suyo y, en las carpetas compartidas con el permiso
«Ver la papelera», lo que se borró allí).

    GET    /api/v1/trash[?root_key=&q=&sort=&order=&limit=&offset=]   lo que hay en la papelera (y de qué carpetas)
    GET    /api/v1/trash/{uid}[?path=]          un elemento; si es una carpeta, lo que tiene dentro
    GET    /api/v1/trash/{uid}/content[?path=]  descargarlo sin restaurarlo (una carpeta, en ZIP)
    POST   /api/v1/trash/{uid}/restore          restaurarlo ({path, on_conflict} o {path, destination})
    DELETE /api/v1/trash/{uid}[?path=]          eliminarlo para siempre
    POST   /api/v1/trash/empty                  vaciarla ({root_key}): una tarea en segundo plano (jobs.py)

Lo que cambia algo pide un token de escritura (o la sesión de la web). Las mismas comprobaciones, pasos y auditoría
que la web (``web/views/trash.py``).
"""
from __future__ import annotations

from flask import abort, g, request

from ....core import backends, jobs, storage, trash
from ....core.audit.details import detail_of
from ....core.permissions import PERMISSION_LABELS
from ....i18n import _
from ...errors import storage_failed
from ...context import get_db, settings
from ...downloads import send_entry, zip_response
from ...guards import audit_event, client_ip, deny, root_perms
from .common import _int_arg, _json, _place, bp, require_write

MAX_TRASH_PAGE = 1000
TRASH_SORTS = ("name", "deleted_at", "size", "type", "path", "deleted_by")  # los de la papelera (repo.SORTS)




def _require_see() -> None:
    if not trash.can_see(settings(), g.user):
        deny(403, "no_permission", _("You are not allowed to: %(action)s.",
                                     action=str(PERMISSION_LABELS["view_trash"]).lower()))


def _trash_item(uid: str):
    _require_see()
    row = trash.find(get_db(), settings(), g.user, uid)
    if row is None:
        abort(404)
    return row


def _trashed(row) -> dict:
    """Un elemento de la papelera para la API."""
    d = trash.describe(settings(), row, g.user)
    return {"uid": d["uid"], "name": d["name"], "type": "dir" if d["is_dir"] else "file", "size": d["size"],
            "size_complete": bool(d.get("size_complete", 1)), "address": d["address"], "owner": d.get("owner"),
            "root_label": d["root_label"], "path": d["rel"], "deleted_at": d["deleted_at"],
            "deleted_by": d.get("deleted_by"), "expires_at": d["expires_at"]}


@bp.route("/trash")
def trash_list():
    _require_see()
    cfg, conn = settings(), get_db()
    folders = trash.folders(conn, cfg, g.user)
    root_key = request.args.get("root_key", "")
    if root_key and root_key not in {f["root_key"] for f in folders}:
        abort(404, description=_("That folder has nothing in the trash."))
    sort = request.args.get("sort", "name")
    if sort not in TRASH_SORTS:
        abort(400, description=_("«sort» must be one of: %(keys)s.", keys=", ".join(TRASH_SORTS)))
    limit = _int_arg("limit", 100, MAX_TRASH_PAGE)
    offset = _int_arg("offset", 0, 10 ** 9)
    found = trash.visible(conn, cfg, g.user, root_key, query=request.args.get("q", "").strip(), sort=sort,
                          descending=request.args.get("order") == "desc", limit=limit + 1, offset=offset)
    return {"folders": [{"root_key": f["root_key"], "label": str(f["label"]), "count": f["count"], "size": f["size"]}
                        for f in folders],
            "offset": offset, "has_more": len(found) > limit, "items": [_trashed(r) for r in found[:limit]]}


@bp.route("/trash/<uid>")
def trash_get(uid: str):
    row = _trash_item(uid)
    body = _trashed(row)
    if row["is_dir"]:
        try:
            sub = trash.clean_sub(settings(), row, request.args.get("path", ""))
            entries = trash.browse(get_db(), settings(), row, sub)
        except trash.TrashError as exc:
            abort(404, description=exc.message)
        body["subpath"] = sub
        body["entries"] = [{"name": e["name"], "type": "dir" if e["is_dir"] else "file", "size": e["size"],
                            "path": e["sub"]} for e in entries]
    return body


@bp.route("/trash/<uid>/content")
def trash_content(uid: str):
    """Descargar sin restaurar (``path``: algo de dentro): un archivo tal cual; una carpeta, en ZIP."""
    row = _trash_item(uid)
    cfg = settings()
    if not trash.can_download(cfg, g.user, row):
        deny(403, "no_permission", _("You are not allowed to: %(action)s.",
                                     action=str(PERMISSION_LABELS["download"]).lower()))
    sub = request.args.get("path", "")
    try:
        root, rel = trash.download_target(get_db(), cfg, row, sub)
        entry = root["backend"].stat(rel)
    except (trash.TrashError, backends.BackendError, OSError):
        abort(404)
    if entry is None:
        abort(404)
    rv = zip_response(cfg, [(root, rel)]) if entry.is_dir else send_entry(root, rel, entry)
    audit_event("download", storage.target_of(settings(), row["root_key"], backends.join_rel(row['rel'], sub) if sub else row['rel']), detail_of(mode="trash"))
    return rv


@bp.route("/trash/<uid>/restore", methods=["POST"])
def trash_restore(uid: str):
    """A su sitio (``on_conflict``: ``keep`` con otro nombre o ``replace`` si ya hay algo con ese nombre; sin él, 409) o a
    otra carpeta (``destination``: nunca reemplaza). ``path``: solo algo de dentro de una carpeta borrada."""
    require_write()
    row = _trash_item(uid)
    data = _json()
    cfg, sub = settings(), str(data.get("path") or "")
    try:
        if data.get("destination") is not None:
            dst_root, dst_dir = _place(data["destination"], "destination")
            if "upload" not in root_perms(dst_root):
                deny(403, "no_permission", _("You are not allowed to upload files here"))
            target, address = trash.restore_to(get_db(), cfg, g.user, row, dst_root, dst_dir, sub=sub,
                                               ip=client_ip()), dst_root["address"]
        else:
            on_conflict = data.get("on_conflict")
            if on_conflict not in (None, "keep", "replace"):
                abort(400, description=_("«on_conflict» must be «keep» or «replace»."))
            root, target = trash.restore(get_db(), cfg, g.user, row, on_conflict, ip=client_ip(), sub=sub)
            address = root["address"]
    except trash.TrashConflict as exc:
        return {"error": _("There is already something called «%(name)s» there: send «on_conflict» «keep» (restore it with "
                           "another name) or «replace».", name=exc.name), "name": exc.name}, 409
    except trash.TrashError as exc:
        abort(409, description=exc.message)
    return {"address": address, "path": target, "name": backends.name_of(target)}


@bp.route("/trash/<uid>", methods=["DELETE"])
def trash_purge(uid: str):
    """Eliminarlo para siempre (``path``: solo algo de dentro de una carpeta borrada)."""
    require_write()
    row = _trash_item(uid)
    try:
        trash.purge(get_db(), settings(), row, g.user["username"], ip=client_ip(), sub=request.args.get("path", ""))
    except trash.TrashError as exc:
        raise storage_failed(exc) from exc
    return "", 204


@bp.route("/trash/empty", methods=["POST"])
def trash_empty():
    """Vaciar lo que se ve (o lo de una carpeta: ``root_key``). Puede ser mucho: una tarea en segundo plano (202), que
    se sigue en ``/api/v1/jobs/{id}``."""
    require_write()
    _require_see()
    from ...views.jobs import start_empty, view_of  # noqa: PLC0415 (jobs importa las vistas)
    data = request.get_json(silent=True) or {}
    try:
        job = start_empty(str(data.get("root_key") or ""))
    except jobs.JobError as exc:
        return {"error": exc.message}, exc.status
    return view_of(job), 202
