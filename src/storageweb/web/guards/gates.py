"""Lo primero de cada petición: las direcciones IP bloqueadas (``ip_gate``) y el modo mantenimiento mientras se
restaura una copia (``maintenance_gate``: 503).
"""
from __future__ import annotations

from flask import Response, g, request

from ...core import backups, ipban
from ...i18n import _
from ..context import get_db, static_request
from .common import client_ip, deny, wants_json
from .current_user import DAV_BLUEPRINT


def ip_gate() -> None:
    """Primer filtro: una IP bloqueada no llega a nada más (salvo los ficheros de static/, públicos: sin consultar la
    base de datos por cada uno)."""
    if static_request():
        return
    if ipban.banned(get_db(), client_ip()):
        deny(403, "ip_banned", _("Your IP address is blocked. Contact the administrator."))


def maintenance_gate():
    """Mientras se restaura una copia (``backups.RESTORING``), el resto de peticiones esperan fuera: 503. Menos
    ``/healthz``, que dice «restaurando» con un 200: con un 503, Docker daría el contenedor por no sano y un
    orquestador (Kubernetes, Swarm, autoheal) podría reiniciarlo a mitad de la restauración."""
    if not backups.RESTORING.is_set() or request.endpoint in ("static", "health.healthz"):
        return None
    message = _("A backup is being restored. Try again in a moment.")
    g.deny_reason = "maintenance"
    if request.blueprint == DAV_BLUEPRINT or wants_json():
        return Response(f"503 Service Unavailable\n{message}\n", 503, mimetype="text/plain",
                        headers={"Retry-After": "30"})
    from ..errors import error_page  # noqa: PLC0415 (errors importa de aquí)
    return Response(error_page(503, _("Under maintenance"), message), 503, headers={"Retry-After": "30"})
