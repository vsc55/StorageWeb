"""Conectar una aplicación iniciando sesión en el navegador (core/connect.py: el flujo y su seguridad).

- ``/connect/<cliente>``: con la sesión del usuario (si no la hay, pasa por el inicio de sesión, también
  el de Entra ID, y vuelve), pregunta si se permite y, al aceptar, devuelve el navegador a la aplicación
  con un código de un solo uso.
- ``/connect/token``: la aplicación canjea el código con su verifier y recibe el token (JSON). Sin cookies
  (no hay CSRF posible: el secreto es el verifier).
- ``/connect/desktop``: entrar sin navegador con la cuenta del sistema (VS Code con la cuenta de Windows). ``GET``
  dice qué métodos lo admiten y qué token pedir a su proveedor (``AuthMethod.desktop``); ``POST`` canjea ese token
  (``AuthMethod.desktop_identity``: comprobado de verdad, con su firma) por un token de API, con las mismas reglas
  que el inicio de sesión de ese método (``accounts.login_sso``: alta automática, grupos permitidos, roles…).
"""
from __future__ import annotations

from flask import Blueprint, abort, g, jsonify, render_template, request

from ... import providers
from ...core import accounts, connect, blocking, tokens
from ...providers import AuthDenied
from ...core import audit
from ...core.audit.details import detail_of
from ..context import get_db, runtime, settings
from ...i18n import _
from ..guards import audit_event, client_ip, login_required, require_api_tokens

bp = Blueprint("connect", __name__)


@bp.route("/connect/token", methods=["POST"])
def token():
    if not settings()["security"]["api_tokens_enabled"]:
        return jsonify(error="tokens_disabled", message=_("API tokens are turned off.")), 403
    data = request.get_json(silent=True) or request.form
    try:
        user, plain, label, days, reused = connect.redeem(get_db(), runtime().encryption_key, data.get("code"),
                                                         data.get("verifier"), **tokens.policy(settings()))
    except connect.ConnectError:
        blocking.record_offense(get_db(), settings(), client_ip(), "token_invalid")
        return jsonify(error="invalid_grant"), 400
    except tokens.TokenError as exc:          # ya tiene los tokens que puede (security.api_token_max_per_user)
        return jsonify(error="too_many_tokens", message=exc.message), 409
    # Uno suyo reutilizado: el mismo token con otro valor (rotado); si no, uno nuevo
    audit.log(get_db(), "api_token_rotated" if reused else "api_token_created", label, username=user["username"],
              ip=client_ip(), detail=tokens.new_audit_detail(get_db(), plain, settings(), replaces=reused, flow="connect"))
    response = jsonify(username=user["username"], token=plain, label=label, days=days)
    response.headers["Cache-Control"] = "no-store"
    return response


# Lo que cuenta para el bloqueo de IPs: un token que no firmó Microsoft (la firma se mira lo primero). Un token
# auténtico caducado, de otra organización o de otra aplicación es un error de quien lo usa, no un ataque (como los
# tokens de API caducados, que tampoco cuentan: la IP de una oficina entera)
BAD_TOKEN = frozenset({"invalid_token"})
# Lo que se dice a la aplicación de cada rechazo de un token auténtico
REFUSED = frozenset({"expired", "client", "tenant", "version"})


def _desktop_methods() -> list:
    cfg = settings()
    return [(m, found) for m in providers.methods() if m.enabled(cfg) and (found := m.desktop(m.section(cfg)))]


@bp.route("/connect/desktop", methods=["GET", "POST"])
def desktop():
    """``GET``: los métodos con los que una aplicación de escritorio puede entrar con la cuenta del sistema y qué
    pedir a su proveedor (nada secreto: el tenant y el permiso ya se ven en el inicio de sesión web). ``POST`` (JSON
    ``method``, ``client``, ``access_token``, ``device``): el token de API, como ``/connect/token``."""
    if request.method == "GET":
        return jsonify(methods=[{"key": m.key, "label": str(m.label), **found} for m, found in _desktop_methods()])
    cfg = settings()
    if not cfg["security"]["api_tokens_enabled"]:
        return jsonify(error="tokens_disabled", message=_("API tokens are turned off.")), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    method = next((m for m, _found in _desktop_methods() if m.key == data.get("method")), None)
    if method is None:
        return jsonify(error="not_enabled", message=_("Signing in from desktop applications is off.")), 404
    if not isinstance(data.get("client"), str) or data["client"] not in connect.CLIENTS:
        return jsonify(error="unknown_client", message=_("Unknown application.")), 400
    ip = client_ip()
    try:
        identity = method.desktop_identity(method.section(cfg), str(data.get("access_token") or ""))
    except AuthDenied as exc:
        if exc.code == "unavailable":
            # Microsoft no contesta: no es culpa de quien entra, y sin auditar (cualquiera, sin autenticar, llenaría
            # la auditoría mientras dure; el registro del servidor ya lo dice al pedir las claves)
            return jsonify(error="unavailable", message=exc.message), 503
        if exc.code in BAD_TOKEN:
            blocking.record_offense(get_db(), cfg, ip, "token_invalid")
        audit.log(get_db(), "login_failed", ip=ip, detail=detail_of(method=method.key, flow="desktop", reason=exc.code))
        invalid = exc.code in BAD_TOKEN or exc.code in REFUSED
        return jsonify(error="invalid_token" if invalid else "denied", message=exc.message), 401 if invalid else 403
    try:
        # Sin reactivar una cuenta que desactivó el directorio: el token de Microsoft puede ser de antes (vale ~1 h)
        user = accounts.login_sso(get_db(), cfg, method.key, identity, ip=ip, reenable=False)
    except accounts.AccountError as exc:
        audit.log(get_db(), "login_denied", username=identity.username, ip=ip,
                  detail=detail_of(method=method.key, flow="desktop", reason=exc.code))
        return jsonify(error="denied", message=exc.message), 403
    try:
        plain, label, days, replaced = connect.desktop_token(
            get_db(), runtime().encryption_key, user, data["client"], str(data.get("device") or ""),
            proof=str(data.get("access_token") or ""), **tokens.policy(cfg))
    except tokens.TokenError as exc:          # ya tiene los tokens que puede (security.api_token_max_per_user)
        return jsonify(error="too_many_tokens", message=exc.message), 409
    if replaced:   # el mismo token de Microsoft otra vez: el token de API que dio antes deja de valer
        audit.log(get_db(), "api_token_revoked", user["username"], username=user["username"], ip=ip, detail=replaced)
    app_label = connect.CLIENTS[data["client"]].label
    audit.log(get_db(), "app_authorized", app_label, username=user["username"], ip=ip, detail=detail_of(method=method.key, flow="desktop"))
    audit.log(get_db(), "api_token_created", label, username=user["username"], ip=ip,
              detail=tokens.new_audit_detail(get_db(), plain, cfg, flow="connect-desktop"))
    response = jsonify(username=user["username"], token=plain, label=label, days=days)
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/connect/<client>", methods=["GET", "POST"])
@login_required
def authorize(client: str):
    """Pregunta a la persona si deja que una aplicación entre con su cuenta y, si dice que sí, la devuelve a ella con
    un código de un solo uso. El token no pasa por el navegador: la aplicación cambia el código por él
    (:func:`token`).

    ``400`` si la petición no es de una aplicación conocida: nunca se redirige a una dirección que no sea la suya."""
    require_api_tokens()
    if not settings()["security"]["app_connect_enabled"]:      # API y WebDAV → «Conectar desde el navegador», apagado
        abort(404)
    values = request.values
    redirect_uri, state = values.get("redirect_uri", ""), values.get("state", "")
    try:
        app = connect.check_request(client, redirect_uri, values.get("challenge"), state)
    except connect.ConnectError as exc:
        abort(400, description=exc.message)
    device = connect.clean_device(values.get("device"))
    if request.method == "POST":
        if request.form.get("action") != "allow":
            return render_template("auth/connect.html", app=app, done="denied",
                                   target=connect.back_url(app, redirect_uri, error="access_denied", state=state))
        try:
            scope = request.form.get("scope", "write")
            # Solo los de una aplicación (lectura o escritura): otro (``admin``) no se pide desde aquí → 400
            # (connect.issue). Con la política de solo lectura, el de escritura baja a lectura
            if scope in tokens.APP_SCOPES and scope not in tokens.scopes_for(settings()["security"]["api_token_max_scope"]):
                scope = "read"
            security = settings()["security"]
            max_days = security["api_token_max_days"]
            asked_days = request.form.get("days", "365")
            if not asked_days.isdecimal():
                raise connect.ConnectError(_("Invalid scope or expiry."))
            days = tokens.clamp_days(int(asked_days), max_days)
            # Reutilizar uno de los suyos (se rota al canjear el código): solo uno de los que se le ofrecen
            reuse = 0
            if request.form.get("token_choice") == "reuse":
                reuse = request.form.get("token_id", 0, type=int)
                if reuse not in {t["id"] for t in connect.reusable(get_db(), g.user, max_days,
                                                                   security["api_token_max_scope"])}:
                    raise connect.ConnectError(_("That token cannot be reused: choose another one."))
            code = connect.issue(get_db(), runtime().encryption_key, g.user["id"], app, device, values["challenge"],
                                 scope=scope, days=days, max_days=max_days, reuse=reuse)
        except connect.ConnectError as exc:
            abort(400, description=exc.message)
        audit_event("app_authorized", app.label, detail=detail_of(label=device))
        return render_template("auth/connect.html", app=app, done="allowed",
                               target=connect.back_url(app, redirect_uri, code=code, state=state))
    return render_template("auth/connect.html", app=app, done=None, device=device, client=client,
                           redirect_uri=redirect_uri, state=state, challenge=values.get("challenge"),
                           scope_labels={k: tokens.SCOPE_LABELS[k]
                                         for k in tokens.scopes_for(settings()["security"]["api_token_max_scope"])},
                           expiry_days=tokens.allowed_days(settings()["security"]["api_token_max_days"]),
                           reusable=connect.reusable(get_db(), g.user, settings()["security"]["api_token_max_days"],
                                                     settings()["security"]["api_token_max_scope"]))
