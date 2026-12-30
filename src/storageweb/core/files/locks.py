"""Los bloqueos de la unidad de red (``LOCK`` de WebDAV, RFC 4918; ADR 0028): quien abre un documento en Word lo tiene
para él, y nadie se lo cambia por ningún camino.

- Van por el sitio de verdad del archivo (``Backend.place_key``), no por la carpeta compartida por la que se llega.
- :func:`require_free` se llama antes de cambiar algo, con la ruta reservada o dentro de la misma transacción que apunta
  la operación (``operations.py``): lo que se comprueba sigue valiendo al escribir.
- Por la unidad de red, quien lo pidió presenta su token (:func:`presenting`). Los demás caminos no presentan ninguno:
  para ellos lo que está en uso no se toca, tampoco si es de uno mismo.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from contextvars import ContextVar

from ...clock import iso_in
from ...db.connection import write_lock
from ...db.repositories import file_locks as repo
from ...db.types import Connection
from ...db.repositories import pending_operations
from ...i18n import _, format_time
from ...settings.errors import UserError
from ... import changes
from .. import backends, permissions

MAX_PER_USER = 1000                  # los que puede tener una persona a la vez: un programa que no los suelta
MAX_OWNER_CHARS = 2000               # lo que un programa cuenta de quién lo pide (``<owner>``)
SETTLE_SECONDS = 5.0                 # lo que se espera a quien ya estaba guardando dentro de una carpeta

_presented: ContextVar[tuple[int | None, frozenset[str]]] = ContextVar("file_lock_tokens", default=(None, frozenset()))


class LockedError(UserError):
    """Está en uso: ``locks``, las filas de los bloqueos que lo impiden."""

    status = 423

    def __init__(self, locks: list, name: str):
        self.locks = locks
        super().__init__(_("«%(name)s» is in use by %(user)s until %(time)s, from the network drive.",
                           name=backends.name_of(locks[0]["rel"]) or name, user=locks[0]["username"],
                           time=format_time(locks[0]["expires_at"])))


class TooManyLocks(UserError):
    """Más de :data:`MAX_PER_USER` de una misma persona."""


@contextmanager
def presenting(user_id: int | None, uids: Iterable[str]):
    """Lo de dentro presenta estos bloqueos (la cabecera ``If``). Solo valen los de esa persona."""
    token = _presented.set((user_id, frozenset(uids)))
    try:
        yield
    finally:
        _presented.reset(token)


def above(key: str) -> list[str]:
    """Las carpetas que contienen a ``key``, de la más cercana a la primera."""
    kind, _sep, path = key.partition("|")
    parts = path.split("/")
    return [f"{kind}|{'/'.join(parts[:n])}" for n in range(len(parts) - 1, 0, -1)]


def is_presented(lock) -> bool:
    """Si es de quien lo presenta (:func:`presenting`)."""
    user_id, uids = _presented.get()
    return lock["user_id"] == user_id and lock["uid"] in uids


def require_free(conn: Connection, root: dict, rel: str, *, member: bool = False, inside: bool = False) -> None:
    """:class:`LockedError` si cambiar ``rel`` toca algo en uso cuyo bloqueo no se ha presentado. ``member``: se crea,
    se borra o se mueve, y cambia lo que hay en su carpeta; ``inside``: también se lleva lo de dentro."""
    key = root["backend"].place_key(rel)
    found: dict[str, list] = {}
    for lock in repo.affecting(conn, key, above(key), member=member, with_inside=inside):
        found.setdefault(lock["place_key"], []).append(lock)
    # De uno que comparten varios basta con presentar el de cualquiera de ellos
    held = [locks[0] for locks in found.values() if not any(is_presented(lock) for lock in locks)]
    if held:
        raise LockedError(held, backends.name_of(rel))


def covering(conn: Connection, root: dict, rel: str) -> list:
    """Los que valen para ``rel``: los suyos y los de una carpeta de encima con todo lo de dentro."""
    key = root["backend"].place_key(rel)
    return repo.affecting(conn, key, above(key), member=False, with_inside=False)


def in_folder(conn: Connection, root: dict, rel: str) -> Callable[[str], list]:
    """Para un listado: ``de(ruta)`` son los que valen para ``rel`` o para algo de dentro. Una sola consulta, y sin
    ninguno no se mira nada más."""
    backend = root["backend"]
    key = backend.place_key(rel)
    rows = repo.affecting(conn, key, above(key), member=False, with_inside=True)
    if not rows:
        return lambda _rel: []
    by_key: dict[str, list] = {}
    for row in rows:
        by_key.setdefault(row["place_key"], []).append(row)

    def of(child: str) -> list:
        own = backend.place_inside(key, child[len(rel):].lstrip("/"))
        return by_key.get(own, []) + [row for parent in above(own) for row in by_key.get(parent, []) if row["whole"]]
    return of


def acquire(conn: Connection, user, root: dict, rel: str, *, shared: bool, whole: bool, client_owner: str | None,
            seconds: int):
    """Bloquea ``rel`` (``whole``: con todo lo de dentro) durante ``seconds``. :class:`LockedError` si choca con otro:
    uno exclusivo no convive con ninguno, tampoco de la misma persona. ``backends.BusyError`` si se está moviendo o
    borrando."""
    backend = root["backend"]
    key = backend.place_key(rel)
    repo.delete_expired(conn)
    with backend.claim(rel):                 # quien lo está guardando ahora acaba antes
        with write_lock(conn, "file_locks"):
            clash = [lock for lock in repo.affecting(conn, key, above(key), member=False, with_inside=whole)
                     if not (shared and lock["shared"])]
            if clash:
                raise LockedError(clash, backends.name_of(rel))
            if pending_operations.touching(conn, key, above(key)):
                raise backends.BusyError(_("Someone is moving or deleting this right now: try again in a moment."))
            if repo.count_of(conn, user["id"]) >= MAX_PER_USER:
                raise TooManyLocks(_("Too many files in use at once: close some first."))
            row = repo.add(conn, place_key=key, root_key=root["key"], rel=backends.clean_rel(rel), shared=shared,
                           whole=whole, user_id=user["id"], client_owner=client_owner,
                           expires_at=iso_in(seconds=seconds))
    if whole:
        deadline = time.monotonic() + SETTLE_SECONDS
        while backends.claimed_inside(key) and time.monotonic() < deadline:
            time.sleep(0.02)
    _changed(root, rel, row)
    return row


def renew(conn: Connection, root: dict, rel: str, lock, seconds: int):
    repo.renew(conn, lock["id"], iso_in(seconds=seconds))
    _changed(root, rel, lock)
    return repo.get_by_uid(conn, lock["uid"])


def get(conn: Connection, uid: str):
    """El bloqueo, si sigue valiendo."""
    return repo.get_by_uid(conn, uid)


def release(conn: Connection, root: dict, rel: str, lock) -> None:
    """Suelta ``lock``, que vale para ``rel``: es el suyo o el de una carpeta de encima."""
    repo.delete(conn, lock["id"])
    _changed(root, rel, lock)


def can_release(user, lock) -> bool:
    """Quién lo suelta sin su token, desde la web o la API: quien lo tiene y un administrador."""
    return lock["user_id"] == user["id"] or permissions.is_admin(user)


def release_all(conn: Connection, user, root: dict, rel: str) -> tuple[list, list]:
    """Suelta los que valen para ``rel`` y esta persona puede soltar (:func:`can_release`): los que ha soltado y los que
    siguen."""
    rows = covering(conn, root, rel)
    mine = [row for row in rows if can_release(user, row)]
    for row in mine:
        release(conn, root, rel, row)
    return mine, [row for row in rows if row not in mine]


def _changed(root: dict, rel: str, lock) -> None:
    """Que las páginas abiertas de su carpeta lo vean (``changes.py``)."""
    backend = root["backend"]
    while rel and backend.place_key(rel) != lock["place_key"]:
        rel = backends.parent_rel(rel)
    changes.bump(changes.folder_key(backend, backends.parent_rel(rel)), changes.folder_key(backend, rel))


def drop(conn: Connection, root: dict, rel: str) -> None:
    """``rel`` ya no está ahí (se movió o se borró): sus bloqueos, y los de lo de dentro, se acaban."""
    repo.delete_at(conn, root["backend"].place_key(rel))
