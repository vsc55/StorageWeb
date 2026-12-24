"""Lo primero de cada petición: las direcciones IP bloqueadas (``ip_gate``), los servicios cerrados
(``service_gate``: 503) y el modo mantenimiento mientras se restaura una copia (``maintenance_gate``: 503).
"""
from __future__ import annotations

from flask import Response, g, request

from ...core import backups, blocking
from ...i18n import _
from ..context import get_db, settings, static_request
from .common import client_ip, deny, wants_json
from .current_user import DAV_BLUEPRINT


# Lo que va a programas (la API, el canje de /connect y cualquier petición con un token): el servicio «api»
PROGRAM_PATHS = ("/api/v1", "/connect/token", "/connect/desktop")


def request_service() -> str:
    """A qué servicio va esta petición (core/blocking.SERVICES), para los bloqueos de IP de un servicio: ``webdav`` (la
    unidad de red), ``api`` (la API, el canje de /connect y cualquier petición con un token Bearer), ``links`` (los
    enlaces para compartir, /s/…) o ``web`` (lo demás: la web con su sesión, también /api/uploads desde el navegador)."""
    path = request.path
    if request.blueprint == DAV_BLUEPRINT or path == "/dav" or path.startswith("/dav/"):
        return "webdav"
    if path.startswith(PROGRAM_PATHS) or request.headers.get("Authorization", "").lower().startswith("bearer "):
        return "api"
    if path.startswith("/s/"):
        return "links"
    return "web"


def ip_gate() -> None:
    """Primer filtro: una IP bloqueada no llega a nada más (salvo los ficheros de static/, públicos: sin consultar la
    base de datos por cada uno). Un bloqueo de solo unos servicios, solo en ellos (:func:`request_service`)."""
    if static_request():
        return
    rule = blocking.banned(get_db(), client_ip(), request_service())
    if rule:
        deny(403, "ip_banned", _("Your IP address is blocked for this service. Contact the administrator.")
             if blocking.services_of(rule) else _("Your IP address is blocked. Contact the administrator."))


# Lo que un servicio cerrado no corta: la API de administración (con ella se vuelve a abrir), las métricas y la salud
OPEN_ALWAYS = ("health.healthz", "metrics.metrics_page")
ADMIN_API = "/api/v1/admin"


def service_gate() -> None:
    """Un servicio cerrado (``core/blocking/services``: la unidad de red, la API, los enlaces para compartir) contesta 503
    ``service_closed`` con su motivo y su hora de vuelta, a todos. Las peticiones de la web no consultan nada."""
    if static_request() or request.endpoint in OPEN_ALWAYS or request.path.startswith(ADMIN_API):
        return
    service = request_service()
    if service not in blocking.CLOSABLE:
        return
    entry = blocking.closed(settings(), service)       # de los ajustes efectivos: sin consultar nada
    if entry:
        deny(503, "service_closed", blocking.closed_text(service, entry))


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
