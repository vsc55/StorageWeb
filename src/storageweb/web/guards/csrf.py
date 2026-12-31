"""El token CSRF: en cada formulario (``_csrf``) o en la cabecera ``X-CSRF-Token`` (``SW.fetch``); los programas con un
token de API no lo necesitan. Un fallo se apunta en la auditoría.
"""
from __future__ import annotations

import hmac
import secrets

from flask import abort, g, request, session

from ...core import blocking
from ...core.audit.details import detail_of
from ...i18n import _
from ..context import get_db, settings
from ..receiving import current_check
from .access import needs_login
from .auditing import audit_event
from .common import client_ip
from .current_user import CONNECT_ENDPOINTS, DAV_BLUEPRINT, SSO_POST_ENDPOINTS


def csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def csrf_ok(sent: str | None) -> bool:
    """Si ``sent`` es el token CSRF de esta sesión (comparado en tiempo constante)."""
    expected = session.get("_csrf")
    return bool(expected and sent) and hmac.compare_digest(str(expected).encode(), sent.encode())


def check_csrf():
    """Corta con ``400`` lo que cambia algo sin el token de la página, y cuenta para bloquear la IP. No se pide donde
    no hay cookie que aprovechar: los tokens de API, la unidad de red, conectar una aplicación y la vuelta de un
    proveedor."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if g.get("api_token") is not None or request.blueprint == DAV_BLUEPRINT:
        return  # sin cookies no hay CSRF posible: las credenciales van en la cabecera
    if request.endpoint in CONNECT_ENDPOINTS:
        return  # canje de un código de /connect: no usa la sesión, el secreto es el verifier (PKCE)
    if request.endpoint in SSO_POST_ENDPOINTS:
        return  # la vuelta de un proveedor SAML (POST de otro sitio): firmada, y tiene que responder a su petición
    sent = request.headers.get("X-CSRF-Token")
    if not sent and current_check() is not None:
        return  # solo se comprueba si se recibe el cuerpo: el token de un formulario va dentro y se mira cuando llega
    if not csrf_ok(sent or request.form.get("_csrf")):
        if g.get("session_ended"):
            # La página se abrió con una sesión que ya no existe (la cerró un admin, se desactivó la cuenta, caducó):
            # su token CSRF se fue con ella. No es un ataque: a entrar otra vez (o el 401 para el JavaScript)
            return needs_login()
        blocking.record_offense(get_db(), settings(), client_ip(), "csrf")
        audit_event("csrf_rejected", request.path, detail_of(http_method=request.method))
        abort(400, description=_("Invalid CSRF token. Reload the page and try again."))
