"""Quién pide (``load_current_user``, antes de cada petición): la cookie de sesión (su fila en ``sessions``: cerrada
= fuera), un token de API (``Authorization: Bearer``, solo en los blueprints de ``TOKEN_BLUEPRINTS``) o la unidad de
red (``Basic``: usuario y token, o la contraseña si se permite, con su caché).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import threading
import time

from flask import abort, g, request, session

from ... import providers
from ...clock import iso_ago, now_iso
from ...core import accounts, audit, blocking, mfa, people, sessions, tokens
from ...core.audit.details import detail_of
from ...core.permissions import without_admin
from ...i18n import _
from ..context import end_attempt, get_db, login_limiter, settings, start_attempt, static_request
from .common import client_agent, client_ip, deny
from .login_session import clear_session


DAV_BLUEPRINT = "dav"


TOKEN_BLUEPRINTS = ("api_v1", "api_v1_admin", "files", "uploads", "health", DAV_BLUEPRINT)


# Canjes de las aplicaciones (sin cookies, no hay CSRF posible): el código del navegador con su verifier
# (/connect/token) y el token de Microsoft de la cuenta de Windows (/connect/desktop)
CONNECT_ENDPOINTS = frozenset({"connect.token", "connect.desktop"})


# La vuelta de un proveedor que responde con un POST (SAML, HTTP-POST): sin el token CSRF (``AuthMethod.post_callback``)
SSO_POST_ENDPOINTS = frozenset({"auth.sso_callback"})


METRICS_ENDPOINT = "metrics.metrics_page"


# Lo que una página pide sola, sin que la persona haga nada (si algo cambió: web/live.py): no renueva la sesión
PASSIVE_ENDPOINTS = frozenset({"live.changes_view"})


def load_current_user() -> None:
    """Quién hace esta petición: deja ``g.user`` (``None`` si nadie), ``g.api_token`` y ``g.session_id``.

    La unidad de red entra solo con lo que manda en la cabecera, nunca con la cookie; con ``Bearer`` vale el token;
    si no, la sesión. Si la cuenta está desactivada o su sesión se cerró o caducó, la quita y deja
    ``g.session_ended``."""
    g.user = None
    g.api_token = None
    g.session_id = None
    header = request.headers.get("Authorization", "")
    if request.endpoint == METRICS_ENDPOINT:
        return  # /metrics comprueba su propio token (no es un token de API ni hay sesión)
    if static_request():
        return  # los ficheros de static/ son públicos: sin leer la sesión ni la cuenta en la base de datos
    if request.blueprint == DAV_BLUEPRINT:
        _load_dav_user(header)  # WebDAV: solo credenciales en la cabecera, nunca la cookie del navegador
        return
    if header[:7].lower() == "bearer ":
        _load_token_user(header[7:].strip())
        return
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = people.get_by_id(get_db(), user_id)
    if user is None or not user["enabled"]:
        session.clear()
        g.session_ended = True
        return
    session_id = session.get("session_id")
    row = sessions.get(get_db(), session_id) if session_id else None
    if row is None or row["user_id"] != user["id"]:
        clear_session()  # cerrada por un admin, por cambio de contraseña o caducada
        g.session_ended = True
        return
    reason = _session_over(row, user)
    if reason:
        sessions.delete(get_db(), session_id)
        audit.log(get_db(), "session_closed", user["username"], username=user["username"], user_uid=user["uid"],
                  target_uid=user["uid"], ip=client_ip(), detail=detail_of(reason=reason))
        clear_session()
        g.session_ended = True
        return
    now = now_iso()
    # como mucho una escritura por minuto; y lo que la página pregunta sola (¿cambió algo?) no es actividad: una
    # pestaña abierta no mantiene viva la sesión para siempre
    if (row["last_seen_at"][:16] < now[:16] or row["ip"] != client_ip()) and request.endpoint not in PASSIVE_ENDPOINTS:
        sessions.touch(get_db(), session_id, client_ip())
    g.user = user
    g.session_id = session_id


def _session_over(row, user) -> str:
    """Por qué el servidor cierra una sesión válida, o ``""``: ``max_age`` (lleva abierta más de
    ``session.max_hours``, aunque se haya usado sin parar) o ``mfa_required`` (la política le exige ahora el segundo
    paso y no lo tiene: la abrió antes de la política o de que la hicieran administradora; al entrar otra vez se lo
    configurará)."""
    cfg = settings()
    max_hours = cfg["session"].get("max_hours") or 0
    if max_hours and row["created_at"] < iso_ago(hours=max_hours):
        return "max_age"
    if mfa.required(cfg, user) and not mfa.enrolled(get_db(), user):
        return "mfa_required"
    return ""


def _load_token_user(plain: str) -> None:
    """Entra con un token de API: deja ``g.user`` y ``g.api_token`` o corta la petición con su motivo. Con uno que no
    es de administración, un administrador pasa a ser una persona más. Fuera de ``TOKEN_BLUEPRINTS``, ``403``."""
    cfg = settings()
    if not cfg["security"]["api_tokens_enabled"]:
        deny(401, "tokens_disabled", _("API tokens are turned off."))
    found, reason = tokens.check(get_db(), plain, client_ip(), cfg["security"]["api_token_max_days"],
                              user_agent=client_agent())
    if not found:
        # Solo un token inventado o revocado cuenta como intento: uno caducado, desactivado o de una cuenta desactivada es de un
        # programa legítimo que reintenta solo (bloquearía la IP de la oficina)
        if reason == "token_invalid":
            blocking.record_offense(get_db(), cfg, client_ip(), "token_invalid")
        deny(401, reason, _("Your account is disabled.") if reason == "account_disabled"
             else _("An administrator disabled this API token.") if reason == "token_disabled"
             else _("Invalid or expired API token."))
    g.user, g.api_token = found
    if found[1]["scope"] == "admin" and not admin_token_network_ok(cfg, client_ip()):
        deny(403, "network_not_allowed", _("Administration tokens are not accepted from this address."))
    if not tokens.administers(cfg, g.api_token):
        g.user = without_admin(g.user)   # un token de lectura o escritura nunca da la administración
    if request.blueprint not in TOKEN_BLUEPRINTS:
        abort(403, description=_("API tokens can only be used to list, download and upload files."))


def admin_token_network_ok(cfg: dict, ip: str) -> bool:
    """Si un token de administración vale desde ``ip`` (``security.admin_token_allowed_networks``; vacío = desde cualquiera)."""
    return network_ok(cfg["security"].get("admin_token_allowed_networks") or [], ip)


def network_ok(nets: list[str], ip: str) -> bool:
    """Si ``ip`` está en alguna de las redes ``nets`` (vacío = desde cualquiera): los tokens de administración y la
    unidad de red (``security.webdav_allowed_networks``)."""
    if not nets:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr.version == ipaddress.ip_network(n, strict=False).version and addr in ipaddress.ip_network(n, strict=False)
               for n in nets)


# Contraseñas de cuenta ya comprobadas en WebDAV (los clientes envían las credenciales en cada petición
# y comprobar el hash cada vez es lento): huella de usuario+contraseña → (id, hash guardado, caducidad).
# Si la contraseña cambia, el hash guardado ya no coincide y se vuelve a comprobar.
_DAV_CACHE: dict[str, tuple[int, str | None, float]] = {}


_DAV_CACHE_LOCK = threading.Lock()


DAV_CACHE_SECONDS = 60


def _dav_cache_key(username: str, password: str) -> str:
    return hashlib.sha256(f"{username.lower()}\0{password}".encode()).hexdigest()


def _load_dav_user(header: str) -> None:
    """WebDAV: ``Basic usuario:token`` (o la contraseña de la cuenta si se permite) o ``Bearer token``."""
    try:
        _check_dav_user(header)
    finally:
        end_attempt()            # el resto de la petición puede ser un archivo de gigas


def _check_dav_user(header: str) -> None:
    cfg = settings()
    if not cfg["security"]["webdav_enabled"]:
        abort(404)
    # Solo desde sus redes (API y WebDAV → Unidad de red): desde otra, ni se miran las credenciales (no cuenta
    # como intento fallido: es la oficina o la VPN de alguien que se olvidó)
    if not network_ok(cfg["security"].get("webdav_allowed_networks") or [], client_ip()):
        deny(403, "network_not_allowed", _("WebDAV is not available from this address."))
    if header[:7].lower() == "bearer ":
        _load_token_user(header[7:].strip())
        return
    if header[:6].lower() != "basic ":
        return  # sin credenciales: la vista responde 401 para que el cliente las pida
    try:
        username, _sep, password = base64.b64decode(header[6:].strip()).decode("utf-8").partition(":")
    except (binascii.Error, UnicodeDecodeError):
        abort(400)
    username = username.rpartition("\\")[2].strip()  # Windows puede enviar «EQUIPO\usuario»
    ip, limiter = client_ip(), login_limiter()
    if not username:
        return
    # Cada petición trae las credenciales. Solo es un intento (``start_attempt``) si hay algo que probar: no con un
    # token bueno ni con una contraseña ya comprobada
    if limiter.is_blocked(ip, username, "webdav"):
        g.deny_reason = "throttled"
        return
    user, token, reason = None, None, "bad_password"
    if password.startswith(tokens.PREFIX):
        reason = "token_invalid"
        if not cfg["security"]["api_tokens_enabled"]:
            g.deny_reason = "tokens_disabled"
            return
        found, token_reason = tokens.check(get_db(), password, ip, cfg["security"]["api_token_max_days"],
                                  user_agent=client_agent())
        if found and found[0]["username"].lower() == username.lower():
            user, token = found
            if token["scope"] == "admin" and not admin_token_network_ok(cfg, ip):
                # Como con «Bearer»: un token de administración solo vale desde sus redes, también como contraseña
                audit.log(get_db(), "login_failed", username=username, ip=ip, detail=detail_of(reason="network_not_allowed", via="webdav"))
                deny(403, "network_not_allowed", _("Administration tokens are not accepted from this address."))
        elif found is None and token_reason in ("token_expired", "token_disabled", "account_disabled"):
            # Un token que fue bueno: un programa legítimo que reintenta solo, no un intento de adivinar
            g.deny_reason = token_reason
            audit.log(get_db(), "login_failed", username=username, ip=ip, detail=detail_of(reason=token_reason, via="webdav"))
            return
    elif not cfg["security"]["webdav_passwords_enabled"]:
        # La contraseña de la cuenta no se admite: no puede acertar, así que no cuenta como intento (si no,
        # una unidad mal configurada, que reintenta sola, bloquearía al usuario o a la IP de la oficina)
        g.deny_reason = "password_not_allowed"
        audit.log(get_db(), "login_failed", username=username, ip=ip, detail=detail_of(reason="password_not_allowed", via="webdav"))
        return
    else:
        key = _dav_cache_key(username, password)
        with _DAV_CACHE_LOCK:
            cached = _DAV_CACHE.get(key)
        user = people.get_by_id(get_db(), cached[0]) if cached and cached[2] > time.monotonic() else None
        if user is None or not user["enabled"] or user["password_hash"] != cached[1] or not _password_method_on(cfg, user):
            if start_attempt(ip, username, "webdav"):
                g.deny_reason = "throttled"
                return
            try:
                user = accounts.authenticate_password(get_db(), cfg, username, password)
            except accounts.AccountError:  # contraseña buena, cuenta desactivada
                g.deny_reason = "account_disabled"
                audit.log(get_db(), "login_failed", username=username, ip=ip, detail=detail_of(reason="account_disabled", via="webdav"))
                return
            if user is not None:
                with _DAV_CACHE_LOCK:
                    _DAV_CACHE[key] = (user["id"], user["password_hash"], time.monotonic() + DAV_CACHE_SECONDS)
        if user is not None and mfa.needed(get_db(), cfg, user):
            # Con verificación en dos pasos, la contraseña sola no basta en ningún sitio: en la unidad de red, un
            # token. Es su contraseña correcta, así que no cuenta como intento fallido (la unidad reintenta sola).
            g.deny_reason = "mfa_requires_token"
            audit.log(get_db(), "login_failed", username=username, ip=ip, detail=detail_of(reason="mfa_requires_token", via="webdav"))
            return
    if user is None:
        if reason == "token_invalid":
            if start_attempt(ip, username, "webdav"):
                g.deny_reason = "throttled"
                return
            g.deny_reason = "token_invalid"
        limiter.record_failure(ip, username, "webdav")
        audit.log(get_db(), "login_failed", username=username, ip=ip, detail=detail_of(reason=reason, via="webdav"))
        blocking.record_offense(get_db(), cfg, ip, "login_failed")
        return
    limiter.record_success(ip, username, "webdav")
    g.user, g.api_token = user, token
    if token is not None and not tokens.administers(cfg, token):
        g.user = without_admin(user)


def _password_method_on(cfg: dict, user) -> bool:
    """Si la cuenta sigue pudiendo entrar con contraseña: su método (local, PAM) existe y está activado. La caché de
    WebDAV lo mira cada vez: apagar el método corta al momento, no a los ``DAV_CACHE_SECONDS``."""
    method = providers.get(user["source"])
    return method is not None and method.password and method.enabled(cfg)
