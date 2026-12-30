"""Lo que mueve, sustituye o borra, apuntado antes de empezar: si el servidor se corta a mitad, al volver se mira en qué
quedó y se termina (ADR 0027). Sin esto, un corte entre mover un archivo y mover lo que lo señala dejaría enlaces y
favoritos que no llevan a nada, y uno a mitad de sustituir una carpeta dejaría la de antes apartada, donde nadie la ve.

Mientras dura, su fila se renueva cada :data:`BEAT_SECONDS`. Solo se retoma la que lleva :data:`ABANDONED_MINUTES` sin
renovarse: la de otro servidor que comparte la base de datos y sigue trabajando no se toca.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from ...clock import iso_ago
from ...db.connection import connect, db_file, write_lock
from ...db.types import Connection
from ...db.repositories import pending_operations as repo
from .. import audit, backends, favorites, links, people, quota, storage
from ..audit.details import detail_of
from ..safe_paths import PathError
from . import locks, properties
from .paths import path_deleted, path_moved

BEAT_SECONDS = 30.0
ABANDONED_MINUTES = 3
MOVE, COPY, DELETE = "move", "copy", "delete"
# Lo que no llegó a hacerse, sin duda: no hay nada que mirar
_NOT_DONE = (FileExistsError, FileNotFoundError, PathError)

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_running: dict[int, str] = {}       # las de este proceso que siguen en marcha → su base de datos
_beat: threading.Thread | None = None


@dataclass(frozen=True)
class Spots:
    """Con qué nombres se prepara lo nuevo (``incoming``) y se aparta lo de antes (``aside``), junto al destino."""
    incoming: str
    aside: str


@contextmanager
def relocating(conn: Connection, user, src_root: dict, rel: str, dst_root: dict, new_rel: str, *, move: bool,
               replaces: bool = False) -> Iterator[Spots]:
    """Para mover, renombrar o copiar ``rel`` a la ruta exacta ``new_rel`` (``replaces``: encima de lo que hay). Al
    salir bien, los favoritos, los enlaces y «Recientes» ya siguen a lo que se movió. ``locks.LockedError`` si algo de
    lo que cambia está en uso."""
    spots = Spots(dst_root["backend"].beside(new_rel), dst_root["backend"].beside(new_rel))

    def check() -> None:
        if move:
            locks.require_free(conn, src_root, rel, member=True, inside=True)
        locks.require_free(conn, dst_root, new_rel, member=not replaces, inside=True)
    with _noted(conn, MOVE if move else COPY, user, src_root, rel, dst_root, new_rel, spots if replaces else None,
                check=check):
        yield spots
        if move:
            path_moved(conn, user, src_root["key"], rel, dst_root["key"], new_rel)
            properties.moved(conn, src_root, rel, dst_root, new_rel)
            locks.drop(conn, src_root, rel)
        else:
            properties.copied(conn, src_root, rel, dst_root, new_rel)


@contextmanager
def deleting(conn: Connection, user, root: dict, rel: str, *, aside: bool = False) -> Iterator[str | None]:
    """Para borrar ``rel``, también a la papelera. Lo que lo señalaba lo quita quien llama, dentro.
    ``locks.LockedError`` si está en uso, o algo de dentro. ``aside``: antes de borrarlo hay que poner otra cosa en su
    lugar; da el nombre con el que apartarlo mientras tanto, y lo apartado se borra al salir bien."""
    spots = Spots("", root["backend"].beside(rel)) if aside else None

    def check() -> None:
        locks.require_free(conn, root, rel, member=True, inside=True)
    with _noted(conn, DELETE, user, root, rel, spots=spots, check=check):
        yield spots.aside if spots else None
        properties.drop(conn, root, rel)
        locks.drop(conn, root, rel)


@contextmanager
def _noted(conn: Connection, action: str, user, root: dict, rel: str, dst_root: dict | None = None,
           new_rel: str | None = None, spots: Spots | None = None, *, check: Callable[[], None]) -> Iterator[None]:
    with write_lock(conn):              # entre mirar que nadie lo tiene y apuntarlo, nadie lo bloquea
        check()
        row = repo.add(conn, action=action, user_id=user["id"], root_key=root["key"], rel=rel,
                       new_root_key=dst_root["key"] if dst_root else None, new_rel=new_rel,
                       incoming_rel=(spots.incoming or None) if spots else None, aside_rel=spots.aside if spots else None,
                       place_key=root["backend"].place_key(rel),
                       new_place_key=dst_root["backend"].place_key(new_rel) if dst_root else None)
    _start(row["id"], str(db_file(conn)))
    try:
        yield
    except Exception as exc:            # puede haberse hecho del todo, en parte o nada: se mira
        if isinstance(exc, _NOT_DONE) and not (action == DELETE and spots):
            repo.delete(conn, row["id"])
            raise
        _settle_or_later(conn, row, user, root, dst_root)
        raise
    else:
        if action == DELETE and spots:
            try:
                root["backend"].delete(spots.aside)
            except Exception:  # noqa: BLE001 (lo nuevo ya está en su sitio: lo de antes queda a la vista)
                _log.warning("Could not delete what was in %s:/%s; it is kept beside it", root["address"], rel,
                             exc_info=True)
                _settle_or_later(conn, row, user, root, dst_root)
                return
        repo.delete(conn, row["id"])
    finally:
        with _lock:
            _running.pop(row["id"], None)


def _start(row_id: int, database: str) -> None:
    global _beat
    with _lock:
        _running[row_id] = database
        if _beat is None or not _beat.is_alive():
            _beat = threading.Thread(target=_beat_loop, name="storageweb-operations", daemon=True)
            _beat.start()


def _beat_loop() -> None:
    """Renueva las filas de lo que está en marcha; sin nada, acaba."""
    global _beat
    while True:
        time.sleep(BEAT_SECONDS)
        with _lock:
            running = dict(_running)
            if not running:
                _beat = None
                return
        for database in set(running.values()):
            try:
                conn = connect(database)
                try:
                    repo.touch(conn, [row_id for row_id, where in running.items() if where == database])
                finally:
                    conn.close()
            except Exception:  # noqa: BLE001 (se vuelve a probar en la siguiente)
                _log.warning("Could not renew the operations in progress", exc_info=True)


def _settle_or_later(conn: Connection, row, user, root: dict, dst_root: dict | None) -> None:
    try:
        _settle(conn, row, user, root, dst_root)
    except Exception:  # noqa: BLE001 (no se ha podido saber: se queda apuntado y se vuelve a mirar más tarde)
        _log.warning("Could not tell how %s of %s:/%s ended; it will be checked again", row["action"], root["address"],
                     row["rel"], exc_info=True)


def _settle(conn: Connection, row, user, root: dict, dst_root: dict | None) -> bool:
    """Termina una operación cortada según lo que hay ahora en el almacenamiento, y la da por acabada. ``True`` si lo
    que faltaba era apuntar que sí se hizo."""
    entry, finished = root["backend"].stat(row["rel"]), False
    if row["action"] == DELETE:
        if row["aside_rel"] and root["backend"].stat(row["aside_rel"]) is not None:
            # Se iba a poner otra cosa en su lugar. Si no llegó, vuelve; si hay algo, los dos: puede ser parte de esto
            back = row["rel"] if entry is None else _free_beside(root["backend"], row["rel"])
            root["backend"].move(row["aside_rel"], back)
            entry = root["backend"].stat(row["rel"])
        if entry is None:
            path_deleted(conn, user, root["key"], row["rel"])
            properties.drop(conn, root, row["rel"])
            locks.drop(conn, root, row["rel"])
            finished = True
    else:
        there = _clean_destination(dst_root["backend"], row, entry is None)
        if row["action"] == MOVE and entry is None and there:
            path_moved(conn, user, root["key"], row["rel"], dst_root["key"], row["new_rel"])
            properties.moved(conn, root, row["rel"], dst_root, row["new_rel"], resumed=True)
            locks.drop(conn, root, row["rel"])
            finished = True
        quota.invalidate(dst_root)
    if entry is not None and entry.is_dir and row["action"] != COPY:
        _follow_parts(conn, row, user, root, dst_root)
    quota.invalidate(root)
    repo.delete(conn, row["id"])
    return finished


def _clean_destination(backend, row, gone: bool) -> bool:
    """Deja el destino con lo nuevo o con lo de antes, y sin restos de ninguno. ``gone``: lo original ya no está.
    Devuelve si lo que hay ahí puede ser lo que se movía."""
    there = backend.stat(row["new_rel"]) is not None
    incoming = bool(row["incoming_rel"]) and backend.stat(row["incoming_rel"]) is not None
    if row["aside_rel"] and backend.stat(row["aside_rel"]) is not None:
        renaming = row["action"] == MOVE and row["root_key"] == row["new_root_key"]
        if not there:                   # se apartó lo de antes y lo nuevo no llegó a ponerse: vuelve a su sitio
            backend.move(row["aside_rel"], row["new_rel"])
            there = False
        elif not incoming and (gone or not renaming):
            backend.delete(row["aside_rel"])
        else:                           # no se llegó a sustituir, y mientras tanto alguien ha puesto algo: los dos
            backend.move(row["aside_rel"], _free_beside(backend, row["new_rel"]))
    if incoming:
        backend.delete(row["incoming_rel"])          # lo original sigue donde estaba
    return there


def _free_beside(backend, rel: str) -> str:
    """Un nombre libre al lado de ``rel``, a la vista."""
    return backend.unique_rel(backends.parent_rel(rel), backends.name_of(rel))


def _follow_parts(conn: Connection, row, user, root: dict, dst_root: dict | None) -> None:
    """Una carpeta que se quedó a medias (borrar una es ir archivo a archivo, y en el almacenamiento de objetos moverla
    también): los favoritos y los enlaces de lo de dentro que ya no está siguen a donde fue, o se quitan."""
    key, rel = root["key"], row["rel"]
    for inner in sorted(favorites.rels_under(conn, user, key, rel) | links.rels_under(conn, user, key, rel)):
        if root["backend"].stat(inner) is not None:
            continue
        if dst_root is None:
            path_deleted(conn, user, key, inner)
        else:
            new_rel = row["new_rel"] + inner[len(rel):]
            if dst_root["backend"].stat(new_rel) is not None:
                path_moved(conn, user, key, inner, dst_root["key"], new_rel)


def finish_pending(conn: Connection, cfg: dict) -> int:
    """Termina las operaciones que quedaron a medias al cortarse el servidor. Las de una carpeta que ahora no contesta
    se quedan para la próxima vez. Devuelve cuántas se han resuelto."""
    done = 0
    for row in repo.abandoned(conn, iso_ago(minutes=ABANDONED_MINUTES)):
        with _lock:
            if _running.get(row["id"]) == str(db_file(conn)):
                continue
        user = people.get_by_id(conn, row["user_id"]) if row["user_id"] else None
        root = _root(cfg, user, row["root_key"])
        dst_root = _root(cfg, user, row["new_root_key"]) if row["new_root_key"] else None
        if user is None or root is None or (row["new_root_key"] and dst_root is None):
            repo.delete(conn, row["id"])         # la cuenta o la carpeta ya no existen, y lo suyo se fue con ellas
            continue
        try:
            finished = _settle(conn, row, user, root, dst_root)
        except (backends.BackendError, PathError, OSError) as exc:
            _log.warning("An interrupted %s in %s cannot be checked yet: %s", row["action"], root["address"],
                         backends.error_text(exc))
            continue
        done += 1
        _log.warning("Interrupted %s of %s:/%s: %s", row["action"], root["address"], row["rel"],
                     "it had been done, and now it is recorded" if finished else "it had not been done")
        if finished:
            to = f"{dst_root['address']}:/{row['new_rel']}" if dst_root else None
            audit.log(conn, row["action"], f"{root['address']}:/{row['rel']}", username=user["username"],
                      detail=detail_of(to=to, reason="interrupted"))
    return done


def _root(cfg: dict, user, key: str) -> dict | None:
    """La carpeta de una operación, sin mirar permisos: ya se comprobaron al empezarla."""
    if key == storage.HOME:
        return storage.home_root(user, cfg) if user is not None else None
    share = next((s for s in cfg["storage"].get("shares", []) if s.get("uid") == key), None)
    return storage.share_root(cfg, share) if share else None
