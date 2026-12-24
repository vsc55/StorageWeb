"""API v1: los enlaces para compartir de cada persona (solo los suyos, con su dirección).

    GET    /api/v1/links[?state=]               mis enlaces
    POST   /api/v1/links                        crear uno ({address, path, mode, days, password, max_downloads, note})
    GET    /api/v1/links/{uid}                  uno mío (con su dirección)
    DELETE /api/v1/links/{uid}                  dejar de compartirlo
    GET    /api/v1/links/{uid}/activity         lo que ha pasado con él

Lo que cambia algo pide un token de escritura (o la sesión de la web). Las mismas comprobaciones y auditoría que la
web (``web/views/links.py``). Los de todos, para un administrador y sin su dirección, en ``/api/v1/admin/links``
(``admin/links.py``, que usa :func:`_link` y :func:`_activity` de aquí).
"""
from __future__ import annotations

from flask import abort, g, request

from ....core import links, storage
from ....i18n import _
from ...context import external_url, get_db, runtime, settings
from ...guards import audit_event, client_ip
from .common import _json, bp, require_write


def _link(row, *, with_url: bool = False) -> dict:
    """Un enlace para la API; con ``with_url``, su dirección (solo a su dueño y si no está revocado)."""
    # «root», su dirección (la de /api/v1/files/{root}/…): lo guardado es su clave
    out = {"uid": row["uid"], "address": storage.address_of(settings(), row["root_key"]), "path": row["rel"], "type": "dir" if row["is_dir"] else "file",
           "mode": row["mode"], "state": links.state(row), "created_at": row["created_at"],
           "expires_at": row["expires_at"], "max_downloads": row["max_downloads"], "downloads": row["downloads"],
           "uploads": row["uploads"], "has_password": bool(row["password_hash"]), "note": row["note"] or "",
           "last_used_at": row["last_used_at"]}
    if "owner" in row.keys():
        out["owner"] = row["owner"]
    if with_url and row["owner_id"] == g.user["id"] and out["state"] != "revoked":
        token = links.token_of(row, runtime().secrets_key)
        out["url"] = external_url("links.public", token=token) if token else None
    return out


def _own_link(uid: str):
    """El enlace ``uid`` si es de quien pregunta; si no, 404 (no se dice si existe). Los de otros, un administrador
    en ``/api/v1/admin/links``."""
    row = links.get(get_db(), uid)
    if row is None or row["owner_id"] != g.user["id"]:
        abort(404)
    return row


def _activity(uid: str) -> dict:
    """El resumen y los eventos de un enlace (también para ``admin/links.py``)."""
    summary = links.activity(get_db(), [uid]).get(uid, {})
    return {"summary": dict(summary), "events": [
        {"at": e["at"], "event": e["event"], "path": e["rel"], "ip": e["ip"], "user_agent": e["user_agent"],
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
        root = storage.root_at(g.user, cfg, str(data.get("address") or ""))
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
    audit_event("link_created", storage.target_of(settings(), row["root_key"], row['rel']), detail)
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
    audit_event("link_revoked", storage.target_of(settings(), row["root_key"], row['rel']), f"owner={row['owner']}")
    return "", 204


@bp.route("/links/<uid>/activity")
def links_activity(uid: str):
    _own_link(uid)
    return _activity(uid)
