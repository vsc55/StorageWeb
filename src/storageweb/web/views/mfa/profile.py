"""La verificación en dos pasos en *Mi perfil*: activarla, las passkeys, los códigos de recuperación y la
prueba de que eres tú antes de cambiar nada."""
from __future__ import annotations

import time

from flask import flash, g, jsonify, redirect, render_template, request, session, url_for

from ....core import blocking, mfa
from ....core.audit.details import detail_of
from ....i18n import _
from ...context import get_db, settings, start_attempt
from ...guards import audit_event, client_ip, login_required, safe_next
from .common import (PROOF_SECONDS, TOO_MANY, _CHALLENGE, _PROOF, _assert, _back, _back_url, _body, _error, _issue,
                     _issuer, _keep_codes, _key, _limiter, _no_passkeys, _reason, _register, _resident, _show_codes,
                     _take_codes, _too_many, bp)


# --------------------------------------------------------------------------- Mi perfil

def _own_account(*, notify: bool = True):
    """La cuenta de la sesión, si puede usar la verificación en dos pasos (las que entran con contraseña)."""
    if not mfa.applies(g.user):
        if notify:
            flash(_("You sign in with your organization's account: its two-step verification protects you."), "info")
        return None
    return g.user


def proof_ok(user) -> bool:
    """Si esta sesión demostró el segundo factor hace menos de :data:`PROOF_SECONDS` (para *Mi perfil*)."""
    held = session.get(_PROOF) or {}
    return held.get("user_id") == user["id"] and held.get("expires_ts", 0) > time.time()


def _grant_proof(user) -> None:
    session[_PROOF] = {"user_id": user["id"], "expires_ts": time.time() + PROOF_SECONDS}


def _manage_blocked(user) -> bool:
    """Demasiados fallos al confirmar en *Mi perfil*: el mismo limitador y la misma clave (IP + cuenta) que el
    inicio de sesión. Sin él, una sesión abierta en un equipo ajeno probaría códigos sin freno hasta acertar uno
    (y cada intento compara contra los diez códigos de recuperación: también es CPU)."""
    if start_attempt(client_ip(), user["username"]):
        audit_event("login_blocked", None, detail_of(stage="manage"))
        return True
    return False


def _manage_failed(user, reason: str) -> None:
    audit_event("mfa_failed", None, detail_of(stage="manage", reason=reason))
    _limiter().record_failure(client_ip(), user["username"])
    blocking.record_offense(get_db(), settings(), client_ip(), "mfa_failed")


def _proved(user) -> bool:
    """Cambiar algo del segundo paso pide haberlo demostrado hace poco (:func:`proof_ok`) o un código válido en el
    mismo formulario (de la aplicación o de recuperación)."""
    if proof_ok(user):
        return True
    if _manage_blocked(user):
        flash(str(TOO_MANY), "error")
        return False
    code = request.form.get("code") or ""
    kind = mfa.verify(get_db(), _key(), user, code)
    if not kind:
        _manage_failed(user, "empty" if not code.strip() else "bad_code")
        flash(_("The code is not valid."), "error")
        return False
    if kind == "recovery":
        audit_event("mfa_recovery_used", None, detail_of(left_count=mfa.status(get_db(), user)["recovery_left"]))
    _grant_proof(user)
    return True


def _may_add(user) -> bool:
    """Añadir un factor a una cuenta que ya tiene uno es añadir otra forma de entrar: pide la prueba."""
    return not mfa.enrolled(get_db(), user) or proof_ok(user)


@bp.route("/profile/mfa/prove", methods=["POST"])
@login_required
def prove():
    user = _own_account()
    if user is not None and mfa.enrolled(get_db(), user) and _proved(user):
        flash(_("Confirmed: for the next few minutes you can change your two-step verification."), "ok")
    return _back()


@bp.route("/profile/mfa/begin", methods=["POST"])
@login_required
def begin():
    user = _own_account()
    if user is None or mfa.has_totp(get_db(), user):
        return _back()
    if mfa.enrolled(get_db(), user) and not _proved(user):
        return _back()
    mfa.enroll_begin(get_db(), _key(), user, _issuer())
    audit_event("mfa_enroll_started", user["username"])
    return redirect(url_for("mfa.setup"))


@bp.route("/profile/mfa", methods=["GET"])
@login_required
def setup():
    user = _own_account()
    if user is not None and not _may_add(user):
        # Un alta a medias en una cuenta que ya tiene un factor: la semilla y terminarla piden la prueba reciente
        # (con la sesión sola no se añade una forma de entrar)
        flash(_("Confirm it is you first (a code or a passkey)."), "error")
        return _back()
    setup_data = mfa.pending_setup(get_db(), _key(), user, _issuer()) if user else None
    if setup_data is None:
        return _back()
    return render_template("auth/mfa_setup.html", setup=setup_data)


@bp.route("/profile/mfa/confirm", methods=["POST"])
@login_required
def confirm():
    user = _own_account()
    if user is None:
        return _back()
    if not _may_add(user):
        flash(_("Confirm it is you first (a code or a passkey)."), "error")
        return _back()
    code = request.form.get("code") or ""
    codes = mfa.enroll_confirm(get_db(), _key(), user, code)
    if codes is None:
        audit_event("mfa_failed", None, detail_of(stage="enroll", reason="bad_code" if code.strip() else "empty"))
        flash(_("The code is not valid. Check that the phone's clock is right and try again."), "error")
        return redirect(url_for("mfa.setup"))
    audit_event("mfa_enrolled", None, detail_of(kind="app"))
    if not codes:
        flash(_("The authenticator app is ready. Your recovery codes have not changed."), "ok")
    return _show_codes(codes)


@bp.route("/profile/mfa/cancel", methods=["POST"])
@login_required
def cancel():
    user = _own_account()
    if user is not None and mfa.status(get_db(), user)["pending"]:
        mfa.delete_totp(get_db(), user)      # solo el alta a medias de la app: lo demás sigue
    return _back()


@bp.route("/profile/mfa/recovery", methods=["POST"])
@login_required
def regenerate():
    user = _own_account()
    if user is None or not mfa.enrolled(get_db(), user) or not _proved(user):
        return _back()
    codes = mfa.recovery_regenerate(get_db(), user)
    audit_event("mfa_recovery_regenerated")
    return _show_codes(codes)


def _off_message(user) -> None:
    if mfa.enrolled(get_db(), user):
        return
    if mfa.required(settings(), user):
        flash(_("Two-step verification is off. Your organization requires it: you will set it up again on your next "
                "sign-in."), "warn")
    else:
        flash(_("Two-step verification is off."), "ok")


@bp.route("/profile/mfa/disable", methods=["POST"])
@login_required
def disable():
    """Quita TODO (la app, las passkeys y los códigos)."""
    user = _own_account()
    if user is None or not mfa.enrolled(get_db(), user) or not _proved(user):
        return _back()
    mfa.disable(get_db(), user)
    session.pop(_PROOF, None)
    audit_event("mfa_disabled", None, detail_of(kind="all"))
    _off_message(user)
    return _back()


@bp.route("/profile/mfa/totp/delete", methods=["POST"])
@login_required
def totp_delete():
    """Quita solo la app de códigos (las passkeys siguen)."""
    user = _own_account()
    if user is None or not mfa.has_totp(get_db(), user) or not _proved(user):
        return _back()
    mfa.delete_totp(get_db(), user)
    audit_event("mfa_disabled", None, detail_of(kind="app"))
    if mfa.enrolled(get_db(), user):
        flash(_("The authenticator app was removed. Your passkeys still protect the account."), "ok")
    _off_message(user)
    return _back()


@bp.route("/profile/mfa/passkeys/options", methods=["POST"])
@login_required
def passkey_options():
    """El challenge de una ceremonia de *Mi perfil*: ``{"for": "register"}`` (añadir una) o ``"prove"`` (demostrar
    que eres tú con una que ya tienes)."""
    user = _own_account(notify=False)
    rp_id = mfa.passkey_scope(settings())[0]
    if user is None or not rp_id:
        return _no_passkeys()
    if _body().get("for") == "prove":
        if not mfa.status(get_db(), user)["passkeys"]:
            return _no_passkeys()
        return jsonify(mfa.assertion_options(get_db(), user, rp_id=rp_id, challenge=_issue("prove", user)))
    if not _may_add(user):
        return _error(_("Confirm it is you first (a code or a passkey)."), 403, redirect=_back_url())
    return jsonify(mfa.registration_options(get_db(), user, rp_id=rp_id, rp_name=_issuer(),
                                            challenge=_issue("register", user), resident=_resident(user)))


@bp.route("/profile/mfa/passkeys/register", methods=["POST"])
@login_required
def passkey_register():
    """Añade una passkey a la cuenta propia. Si ya tiene un segundo paso hay que demostrarlo antes; si es el primero,
    también se crean los códigos de recuperación."""
    user = _own_account(notify=False)
    if user is None:
        return _no_passkeys()
    if not _may_add(user):
        session.pop(_CHALLENGE, None)
        return _error(_("Confirm it is you first (a code or a passkey)."), 403, redirect=_back_url())
    data = _body()
    first = not mfa.enrolled(get_db(), user)
    try:
        codes = _register(user, "register", data)
    except mfa.PasskeyError as exc:
        audit_event("mfa_failed", None, detail_of(stage="enroll", reason=_reason(exc.reason)))
        return _error(_("The passkey could not be added."))
    label = mfa.clean_label(data.get("label") or "") or "Passkey"
    audit_event("passkey_added", label)
    if first:
        audit_event("mfa_enrolled", None, detail_of(kind="passkey"))
        _grant_proof(user)      # acaba de demostrarla: puede seguir (ponerle nombre, añadir otra) sin pedirla
    flash(_("Passkey «%(name)s» added.", name=label), "ok")
    _keep_codes(codes)
    return jsonify({"redirect": url_for("mfa.codes") if codes else _back_url()})


@bp.route("/profile/mfa/passkeys/prove", methods=["POST"])
@login_required
def passkey_prove():
    user = _own_account(notify=False)
    if user is None:
        return _no_passkeys()
    if _manage_blocked(user):
        session.pop(_CHALLENGE, None)
        return _too_many()
    try:
        _assert(user, "prove", _body())
    except mfa.PasskeyError as exc:
        _manage_failed(user, _reason(exc.reason))
        return _error(_("The passkey was not accepted."))
    _grant_proof(user)
    flash(_("Confirmed: for the next few minutes you can change your two-step verification."), "ok")
    return jsonify({"redirect": _back_url()})


@bp.route("/profile/mfa/passkeys/<int:passkey_id>/rename", methods=["POST"])
@login_required
def passkey_rename(passkey_id: int):
    user = _own_account()
    if user is None:
        return _back()
    old = mfa.passkey_label(get_db(), user, passkey_id)
    # Como quitarla: la página solo enseña el formulario con la prueba hecha, y aquí se vuelve a comprobar (un POST
    # a mano desde una sesión abierta no la renombra)
    if not old or not _proved(user):
        return _back()
    label = request.form.get("label") or ""
    if mfa.rename_passkey(get_db(), user, passkey_id, label):
        audit_event("passkey_renamed", mfa.clean_label(label), detail_of(from_=old))
    return _back()


@bp.route("/profile/mfa/passkeys/<int:passkey_id>/delete", methods=["POST"])
@login_required
def passkey_delete(passkey_id: int):
    user = _own_account()
    if user is None:
        return _back()
    label = mfa.passkey_label(get_db(), user, passkey_id)
    if not label or not _proved(user):
        return _back()
    mfa.delete_passkey(get_db(), user, passkey_id)
    audit_event("passkey_removed", label)
    flash(_("Passkey «%(name)s» removed.", name=label), "ok")
    _off_message(user)
    return _back()


@bp.route("/profile/mfa/codes")
@login_required
def codes():
    shown = _take_codes()
    if not shown:
        return _back()
    return render_template("auth/mfa_codes.html", codes=shown["codes"], next_url=safe_next(shown.get("next")) or "")
