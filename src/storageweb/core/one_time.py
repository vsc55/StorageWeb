"""Lo que vale una sola vez y unos minutos, en la base de datos: lo gastado en un proceso no vale en otro.

- Lo que lo nombra (un código, un reto, una referencia de la cookie) se guarda como hash: quien lea la base de datos no
  puede usarlo.
- Lo que hay que recuperar va cifrado con la clave de los ajustes, que está fuera, y atado a su fila: cambiado de sitio
  o con otra caducidad no se abre.
- Se gasta en una sola sentencia: de dos a la vez, uno se queda sin nada.
- Caduca al leerlo, se limpie o no.
- Al restaurar una copia no revive nada (:func:`void`), y las copias no se lo llevan (``core/backups/archive.py``).

Nada de esto va al registro, a la auditoría ni a las métricas.
"""
from __future__ import annotations

import json
from typing import NamedTuple

from ..clock import iso_from_ts, iso_in, now_iso
from ..db.connection import has_table
from ..db.types import Connection
from ..db.repositories import one_time_values as repo
from ..i18n import N_, _l
from ..settings import secretbox
from ..text import sha256_hex
from . import maintenance, state

VOIDED_KEY = "state:one_time"       # {"voided_at"}: lo empezado antes ya no vale


class Kind(NamedTuple):
    """Una clase: cuánto vale y cuántos se guardan como mucho, en total y de cada persona. Al pasarse, se van los más
    antiguos: nadie llena el sitio de los demás."""
    name: str
    seconds: int
    most: int = 5000
    each: int = 5


class Found(NamedTuple):
    value: dict
    user_id: int | None


def keep(conn: Connection, encryption_key: bytes, kind: Kind, name: str, value: dict, *, user_id: int | None = None,
         seconds: int | None = None) -> Found | None:
    """Guarda ``value`` con ese nombre, en lugar de lo que hubiera, que devuelve si aún valía."""
    key_hash, expires_at = sha256_hex(name), iso_in(seconds=kind.seconds if seconds is None else seconds)
    sealed = secretbox.encrypt(encryption_key, json.dumps(value), _place(kind.name, key_hash, expires_at))
    return _open(encryption_key, repo.put(conn, kind=kind.name, key_hash=key_hash, user_id=user_id, value_enc=sealed,
                                          expires_at=expires_at, now=now_iso(), most=kind.most, each=kind.each))


def take(conn: Connection, encryption_key: bytes, kind: Kind, name: str) -> Found | None:
    """Lo que se guardó con ese nombre, que ya no volverá a dar. ``None`` si no hay o ha caducado."""
    return _open(encryption_key, repo.take(conn, kind.name, sha256_hex(name))) if name else None


def peek(conn: Connection, encryption_key: bytes, kind: Kind, name: str) -> Found | None:
    """Lo mismo, sin gastarlo: algo que se pregunta varias veces hasta que acaba."""
    return _open(encryption_key, repo.get(conn, kind.name, sha256_hex(name))) if name else None


def drop(conn: Connection, kind: Kind, name: str) -> None:
    if name:
        repo.take(conn, kind.name, sha256_hex(name))


def of_user(conn: Connection, encryption_key: bytes, kind: Kind, user_id: int) -> list[dict]:
    """Lo guardado de esa persona, de lo más nuevo a lo más antiguo."""
    found = (_open(encryption_key, row) for row in repo.of_user(conn, kind.name, user_id, now_iso()))
    return [each.value for each in found if each is not None]


def first_use(conn: Connection, kind: Kind, name: str, *, issued_ts: float, until_ts: float) -> bool:
    """Gasta algo que no se guardó al darlo (lo lleva la cookie, o lo firma otro): ``True`` solo la primera vez.
    ``issued_ts``: cuándo se dio; si se ha restaurado una copia después, no vale, porque la marca de haberlo gastado se
    habrá perdido. ``until_ts``: hasta cuándo valdría, que es lo que hay que recordarlo."""
    voided_at = (state.get(conn, VOIDED_KEY) or {}).get("voided_at", "")
    if not name or iso_from_ts(issued_ts) <= voided_at:
        return False
    return repo.mark(conn, kind.name, sha256_hex(name), max(iso_from_ts(until_ts), iso_in(seconds=kind.seconds)),
                     now_iso())


def void(conn: Connection) -> None:
    """Se ha restaurado una copia: nada de lo empezado antes vale."""
    repo.delete_all(conn)
    state.put(conn, VOIDED_KEY, {"voided_at": now_iso()}, "system")


def leave_out(copy: Connection) -> None:
    """Lo quita de una copia de seguridad, que lleva también la clave: los códigos de recuperación de quien los
    estuviera creando en ese momento se podrían leer siempre."""
    if has_table(copy, "one_time_values"):
        repo.delete_all(copy)


def _place(kind: str, key_hash: str, expires_at: str) -> str:
    return f"one_time_values|{kind}|{key_hash}|{expires_at}"


def _open(encryption_key: bytes, row) -> Found | None:
    if row is None or row["value_enc"] is None or row["expires_at"] <= now_iso():
        return None
    try:
        text = secretbox.decrypt(encryption_key, row["value_enc"],
                                 _place(row["kind"], row["key_hash"], row["expires_at"]))
    except secretbox.SecretError:           # se ha cambiado la clave, o la fila: como si no estuviera
        return None
    return Found(json.loads(text), row["user_id"])


@maintenance.task("one_time_cleanup", minutes=15, order=15, icon="key", topic="access",
                  label=_l("Expired one-time codes"),
                  hint=_l("Removes the codes and the unfinished sign-ins that are no longer valid."))
def _cleanup_task(conn: Connection, cfg: dict, run) -> None:
    run.figure("removed", repo.delete_expired(conn, now_iso()), N_("Expired"), "fixed")
