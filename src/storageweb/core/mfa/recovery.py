"""Los códigos de recuperación (de la cuenta: se generan con el primer factor, se gastan uno a uno, solo se guarda
su hash) y la baja: de la app, o de todo.
"""
from __future__ import annotations

import secrets

from werkzeug.security import generate_password_hash

from ...db.types import Connection
from ...db.repositories import mfa as repo
from .policy import enrolled


RECOVERY_COUNT = 10


# Dos grupos de cinco con un alfabeto sin 0/O ni 1/I/l: se apuntan y se vuelven a leer, y los caracteres que se
# confunden son los que convierten un código que funciona en una consulta al soporte. 50 bits por código.
_RECOVERY_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


_RECOVERY_GROUP = 5


def _normalize(code: str) -> str:
    """Un código de recuperación como se generó, haga lo que haga el teclado (espacios, guion, minúsculas)."""
    return "".join(str(code or "").split()).replace("-", "").upper()


def _new_recovery(conn: Connection, user) -> list[str]:
    def one() -> str:
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(_RECOVERY_GROUP * 2))
        return f"{raw[:_RECOVERY_GROUP]}-{raw[_RECOVERY_GROUP:]}"
    codes = [one() for _ in range(RECOVERY_COUNT)]
    # Con el mismo hash que las contraseñas: lo guardado no permite volver a enseñarlos.
    repo.set_recovery(conn, user["id"], [generate_password_hash(_normalize(c)) for c in codes])
    return codes


def recovery_regenerate(conn: Connection, user) -> list[str]:
    """Un juego nuevo que sustituye entero al anterior; ``[]`` si no hay factor activo."""
    return _new_recovery(conn, user) if enrolled(conn, user) else []


def disable(conn: Connection, user) -> bool:
    """Quita TODO el segundo paso (app, passkeys y códigos): el reinicio del administrador y ``mfa-reset``. Devuelve
    si había algo. (Las semillas se vuelven a cifrar con otra clave en ``settings.secretbox.rekey``.)"""
    return repo.delete_all(conn, user["id"])


def delete_totp(conn: Connection, user) -> bool:
    """Quita solo la app de códigos (las passkeys siguen; los códigos de recuperación, si queda alguna)."""
    return repo.delete_totp(conn, user["id"])
