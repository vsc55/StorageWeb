"""Lo de cualquier petición: la IP de quien pide (detrás de un proxy de confianza, la que él dice) y cortarla con un
motivo para los programas (``deny``: ``X-StorageWeb-Reason``) o pedir JSON.
"""
from __future__ import annotations

from flask import abort, g, request

from ...core import apps, blocking


def client_ip() -> str:
    """La IP de quien pide (detrás de un proxy de confianza, la que él dice). Una IPv4 vista como IPv6
    (``::ffff:a.b.c.d``: un servidor que escucha en ``::`` con doble pila) se da como IPv4, para que los bloqueos, las
    redes permitidas y los intentos fallidos escritos para ella la reconozcan (``ipban.canonical_ip``)."""
    return blocking.canonical_ip(request.remote_addr) or "-"


# La extensión de VS Code se presenta también en una cabecera suya: el User-Agent lo cambian otras extensiones del
# mismo VS Code (comparten proceso y algunas envuelven el fetch de todas, p. ej. AI Toolkit)
AGENT_HEADER = "X-StorageWeb-Agent"


def client_agent() -> str | None:
    """Con qué programa pide: lo que dice la extensión de VS Code en :data:`AGENT_HEADER` o, si no, el User-Agent."""
    own = request.headers.get(AGENT_HEADER, "")
    return own[:200] if apps.is_extension_agent(own) else request.headers.get("User-Agent")


def request_via() -> str:
    """Por dónde llega esta petición (``core/vias.VIAS``): la extensión de VS Code (se presenta, o es un token suyo),
    WebDAV, la API (``/api/v1`` o cualquier otra con un token), los enlaces para compartir (``/s/…``) o la web."""
    token = g.get("api_token")
    if token is not None and (apps.is_extension_agent(client_agent()) or apps.is_vscode(token["label"])):
        return "vscode"
    if request.blueprint == "dav":
        return "webdav"
    if token is not None or (request.blueprint or "").startswith("api_v1"):
        return "api"
    return "links" if request.path.startswith("/s/") else "web"


# Por qué se deniega algo, para los programas (extensión de VS Code, scripts, unidad de red): un código fijo en esta
# cabecera de la respuesta de error (401 account_disabled, token_expired, token_disabled, token_invalid, tokens_disabled,
# password_not_allowed, mfa_requires_token, throttled, signed_out; 403 ip_banned, read_only, token_read_only,
# no_permission, same_path, network_not_allowed, admin_token_required, session_required; 409 locked; 413 too_large;
# 423 integrity_blocked, in_use; 503 maintenance, location_maintenance, location_unreachable,
# service_closed).
# La pone set_security_headers.
REASON_HEADER = "X-StorageWeb-Reason"


def deny(status: int, reason: str, description: str | None = None):
    """Corta la petición con ``status`` y el motivo ``reason`` en :data:`REASON_HEADER`."""
    g.deny_reason = reason
    abort(status, description=description)


def wants_json() -> bool:
    """La petición prefiere JSON (el JavaScript de la página, la API) en vez de una página."""
    return request.accept_mimetypes.best == "application/json"
