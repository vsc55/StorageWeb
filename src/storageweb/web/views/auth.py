"""Rutas de inicio/cierre de sesión: el formulario (métodos con contraseña) y el SSO de cada método.

Nada aquí depende de un proveedor concreto: ``/auth/<método>/login`` y ``/auth/<método>/callback``
sirven para cualquier método SSO registrado (``providers.AuthMethod``). La de un proveedor OAuth2 / OIDC
(también Entra ID) es ``/auth/oidc-<uid>/callback``.
"""
from __future__ import annotations

import hashlib
import hmac
import threading
import time

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, session,
                   url_for)

from ... import providers
from ...core import accounts, ipban, mfa
from ...core import shares as share_core
from ...core import audit
from ...core import sessions
from ...core import people
from ...i18n import _
from ...i18n import normalize as normalize_locale
from ...providers import SSOError
from ...settings import runtime_view
from ..context import external_url, get_db, login_limiter, settings, throttle_action, throttle_message
from ..guards import audit_event, client_ip, end_session, safe_next, start_session, to_login
from . import mfa as mfa_views
from .settings.common import save_partial

bp = Blueprint("auth", __name__)


def _enabled(cfg: dict, *, sso: bool) -> list:
    """Los métodos encendidos de un tipo, en el orden elegido (``security.login_order``)."""
    found = [m for m in providers.methods() if m.enabled(cfg) and (m.sso if sso else m.password)]
    return providers.in_order(found, cfg["security"].get("login_order") or [])


@bp.route("/login", methods=["GET", "POST"])
def login():
    cfg = settings()
    if g.get("user"):
        return redirect(safe_next(request.args.get("next")))
    form_enabled = bool(_enabled(cfg, sso=False))
    next_url = request.values.get("next", "")
    if request.method == "GET" and not request.args.get("manual"):
        # Entrar directamente con el proveedor SSO (en un equipo unido a Entra ID, sin escribir nada).
        # Tras salir o tras un error se vuelve con «?manual=1»: si no, se entraría otra vez en bucle.
        auto = next((m for m in _enabled(cfg, sso=True) if m.section(cfg).get("auto_login")), None)
        if auto is not None:
            return redirect(url_for("auth.sso_login", method=auto.key, next=next_url))

    if request.method == "POST" and form_enabled:
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        ip = client_ip()
        limiter = login_limiter()

        if not username or not password:
            flash(_("Enter your user name and password."), "error")
        elif wait := limiter.wait(ip, username):
            audit.log(get_db(), throttle_action(wait), username=username, ip=ip, detail=f"wait={wait}")
            flash(throttle_message(wait), "error")
        else:
            try:
                user = accounts.authenticate_password(get_db(), cfg, username, password)
            except accounts.AccountError as exc:
                # Contraseña buena, cuenta desactivada: no es un intento de adivinar, así que no cuenta ni bloquea
                audit.log(get_db(), "login_failed", username=username, ip=ip, detail="account_disabled")
                flash(exc.message, "error")
                return redirect(url_for("auth.login", manual=1, next=next_url or None))
            step = mfa.needed(get_db(), cfg, user) if user else ""
            if step:
                # Falta el segundo factor: no hay sesión todavía (y el limitador no se reinicia hasta el código)
                return mfa_views.hold(user, username, next_url, step)
            if user:
                limiter.success(ip, username)
                start_session(user)
                audit.log(get_db(), "login", username=user["username"], ip=ip, detail=user["source"])
                return redirect(safe_next(next_url))
            limiter.failure(ip, username)
            audit.log(get_db(), "login_failed", username=username, ip=ip)
            ipban.offense(get_db(), cfg, ip, "login_failed")
            flash(_("Wrong user name or password."), "error")

    buttons = [(m.key, m.login_button(m.section(cfg))) for m in _enabled(cfg, sso=True)]
    # Tras un intento fallido con la cuenta local, el formulario sale desplegado y con el usuario escrito
    tried = request.method == "POST" and form_enabled
    return render_template("login.html", form_enabled=form_enabled, sso_buttons=buttons, next_url=next_url,
                           local_open=tried, username=(request.form.get("username") or "").strip() if tried else "",
                           passwordless=form_enabled and mfa.passwordless_on(cfg))


@bp.route("/locale", methods=["POST"])
def change_locale():
    """Cambia el idioma: se guarda en la sesión y, si hay usuario, en su cuenta."""
    locale = normalize_locale(request.form.get("locale"))
    if locale:
        session["locale"] = locale
        if g.get("user") is not None:
            people.update(get_db(), g.user["id"], locale=locale)
        audit_event("preference_changed", None, f"locale={locale}")
    return redirect(safe_next(request.form.get("next")))


@bp.route("/logout", methods=["POST"])
def logout():
    user = g.get("user")
    method = providers.get(session.get("src") or "")
    if user:
        audit.log(get_db(), "logout", username=user["username"], ip=client_ip())
    end_session()
    cfg = settings()
    if method is not None and method.sso and method.enabled(cfg):
        url = method.logout_url(method.section(cfg), external_url("auth.login", manual=1))
        if url:  # cerrar también la sesión en el proveedor
            return redirect(url)
    flash(_("You have signed out."), "info")
    return to_login()


def redirect_uri(key: str) -> str:
    """Dirección de vuelta del método: ``/auth/<método>/callback`` en la dirección pública (``network.public_url``)
    o, sin ella, en la dirección con la que entró el navegador. Nunca se guarda: así sigue a la dirección pública."""
    return external_url("auth.sso_callback", method=key)


def _sso_method(key: str):
    method = providers.get(key)
    if method is None or not method.sso:
        abort(404)
    return method


@bp.route("/auth/<method>/login")
def sso_login(method: str):
    m = _sso_method(method)
    cfg = settings()
    if not m.enabled(cfg):
        return to_login()
    try:
        return start_sso(m, m.section(cfg), {"next": request.args.get("next", "")})
    except Exception:  # p. ej. MSAL sin conexión al descubrir la autoridad
        current_app.logger.exception("Could not start the SSO login")
        flash(_("Could not contact the identity provider."), "error")
        return to_login()


def start_sso(m, section: dict, extra: dict):
    """Lleva al proveedor ``m`` (con sus ajustes ``section``): la entrada de verdad (``sso_login``) o una de prueba
    (*Probar SSO*: ``extra`` con ``test`` = el uid del administrador que la empieza). Lo que se espera a la
    vuelta queda en la sesión y, si vuelve con un POST de otro sitio, en el servidor. Puede lanzar si no se puede
    contactar con el proveedor."""
    auth_url, flow = m.begin(section, redirect_uri(m.key))
    pending = {"method": m.key, "flow": flow, "next": "", **extra}
    if extra.get("test"):
        # Una prueba, en el servidor y no en la cookie de la sesión: la página de detrás sigue haciendo peticiones
        # mientras tanto (ponerse al día) y sus respuestas devolvían la cookie sin ella
        _remember_test(pending)
        return redirect(auth_url)
    session["sso"] = pending
    response = redirect(auth_url)
    if m.post_callback:
        # Vuelve con un POST de otro sitio, sin la cookie de la sesión (SameSite=Lax): lo que se espera se guarda en el
        # servidor, y una cookie propia (SameSite=None, solo con HTTPS) ata la vuelta a este navegador: si no, alguien
        # podría hacer que otro entrara con su cuenta mandándole su respuesta (login CSRF)
        m.remember(pending)
        if request.is_secure and flow.get("relay"):
            response.set_cookie(SSO_BROWSER_COOKIE, _browser_mark(flow["relay"]), max_age=600, secure=True,
                                httponly=True, samesite="None", path=f"/auth/{m.key}/callback")
    return response


SSO_BROWSER_COOKIE = "sw_sso_browser"

# Las entradas de prueba (Probar SSO) esperando su vuelta, por el state (OIDC) o el RelayState (SAML) que devuelve el
# proveedor: ``{id: (hasta cuándo, lo que se espera)}``
_TESTS: dict[str, tuple[float, dict]] = {}
_TESTS_LOCK = threading.Lock()
TEST_SECONDS = 900


def _flow_id(flow: dict) -> str:
    return str(flow.get("state") or flow.get("relay") or "")


def _remember_test(pending: dict) -> None:
    key = _flow_id(pending.get("flow") or {})
    if not key:
        raise RuntimeError("the sign-in flow has no state")
    now = time.time()
    with _TESTS_LOCK:
        for old in [k for k, (until, _p) in _TESTS.items() if until < now]:
            _TESTS.pop(old, None)
        _TESTS[key] = (now + TEST_SECONDS, pending)


def _recall_test(args) -> dict:
    """La prueba que vuelve (su state o su RelayState), una sola vez; ``{}`` si no hay."""
    key = str(args.get("state") or args.get("RelayState") or "")
    with _TESTS_LOCK:
        found = _TESTS.pop(key, None) if key else None
    return found[1] if found and found[0] >= time.time() else {}



def _browser_mark(relay: str) -> str:
    return hashlib.sha256(f"{current_app.secret_key}|{relay}".encode()).hexdigest()


@bp.route("/auth/<method>/callback", methods=["GET", "POST"])
def sso_callback(method: str):
    m = _sso_method(method)
    cfg = settings()
    ip = client_ip()
    if request.method == "POST" and not m.post_callback:
        abort(405)
    pending = session.pop("sso", None) or {}
    if m.post_callback and request.method == "POST":
        # Lo guardado en el servidor (la cookie de la sesión no llega con un POST de otro sitio)
        pending = m.recall(request.form.to_dict()) or pending
        relay = (pending.get("flow") or {}).get("relay") or ""
        if request.is_secure and not hmac.compare_digest(request.cookies.get(SSO_BROWSER_COOKIE, ""),
                                                         _browser_mark(relay) if relay else "x"):
            pending = {}
    if not pending.get("flow"):
        pending = _recall_test(request.values)               # una prueba (Probar SSO)
    if pending.get("test") and pending.get("flow") and pending.get("method") == m.key:
        # De quien la empezó: con la cookie de la sesión (OIDC), la misma cuenta; sin ella (SAML), solo el resultado
        if g.get("user") is not None and g.user["uid"] != pending["test"]:
            flash(_("The sign-in session expired. Try again."), "error")
            return to_login()
        return _sso_test_done(m, cfg, pending, ip)
    if not m.enabled(cfg):
        return to_login()
    if not pending.get("flow") or pending.get("method") != m.key:
        flash(_("The sign-in session expired. Try again."), "error")
        return to_login()
    try:
        user, identity = accounts.complete_sso(get_db(), cfg, m.key, pending["flow"], request.values.to_dict(), ip=ip,
                                               on_rename=rename_in_shares)
    except SSOError as exc:
        current_app.logger.warning("SSO error: %s", exc)
        audit.log(get_db(), "login_failed", ip=ip, detail=f"{m.key}:{exc.code}")
        flash(_("Could not sign in with %(method)s.", method=m.label), "error")
        return to_login()
    except accounts.AccountError as exc:
        audit.log(get_db(), "login_denied", ip=ip, detail=f"{m.key}:{exc.code}")
        flash(exc.message, "error")
        return to_login()

    start_session(user, identity.session_id)
    audit.log(get_db(), "login", username=user["username"], ip=ip, detail=accounts.login_detail(m.key, identity))
    response = redirect(safe_next(pending.get("next", "")))
    if m.post_callback:
        response.delete_cookie(SSO_BROWSER_COOKIE, path=f"/auth/{m.key}/callback")
    return response


def _sso_test_done(m, cfg: dict, pending: dict, ip: str):
    """La vuelta de *Probar SSO*: lo que pasaría (``accounts.try_sso``, sin efectos: nunca abre sesión ni
    crea la cuenta), guardado para el administrador que la empezó y de vuelta a su pestaña. Con SAML la vuelta es un
    POST de otro sitio sin la cookie de la sesión: no se toca la sesión (se perdería la suya); el resultado va en el
    servidor y se pide por su id (settings.auth_test_sso_done: la ventana de la prueba avisa a la página y se cierra)."""
    from .settings import signin  # noqa: PLC0415 (la pestaña de la prueba)
    found = accounts.try_sso(get_db(), cfg, m.key, pending["flow"], request.values.to_dict())
    admin = people.get_by_uid(get_db(), pending["test"])
    audit.log(get_db(), "login_tested", found["username"] or None, username=admin["username"] if admin else None,
              ip=ip, detail=f"{m.key}:sso:{'ok' if found['ok'] else found['reason']}"[:200])
    tid = signin.remember_sso_test(pending["test"], found)
    response = redirect(url_for("settings.auth_test_sso_done", tid=tid))
    if m.post_callback:
        response.delete_cookie(SSO_BROWSER_COOKIE, path=f"/auth/{m.key}/callback")
    return response


@bp.route("/auth/<method>/metadata")
def sso_metadata(method: str):
    """Los metadatos de StorageWeb para un proveedor que los usa (SAML): su Entity ID (esta misma dirección) y su
    dirección de vuelta. Públicos (los importa el proveedor); 404 si el método no tiene."""
    m = _sso_method(method)
    xml = m.sp_metadata(m.section(settings()), external_url("auth.sso_metadata", method=m.key), redirect_uri(m.key))
    if xml is None:
        abort(404)
    return current_app.response_class(xml, mimetype="application/samlmetadata+xml")


def rename_in_shares(old: str, new: str) -> None:
    """Una cuenta cambió de nombre al entrar (UPN nuevo): las carpetas compartidas que la nombraban pasan al
    nombre nuevo. Si esa lista está fijada en config.json no se puede: queda en la auditoría para hacerlo a mano."""
    renamed = share_core.rename_user(runtime_view(settings())["storage"]["shares"], old, new)
    if renamed is None:
        return
    _draft, error = save_partial(lambda: {"storage": {"shares": renamed}}, strict=True, actor="system")
    if error:
        current_app.logger.warning("Shared folders still name %s: %s", old, error)
        audit.log(get_db(), "user_rename_failed", username=new, detail=f"shares: {error}"[:200])


@bp.route("/auth/<method>/frontchannel-logout")
def sso_frontchannel_logout(method: str):
    """Cierre de sesión de canal frontal: el proveedor (Entra ID) carga esta dirección en un marco invisible cuando
    la persona cierra sesión en él, con su sesión (``sid``). Se cierran las sesiones de StorageWeb iniciadas con
    ella. No usa la cookie (en un marco de otro sitio no llega); el ``sid`` lo genera el proveedor y no se adivina."""
    m = _sso_method(method)
    provider_sid = m.frontchannel_session(m.section(settings()), request.args.to_dict())
    if provider_sid is None:
        abort(404)
    if provider_sid:
        for user in sessions.delete_by_provider_sid(get_db(), m.key, provider_sid[:200]):
            audit.log(get_db(), "logout", username=user["username"], ip=client_ip(), detail=f"{m.key}:frontchannel")
    response = current_app.response_class("", mimetype="text/plain")
    response.headers["Cache-Control"] = "no-store"
    return response
