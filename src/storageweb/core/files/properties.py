"""Las propiedades que un programa le pone a un archivo o a una carpeta por la unidad de red (``PROPPATCH`` de WebDAV,
RFC 4918). StorageWeb las guarda y las devuelve tal cual, sin usarlas: Windows pone así sus fechas y sus atributos a cada
archivo que copia.

- Van por el sitio de verdad del archivo (``Backend.place_key``), como los bloqueos (``locks.py``), y lo siguen al
  moverlo, al copiarlo y al ir y volver de la papelera (``operations.py``, ``core/trash/``).
- Las fechas de Windows son del contenido de ese momento: si el archivo ha cambiado después, no se devuelven. Un
  programa que sincroniza creería que no ha cambiado.
- Las de lo que ya no está (se borró fuera de StorageWeb) las quita una tarea diaria.
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable

from ...db.connection import write_lock
from ...db.types import Connection
from ...db.repositories import file_properties as repo
from ...i18n import N_, _l
from .. import backends, maintenance, people, storage
from ..safe_paths import PathError
from . import locks

MAX_PER_ITEM = 50                   # las que puede tener un archivo
MAX_CHARS = 8000                    # lo que ocupan todas las de un archivo, con sus nombres
CLEANUP_SECONDS = 120.0             # lo que dura cada pasada de la limpieza; la siguiente sigue donde se quedó
_CLEANUP_KEY = "property_cleanup_cursor"
_BATCH = 200
_OF_CONTENT = ("{urn:schemas-microsoft-com:}Win32LastModifiedTime", "{urn:schemas-microsoft-com:}Win32LastAccessTime")

Props = dict[str, str]              # «{espacio de nombres}nombre» → el XML de la propiedad


class TooManyProperties(Exception):
    """Más de las que caben en un archivo (:data:`MAX_PER_ITEM`, :data:`MAX_CHARS`)."""


def of(row, version: str | None) -> Props:
    """Las de ``row`` que siguen valiendo para un archivo que ahora es ``version`` (una carpeta no la tiene)."""
    if row is None:
        return {}
    props = json.loads(row["props"])
    if row["version"] != version:
        for name in _OF_CONTENT:
            props.pop(name, None)
    return props


def get(conn: Connection, root: dict, rel: str, version: str | None) -> Props:
    """Las de ``rel``."""
    return of(repo.get(conn, root["backend"].place_key(rel)), version)


def in_folder(conn: Connection, root: dict, rel: str) -> Callable[[list[str]], dict]:
    """Para un listado: ``de(rutas)`` son las filas de estas cosas de dentro de ``rel``, por su ruta. Se piden a trozos:
    una carpeta puede tener cien mil. Si no hay ninguna, no se pregunta más."""
    backend = root["backend"]
    key = backend.place_key(rel)
    if not repo.any_at(conn, key):
        return lambda _rels: {}

    def of_these(rels: list[str]) -> dict:
        keys = {backend.place_inside(key, child[len(rel):].lstrip("/")): child for child in rels}
        return {keys[row["place_key"]]: row for row in repo.of_many(conn, list(keys))}
    return of_these


def change(conn: Connection, root: dict, rel: str, version: str | None, changes: list[tuple[str, str | None]]) -> None:
    """Pone o quita (``None``) propiedades de ``rel``, en orden y todas o ninguna. ``locks.LockedError`` si está en uso;
    :class:`TooManyProperties` si no caben."""
    key = root["backend"].place_key(rel)
    with write_lock(conn, "file_locks"):              # dos a la vez: la segunda parte de lo que dejó la primera
        locks.require_free(conn, root, rel)
        row = repo.get(conn, key)
        props = of(row, version)
        for name, value in changes:
            if value is None:
                props.pop(name, None)
            else:
                props[name] = value
        text = json.dumps(props, ensure_ascii=False)
        if len(props) > MAX_PER_ITEM or len(text) > MAX_CHARS:
            raise TooManyProperties
        if props:
            repo.save(conn, key, text, version)
        elif row is not None:
            repo.delete(conn, [row["id"]])


def moved(conn: Connection, root: dict, rel: str, dst_root: dict, new_rel: str, *, resumed: bool = False) -> None:
    """``rel`` está ahora en ``new_rel``: sus propiedades y las de lo de dentro, también, en lugar de las que hubiera.
    ``resumed``: se termina algo que se cortó, y puede que ya se hubieran movido."""
    _follow(conn, root, rel, dst_root, new_rel, repo.move, resumed)


def copied(conn: Connection, root: dict, rel: str, dst_root: dict, new_rel: str) -> None:
    """``new_rel`` es una copia de ``rel``: lleva las mismas."""
    _follow(conn, root, rel, dst_root, new_rel, repo.copy)


def _follow(conn: Connection, root: dict, rel: str, dst_root: dict, new_rel: str, how: Callable,
            resumed: bool = False) -> None:
    key, new_key = root["backend"].place_key(rel), dst_root["backend"].place_key(new_rel)
    if key == new_key:                  # en Windows, renombrar cambiando solo las mayúsculas
        return
    with write_lock(conn, "file_locks"):
        if repo.any_at(conn, key):
            how(conn, key, new_key)
        elif not resumed and repo.any_at(conn, new_key):
            repo.delete_at(conn, new_key)


def drop(conn: Connection, root: dict, rel: str) -> None:
    """Lo que había en ``rel`` ya no está: fuera las suyas y las de lo de dentro."""
    key = root["backend"].place_key(rel)
    if repo.any_at(conn, key):
        repo.delete_at(conn, key)


# --------------------------------------------------------------------------- la limpieza

def _roots(conn: Connection, cfg: dict) -> dict[str, dict]:
    """Todas las carpetas de StorageWeb por su sitio de verdad: las compartidas y la personal de cada cuenta."""
    roots = [storage.share_root(cfg, share) for share in cfg["storage"]["shares"]]
    roots += [storage.home_root(user, cfg) for user in people.list_all(conn)]
    return {root["backend"].place_key(""): root for root in roots if root["backend"].type != "unavailable"}


def clean(conn: Connection, cfg: dict, seconds: float, after: int = 0) -> tuple[int, int]:
    """Quita las de lo que ya no está, desde la fila ``after`` y como mucho ``seconds``. Las de una carpeta que no
    responde, o que ya no es de StorageWeb, se quedan. ``(cuántas ha quitado, por dónde seguir: 0 = ha terminado)``."""
    roots, removed, deadline = _roots(conn, cfg), 0, time.monotonic() + seconds
    answers: dict[str, bool] = {}
    while rows := repo.after(conn, after, _BATCH):
        gone = []
        for row in rows:
            if time.monotonic() > deadline:
                repo.delete(conn, gone)
                return removed + len(gone), after
            after, key = row["id"], row["place_key"]
            place = next((above for above in (key, *locks.above(key)) if above in roots), None)
            if place is not None and _is_gone(roots[place], key[len(place):].lstrip("/"), place, answers):
                gone.append(row["id"])
        repo.delete(conn, gone)
        removed += len(gone)
    return removed, 0


def _is_gone(root: dict, rel: str, place: str, answers: dict[str, bool]) -> bool:
    """``answers``: si cada carpeta responde, para preguntarlo una vez."""
    backend = root["backend"]
    try:
        if place not in answers:
            answers[place] = backend.root_exists()
        return answers[place] and backend.stat(rel) is None
    except (backends.BackendError, PathError, OSError):
        answers[place] = False
        return False


@maintenance.task("property_cleanup", minutes=1440, order=14, icon="file", topic="files",
                  label=_l("Properties of deleted files"),
                  hint=_l("Removes what programs noted through the network drive about files that are no longer "
                          "there."))
def _cleanup_task(conn: Connection, cfg: dict, run) -> None:
    after = int((maintenance.state(conn).get(_CLEANUP_KEY) or {}).get("after") or 0)
    removed, after = clean(conn, cfg, CLEANUP_SECONDS, after)
    maintenance.put_state(conn, _CLEANUP_KEY, {"after": after})
    run.figure("removed", removed, N_("Files no longer there"), "fixed")
    if after:
        run.note(N_("Part of the round: it goes on in the next run."))
