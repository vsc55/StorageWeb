"""Las passkeys (WebAuthn): sus ceremonias de alta y de entrada (el challenge, de un solo uso también en el servidor),
entrar solo con una (``security.passkey_login_enabled``), y nombrarlas o quitarlas.
"""
from __future__ import annotations

import sqlite3
from sqlite3 import Connection
import threading
import time

from ... import providers
from ...db.repositories import mfa as repo
from .. import people
from . import cbor, cose, webauthn
from .policy import enrolled
from .recovery import _new_recovery


MAX_PASSKEY_LABEL_CHARS = 64


# Lo que vive un challenge de passkey (y el ``timeout`` que se le da al navegador)
CHALLENGE_SECONDS = 300


class PasskeyError(Exception):
    """La passkey no vale. ``reason`` va a la auditoría; a quien la mandó solo se le dice que no vale."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def passkey_scope(cfg: dict) -> tuple[str, str]:
    """``(rp_id, origen)`` de las passkeys, o ``("", "")`` si este servidor no puede ofrecerlas: desactivadas
    (``security.passkeys_enabled``) o sin una dirección pública con nombre y HTTPS (``network.public_url``)."""
    if not cfg["security"].get("passkeys_enabled", True):
        return "", ""
    return webauthn.scope_from(cfg["network"].get("public_url", ""))


def new_challenge() -> str:
    return webauthn.new_challenge()


# Challenges ya gastados, hasta que caducan. El challenge viaja en la cookie firmada, y la cookie es del cliente:
# quitarlo de ella («session.pop») no impide reenviar la cookie de antes con la misma respuesta. Con un contador de
# firmas el reenvío se notaría, pero los autenticadores de plataforma no llevan (siempre 0), así que el único
# «una sola vez» que vale es este, del lado del servidor. En memoria del proceso, como los códigos de /connect:
# Waitress es un proceso y un challenge vive 5 minutos.
_SPENT: dict[str, float] = {}


_SPENT_LOCK = threading.Lock()


def spend_challenge(challenge: str, expires_at: float) -> bool:
    """Gasta un challenge emitido por este servidor: ``True`` la primera vez, ``False`` si ya se usó."""
    if not challenge:
        return False
    now = time.time()
    with _SPENT_LOCK:
        for old in [c for c, exp in _SPENT.items() if exp < now]:
            del _SPENT[old]
        if challenge in _SPENT:
            return False
        _SPENT[challenge] = max(float(expires_at or 0), now)
        return True


def _user_handle(uid) -> str:
    """El ``user.id`` de las passkeys de una cuenta: su uid (no el nombre: un cambio de nombre no puede soltarlas)."""
    return webauthn.b64u_encode(str(uid).encode())


def registration_options(conn: Connection, user, *, rp_id: str, rp_name: str, challenge: str,
                         resident: bool = False) -> dict:
    """Lo que necesita ``navigator.credentials.create()``. ``exclude`` evita registrar dos veces el mismo
    autenticador. ``resident`` (entrar sin contraseña encendido): pedir que la passkey se guarde en el dispositivo
    (credencial residente), que es lo que deja al navegador ofrecerla sin escribir el usuario; si no, se desaconseja
    (las llaves de seguridad tienen pocos huecos)."""
    return {"challenge": challenge, "rp": {"id": rp_id, "name": rp_name},
            "user": {"id": _user_handle(user["uid"]), "name": user["username"],
                     "displayName": people.shown_name(user)},
            "algorithms": list(cose.SUPPORTED), "timeout": CHALLENGE_SECONDS * 1000,
            "exclude": [k["credential_id"] for k in repo.passkeys(conn, user["id"])],
            "residentKey": "preferred" if resident else "discouraged"}


def register_passkey(conn: Connection, user, *, attestation_object: bytes, client_data_json: bytes, challenge: str,
                     rp_id: str, origin: str, label: str) -> list[str]:
    """Verifica un registro y guarda la passkey (sin paso de confirmación: la ceremonia firmada sobre un challenge de
    este servidor ES la prueba). Devuelve los códigos de recuperación nuevos si es el primer factor de la cuenta,
    ``[]`` si ya los tenía, o lanza :class:`PasskeyError`."""
    try:
        cred = webauthn.verify_registration(attestation_object=attestation_object, client_data_json=client_data_json,
                                            challenge=challenge, rp_id=rp_id, origin=origin)
    except webauthn.CeremonyError as exc:
        raise PasskeyError(str(exc)) from exc
    credential_id = webauthn.b64u_encode(cred["credential_id"])
    if repo.credential_taken(conn, credential_id):
        raise PasskeyError("credential already registered")
    label = clean_label(label) or "Passkey"
    first = not enrolled(conn, user)
    try:
        repo.add_passkey(conn, user["id"], credential_id=credential_id,
                         public_key=webauthn.b64u_encode(cred["public_key_raw"]), alg=cred["alg"],
                         sign_count=cred["sign_count"], label=label, aaguid=cred["aaguid"].hex())
    except sqlite3.IntegrityError as exc:
        # Dos registros de la misma credencial a la vez (doble clic, dos pestañas): los dos pasaron
        # credential_taken y el UNIQUE decide. El segundo es un rechazo como cualquier otro, no un 500
        conn.rollback()
        raise PasskeyError("credential already registered") from exc
    return _new_recovery(conn, user) if first else []


def assertion_options(conn: Connection, user, *, rp_id: str, challenge: str) -> dict:
    """Lo que necesita ``navigator.credentials.get()``: solo las passkeys de ESTA cuenta."""
    return {"challenge": challenge, "rpId": rp_id, "timeout": CHALLENGE_SECONDS * 1000,
            "allow": [k["credential_id"] for k in repo.passkeys(conn, user["id"])]}


def _check_assertion(conn: Connection, row, *, auth_data: bytes, client_data_json: bytes, signature: bytes,
                     challenge: str, rp_id: str, origin: str, require_uv: bool = False) -> None:
    """Comprueba la firma de una aserción con la passkey ``row`` (su clave, su algoritmo y su contador) y apunta su
    uso; :class:`PasskeyError` si no vale o si otra petición la usó a la vez."""
    try:
        key = cbor.decode(webauthn.b64u_decode(row["public_key"]))
        out = webauthn.verify_assertion(auth_data=auth_data, client_data_json=client_data_json, signature=signature,
                                        challenge=challenge, rp_id=rp_id, origin=origin, public_key=key,
                                        alg=row["alg"], last_sign_count=row["sign_count"], require_uv=require_uv)
    except (webauthn.CeremonyError, cbor.CBORError) as exc:
        raise PasskeyError(str(exc)) from exc
    if not repo.note_passkey_use(conn, row["id"], row["sign_count"], out["sign_count"]):
        raise PasskeyError("concurrent use of the same credential")


def verify_passkey(conn: Connection, user, *, credential_id: str, auth_data: bytes, client_data_json: bytes,
                   signature: bytes, challenge: str, rp_id: str, origin: str) -> str:
    """Comprueba una aserción con una passkey de esta cuenta y apunta su uso. Devuelve su nombre o lanza
    :class:`PasskeyError`."""
    row = repo.passkey(conn, user["id"], str(credential_id or ""))
    if row is None:
        raise PasskeyError("unknown credential")
    _check_assertion(conn, row, auth_data=auth_data, client_data_json=client_data_json, signature=signature,
                     challenge=challenge, rp_id=rp_id, origin=origin)
    return row["label"]


def passwordless_on(cfg: dict) -> bool:
    """Si este servidor ofrece entrar solo con una passkey: ``security.passkey_login_enabled`` y passkeys disponibles."""
    return bool(cfg["security"].get("passkey_login_enabled")) and bool(passkey_scope(cfg)[0])


def passwordless_allowed(cfg: dict, user) -> bool:
    """Si ESTA cuenta puede entrar solo con su passkey: activa, de un método con contraseña encendido que la guarda
    aquí (las locales). En las demás (PAM) el sistema decide si la cuenta sigue valiendo, y eso solo se sabe
    comprobando su contraseña: una passkey no puede saltárselo."""
    method = providers.get(user["source"])
    return (bool(user["enabled"]) and method is not None and method.password and method.stores_password
            and not method.sso and method.enabled(cfg))


def passwordless_options(*, rp_id: str, challenge: str) -> dict:
    """``navigator.credentials.get()`` sin cuenta: lista vacía (el navegador ofrece las passkeys guardadas para este
    sitio) y verificación de la persona obligatoria (PIN, huella o cara), porque vale por los dos pasos."""
    return {"challenge": challenge, "rpId": rp_id, "timeout": CHALLENGE_SECONDS * 1000, "allow": [],
            "userVerification": "required"}


def passkey_owner(conn: Connection, credential_id: str) -> int | None:
    """El id de la cuenta de esa passkey, o ``None`` (para contar los fallos en ella antes de comprobarla)."""
    row = repo.passkey_by_credential(conn, str(credential_id or ""))
    return row["user_id"] if row is not None else None


def verify_passwordless(conn: Connection, *, credential_id: str, user_handle: bytes, auth_data: bytes,
                        client_data_json: bytes, signature: bytes, challenge: str, rp_id: str, origin: str) -> int:
    """Comprueba una aserción sin cuenta previa y apunta su uso. Devuelve el id de la cuenta dueña de la passkey o
    lanza :class:`PasskeyError`. Además de lo de siempre: el ``userHandle`` que devuelve el autenticador tiene que ser
    el de esa cuenta (WebAuthn §7.2, paso 6) y la persona tiene que haberse verificado (flag UV)."""
    row = repo.passkey_by_credential(conn, str(credential_id or ""))
    if row is None:
        raise PasskeyError("unknown credential")
    # Los bytes que se dieron como user.id al registrarla (los de _user_handle, ya decodificados): el uid de la cuenta
    if not user_handle or bytes(user_handle) != str(row["user_uid"]).encode():
        raise PasskeyError("user handle does not match")
    _check_assertion(conn, row, auth_data=auth_data, client_data_json=client_data_json, signature=signature,
                     challenge=challenge, rp_id=rp_id, origin=origin, require_uv=True)
    return row["user_id"]


def clean_label(label: str) -> str:
    return " ".join(str(label or "").split())[:MAX_PASSKEY_LABEL_CHARS]


def passkey_label(conn: Connection, user, passkey_id: int) -> str:
    """El nombre de una passkey de esta cuenta, o ``""`` si no es suya."""
    for k in repo.passkeys(conn, user["id"]):
        if k["id"] == passkey_id:
            return k["label"]
    return ""


def delete_passkey(conn: Connection, user, passkey_id: int) -> bool:
    return repo.delete_passkey(conn, user["id"], int(passkey_id))


def rename_passkey(conn: Connection, user, passkey_id: int, label: str) -> bool:
    label = clean_label(label)
    return bool(label) and repo.rename_passkey(conn, user["id"], int(passkey_id), label)
