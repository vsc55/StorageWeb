"""API de administración: los servicios que se pueden cerrar para todos (*Seguridad → Bloqueos → Servicios*).

    GET    /api/v1/admin/services                    los servicios que se pueden cerrar y si lo están
    PUT    /api/v1/admin/services/{service}/closed   cerrarlo (con minutos y motivo) o cambiar su cierre
    DELETE /api/v1/admin/services/{service}/closed   abrirlo

Mismas funciones que ``web/views/settings/blocking.py``, y misma auditoría. Esta API no se cierra nunca (con ella se abren).
"""
from __future__ import annotations

from flask import abort, g

from .....core import blocking
from .....i18n import _
from ....context import get_db
from ....guards import audit_event
from ..common import _json
from .common import admin_bp


def _service(service: str, closures: dict) -> dict:
    entry = closures.get(service)
    return {"service": service, "label": str(blocking.SERVICE_LABELS[service]), "closed": entry is not None,
            "note": (entry or {}).get("note") or "", "until": (entry or {}).get("until"),
            "closed_by": (entry or {}).get("closed_by"), "closed_at": (entry or {}).get("closed_at")}


def _known(service: str) -> str:
    if service not in blocking.CLOSABLE:
        abort(404)
    return service


@admin_bp.route("/services")
def services_list():
    closures = blocking.stored(get_db())
    return {"services": [_service(s, closures) for s in blocking.CLOSABLE]}


@admin_bp.route("/services/<service>/closed", methods=["PUT"])
def services_close(service: str):
    """Cerrar ``service`` ``minutes`` (0 o sin él = hasta abrirlo), con un ``note`` que lee quien llega."""
    _known(service)
    data = _json()
    minutes = data.get("minutes", 0)
    if not isinstance(minutes, int) or minutes < 0:
        abort(400, description=_("«minutes» must be a whole number (0 = until removed)."))
    entry = blocking.close(get_db(), service, by=g.user["username"], note=str(data.get("note") or ""), minutes=minutes)
    audit_event("service_closed", service, blocking.closure_detail(service, entry))
    return _service(service, blocking.stored(get_db()))


@admin_bp.route("/services/<service>/closed", methods=["DELETE"])
def services_open(service: str):
    if blocking.reopen(get_db(), _known(service), by=g.user["username"]):
        audit_event("service_opened", service)
    return "", 204
