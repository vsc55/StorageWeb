"""API de administración: las direcciones IP bloqueadas y las permitidas (*Seguridad → Bloqueos*).

    GET    /api/v1/admin/ip-rules[?kind=ban|allow]  las IP bloqueadas y las permitidas
    POST   /api/v1/admin/ip-rules                   bloquear (con minutos, en todo o en unos servicios) o permitir una IP o red
    DELETE /api/v1/admin/ip-rules/{rule_id}         quitar un bloqueo o un permiso

Mismas funciones que ``web/views/settings/blocking.py``, y misma auditoría.
"""
from __future__ import annotations

from flask import abort, g, request

from .....core import blocking
from .....core.audit.details import detail_of
from .....i18n import _
from ....context import get_db
from ....guards import audit_event, client_ip
from ..common import _json
from .common import admin_bp


def _rule(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "network": r["network"], "note": r["note"] or "",
            "automatic": bool(r["automatic"]), "created_by": r["created_by"], "created_at": r["created_at"],
            "expires_at": r["expires_at"], "services": list(blocking.services_of(r))}


@admin_bp.route("/ip-rules")
def ip_rules_list():
    return {"rules": [_rule(r) for r in blocking.list_all(get_db(), request.args.get("kind") or None)]}


@admin_bp.route("/ip-rules", methods=["POST"])
def ip_rules_create():
    """Bloquear (``kind: ban``, con ``minutes``; 0 = hasta quitarlo) o permitir siempre (``allow``) una IP o red."""
    data = _json()
    kind, note = data.get("kind"), str(data.get("note") or "")
    if kind not in ("ban", "allow"):
        abort(400, description=_("«kind» must be «ban» or «allow»."))
    minutes = data.get("minutes", 0)
    if not isinstance(minutes, int) or minutes < 0:
        abort(400, description=_("«minutes» must be a whole number (0 = until removed)."))
    services = data.get("services") or list(blocking.SERVICES)
    if not isinstance(services, list) or not services or any(s not in blocking.SERVICES for s in services):
        abort(400, description=_("«services» must be a list of: %(services)s.", services=", ".join(blocking.SERVICES)))
    try:
        if kind == "ban":
            net = blocking.ban(get_db(), str(data.get("network") or ""), by=g.user["username"], note=note,
                            minutes=minutes, current_ip=client_ip(), services=services)
            audit_event("ip_banned", net, blocking.manual_detail(note, services))
        else:
            net = blocking.allow(get_db(), str(data.get("network") or ""), by=g.user["username"], note=note)
            audit_event("ip_allowed", net, detail_of(note=note[:200]))
    except blocking.IPBanError as exc:
        abort(400, description=exc.message)
    rule = next(r for r in blocking.list_all(get_db(), kind) if r["network"] == net)
    return _rule(rule), 201


@admin_bp.route("/ip-rules/<int:rule_id>", methods=["DELETE"])
def ip_rules_delete(rule_id: int):
    rule = blocking.remove(get_db(), rule_id)
    if rule is None:
        abort(404)
    audit_event("ip_unbanned" if rule["kind"] == "ban" else "ip_allow_removed", rule["network"])
    return "", 204
