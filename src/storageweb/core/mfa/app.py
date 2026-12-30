"""La app de códigos (TOTP): darla de alta (una fila sin confirmar hasta que se demuestra con un código) y comprobar un
código, que vale una sola vez.
"""
from __future__ import annotations

from werkzeug.security import check_password_hash

from ... import qr
from ...db.types import Connection
from ...db.repositories import mfa as repo
from ...settings import secretbox
from . import totp
from .policy import enrolled
from .recovery import _new_recovery, _normalize


def _setup(secret: str, user, issuer: str) -> dict:
    uri = totp.provisioning_uri(secret, user["username"], issuer)
    # El QR y la semilla, siempre los dos: el QR es lo que usa todo el mundo, y la semilla la mitad que se puede leer
    # y comprobar, y la única que queda si la cámara no enfoca. svg vacío si el enlace no cabe: se enseña la semilla.
    return {"secret": secret, "secret_groups": totp.secret_groups(secret), "svg": qr.svg(uri),
            "digits": totp.DIGITS, "period": totp.PERIOD_SECONDS}


def enroll_begin(conn: Connection, encryption_key: bytes | None, user, issuer: str) -> dict:
    """Empieza un alta: semilla nueva (sin confirmar), con su QR. Volver a empezar sustituye la pendiente: quien cerró
    la página a medias recibe una semilla nueva, no la que puede estar en una captura de pantalla."""
    if encryption_key is None:
        raise secretbox.SecretError("no encryption key")
    secret = totp.secret_new()
    repo.begin(conn, user["id"], secretbox.encrypt(encryption_key, secret))
    return _setup(secret, user, issuer)


def pending_setup(conn: Connection, encryption_key: bytes | None, user, issuer: str) -> dict | None:
    """El alta pendiente otra vez (al recargar la página), o ``None`` si no hay ninguna."""
    row = repo.factor(conn, user["id"])
    if not row or row["confirmed"]:
        return None
    try:
        return _setup(secretbox.decrypt(encryption_key, row["secret"]), user, issuer)
    except secretbox.SecretError:
        return None


def enroll_confirm(conn: Connection, encryption_key: bytes | None, user, code: str, *,
                   now_ts: float | None = None) -> list[str] | None:
    """Comprueba un alta pendiente con un código de la aplicación y la activa. Devuelve los códigos de recuperación
    nuevos en claro (la única vez que existen como texto), ``[]`` si la cuenta ya los tenía (de sus passkeys: se
    conservan) o ``None`` si el código no vale.

    El paso que la comprobó queda gastado: si no, lo primero que haría el factor nuevo sería aceptar otra vez el
    código que lo creó. Los códigos se generan aquí y no al empezar: un alta abandonada dejaría un juego funcionando.
    """
    row = repo.factor(conn, user["id"])
    if not row or row["confirmed"]:
        return None
    try:
        secret = secretbox.decrypt(encryption_key, row["secret"])
    except secretbox.SecretError:
        return None
    first = not enrolled(conn, user)
    step = totp.verify(secret, code, now_ts=now_ts, after_step=row["last_step"])
    if step is None or not repo.confirm(conn, user["id"], step):
        return None
    return _new_recovery(conn, user) if first else []


def verify(conn: Connection, encryption_key: bytes | None, user, code: str, *, now_ts: float | None = None) -> str:
    """``"totp"``, ``"recovery"`` o ``""``: qué fue el código, si fue algo.

    Primero como TOTP y solo después como código de recuperación, para que seis dígitos nunca gasten uno. Los dos
    caminos gastan lo que usan, y de forma atómica (``note_step``, ``consume_recovery``). Los códigos de recuperación
    valen también en una cuenta que solo tiene passkeys (para el día que se pierde la llave).
    """
    if not enrolled(conn, user):
        return ""
    row = repo.factor(conn, user["id"])
    secret = ""
    if row and row["confirmed"]:
        try:
            secret = secretbox.decrypt(encryption_key, row["secret"])
        except secretbox.SecretError:
            secret = ""   # sin la clave de entonces: solo valen los códigos de recuperación
    step = totp.verify(secret, code, now_ts=now_ts, after_step=row["last_step"]) if secret else None
    if step is not None:
        return "totp" if repo.note_step(conn, user["id"], step) else ""
    got = _normalize(code)
    if not got:
        return ""
    for item in repo.recovery_unused(conn, user["id"]):
        if check_password_hash(item["code_hash"], got):
            return "recovery" if repo.consume_recovery(conn, item["id"]) else ""
    return ""
