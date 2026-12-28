"""*Mi perfil*: los datos de la cuenta, el tema, la contraseña, las sesiones abiertas y los tokens de API."""
from __future__ import annotations

from flask import abort, flash, g, redirect, request, session, url_for

from .. import mfa as mfa_views
from ....core import mfa, people, sessions, token_offers, tokens
from ....core.accounts import stores_password
from ....core.audit.details import detail_of
from ....i18n import _, ngettext
from ....i18n import normalize as normalize_locale
from ....providers import local
from ...context import get_db, settings
from ...forms import next_url
from ...guards import audit_event, login_required, require_api_tokens, safe_next
from ..mfa.profile import _proved as mfa_proved
from .common import _audit, _render, bp, normalize_theme, page_url


@bp.route("/theme", methods=["POST"])
def change_theme():
    """Cambio rápido de tema desde el menú (también antes de iniciar sesión)."""
    theme = normalize_theme(request.form.get("theme"))
    if theme:
        session["theme"] = theme
        if g.get("user") is not None:
            people.update(get_db(), g.user["id"], theme=theme)
        audit_event("preferences_updated", None, detail_of(theme=theme))
    return redirect(safe_next(request.form.get("next")))


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    """Sección «Cuenta»: nombre, email, idioma y tema."""
    user = g.user
    if request.method == "POST":
        fields = {}
        raw_locale = request.form.get("locale")
        locale = normalize_locale(raw_locale)
        theme = normalize_theme(request.form.get("theme"))
        if locale:
            fields["locale"] = locale
            session["locale"] = locale
        elif raw_locale == "":  # «Idioma del navegador»: se olvida la preferencia
            fields["locale"] = None
            session.pop("locale", None)
        if theme:
            fields["theme"] = theme
            session["theme"] = theme
        if stores_password(user["source"]):  # en Entra/PAM los datos personales vienen del origen
            fields["display_name"] = request.form.get("display_name", "").strip()[:200] or None
            fields["email"] = request.form.get("email", "").strip()[:200] or None
        people.update(get_db(), user["id"], **fields)
        _audit("profile_updated", detail_of(fields=sorted(fields)))
        flash(_("Profile saved."), "ok")
        return redirect(url_for("profile.profile"))
    return _render("account")


@bp.route("/profile/<any(security, tokens, drive, space, links, notifications):page_key>")
@login_required
def page(page_key: str):
    return _render(page_key)


def _password_error(message: str, form_field: str) -> None:
    """Lo que impidió cambiar la contraseña, para su formulario al volver a la página (common._render)."""
    session["password_error"] = {"message": message, "form_field": form_field}


@bp.route("/profile/password", methods=["POST"])
@login_required
def change_password():
    """Cambia la contraseña propia, con la de ahora por delante, y cierra las demás sesiones de esa persona; los
    tokens siguen valiendo."""
    user = g.user
    if not stores_password(user["source"]):
        abort(403, description=_("Only local users have a password that can be changed."))
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    if not local.verify(user["password_hash"], current):
        _audit("password_change_failed")
        _password_error(_("The current password is not correct."), "current_password")
    elif new != request.form.get("repeat_password", ""):
        _password_error(_("The new passwords do not match."), "repeat_password")
    elif new == current:
        _password_error(_("The new password must be different from the current one."), "new_password")
    else:
        try:
            people.update(get_db(), user["id"], password_hash=local.hash_password(
                new, username=user["username"], **local.rules(settings())))
        except local.PasswordRefused as exc:
            _password_error(exc.message, "new_password")
        else:
            closed = sessions.delete_for_user(get_db(), user["id"], keep_session_id=g.get("session_id"))
            _audit("password_changed", detail_of(sessions_closed=closed))
            flash(_("Password changed. Your other sessions have been closed."), "ok")
    return redirect(page_url("security") + "#password")


@bp.route("/profile/sessions/<session_id>/close", methods=["POST"])
@login_required
def session_close(session_id: str):
    row = sessions.get(get_db(), session_id)
    if row is not None and row["user_id"] == g.user["id"] and session_id != g.get("session_id"):
        sessions.delete(get_db(), session_id)
        _audit("session_closed", detail_of(session_ip=row["ip"]))
        flash(_("Session closed."), "ok")
    return redirect(page_url("security") + "#sessions")


@bp.route("/profile/sessions/close-others", methods=["POST"])
@login_required
def sessions_close_others():
    closed = sessions.delete_for_user(get_db(), g.user["id"], keep_session_id=g.get("session_id"))
    _audit("sessions_closed", detail_of(count=closed))
    flash(ngettext("%(num)s session closed.", "%(num)s sessions closed.", closed), "ok")
    return redirect(page_url("security") + "#sessions")


@bp.route("/profile/tokens", methods=["POST"])
@login_required
def token_create():
    """Crea un token de API propio y vuelve a la página, que enseña el secreto una sola vez. Uno de administración
    dura menos y pide confirmar el segundo paso a quien lo tenga."""
    require_api_tokens()
    # Desde el Inicio (la pieza «Para desarrolladores»): se vuelve allí y el token se enseña en ella
    back = next_url(page_url("tokens"))
    days = request.form.get("days", 90, type=int)
    if request.form.get("scope") == "admin":
        if not _admin_token_allowed():
            return redirect(back)
        # el plazo que se elige en el formulario es el de los demás: este dura como mucho MAX_ADMIN_DAYS
        days = tokens.clamp_days(days, tokens.admin_max_days(settings()["security"]["api_token_max_days"]))
    elif settings()["security"]["api_token_mfa"] and not _token_proof_ok(code_in_form="code" in request.form):
        return redirect(back)
    try:
        plain, token_id = tokens.create(get_db(), g.user, label=request.form.get("label", ""),
                                        scope=request.form.get("scope", "read"), days=days,
                                        **tokens.policy(settings()))
    except tokens.TokenError as exc:
        flash(exc.message, "error")
    else:
        session["new_token"] = plain  # se muestra una sola vez
        _audit("api_token_created", tokens.new_audit_detail(get_db(), plain, settings()), target=tokens.get_by_id(get_db(), token_id)["label"])
    return redirect(back)


@bp.route("/profile/tokens/offers/<int:offer_id>/collect", methods=["POST"])
@login_required
def token_offer_collect(offer_id: int):
    """Recoger un token que preparó un administrador: el secreto se genera ahora y se enseña una vez, solo a su dueño."""
    require_api_tokens()
    if settings()["security"]["api_token_mfa"] and not _token_proof_ok(code_in_form="code" in request.form):
        return redirect(page_url("tokens"))
    try:
        plain, token_id = token_offers.collect(get_db(), g.user, offer_id, settings())
    except tokens.TokenError as exc:
        flash(exc.message, "error")
    else:
        session["new_token"] = plain  # se muestra una sola vez
        _audit("api_token_created", tokens.new_audit_detail(get_db(), plain, settings(), flow="offer"), target=tokens.get_by_id(get_db(), token_id)["label"])
    return redirect(page_url("tokens"))


@bp.route("/profile/tokens/offers/<int:offer_id>/decline", methods=["POST"])
@login_required
def token_offer_decline(offer_id: int):
    """No querer un token que preparó un administrador."""
    row = token_offers.get_by_id(get_db(), offer_id)
    if row is None or row["user_id"] != g.user["id"]:
        abort(404)
    if detail := token_offers.withdraw(get_db(), row, reason="owner"):
        _audit("api_token_offer_withdrawn", detail)
    flash(_("Token «%(name)s» discarded.", name=row["label"]), "ok")
    return redirect(page_url("tokens"))


def _admin_token_allowed(code_in_form: bool = True) -> bool:
    """Crear o rotar un token de administración (con él, un programa administra todo): solo si están permitidos, y
    quien lo hace confirma antes su segundo paso, si lo tiene (una sesión abierta en un equipo ajeno no basta): con un
    código en el formulario (al crearlo) o confirmado hace poco en *Seguridad*."""
    if not settings()["security"]["admin_tokens_enabled"]:
        flash(_("Administration tokens are turned off (Security → API and WebDAV)."), "error")
        return False
    return _token_proof_ok(code_in_form)


def _token_proof_ok(code_in_form: bool = True) -> bool:
    """Quien crea o rota un token y tiene la verificación en dos pasos la confirma antes: con un código en el
    formulario o confirmada hace poco en *Seguridad* (los de administración siempre; los personales, con
    ``security.api_token_mfa``)."""
    if not mfa.enrolled(get_db(), g.user):
        return True
    if code_in_form:
        return mfa_proved(g.user)
    if not mfa_views.proof_ok(g.user):
        flash(_("Confirm your two-step verification first (Security), then try again."), "error")
        return False
    return True


@bp.route("/profile/tokens/<int:token_id>/rotate", methods=["POST"])
@login_required
def token_rotate(token_id: int):
    """Rotar: un secreto nuevo para el mismo token (nombre, alcance y caducidad); el anterior deja de valer."""
    require_api_tokens()
    token = tokens.get_by_id(get_db(), token_id)
    mine = token is not None and token["user_id"] == g.user["id"]
    if mine and token["scope"] == "admin" and not _admin_token_allowed(code_in_form=False):
        return redirect(page_url("tokens"))
    if (mine and token["scope"] != "admin" and settings()["security"]["api_token_mfa"]
            and not _token_proof_ok(code_in_form=False)):
        return redirect(page_url("tokens"))
    try:
        plain, _token_id = tokens.rotate(get_db(), g.user, token, settings()["security"]["api_token_max_days"])
    except tokens.TokenError:
        abort(404)
    session["new_token"] = plain  # se muestra una sola vez
    _audit("api_token_rotated", tokens.new_audit_detail(get_db(), plain, settings(), replaces=token["prefix"]), target=token["label"])
    flash(_("Token «%(name)s» rotated: copy the new one; the previous one no longer works.", name=token["label"]), "ok")
    return redirect(page_url("tokens"))


@bp.route("/profile/tokens/<int:token_id>/revoke", methods=["POST"])
@login_required
def token_revoke(token_id: int):
    token = tokens.get_by_id(get_db(), token_id)
    if token is None or token["user_id"] != g.user["id"]:
        abort(404)
    if detail := tokens.revoke(get_db(), token, actor=g.user, note=request.form.get("note", "")):
        _audit("api_token_revoked", detail)
    flash(_("Token «%(name)s» revoked.", name=token["label"]), "ok")
    return redirect(page_url("tokens"))
