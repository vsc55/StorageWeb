"""API v1: lo de cada persona. Su papelera, sus enlaces para compartir y sus tareas en segundo plano.

    GET    /api/v1/trash[?folder=&q=&sort=&order=&limit=&offset=]   lo que hay en la papelera (y de qué carpetas)
    GET    /api/v1/trash/{uid}[?path=]          un elemento; si es una carpeta, lo que tiene dentro
    GET    /api/v1/trash/{uid}/content[?path=]  descargarlo sin restaurarlo (una carpeta, en ZIP)
    POST   /api/v1/trash/{uid}/restore          restaurarlo ({path, mode} o {path, destination})
    DELETE /api/v1/trash/{uid}[?path=]          eliminarlo para siempre
    POST   /api/v1/trash/empty                  vaciarla ({folder}): una tarea en segundo plano
    GET    /api/v1/links[?state=]               mis enlaces
    POST   /api/v1/links                        crear uno ({root, path, mode, days, password, max_downloads, note})
    GET    /api/v1/links/{uid}                  uno mío (con su dirección)
    DELETE /api/v1/links/{uid}                  dejar de compartirlo
    GET    /api/v1/links/{uid}/activity         lo que ha pasado con él
    GET    /api/v1/jobs                         mis tareas en segundo plano
    GET    /api/v1/jobs/{job_id}                cómo va una
    POST   /api/v1/jobs/{job_id}/cancel         cancelarla

Lo que cambia algo pide un token de escritura (o la sesión de la web). Las mismas comprobaciones, pasos y auditoría
que la web (``web/views/trash.py``, ``web/views/links.py``, ``web/views/jobs.py``). Los enlaces de todos, para un
administrador, en ``/api/v1/admin/links`` (``admin/links.py``).
"""
from __future__ import annotations

from flask import abort, g, request

from ....core import backends, jobs, links, storage, trash
from ....core.permissions import PERMISSION_LABELS
from ....i18n import _
from ...context import external_url, get_db, runtime, settings
from ...downloads import send_entry, zip_response
from ...guards import audit_event, client_ip, deny, root_perms
from .common import _int_arg, _json, _place, bp, require_write

MAX_TRASH_PAGE = 1000
TRASH_SORTS = ("name", "deleted", "size", "type", "where", "by")  # los de la papelera (repo.SORTS)


# --------------------------------------------------------------------------- papelera

def _require_see() -> None:
    if not trash.can_see(settings(), g.user):
        deny(403, "no_permission", _("You are not allowed to: %(action)s.",
                                     action=str(PERMISSION_LABELS["trash"]).lower()))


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
            "size_complete": bool(d.get("size_complete", 1)), "root": d["root"], "owner": d.get("owner"),
            "folder": d["folder_label"], "path": d["rel"], "deleted_at": d["deleted_at"],
            "deleted_by": d.get("deleted_by"), "expires": d["expires"]}


@bp.route("/trash")
def trash_list():
    _require_see()
    cfg, db = settings(), get_db()
    folders = trash.folders(db, cfg, g.user)
    folder = request.args.get("folder", "")
    if folder and folder not in {f["key"] for f in folders}:
        abort(404, description=_("That folder has nothing in the trash."))
    sort = request.args.get("sort", "name")
    if sort not in TRASH_SORTS:
        abort(400, description=_("«sort» must be one of: %(keys)s.", keys=", ".join(TRASH_SORTS)))
    limit = _int_arg("limit", 100, MAX_TRASH_PAGE)
    offset = _int_arg("offset", 0, 10 ** 9)
    found = trash.visible(db, cfg, g.user, folder, query=request.args.get("q", "").strip(), sort=sort,
                          descending=request.args.get("order") == "desc", limit=limit + 1, offset=offset)
    return {"folders": [{"key": f["key"], "label": str(f["label"]), "count": f["count"], "size": f["size"]}
                        for f in folders],
            "offset": offset, "more": len(found) > limit, "items": [_trashed(r) for r in found[:limit]]}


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
        body["inside"] = sub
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
    audit_event("download", f"{row['root']}:/{backends.join_rel(row['rel'], sub) if sub else row['rel']}", "trash api")
    if entry.is_dir:
        return zip_response(cfg, [(root, rel)])
    return send_entry(root, rel, entry)


@bp.route("/trash/<uid>/restore", methods=["POST"])
def trash_restore(uid: str):
    """A su sitio (``mode``: ``keep`` con otro nombre o ``replace`` si ya hay algo con ese nombre; sin él, 409) o a
    otra carpeta (``destination``: nunca reemplaza). ``path``: solo algo de dentro de una carpeta borrada."""
    require_write()
    row = _trash_item(uid)
    data = _json()
    cfg, sub = settings(), str(data.get("path") or "")
    try:
        if data.get("destination") is not None:
            dst, dst_dir = _place(data["destination"], "destination")
            if "upload" not in root_perms(dst):
                deny(403, "no_permission", _("You are not allowed to upload files here"))
            target, root_name = trash.restore_to(get_db(), cfg, g.user, row, dst, dst_dir, sub=sub,
                                                 ip=client_ip()), dst["name"]
        else:
            mode = data.get("mode")
            if mode not in (None, "keep", "replace"):
                abort(400, description=_("«mode» must be «keep» or «replace»."))
            root, target = trash.restore(get_db(), cfg, g.user, row, mode, ip=client_ip(), sub=sub)
            root_name = root["name"]
    except trash.TrashConflict as exc:
        return {"error": _("There is already something called «%(name)s» there: send «mode» «keep» (restore it with "
                           "another name) or «replace».", name=exc.name), "name": exc.name}, 409
    except trash.TrashError as exc:
        abort(409, description=exc.message)
    return {"root": root_name, "path": target, "name": backends.name_of(target)}


@bp.route("/trash/<uid>", methods=["DELETE"])
def trash_purge(uid: str):
    """Eliminarlo para siempre (``path``: solo algo de dentro de una carpeta borrada)."""
    require_write()
    row = _trash_item(uid)
    try:
        trash.purge(get_db(), settings(), row, g.user["username"], ip=client_ip(), sub=request.args.get("path", ""))
    except trash.TrashError as exc:
        abort(502, description=exc.message)
    return "", 204


@bp.route("/trash/empty", methods=["POST"])
def trash_empty():
    """Vaciar lo que se ve (o lo de una carpeta: ``folder``). Puede ser mucho: una tarea en segundo plano (202), que
    se sigue en ``/api/v1/jobs/{id}``."""
    require_write()
    _require_see()
    from ...views.jobs import start_empty, view_of  # noqa: PLC0415 (jobs importa las vistas)
    data = request.get_json(silent=True) or {}
    try:
        job = start_empty(str(data.get("folder") or ""))
    except jobs.JobError as exc:
        return {"error": exc.message}, exc.status
    return view_of(job), 202


# --------------------------------------------------------------------------- enlaces para compartir

def _link(row, *, with_url: bool = False) -> dict:
    """Un enlace para la API; con ``with_url``, su dirección (solo a su dueño y si no está revocado)."""
    out = {"uid": row["uid"], "root": row["root"], "path": row["rel"], "type": "dir" if row["is_dir"] else "file",
           "mode": row["mode"], "state": links.state(row), "created_at": row["created_at"],
           "expires_at": row["expires_at"], "max_downloads": row["max_downloads"], "downloads": row["downloads"],
           "uploads": row["uploads"], "password": bool(row["password_hash"]), "note": row["note"] or "",
           "last_used_at": row["last_used_at"]}
    if "owner" in row.keys():
        out["owner"] = row["owner"]
    if with_url and row["user_id"] == g.user["id"] and out["state"] != "revoked":
        token = links.token_of(row, runtime().secrets_key)
        out["url"] = external_url("links.public", token=token) if token else None
    return out


def _own_link(uid: str):
    """El enlace ``uid`` si es de quien pregunta; si no, 404 (no se dice si existe). Los de otros, un administrador
    en ``/api/v1/admin/links``."""
    row = links.get(get_db(), uid)
    if row is None or row["user_id"] != g.user["id"]:
        abort(404)
    return row


def _activity(uid: str) -> dict:
    """El resumen y los eventos de un enlace (también para ``admin/links.py``)."""
    summary = links.activity(get_db(), [uid]).get(uid, {})
    return {"summary": dict(summary), "events": [
        {"at": e["at"], "event": e["event"], "path": e["path"], "ip": e["ip"], "user_agent": e["user_agent"],
         "detail": e["detail"]} for e in links.events(get_db(), uid)]}


@bp.route("/links")
def links_list():
    items = [_link(r) for r in links.for_user(get_db(), g.user)]
    state = request.args.get("state", "")
    if state:
        items = [i for i in items if i["state"] == state]
    return {"links": items}


@bp.route("/links", methods=["POST"])
def links_create():
    """Un enlace nuevo. La dirección (con su secreto) va en ``url``."""
    require_write()
    data = _json()
    cfg = settings()
    try:
        root = storage.find_root(g.user, cfg, str(data.get("root") or ""))
    except storage.RootNotFound:
        abort(404, description=_("Folder not found"))
    days, limit = data.get("days"), data.get("max_downloads")
    if (days is not None and not isinstance(days, int)) or (limit is not None and not isinstance(limit, int)):
        abort(400, description=_("Write whole numbers for the days and the downloads."))
    try:
        row, token = links.create(get_db(), cfg, runtime().secrets_key, g.user, root, str(data.get("path") or ""),
                                  mode=str(data.get("mode") or "download"), days=days,
                                  password=str(data.get("password") or ""), max_downloads=limit,
                                  note=str(data.get("note") or ""))
    except links.LinkError as exc:
        abort(400, description=exc.message)
    detail = ", ".join(filter(None, [row["mode"], f"{days}d" if days else None,
                                     "password" if row["password_hash"] else None,
                                     f"max={row['max_downloads']}" if row["max_downloads"] else None, "api"]))
    audit_event("link_created", f"{row['root']}:/{row['rel']}", detail)
    links.record(get_db(), row, "created", ip=client_ip(), user_agent=request.user_agent.string,
                 detail=f"{g.user['username']}: {detail}")
    return {**_link(row), "url": external_url("links.public", token=token)}, 201


@bp.route("/links/<uid>")
def links_get(uid: str):
    return _link(_own_link(uid), with_url=True)


@bp.route("/links/<uid>", methods=["DELETE"])
def links_revoke(uid: str):
    """Dejar de compartir: el enlace y su historial se quedan (``revoked``)."""
    require_write()
    _own_link(uid)
    row = links.revoke(get_db(), uid, g.user, ip=client_ip(), user_agent=request.user_agent.string)
    if row is None:
        abort(409, description=_("It was already removed."))
    audit_event("link_revoked", f"{row['root']}:/{row['rel']}", f"owner={row['owner']} api")
    return "", 204


@bp.route("/links/<uid>/activity")
def links_activity(uid: str):
    _own_link(uid)
    return _activity(uid)


# --------------------------------------------------------------------------- tareas en segundo plano

def _job(job_id: str):
    job = jobs.get(job_id, g.user["id"])
    if job is None:
        abort(404)
    return job


@bp.route("/jobs")
def jobs_list():
    from ...views.jobs import view_of  # noqa: PLC0415
    return {"jobs": [view_of(j) for j in jobs.for_user(g.user["id"])]}


@bp.route("/jobs/<job_id>")
def jobs_get(job_id: str):
    from ...views.jobs import view_of  # noqa: PLC0415
    return view_of(_job(job_id))


@bp.route("/jobs/<job_id>/cancel", methods=["POST"])
def jobs_cancel(job_id: str):
    from ...views.jobs import view_of  # noqa: PLC0415
    require_write()
    _job(job_id)
    return view_of(jobs.cancel(job_id, g.user["id"]))
