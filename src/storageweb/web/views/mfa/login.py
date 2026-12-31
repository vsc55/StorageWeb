"""El paso intermedio del inicio de sesión: el código (o la passkey) de quien ya puso la contraseña, y el alta
obligatoria cuando aún no tiene ninguno."""
from __future__ import annotations

import time

from flask import flash, jsonify, redirect, render_template, request, session, url_for

from ....core import blocking, mfa
from ....core import audit
from ....core import people
from ....core.audit.details import detail_of
from ....i18n import _
from ...context import get_db, settings, start_attempt, throttle_action, throttle_message
from ...guards import audit_event, clear_session, client_ip, safe_next, start_session, to_login
from .common import (HOLD_SECONDS, _CHALLENGE, _PENDING, _assert, _body, _error, _issue, _issuer, _keep_codes,
                     _key, _limiter, _no_passkeys, _reason, _register, _resident, _show_codes, _too_many, bp,
                     passkeys_available)


# --------------------------------------------------------------------------- el paso intermedio del inicio de sesión

def hold(user, typed_username: str, next_url: str, step: str):
    """Aparca un inicio de sesión con contraseña correcta que aún debe el segundo factor y lleva a su página."""
    clear_session()
    session[_PENDING] = {"user_id": user["id"], "username": typed_username, "next": next_url, "step": step,
                         "expires_ts": time.time() + HOLD_SECONDS}
    return redirect(url_for("mfa.login_enroll" if step == "enroll" else "mfa.login_verify"))


def _pending():
    """``(usuario, nota)`` del inicio de sesión aparcado, o ``None`` si no hay, caducó o la cuenta ya no vale."""
    held = session.get(_PENDING)
    if not held or held.get("expires_ts", 0) < time.time():
        session.pop(_PENDING, None)
        return None
    user = people.get_by_id(get_db(), held["user_id"])
    if user is None or not user["enabled"]:
        session.pop(_PENDING, None)
        return None
    return user, held


def _expired():
    flash(_("The sign-in waited too long for the code. Sign in again."), "error")
    return to_login()


def _expired_json():
    flash(_("The sign-in waited too long for the code. Sign in again."), "error")
    return _error(_("The sign-in waited too long for the code. Sign in again."), 401,
                  redirect=url_for("auth.login", show_page=1))


def _parked(json: bool = False):
    """El inicio de sesión aparcado (:func:`_pending`): ``(usuario, nota, None)``, o ``(None, None, respuesta)`` si
    caducó (otra vez a entrar). ``json``: la respuesta para las ceremonias de passkey."""
    found = _pending()
    if found is None:
        return None, None, (_expired_json() if json else _expired())
    user, held = found
    return user, held, None


def _held_enroll(json: bool = False):
    """Como :func:`_parked`, para el alta obligatoria: si la cuenta ya tiene el factor (otra pestaña), la respuesta
    lleva a pedir el código."""
    user, held, answer = _parked(json)
    if answer is not None:
        return None, None, answer
    if mfa.enrolled(get_db(), user):
        session[_PENDING] = {**held, "step": "verify"}
        target = url_for("mfa.login_verify")
        return None, None, (jsonify({"redirect": target}) if json else redirect(target))
    return user, held, None


def _blocked(user, held: dict) -> int:
    """Segundos que faltan para poder probar otro código (``0`` = ya; ``context.start_attempt``)."""
    wait = start_attempt(client_ip(), held["username"])
    if wait:
        audit.log(get_db(), throttle_action(wait), username=user["username"], ip=client_ip(), detail=detail_of(stage="mfa", wait=wait))
    return wait


def _failed(user, held: dict, stage: str, code: str = "", *, error: str = "", notify: bool = True) -> None:
    """Un código o una passkey rechazados: auditoría con el detalle y lo mismo que una contraseña errónea."""
    ip = client_ip()
    reason = error or ("empty" if not code.strip() else "bad_code")
    audit.log(get_db(), "mfa_failed", username=user["username"], ip=ip, detail=detail_of(stage=stage, reason=reason))
    _limiter().record_failure(ip, held["username"])
    blocking.record_offense(get_db(), settings(), ip, "mfa_failed")
    if notify:
        # Lo mismo para vacío que para equivocado: cuál fue no se le dice a quien los está mandando
        flash(_("The code is not valid."), "error")


def _finish(user, held: dict, kind: str):
    """La segunda mitad de la autenticación: vuelve a leer la cuenta, abre la sesión y la registra."""
    user = people.get_by_id(get_db(), user["id"])
    if user is None or not user["enabled"]:
        session.pop(_PENDING, None)
        flash(_("Your account is disabled."), "error")
        return None
    _limiter().record_success(client_ip(), held["username"])
    start_session(user)   # también quita la nota, el challenge y la prueba
    audit.log(get_db(), "login", username=user["username"], ip=client_ip(), detail=detail_of(method=user["source"], mfa=kind))
    return user


@bp.route("/login/mfa", methods=["GET", "POST"])
def login_verify():
    """Pide el código a quien ya puso bien la contraseña y, si vale, abre la sesión. Vale el de la aplicación o uno
    de recuperación, que se gasta."""
    user, held, answer = _parked()
    if answer is not None:
        return answer
    if request.method == "POST":
        code = request.form.get("code") or ""
        if wait := _blocked(user, held):
            flash(throttle_message(wait), "error")
        else:
            kind = mfa.verify(get_db(), _key(), user, code)
            if kind:
                if _finish(user, held, kind) is None:
                    return to_login()
                if kind == "recovery":
                    left = mfa.status(get_db(), user)["recovery_left"]
                    audit.log(get_db(), "mfa_recovery_used", username=user["username"], ip=client_ip(),
                              detail=detail_of(left_count=left))
                    flash(_("You used a recovery code (%(num)s left). Generate new ones in My profile.", num=left),
                          "warn" if left <= 2 else "ok")
                return redirect(safe_next(held.get("next")))
            _failed(user, held, "verify", code)
    state = mfa.status(get_db(), user)
    return render_template("auth/login_mfa.html", user=user, mfa=state,
                           passkeys_on=bool(state["passkeys"]) and passkeys_available())


@bp.route("/login/mfa/passkey/options", methods=["POST"])
def login_passkey_options():
    user, held, answer = _parked(json=True)
    if answer is not None:
        return answer
    rp_id = mfa.passkey_scope(settings())[0]
    if not rp_id or not mfa.status(get_db(), user)["passkeys"]:
        return _no_passkeys()
    if _blocked(user, held):
        return _too_many()
    return jsonify(mfa.assertion_options(get_db(), user, rp_id=rp_id, challenge=_issue("login", user)))


@bp.route("/login/mfa/passkey", methods=["POST"])
def login_passkey():
    user, held, answer = _parked(json=True)
    if answer is not None:
        return answer
    if _blocked(user, held):
        return _too_many()
    try:
        _assert(user, "login", _body())
    except mfa.PasskeyError as exc:
        _failed(user, held, "passkey", error=_reason(exc.reason), notify=False)
        return _error(_("The passkey was not accepted."))
    if _finish(user, held, "passkey") is None:
        return jsonify({"redirect": url_for("auth.login", show_page=1)})
    return jsonify({"redirect": safe_next(held.get("next"))})


@bp.route("/login/mfa/enroll", methods=["GET", "POST"])
def login_enroll():
    """Alta obligatoria dentro del inicio de sesión: la política exige el factor y la cuenta no lo tiene. Encender la
    política no deja fuera a nadie (tampoco al último administrador): lo configura aquí y entra."""
    user, held, answer = _held_enroll()
    if answer is not None:
        return answer
    if request.method == "POST":
        code = request.form.get("code") or ""
        if wait := start_attempt(client_ip(), held["username"]):
            flash(throttle_message(wait), "error")
        else:
            codes = mfa.enroll_confirm(get_db(), _key(), user, code)
            if codes is not None:
                if _finish(user, held, "totp") is None:
                    mfa.disable(get_db(), user)     # el alta no acabó (ver login_enroll_passkey)
                    return to_login()
                audit.log(get_db(), "mfa_enrolled", username=user["username"], ip=client_ip(), detail=detail_of(trigger="forced", kind="app"))
                return _show_codes(codes, held.get("next"))
            _failed(user, held, "enroll", code)
    setup = mfa.pending_setup(get_db(), _key(), user, _issuer()) or mfa.enroll_begin(get_db(), _key(), user, _issuer())
    return render_template("auth/login_mfa_enroll.html", user=user, setup=setup, passkeys_on=passkeys_available())


@bp.route("/login/mfa/enroll/passkey/options", methods=["POST"])
def login_enroll_passkey_options():
    user, held, answer = _held_enroll(json=True)
    if answer is not None:
        return answer
    rp_id = mfa.passkey_scope(settings())[0]
    if not rp_id:
        return _no_passkeys()
    return jsonify(mfa.registration_options(get_db(), user, rp_id=rp_id, rp_name=_issuer(),
                                            challenge=_issue("enroll", user), resident=_resident(user)))


@bp.route("/login/mfa/enroll/passkey", methods=["POST"])
def login_enroll_passkey():
    """Da de alta una passkey a quien no puede entrar sin un segundo paso, y abre la sesión. Si la cuenta se
    desactiva entre medias, se quita lo creado."""
    user, held, answer = _held_enroll(json=True)
    if answer is not None:
        return answer
    if _blocked(user, held):
        return _too_many()
    data = _body()
    try:
        codes = _register(user, "enroll", data)
    except mfa.PasskeyError as exc:
        _failed(user, held, "enroll", error=_reason(exc.reason), notify=False)
        return _error(_("The passkey could not be added."))
    if mfa.status(get_db(), user)["pending"]:
        mfa.delete_totp(get_db(), user)      # el alta de la app que quedó a medias en la misma página
    if _finish(user, held, "passkey") is None:
        # La cuenta se desactivó mientras tanto: el alta no acabó. Quitar lo creado (la cuenta no tenía nada:
        # es el alta obligatoria) en vez de dejar una passkey y unos códigos de recuperación que nadie ha visto
        mfa.disable(get_db(), user)
        return jsonify({"redirect": url_for("auth.login", show_page=1)})
    audit.log(get_db(), "mfa_enrolled", username=user["username"], ip=client_ip(), detail=detail_of(trigger="forced", kind="passkey"))
    audit.log(get_db(), "passkey_added", username=user["username"], ip=client_ip(),
              target=mfa.clean_label(data.get("label") or "") or "Passkey")
    _keep_codes(codes, held.get("next"))
    return jsonify({"redirect": url_for("mfa.codes") if codes else safe_next(held.get("next"))})


@bp.route("/login/mfa/cancel", methods=["POST"])
def login_cancel():
    held = session.get(_PENDING) or {}
    if held:
        audit_event("login_cancelled", held.get("username"), detail_of(stage="mfa"), username=held.get("username"))
    session.pop(_PENDING, None)
    session.pop(_CHALLENGE, None)
    return to_login()
