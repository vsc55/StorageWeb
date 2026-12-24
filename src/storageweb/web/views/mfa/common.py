"""Lo común de la verificación en dos pasos en la web: el blueprint ``mfa``, sus constantes y las piezas de las
ceremonias de passkeys (emitir y gastar el challenge, registrar y comprobar)."""
from __future__ import annotations

import secrets
import threading
import time

from flask import Blueprint, jsonify, redirect, request, session, url_for

from ....core import mfa
from ....core.mfa import webauthn
from ....i18n import _l
from ...context import get_db, login_limiter, runtime, settings
from ...guards import safe_next

bp = Blueprint("mfa", __name__)

HOLD_SECONDS = 300          # cuánto vive el inicio de sesión aparcado esperando el código
PROOF_SECONDS = 300         # cuánto vale haber demostrado el segundo factor para cambiarlo en Mi perfil
_PENDING = "mfa_pending"    # la nota en la cookie
_CODES = "mfa_new_recovery" # la referencia a los códigos de recuperación recién generados (se enseñan una vez)
_CHALLENGE = "mfa_challenge"
_PROOF = "mfa_proof"


def _issuer() -> str:
    return settings()["app_name"] or "StorageWeb"


def _key():
    return runtime().encryption_key


# --------------------------------------------------------------------------- piezas de las passkeys

def passkeys_available() -> bool:
    """Si este servidor puede ofrecer passkeys ahora (ajuste activado y dirección pública con nombre y HTTPS)."""
    return bool(mfa.passkey_scope(settings())[0])


def _issue(purpose: str, user, **extra) -> str:
    """Un challenge para ``purpose`` y esta cuenta (``None``: entrar sin contraseña, aún sin cuenta)."""
    challenge = mfa.new_challenge()
    session[_CHALLENGE] = {"challenge": challenge, "purpose": purpose, "user_id": user["id"] if user is not None else None,
                           "expires_ts": time.time() + mfa.CHALLENGE_SECONDS, **extra}
    return challenge


def _take(purpose: str, user, held: dict | None = None) -> str:
    """El challenge emitido para esto y esta cuenta, gastado (una sola respuesta por challenge), o ``""``.

    Gastado en los dos lados: fuera de la cookie y apuntado en el servidor. Lo primero solo no basta (la cookie es del
    cliente y la de antes aún lo lleva). ``held``: la nota ya sacada de la cookie (para leer lo que lleva además)."""
    held = held if held is not None else (session.pop(_CHALLENGE, None) or {})
    owner = user["id"] if user is not None else None
    if held.get("purpose") != purpose or held.get("user_id") != owner or held.get("expires_ts", 0) < time.time():
        return ""
    challenge = str(held.get("challenge") or "")
    return challenge if mfa.spend_challenge(challenge, held.get("expires_ts", 0)) else ""


def _resident(user) -> bool:
    """Si una passkey nueva de esta cuenta debe guardarse en el dispositivo (para entrar sin contraseña con ella)."""
    return mfa.passwordless_on(settings()) and mfa.passwordless_allowed(settings(), user)


def _body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _raw(data: dict, name: str) -> bytes:
    return webauthn.b64u_decode(str(data.get(name) or ""))


def _error(message: str, status: int = 400, **extra):
    return jsonify({"error": message, **extra}), status


def _reason(reason: str) -> str:
    """El motivo de un rechazo como palabra para la auditoría (``error=signature_does_not_verify``)."""
    return "_".join(str(reason or "unknown").split())


def _ceremony(purpose: str, user) -> tuple[str, str, str]:
    """``(rp_id, origen, challenge)`` para verificar una ceremonia de passkey de ``purpose``: el challenge se gasta
    aquí. Lanza :class:`mfa.PasskeyError` si no hay passkeys en este servidor o el challenge no vale."""
    rp_id, origin = mfa.passkey_scope(settings())
    challenge = _take(purpose, user)
    if not rp_id or not challenge:
        raise mfa.PasskeyError("no challenge" if rp_id else "passkeys unavailable")
    return rp_id, origin, challenge


def _register(user, purpose: str, data: dict) -> list[str]:
    """Verifica un registro de passkey con el challenge de ``purpose``; lanza :class:`mfa.PasskeyError`."""
    rp_id, origin, challenge = _ceremony(purpose, user)
    return mfa.register_passkey(get_db(), user, attestation_object=_raw(data, "attestation_object"),
                                client_data_json=_raw(data, "client_data_json"), challenge=challenge,
                                rp_id=rp_id, origin=origin, label=str(data.get("label") or ""))


def _assert(user, purpose: str, data: dict) -> str:
    """Verifica una aserción con el challenge de ``purpose``; devuelve el nombre de la passkey o lanza."""
    rp_id, origin, challenge = _ceremony(purpose, user)
    return mfa.verify_passkey(get_db(), user, credential_id=str(data.get("id") or ""),
                              auth_data=_raw(data, "authenticator_data"),
                              client_data_json=_raw(data, "client_data_json"), signature=_raw(data, "signature"),
                              challenge=challenge, rp_id=rp_id, origin=origin)


TOO_MANY = _l("Too many failed attempts. Wait a few minutes.")
NO_PASSKEYS = _l("Passkeys are not available on this server.")


def _too_many():
    return _error(str(TOO_MANY), 429)


def _no_passkeys():
    return _error(str(NO_PASSKEYS))


_limiter = login_limiter


def _back_url() -> str:
    return url_for("profile.page", page_key="security") + "#mfa"


def _back():
    return redirect(_back_url())


# Los códigos de recuperación recién generados, hasta que se enseñan: en la memoria del servidor, no en la cookie (va
# firmada pero no cifrada: cualquiera con una copia de ella los leería). En la cookie, solo una referencia de un
# uso, de la misma cuenta y que caduca. Si el servidor se reinicia entre medias, se generan otros en Mi perfil.
CODES_SECONDS = 600
_SHOWN: dict[str, tuple[int | None, dict, float]] = {}    # referencia → (cuenta, {codes, next}, hasta)
_SHOWN_LOCK = threading.Lock()


def _keep_codes(codes: list[str], next_url: str | None = None) -> None:
    if not codes:
        return
    ref, now = secrets.token_urlsafe(24), time.monotonic()
    with _SHOWN_LOCK:
        for old in [k for k, (_uid, _data, until) in _SHOWN.items() if until < now]:
            del _SHOWN[old]
        _SHOWN[ref] = (session.get("user_id"), {"codes": codes, "next": next_url or ""}, now + CODES_SECONDS)
    session[_CODES] = ref


def _take_codes() -> dict | None:
    """Los códigos guardados por :func:`_keep_codes` para esta sesión (``{codes, next}``), una sola vez."""
    ref = session.pop(_CODES, None)
    if not isinstance(ref, str):
        return None
    with _SHOWN_LOCK:
        found = _SHOWN.pop(ref, None)
    if found is None or found[0] != session.get("user_id") or found[2] < time.monotonic():
        return None
    return found[1]


def _show_codes(codes: list[str], next_url: str | None = None):
    """Los códigos de recuperación recién generados se enseñan una sola vez, en su propia página."""
    if not codes:
        return redirect(safe_next(next_url)) if next_url else _back()
    _keep_codes(codes, next_url)
    return redirect(url_for("mfa.codes"))
