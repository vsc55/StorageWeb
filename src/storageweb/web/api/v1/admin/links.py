"""API de administración: los enlaces para compartir de todos (*Acceso → Compartir*).

    GET    /api/v1/admin/links[?state=&user=]       los de todos (con ``owner``; nunca la dirección)
    GET    /api/v1/admin/links/{uid}                uno, de quien sea
    DELETE /api/v1/admin/links/{uid}                revocarlo (queda «revocado», con su historial)
    GET    /api/v1/admin/links/{uid}/activity       lo que ha pasado con él

Los propios de cada persona, con su dirección, están en ``/api/v1/links`` (``v1/links.py``). Un administrador nunca ve
la dirección de un enlace ajeno: la tiene su dueño (como en la web). Mismas funciones (``core/links``) y auditoría.
"""
from __future__ import annotations

from flask import abort, g, request

from .....core import links
from .....core import people, storage
from .....core.audit.details import detail_of
from .....i18n import _
from ....context import get_db, settings
from ....guards import audit_event, client_ip
from ..links import _activity, _link
from .common import admin_bp


def _link_or_404(uid: str):
    row = links.get(get_db(), uid)
    if row is None:
        abort(404)
    return row


@admin_bp.route("/links")
def links_list():
    """``state``: ``ok``, ``expired``, ``used_up`` o ``revoked``; ``user``: los de esa persona (``uid`` o nombre)."""
    items = [_link(r) for r in links.list_all(get_db())]
    state, who = request.args.get("state"), request.args.get("user")
    if state:
        items = [i for i in items if i["state"] == state]
    if who:
        owner = people.get_by_uid(get_db(), who) or people.get_by_username(get_db(), who)
        items = [i for i in items if owner is not None and i["owner"] == owner["username"]]
    return {"links": items}


@admin_bp.route("/links/<uid>")
def links_get(uid: str):
    return _link(_link_or_404(uid))


@admin_bp.route("/links/<uid>", methods=["DELETE"])
def links_revoke(uid: str):
    _link_or_404(uid)
    row = links.revoke(get_db(), uid, g.user, is_admin=True, ip=client_ip(), user_agent=request.user_agent.string)
    if row is None:
        abort(409, description=_("It was already revoked."))
    audit_event("link_revoked", storage.target_of(settings(), row["root_key"], row['rel']), detail_of(owner=row["owner"]))
    return "", 204


@admin_bp.route("/links/<uid>/activity")
def links_activity(uid: str):
    _link_or_404(uid)
    return _activity(uid)
