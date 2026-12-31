"""Lo que hace un programa al guardar por la unidad de red. Word y Excel no escriben encima del documento: guardan uno
nuevo al lado, apartan el de antes a un ``.tmp``, ponen el nuevo en su sitio y borran el ``.tmp``. Visto paso a paso es
un cambio de nombre y un borrado, y el documento se quedaría sin sus enlaces y sus favoritos.

- Al apartarlo se apunta de dónde era (:func:`set_aside`), unos minutos (``core/one_time.py``).
- Al borrarlo, si en su sitio ya hay otro, era eso (:func:`original_of`): lo que lo señalaba vuelve al documento, y el
  de antes se va como cualquier archivo sustituido, sin pasar por la papelera (:func:`finish`).
- Si no, es un borrado como los demás.
"""
from __future__ import annotations

from .. import backends, one_time, quota
from ...db.types import Connection
from .operations import deleting
from .paths import path_moved

SET_ASIDE = one_time.Kind("set_aside", 600, each=50)
ENDING = ".tmp"
OPEN_MARK, OPEN_MARK_BYTES = "~$", 1024         # el archivo que Office deja al lado de lo que tiene abierto


def _name(user, root: dict, rel: str) -> str:
    return f"{user['id']}|{root['backend'].place_key(rel)}"


def set_aside(conn: Connection, encryption_key: bytes, user, root: dict, rel: str, new_rel: str) -> None:
    """``user`` acaba de cambiar el nombre del archivo ``rel`` por ``new_rel``: si parece que lo aparta para guardar
    otro en su sitio, se apunta."""
    if (new_rel.lower().endswith(ENDING) and not rel.lower().endswith(ENDING)
            and backends.parent_rel(new_rel) == backends.parent_rel(rel)):
        one_time.keep(conn, encryption_key, SET_ASIDE, _name(user, root, new_rel), {"rel": rel}, user_id=user["id"])


def original_of(conn: Connection, encryption_key: bytes, user, root: dict, rel: str) -> str | None:
    """La ruta del documento del que ``rel`` es la versión de antes, si ``user`` lo apartó y ya hay otro en su sitio."""
    if not rel.lower().endswith(ENDING):
        return None
    found = one_time.peek(conn, encryption_key, SET_ASIDE, _name(user, root, rel))
    return found.value["rel"] if found is not None and root["backend"].is_file(found.value["rel"]) else None


def finish(conn: Connection, user, root: dict, rel: str, size: int, original: str) -> None:
    """Quita ``rel``, la versión de antes de ``original``. ``locks.LockedError`` si está en uso."""
    with deleting(conn, user, root, rel):
        path_moved(conn, user, root["key"], rel, root["key"], original)
        root["backend"].delete(rel)
        quota.record(root, -size)
    one_time.drop(conn, SET_ASIDE, _name(user, root, rel))


def is_open_mark(entry: backends.Entry) -> bool:
    """Si es lo que Office deja al lado de un documento mientras lo tiene abierto, y quita al cerrarlo."""
    return entry.name.startswith(OPEN_MARK) and not entry.is_dir and (entry.size or 0) <= OPEN_MARK_BYTES
