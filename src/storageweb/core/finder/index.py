"""El índice de Buscar (``storage.search_engine = "index"``): lo que hay en cada carpeta (nombre, extensión, tamaño,
fecha) y, si se permite, su texto, en la base de datos (migración 027; la única puerta a ``search_index``).

- **Sitios** (:func:`place_of`): cada almacenamiento una vez (``tipo|descripción``, como ``changes.folder_key``), así
  la carpeta personal de cada persona y cada compartida está una sola vez aunque lleguen varias personas a ella.
- **La tarea** ``search_index`` (:func:`_index_task`) lista carpetas, de las nunca listadas y las cambiadas a las que
  hace más que se listaron, con un tiempo por vuelta, y lee el texto de lo nuevo o cambiado. Lo que ya no está, se
  quita; los sitios que ya no se buscan (una carpeta borrada, una ubicación en «No buscar»), también.
- **Lo cambiado por StorageWeb** (web, unidad de red, API: :func:`storageweb.changes.on_touch`) marca su carpeta, y
  antes de buscar en un sitio se repasan sus carpetas marcadas (:func:`refresh_dirty`): lo subido hace un momento ya
  sale. Lo cambiado directamente en el disco, en la vuelta siguiente de la tarea.
- **Buscar** (:func:`matches`): la base de datos filtra lo que puede (nombre, extensión, tipo, tamaño, fecha y el
  texto, con trigramas) y :meth:`Query.check` decide. Un sitio que aún no se ha listado entero se busca en el momento
  (:func:`ready`): nunca falta nada."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from sqlite3 import Connection

from ... import changes, patterns
from ...clock import now_iso
from ...db.connection import contains
from ...db.repositories import search_index as repo
from ...i18n import N_, _l, format_size
from ...text import fold
from .. import backends, maintenance, people, preview, storage
from ..security import UPLOAD_TMP_PREFIX, PathError
from . import content
from .query import KINDS, Query

TASK_SECONDS = 120.0            # lo que dura como mucho cada vuelta programada (a mano, hasta acabar)
REFRESH_FOLDERS = 40            # carpetas cambiadas que se repasan antes de buscar en un sitio
TEXT_MAX = 1024 * 1024          # el texto que se guarda de cada archivo
BATCH = 500                     # filas que se piden de cada vez al buscar

stats = repo.stats
place_stats = repo.place_stats


def enabled(cfg: dict) -> bool:
    return cfg["storage"].get("search_engine") == "index"


def place_of(root: dict) -> str:
    backend = root["backend"]
    return f"{backend.kind}|{backend.describe()}"


# --- lo que cambia por StorageWeb ---------------------------------------------------------------------------------------

_DIRTY: set[tuple[str, str]] = set()
_DIRTY_LOCK = threading.Lock()
MAX_DIRTY = 20000


def _touched(backend, rel: str) -> None:
    """Una escritura: su carpeta, a repasar (en memoria; la tarea o la próxima búsqueda lo pasan a la base de datos)."""
    if not isinstance(backend, backends.Backend) or backend.kind == "unavailable":
        return
    with _DIRTY_LOCK:
        if len(_DIRTY) < MAX_DIRTY:
            _DIRTY.add((f"{backend.kind}|{backend.describe()}", backends.parent_rel(rel)))


changes.on_touch(_touched)


def _flush_dirty(conn: Connection, place: str | None = None) -> None:
    with _DIRTY_LOCK:
        taken = {d for d in _DIRTY if place is None or d[0] == place}
        _DIRTY.difference_update(taken)
    for p, rel in taken:
        repo.dirty(conn, p, rel)
    if taken:
        conn.commit()


# --- qué se indexa -------------------------------------------------------------------------------------------------------

def _location_mode(cfg: dict, root: dict) -> str:
    if not root.get("location"):
        return "content"
    loc = backends.find_location(cfg, root["location"])
    return (loc or {}).get("search") or "names"


def searchable(cfg: dict, root: dict) -> bool:
    """Si en esa carpeta de StorageWeb se busca (una ubicación en «No buscar», no)."""
    return _location_mode(cfg, root) != "off"


def text_allowed(cfg: dict, root: dict) -> bool:
    """Si se lee el texto de sus archivos: el ajuste encendido y, en una ubicación, «También el contenido»."""
    return bool(cfg["storage"].get("search_content", True)) and _location_mode(cfg, root) == "content"


def text_indexed(cfg: dict, root: dict) -> bool:
    return text_allowed(cfg, root) and bool(cfg["storage"].get("search_index_content", True))


def index_roots(conn: Connection, cfg: dict) -> dict[str, dict]:
    """Sitio → carpeta de StorageWeb de todo lo que se indexa: las compartidas y la personal de cada cuenta activa
    (sin las ubicaciones en «No buscar», las que no están disponibles o en mantenimiento)."""
    roots = [storage.make_root(cfg, s["name"], s.get("label") or s["name"], s.get("location", ""), s["path"])
             for s in cfg["storage"]["shares"]]
    for user in people.list_all(conn, status="active"):
        roots.append(storage.make_root(cfg, storage.HOME, user["username"], cfg["storage"].get("home_location", ""),
                                       storage.home_path_for(user, cfg)))
    out = {}
    for root in roots:
        if root["backend"].kind == "unavailable" or not searchable(cfg, root):
            continue
        out.setdefault(place_of(root), root)
    return out


# --- listar una carpeta --------------------------------------------------------------------------------------------------

def _list_folder(conn: Connection, cfg: dict, root: dict, place: str, rel: str, with_text: bool) -> tuple[int, int]:
    """Pone al día lo de ``rel`` (sin bajar): lo nuevo o cambiado entra (su texto, por leer), lo que ya no está sale y
    sus subcarpetas quedan por listar. Devuelve (cambios, quitados)."""
    try:
        children = storage.list_directory(root, rel, True, hidden=patterns.of(cfg))
    except (PathError, FileNotFoundError):
        if rel:
            repo.delete_under(conn, place, rel)          # la carpeta ya no existe
        else:                                            # la raíz aún no existe (una carpeta personal sin crear): vacía,
            for gone in repo.children(conn, place, ""):  # pero mirada (si no, el sitio nunca llegaría al 100 %)
                repo.delete_under(conn, place, gone)
            repo.mark_listed(conn, place, rel, now_iso())
        conn.commit()
        return 0, 1 if rel else 0
    except (backends.BackendError, PermissionError, OSError):
        repo.mark_listed(conn, place, rel, now_iso())    # no se puede leer ahora: otra vuelta
        conn.commit()
        return 0, 0
    known = repo.children(conn, place, rel)
    changed = removed = 0
    seen = set()
    for child in children:
        if child["name"].startswith(UPLOAD_TMP_PREFIX):
            continue
        seen.add(child["rel"])
        old = known.get(child["rel"])
        size, mtime, is_dir = int(child["bytes"] or 0), child["ts"], bool(child["is_dir"])
        if is_dir:
            repo.want_folder(conn, place, child["rel"])
        if old is not None and bool(old["is_dir"]) == is_dir and old["size"] == size and old["mtime"] == mtime:
            continue
        if old is not None and old["text_state"] == "done":
            repo.drop_text(conn, old["id"])
        if old is not None and bool(old["is_dir"]) != is_dir:
            repo.delete_under(conn, place, child["rel"])
        state = "none" if is_dir or not content.readable(child["name"]) else ("" if with_text else "skip")
        repo.upsert_file(conn, place, child["rel"], rel, child["name"], fold(child["name"]),
                         preview.extension(child["name"]), is_dir, size, mtime, state)
        changed += 1
    for gone in set(known) - seen:
        repo.delete_under(conn, place, gone)
        removed += 1
    repo.mark_listed(conn, place, rel, now_iso())
    conn.commit()
    return changed, removed


def _read_texts(conn: Connection, cfg: dict, roots: dict[str, dict], deadline: float, run) -> int:
    """Lee el texto de lo pendiente (de los sitios que lo guardan) hasta ``deadline``."""
    places = [p for p, r in roots.items() if text_indexed(cfg, r)]
    repo.skip_text(conn, [p for p in roots if p not in places])
    repo.unskip_text(conn, places)
    conn.commit()
    biggest = int(cfg["storage"].get("search_content_max_mb") or 20) * 1024 * 1024
    read = 0
    while time.monotonic() < deadline and not (run and run.cancel):
        rows = repo.pending_text(conn, places, 50)
        if not rows:
            break
        for row in rows:
            if time.monotonic() >= deadline or (run and run.cancel):
                break
            root = roots[row["place"]]
            text = content.text_of(root["backend"], row["rel"], row["name"], row["size"], biggest)
            repo.set_text(conn, row["id"], fold(text)[:TEXT_MAX], text[:TEXT_MAX])
            conn.commit()
            read += 1
    return read


@maintenance.task("search_index", minutes=15, order=64, cancellable=True, icon="search", group="files",
                  details="search", page="search", needs=enabled,
                  label=_l("Search index"),
                  hint=_l("Keeps the search index up to date: lists the folders bit by bit and reads the text of what "
                          "is new or changed. Only with the index engine (System → Finder)."))
def _index_task(conn: Connection, cfg: dict, run) -> None:
    """Una vuelta: lo cambiado primero, luego las carpetas que hace más que se listaron, hasta :data:`TASK_SECONDS`
    (a mano, todo); después, el texto pendiente."""
    roots = index_roots(conn, cfg)
    for place in repo.places(conn):
        if place not in roots:
            repo.forget_place(conn, place)
    for place, root in roots.items():
        repo.want_folder(conn, place, "")
    conn.commit()
    _flush_dirty(conn)
    deadline = time.monotonic() + (float("inf") if run.by_hand else TASK_SECONDS)
    listed = changed = removed = 0
    done: set[tuple[str, str]] = set()          # lo listado en esta vuelta (va al final de la cola: cuando sale, se acabó)
    while time.monotonic() < deadline and not run.cancel:
        batch = [row for row in repo.next_folders(conn, list(roots), 50) if (row["place"], row["rel"]) not in done]
        if not batch:
            break
        for row in batch:
            if time.monotonic() >= deadline or run.cancel:
                break
            root = roots[row["place"]]
            run.step(current=f"{root.get('label') or root['name']}{' / ' + row['rel'] if row['rel'] else ''}")
            c, r = _list_folder(conn, cfg, root, row["place"], row["rel"], text_indexed(cfg, root))
            done.add((row["place"], row["rel"]))
            listed, changed, removed = listed + 1, changed + c, removed + r
    texts = _read_texts(conn, cfg, roots, deadline if not run.by_hand else float("inf"), run)
    run.figure("listed", listed, N_("Folders looked at"))
    run.figure("changed", changed, N_("Files added or updated"), "fixed" if changed else "info")
    run.figure("removed", removed, N_("Files no longer there"), "fixed" if removed else "info")
    run.figure("texts", texts, N_("Files whose text was read"))


class IndexBusy(Exception):
    """El índice se está rellenando ahora: no se puede vaciar hasta que acabe."""


CLEAR_BATCH = 2000                 # filas por tanda al vaciarlo (una transacción corta cada una)
_CLEARING = threading.Event()
count_rows = repo.count_rows


def clearing() -> bool:
    """Si se está vaciando ahora (la página lo dice y espera)."""
    return _CLEARING.is_set()


def clear(conn: Connection, progress=None, stopped=None) -> int:
    """Vaciar el índice entero, por tandas de :data:`CLEAR_BATCH` (``progress(hechas, total)`` tras cada una;
    ``stopped()``: parar a medias, que deja el índice a medio vaciar, sin más). Se rehace en las vueltas siguientes.
    Mientras, la tarea no arranca; si ya está en marcha, :class:`IndexBusy` (vaciarlo a medias de una vuelta dejaría
    lo que esta escriba después). Devuelve cuántas filas quitó."""
    with maintenance.holding("search_index") as held:
        if not held:
            raise IndexBusy()
        _CLEARING.set()
        try:
            with _DIRTY_LOCK:
                _DIRTY.clear()
            total, gone = repo.count_rows(conn), 0
            if progress:
                progress(0, total)
            while not (stopped and stopped()):
                done = repo.delete_some(conn, CLEAR_BATCH)
                conn.commit()
                if not done:
                    break
                gone += done
                if progress:
                    progress(gone, max(total, gone))
            return gone
        finally:
            _CLEARING.clear()


# --- buscar en él --------------------------------------------------------------------------------------------------------

def ready(conn: Connection, root: dict) -> bool:
    """Si ese sitio se ha listado entero al menos una vez (si no, se busca en él en el momento)."""
    return repo.never_listed(conn, place_of(root)) == 0


def refresh_dirty(conn: Connection, cfg: dict, root: dict) -> None:
    """Antes de buscar en un sitio: sus carpetas cambiadas por StorageWeb, listadas otra vez (como mucho
    :data:`REFRESH_FOLDERS`; el resto, la tarea)."""
    place = place_of(root)
    _flush_dirty(conn, place)
    for row in repo.dirty_folders(conn, place, REFRESH_FOLDERS):
        _list_folder(conn, cfg, root, place, row["rel"], text_indexed(cfg, root))


def _prefilter(query: Query, with_text: bool) -> tuple[list[str], list]:
    """Lo que la base de datos puede filtrar sin cambiar el resultado: con «todas», cada condición positiva."""
    where, args = [], []
    if query.match != "all":
        return where, args
    for term in query.filters:
        if term.negate:
            continue
        if term.key == "name" and not query.inside:
            where.append("f.fold LIKE ? ESCAPE '\\'")
            args.append(contains(term.value))
        elif term.key == "ext":
            where.append(f"f.is_dir = 0 AND f.ext IN ({', '.join('?' for _ in term.value)})")
            args += list(term.value)
        elif term.key == "kind" and "folder" not in term.value and "file" not in term.value:
            exts = sorted({e for k in term.value for e in KINDS[k]})
            where.append(f"f.is_dir = 0 AND f.ext IN ({', '.join('?' for _ in exts)})")
            args += exts
        elif term.key == "size":
            low, high = term.value
            where.append("f.is_dir = 0")
            if low is not None:
                where.append("f.size >= ?")
                args.append(low)
            if high is not None:
                where.append("f.size <= ?")
                args.append(high)
        elif term.key == "modified":
            low, high = term.value
            if low is not None:
                where.append("f.mtime >= ?")
                args.append(low.timestamp())
            if high is not None:
                where.append("f.mtime < ?")
                args.append(high.timestamp())
        elif term.key == "content" and with_text:
            where.append("f.id IN (SELECT rowid FROM search_text WHERE body LIKE ? ESCAPE '\\')")
            args.append(contains(term.value))
    return where, args


def matches(conn: Connection, cfg: dict, root: dict, start: str, query: Query, result, stopped=None):
    """Lo de ``root`` bajo ``start`` que cumple ``query``, del índice: cada resultado como los de la búsqueda en el
    momento (:func:`storageweb.core.finder.engine.search`), que cuenta en ``result`` lo mirado."""
    place = place_of(root)
    hidden = patterns.of(cfg)
    show_dot = cfg["storage"]["show_hidden"]
    with_text = query.wants_text and text_indexed(cfg, root)
    live_text = query.wants_text and text_allowed(cfg, root) and not with_text
    biggest = int(cfg["storage"].get("search_content_max_mb") or 20) * 1024 * 1024
    where, args = _prefilter(query, with_text)
    now = datetime.now(timezone.utc)
    needles = query.words()
    offset = 0
    while True:
        rows = repo.find(conn, place, start, where, args, with_text, BATCH, offset)
        if not rows:
            return
        offset += len(rows)
        for row in rows:
            if stopped and stopped():
                return
            name, rel, is_dir = row["name"], row["rel"], bool(row["is_dir"])
            if (not show_dot and any(part.startswith(".") for part in rel.split("/"))) or hidden(rel, is_dir):
                continue
            result.files += 1
            entry = {"name": name, "is_dir": is_dir, "bytes": row["size"], "ts": row["mtime"]}
            raw = ""
            verdict = query.check(entry, None, now)
            if verdict is None:
                if with_text:
                    raw = row["raw"] or ""
                    body = row["body"] or ""
                elif live_text and not is_dir and content.readable(name):
                    raw = content.text_of(root["backend"], rel, name, row["size"], biggest)
                    body = fold(raw)
                    result.read += 1
                else:
                    body = ""
                verdict = query.check(entry, body, now)
            if verdict:
                yield {"root": root, "rel": rel, "name": name, "is_dir": is_dir,
                       "size": "" if is_dir else format_size(row["size"]), "bytes": row["size"],
                       "mtime": storage.mtime_text(row["mtime"]) if row["mtime"] else "", "ts": row["mtime"],
                       "folder": backends.parent_rel(rel), "in_trash": False,
                       "snippet": content.snippet(raw, needles) if raw else None}
