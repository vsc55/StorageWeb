"""Entrar solo con una passkey, sin usuario ni contraseña (``security.passkey_login_enabled``)."""
from __future__ import annotations

from flask import g, jsonify, request, session

from ....core import blocking, mfa
from ....core import audit
from ....core import people
from ....core.audit.details import detail_of
from ....i18n import _
from ...context import get_db, settings
from ...guards import client_ip, safe_next, start_session
from .common import _CHALLENGE, _body, _error, _issue, _limiter, _no_passkeys, _raw, _reason, _take, _too_many, bp


# --------------------------------------------------------------------------- entrar solo con una passkey
#
# Sin usuario ni contraseña: el navegador ofrece las passkeys guardadas para este sitio y la elegida dice de quién es
# (``userHandle``). Vale por los dos pasos porque la persona se verifica en el dispositivo (PIN, huella o cara: flag
# UV obligatorio). Los fallos cuentan en el limitador del inicio de sesión: por IP mientras no se sabe la cuenta (una
# passkey desconocida) y por IP y cuenta cuando se sabe, igual que una contraseña equivocada.

def _passwordless_failed(ip: str, user, reason: str) -> None:
    audit.log(get_db(), "login_failed", username=user["username"] if user is not None else None, ip=ip,
              detail=detail_of(method="passkey", reason=reason))
    _limiter().record_failure(ip, user["username"] if user is not None else None)
    blocking.record_offense(get_db(), settings(), ip, "login_failed")


@bp.route("/login/passkey/options", methods=["POST"])
def passwordless_options():
    cfg = settings()
    if g.get("user") is not None:
        return jsonify({"redirect": safe_next(request.args.get("next"))})
    if not mfa.passwordless_on(cfg):
        return _no_passkeys()
    if _limiter().is_blocked(client_ip(), None):
        return _too_many()
    rp_id = mfa.passkey_scope(cfg)[0]
    return jsonify(mfa.passwordless_options(
        rp_id=rp_id, challenge=_issue("passwordless", None, next=request.args.get("next", ""))))


@bp.route("/login/passkey", methods=["POST"])
def passwordless():
    """Entra solo con una passkey. Los fallos cuentan para la IP y, si la passkey es de alguien, para su cuenta. Que
    sea buena no basta: la cuenta tiene que admitirlo (las de PAM no)."""
    cfg = settings()
    ip = client_ip()
    held = session.pop(_CHALLENGE, None) or {}
    rp_id, origin = mfa.passkey_scope(cfg)
    if not mfa.passwordless_on(cfg):
        return _no_passkeys()
    if _limiter().is_blocked(ip, None):
        audit.log(get_db(), "login_blocked", ip=ip, detail=detail_of(method="passkey"))
        return _too_many()
    data = _body()
    challenge = _take("passwordless", None, held)
    # De quién es la passkey (si es de alguien) antes de comprobarla: con la cuenta, el bloqueo y los fallos son
    # también los de esa cuenta
    owner_id = mfa.passkey_owner(get_db(), str(data.get("id") or ""))
    owner = people.get_by_id(get_db(), owner_id) if owner_id is not None else None
    if owner is not None and _limiter().is_blocked(ip, owner["username"]):
        audit.log(get_db(), "login_blocked", username=owner["username"], ip=ip, detail=detail_of(method="passkey"))
        return _too_many()
    try:
        if not challenge:
            raise mfa.PasskeyError("no challenge")
        user_id = mfa.verify_passwordless(get_db(), credential_id=str(data.get("id") or ""),
                                          user_handle=_raw(data, "user_handle"),
                                          auth_data=_raw(data, "authenticator_data"),
                                          client_data_json=_raw(data, "client_data_json"),
                                          signature=_raw(data, "signature"), challenge=challenge, rp_id=rp_id,
                                          origin=origin)
    except mfa.PasskeyError as exc:
        _passwordless_failed(ip, owner, _reason(exc.reason))
        return _error(_("The passkey was not accepted."))
    user = people.get_by_id(get_db(), user_id)
    if user is None or not mfa.passwordless_allowed(cfg, user):
        # Desactivada, o una cuenta de PAM: la passkey es buena pero no basta para entrar en ella
        _passwordless_failed(ip, user, "not_allowed")
        return _error(_("This account cannot sign in with a passkey only. Use your password."))
    _limiter().record_success(ip, user["username"])
    people.touch_login(get_db(), user["id"])
    start_session(user)
    audit.log(get_db(), "login", username=user["username"], ip=ip, detail=detail_of(method=user["source"], mfa="passkey-only"))
    return jsonify({"redirect": safe_next(held.get("next"))})
