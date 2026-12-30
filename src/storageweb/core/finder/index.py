"""El índice de Buscar (``finder.engine = "index"``): lo que hay en cada carpeta (nombre, extensión, tamaño,
fecha) y, si se permite, su texto, en su propio archivo (la única puerta a ``finder_index``).

- **Sitios** (:func:`place_of`): cada almacenamiento una vez (``tipo|descripción``, como ``changes.folder_key``), así
  la carpeta personal de cada persona y cada compartida está una sola vez aunque lleguen varias personas a ella.
- **La tarea** ``finder_index`` (:func:`_index_task`) lista carpetas, de las nunca listadas y las cambiadas a las que
  hace más que se listaron, con un tiempo por vuelta, y lee el texto de lo nuevo o cambiado. Lo que ya no está, se
  quita; los sitios que ya no se buscan (una carpeta borrada, una ubicación en «No buscar»), también.
- **Lo cambiado por StorageWeb** (web, unidad de red, API: :func:`storageweb.changes.on_touch`) marca su carpeta, y
  antes de buscar en un sitio se repasan sus carpetas marcadas (:func:`refresh_dirty`): lo subido hace un momento ya
  sale. Lo cambiado directamente en el disco, en la vuelta siguiente de la tarea.
- **Buscar** (:func:`matches`): la base de datos filtra lo que puede (nombre, extensión, tipo, tamaño, fecha y el
  texto, con trigramas) y :meth:`Query.check` decide. Un sitio que aún no se ha listado entero se busca en el momento
  (:func:`ready`): nunca falta nada.
- **Lo movido o renombrado**: lo que deja de estar se guarda ``finder.gone_keep_hours`` horas (``gone_at``); si
  aparece en otro sitio con el mismo id (``Entry.storage_id``: inodo, File ID de SMB…) o, sin id, el mismo tamaño, fecha
  y marca y el mismo nombre o carpeta, es el mismo: se cambia su ruta y no se vuelve a leer (``finder_moves``).
- **Huellas** (:func:`_hash_files`): el SHA-256 de lo que comparte tamaño con otro (primero los 64 KB del principio,
  :data:`HEAD_BYTES`; enteros solo si coinciden), para los duplicados (``core/finder/duplicates.py``)."""
from __future__ import annotations

import hashlib
import threading
import time
from datetime import datetime

from ... import changes, patterns
from ...clock import iso_ago, now_iso, utcnow
from ...db.connection import contains
from ...db.types import Connection
from ...db.repositories import finder_index as repo, written_paths
from ...fsutil import COPY_BLOCK
from ...i18n import N_, _, _l, duration_since, format_size
from ...text import fold
from .. import alerts, backends, claims, maintenance, people, preview, processes, storage
from ..safe_paths import UPLOAD_TMP_PREFIX, PathError
from . import content
from .query import KIND_EXTENSIONS, Query

TASK_SECONDS = 120.0            # lo que dura como mucho cada vuelta programada (a mano, hasta acabar)
REFRESH_FOLDERS = 40            # carpetas cambiadas que se repasan antes de buscar en un sitio
INDEXED_TEXT_BYTES = 1024 * 1024          # el texto que se guarda de cada archivo
FIND_BATCH = 500                     # filas que se piden de cada vez al buscar
GONE_HOURS = 48                 # lo que ya no está se guarda tanto por si aparece en otro sitio (finder.gone_keep_hours)
MOVES_DAYS = 90                 # las mudanzas reconocidas que se recuerdan (la historia de un archivo)
HEAD_BYTES = 64 * 1024          # el principio de un archivo: la primera huella, barata

stats = repo.stats
place_stats = repo.place_stats


def location_overview(conn: Connection, cfg: dict, uid: str) -> dict | None:
    """Cómo va el índice en la ubicación ``uid`` (la pestaña Búsqueda de su ficha): sus sitios, carpetas listadas de
    las conocidas, la última vez que se listó una, archivos y lo que ocupan; ``None`` si el índice no la conoce."""
    if not enabled(cfg):
        return None
    places = [p for p, r in index_roots(conn, cfg).items() if r.get("location_uid") == uid]
    if not places:
        return None
    return {"places": places, **repo.places_overview(conn, places)}


OLD_DAYS = 365                     # «sin cambios desde hace un año» (Inicio: Ordenar tu espacio)


def space_hints(conn: Connection, cfg: dict, root: dict, limit: int = 4) -> dict | None:
    """Para ordenar el espacio de una carpeta (el Inicio): lo que más ocupa y lo que no cambia desde hace
    :data:`OLD_DAYS` días, sacado del índice (nunca recorre el almacenamiento). ``None``: sin el motor de índice o la
    carpeta no se busca; ``{"ready": False}``: aún no se ha listado entera."""
    if not enabled(cfg) or not searchable(cfg, root):
        return None
    if not ready(conn, root):
        return {"ready": False}
    place = place_of(root)
    old, old_size = repo.unchanged_since(conn, place, time.time() - OLD_DAYS * 86400)
    return {"ready": True, "largest": [dict(r) for r in repo.largest(conn, place, limit)], "old": old,
            "old_size": old_size, "old_days": OLD_DAYS}


def summary(conn: Connection, cfg: dict, maint_state: dict) -> dict:
    """Lo que el Resumen dice del índice: si está encendido, el % de carpetas ya miradas, cuándo terminó la última vuelta
    (``maint_state``: el de mantenimiento) y cada cuántos minutos va (0: apagada)."""
    if not enabled(cfg):
        return {"on": False}
    folders, pending = repo.folder_progress(conn)
    hours = maintenance.scheduled_hours(cfg, "finder_index")
    return {"on": True, "percent": (folders - pending) * 100 // folders if folders else 0, "started": folders > 0,
            "last": maint_state.get("finder_index"), "minutes": round(hours * 60)}


def enabled(cfg: dict) -> bool:
    return cfg["finder"].get("engine") == "index"


def place_of(root: dict) -> str:
    backend = root["backend"]
    return f"{backend.type}|{backend.describe()}"


# --- lo que cambia por StorageWeb ---------------------------------------------------------------------------------------

_DIRTY: set[tuple[str, str]] = set()
_DIRTY_LOCK = threading.Lock()
MAX_DIRTY = 20000
# Lo escrito por StorageWeb (sitio, ruta) → cuándo: Integridad no lo cuenta como cambiado fuera (core/finder/integrity)
_WRITTEN: dict[tuple[str, str], float] = {}
WRITTEN_SECONDS = 6 * 3600
MAX_WRITTEN = 200000


def _touched(backend, rel: str) -> None:
    """Una escritura: su carpeta, a repasar (en memoria; la tarea o la próxima búsqueda lo pasan a la base de datos), y
    ella, escrita por StorageWeb."""
    if not isinstance(backend, backends.Backend) or backend.type == "unavailable":
        return
    place = f"{backend.type}|{backend.describe()}"
    now = time.monotonic()
    if not processes.alone():
        processes.surely(lambda: _tell_written(place, backends.clean_rel(rel) if rel else "", now))
        return
    with _DIRTY_LOCK:
        if len(_DIRTY) < MAX_DIRTY:
            _DIRTY.add((place, backends.parent_rel(rel)))
        if len(_WRITTEN) >= MAX_WRITTEN:
            for key in [k for k, at in _WRITTEN.items() if now - at > WRITTEN_SECONDS]:
                del _WRITTEN[key]
        if len(_WRITTEN) < MAX_WRITTEN:
            _WRITTEN[(place, backends.clean_rel(rel) if rel else "")] = now


def _tell_written(place: str, rel: str, now: float) -> None:
    with processes.open_shared() as conn:
        written_paths.add(conn, place, rel, now)


def written(place: str, rel: str) -> bool:
    """Si StorageWeb escribió ``rel`` (o una carpeta que lo contiene: borrar o copiar una carpeta) en las últimas
    :data:`WRITTEN_SECONDS` (en la memoria de este proceso o, si son varios, en lo que comparten)."""
    now = time.monotonic()
    path = rel
    if not processes.alone():
        paths = [path]
        while path:
            path = backends.parent_rel(path)
            paths.append(path)
        with processes.open_shared() as conn:
            return written_paths.any_since(conn, place, paths, now - WRITTEN_SECONDS)
    with _DIRTY_LOCK:
        while True:
            at = _WRITTEN.get((place, path))
            if at is not None and now - at <= WRITTEN_SECONDS:
                return True
            if not path:
                return False
            path = backends.parent_rel(path)


# Quien quiere saber qué cambió al listar (core/finder/integrity): fn(conn, cfg, root, place, rel, listed_at,
# cambios), con cada cambio ``{kind: modified|created|removed, rel, old (fila o None), new (lo listado o None), digest
# (las huellas de ahora de uno modificado, si se leyeron)}``; si quiere esas huellas, fn(conn, cfg, root, place, rel,
# listed_at) → bool; lo movido, fn(conn, place, rel, new_rel); la huella calculada de un archivo, fn(conn, place, rel,
# sha256); y al acabar cada vuelta de la tarea, fn(conn, cfg, roots)
_ON_LISTED: list = []
_WANTS_DIGEST: list = []
_ON_MOVED: list = []
_ON_HASHED: list = []
_AFTER_RUN: list = []


def on_listed(fn) -> None:
    if fn not in _ON_LISTED:
        _ON_LISTED.append(fn)


def wants_digest(fn) -> None:
    if fn not in _WANTS_DIGEST:
        _WANTS_DIGEST.append(fn)


def on_moved(fn) -> None:
    if fn not in _ON_MOVED:
        _ON_MOVED.append(fn)


def on_hashed(fn) -> None:
    if fn not in _ON_HASHED:
        _ON_HASHED.append(fn)


def after_run(fn) -> None:
    if fn not in _AFTER_RUN:
        _AFTER_RUN.append(fn)


def _hashed(conn: Connection, cfg: dict, place: str, rel: str, hash: str) -> None:
    for fn in _ON_HASHED:
        fn(conn, cfg, place, rel, hash)


changes.on_touch(_touched)


def _take_dirty(place: str | None = None) -> set[tuple[str, str]]:
    """Las carpetas por repasar (las de ``place``, o todas), que dejan de estarlo."""
    if not processes.alone():
        with processes.open_shared() as conn:
            rows = written_paths.take_pending(conn, place, time.monotonic() - WRITTEN_SECONDS)
        return {(row["place"], backends.parent_rel(row["rel"])) for row in rows}
    with _DIRTY_LOCK:
        taken = {d for d in _DIRTY if place is None or d[0] == place}
        _DIRTY.difference_update(taken)
    return taken


def _flush_dirty(conn: Connection, place: str | None = None) -> None:
    taken = _take_dirty(place)
    for p, rel in taken:
        repo.dirty(conn, p, rel)
    if taken:
        conn.commit()


# --- qué se indexa -------------------------------------------------------------------------------------------------------

def _location_mode(cfg: dict, root: dict) -> str:
    if not root.get("location_uid"):
        return "content"
    loc = backends.find_location(cfg, root["location_uid"])
    return (loc or {}).get("search_mode") or "names"


def searchable(cfg: dict, root: dict) -> bool:
    """Si en esa carpeta de StorageWeb se busca (una ubicación en «No buscar», no)."""
    return _location_mode(cfg, root) != "off"


def text_allowed(cfg: dict, root: dict) -> bool:
    """Si se lee el texto de sus archivos: el ajuste encendido y, en una ubicación, «También el contenido» (o
    «Dentro y huella»)."""
    return bool(cfg["finder"].get("content", True)) and _location_mode(cfg, root) in ("content", "hash")


def hash_allowed(cfg: dict, root: dict) -> bool:
    """Si se calcula la huella de sus archivos: con el índice y las huellas encendidas; en una ubicación, solo en
    «Dentro y huella» (calcularla es descargar)."""
    if not enabled(cfg) or not cfg["finder"].get("hashes", True):
        return False
    return not root.get("location_uid") or _location_mode(cfg, root) == "hash"


def hash_min_bytes(cfg: dict) -> int:
    """Lo más pequeño que se mira para los duplicados (``finder.hash_min_mb``); los vacíos, nunca."""
    return max(1, int(cfg["finder"].get("hash_min_mb") or 0) * 1024 * 1024)


FRESH_SECONDS = 2.0             # lo que se dedica, al abrir Duplicados o el panel de un archivo, a ponerlo al día


def freshen(conn: Connection, cfg: dict, roots: dict[str, dict], seconds: float = FRESH_SECONDS) -> None:
    """Antes de enseñar duplicados o las copias de un archivo: las carpetas cambiadas por StorageWeb, listadas otra
    vez, y las huellas pendientes del disco del servidor, hasta ``seconds`` (lo remoto, solo la tarea: sería
    descargar en la petición). Así una copia recién hecha sale sin esperar a la tarea."""
    if not enabled(cfg):
        return
    for root in roots.values():
        refresh_dirty(conn, cfg, root)
    local = {place: root for place, root in roots.items() if not root.get("location_uid")}
    if local:
        _hash_files(conn, cfg, local, time.monotonic() + seconds, None)
        conn.commit()


def text_indexed(cfg: dict, root: dict) -> bool:
    return text_allowed(cfg, root) and bool(cfg["finder"].get("index_content", True))


def index_roots(conn: Connection, cfg: dict) -> dict[str, dict]:
    """Sitio → carpeta de StorageWeb de todo lo que se indexa: las compartidas y la personal de cada cuenta activa
    (sin las ubicaciones en «No buscar», las que no están disponibles o en mantenimiento)."""
    def skipped(uid: str) -> bool:
        """Una ubicación en «Nada»: ni se crea su carpeta (eso ya conecta: un servidor caído haría esperar)."""
        return bool(uid) and ((backends.find_location(cfg, uid) or {}).get("search_mode") or "names") == "off"

    roots = [storage.share_root(cfg, s) for s in cfg["storage"]["shares"] if not skipped(s.get("location_uid", ""))]
    home_location = cfg["storage"].get("home_location", "")
    for user in people.list_all(conn, enabled=True) if not skipped(home_location) else ():
        roots.append(storage.make_root(cfg, storage.HOME, user["username"], home_location,
                                       storage.home_path_for(user, cfg), key=storage.HOME))
    out = {}
    for root in roots:
        if root["backend"].type == "unavailable" or not searchable(cfg, root):
            continue
        out.setdefault(place_of(root), root)
    return out


# --- listar una carpeta --------------------------------------------------------------------------------------------------

def _list_folder(conn: Connection, cfg: dict, root: dict, place: str, rel: str, with_text: bool) -> tuple[int, int, int]:
    """Pone al día lo de ``rel`` (sin bajar): lo nuevo o cambiado entra (su texto, por leer), lo que ya no está se va
    (:func:`_went`), lo movido aquí desde otra carpeta se reconoce (:func:`_came_back`) y sus subcarpetas quedan por
    listar. Devuelve (cambios, quitados, movidos)."""
    now = now_iso()
    # Sin conocer (``known``): nunca listada, la primera vuelta del sitio: lo que hay, sin avisos. Una marcada para
    # volver a listarla se conoce, también la que apareció en una carpeta conocida (abajo): lo suyo es nuevo
    known_folder, listed_at = repo.folder_state(conn, place, rel)
    found: list[dict] = []
    try:
        children = storage.list_directory(root, rel, True, hidden=patterns.of(cfg), with_ids=True)
    except (PathError, FileNotFoundError):
        if rel:
            repo.mark_gone(conn, place, rel, now)        # la carpeta ya no existe (quizá se movió: se guarda un rato)
        else:                                            # la raíz aún no existe (una carpeta personal sin crear): vacía,
            for gone in repo.children(conn, place, ""):  # pero mirada (si no, el sitio nunca llegaría al 100 %)
                repo.mark_gone(conn, place, gone, now)
            repo.mark_listed(conn, place, rel, now)
        conn.commit()
        return 0, 1 if rel else 0, 0
    except (backends.BackendError, PermissionError, OSError):
        repo.mark_listed(conn, place, rel, now)          # no se puede leer ahora: otra vuelta
        conn.commit()
        return 0, 0, 0
    known = repo.children(conn, place, rel)
    # Lo que haga falta leer, antes de escribir nada: con la base de datos bloqueada, los demás esperarían a que acabe
    digests = _read_changed(conn, cfg, root, place, listed_at, children, known) if known_folder else {}
    service = bool(cfg["finder"].get("service_hashes", True))
    changed = removed = moved = 0
    seen = set()
    for child in children:
        if child["name"].startswith(UPLOAD_TMP_PREFIX):
            continue
        seen.add(child["rel"])
        old = known.get(child["rel"])
        size, mtime, is_dir = int(child["size"] or 0), child["mtime"], bool(child["is_dir"])
        etag, storage_id = child["etag"] or "", child["storage_id"] or ""
        own = (child["hash"], child["hash_kind"]) if service and child["hash"] and not is_dir else ("", "")
        if is_dir:
            repo.want_folder(conn, place, child["rel"])
        if old is None:
            back = _came_back(conn, place, child, rel)
            if back is not None:
                _move(conn, place, back, child, rel, now)
                moved += 1
                if is_dir or (back["size"] == size and back["mtime"] == mtime):
                    continue
                old = repo.file_at(conn, place, child["rel"])
            elif is_dir:
                if known_folder:
                    # Apareció en una carpeta que ya se conocía: lo de dentro (a cualquier profundidad) es nuevo. En la
                    # base, no en memoria: una copia grande se lista en varias vueltas y el servidor puede reiniciarse
                    # entre medias (antes, lo que quedaba se tomaba por lo de siempre)
                    repo.fresh(conn, place, child["rel"])
            else:
                found.append({"kind": "created", "rel": child["rel"], "old": None, "new": child})
        if old is not None and _unchanged(old, child):
            if (old["etag"], old["storage_id"], old["mtime"]) != (etag, storage_id, mtime):
                repo.set_facts(conn, old["id"], etag, storage_id, mtime)
            if own[0] and old["hash_kind"] != "sha256" and (old["hash"], old["hash_kind"]) != own:
                repo.set_service_hash(conn, old["id"], *own)
            continue
        if old is not None and not is_dir and not old["is_dir"]:
            found.append({"kind": "modified", "rel": child["rel"], "old": old, "new": child,
                          "digest": digests.get(child["rel"])})
        if old is not None and old["text_state"] == "done":
            repo.drop_text(conn, old["id"])
        if old is not None and bool(old["is_dir"]) != is_dir:
            repo.delete_under(conn, place, child["rel"])
        state = "none" if is_dir or not content.readable(child["name"]) else ("" if with_text else "skip")
        repo.upsert_file(conn, place, child["rel"], rel, child["name"], fold(child["name"]),
                         preview.extension(child["name"]), is_dir, size, mtime, state, etag, storage_id, *own)
        changed += 1
    for gone in set(known) - seen:
        if _went(conn, place, known[gone], now):
            moved += 1
        else:
            removed += 1
            if not known[gone]["is_dir"]:
                found.append({"kind": "removed", "rel": gone, "old": known[gone], "new": None})
    repo.mark_listed(conn, place, rel, now)
    if found and known_folder:
        for fn in _ON_LISTED:
            fn(conn, cfg, root, place, rel, listed_at, found)
    conn.commit()
    return changed, removed, moved


def _unchanged(old, child: dict) -> bool:
    """Si ``child`` (lo listado) sigue siendo ``old`` (lo que se sabía)."""
    etag = child["etag"] or ""
    return bool(old["is_dir"]) == bool(child["is_dir"]) and old["size"] == int(child["size"] or 0) and bool(
        old["mtime"] == child["mtime"] or (etag and old["etag"] == etag))


def _read_changed(conn: Connection, cfg: dict, root: dict, place: str, listed_at: str | None, children: list[dict],
                  known: dict) -> dict[str, tuple[str, str]]:
    """Las huellas (:func:`_digest`) de los archivos que han cambiado y que alguien pide (:func:`wants_digest`), si se
    pueden leer al momento: en el disco del servidor y hasta :data:`MAX_NOW_BYTES`."""
    out: dict[str, tuple[str, str]] = {}
    if not enabled(cfg) or root.get("location_uid"):
        return out
    for child in children:
        old, rel, size = known.get(child["rel"]), child["rel"], int(child["size"] or 0)
        if old is None or old["is_dir"] or child["is_dir"] or size > MAX_NOW_BYTES or _unchanged(old, child):
            continue
        if not any(fn(conn, cfg, root, place, rel, listed_at) for fn in _WANTS_DIGEST):
            continue
        try:
            got = _digest(root["backend"], rel, size, True, lambda: False)
        except (backends.BackendError, PathError, OSError):
            continue
        if got and got[1]:
            out[rel] = got
    return out


def _came_back(conn: Connection, place: str, child: dict, parent: str):
    """Algo que se fue de este sitio y es ``child``, que acaba de aparecer: el mismo id o, sin él, el mismo tamaño,
    fecha y marca y el mismo nombre (movido) o carpeta (renombrado)."""
    if child["storage_id"]:
        return repo.gone_by_id(conn, place, child["storage_id"], bool(child["is_dir"]), int(child["size"] or 0),
                               child["mtime"])
    if child["is_dir"]:
        return None
    return repo.gone_like(conn, place, int(child["size"] or 0), child["mtime"], child["etag"] or "", child["name"],
                          parent)


def _move(conn: Connection, place: str, back, child: dict, parent: str, now_iso: str) -> None:
    """``back`` (lo que se fue) es ``child``: su ruta cambia, lo leído se queda."""
    repo.move_row(conn, place, back["rel"], child["rel"], parent, child["name"], fold(child["name"]),
                  preview.extension(child["name"]))
    if back["rel"] != child["rel"]:
        repo.record_move(conn, place, back["rel"], child["rel"], now_iso)
        for fn in _ON_MOVED:
            fn(conn, place, back["rel"], child["rel"])


def _went(conn: Connection, place: str, row, now_iso: str) -> bool:
    """``row`` ya no está en su carpeta. Si ya apareció en otra (la tarea la listó antes) y aún no tiene nada leído, es
    la misma: lo leído pasa a su ruta nueva (``True``). Si no, se guarda un rato por si aparece (``False``)."""
    twin = repo.new_twin(conn, place, row)
    if twin is None:
        repo.mark_gone(conn, place, row["rel"], now_iso)
        return False
    repo.delete_under(conn, place, twin["rel"])
    repo.move_row(conn, place, row["rel"], twin["rel"], twin["parent"], twin["name"], fold(twin["name"]),
                  preview.extension(twin["name"]))
    repo.dirty(conn, place, twin["parent"])        # si cambió además de moverse, la próxima vuelta lo ve
    repo.record_move(conn, place, row["rel"], twin["rel"], now_iso)
    for fn in _ON_MOVED:
        fn(conn, place, row["rel"], twin["rel"])
    return True


def _digest(backend, rel: str, size: int, whole: bool, stopped) -> tuple[str, str] | None:
    """(huella del principio, huella entera o "") de un archivo: el principio son :data:`HEAD_BYTES`; si el archivo
    no es más grande, es también la entera. ``whole``: leerlo entero. ``None``: se paró a medias."""
    fh, _size, _mtime = backend.open(rel)
    with fh:
        head = fh.read(HEAD_BYTES)
        first = hashlib.sha256(head).hexdigest()
        if len(head) < HEAD_BYTES or size <= HEAD_BYTES:
            return first, first
        if not whole:
            return first, ""
        full = hashlib.sha256(head)
        while True:
            if stopped():
                return None
            chunk = fh.read(COPY_BLOCK)
            if not chunk:
                return first, full.hexdigest()
            full.update(chunk)


def _hash_files(conn: Connection, cfg: dict, roots: dict[str, dict], deadline: float, run) -> int:
    """Huellas hasta ``deadline``: primero lo que podría estar repetido (el principio de lo que comparte tamaño con
    otro; luego, entero, lo que además comparte principio) y después, en el disco del servidor, todo lo demás (la
    huella de cada archivo sirve también para comprobar una descarga; en una ubicación externa sería descargarlo
    todo: solo lo que podría estar repetido). Un archivo que no se puede leer queda con «!» (no se reintenta hasta que
    cambie)."""
    places = [p for p, r in roots.items() if hash_allowed(cfg, r)]
    if not places:
        return 0
    local = [p for p in places if not roots[p].get("location_uid")]
    smallest = hash_min_bytes(cfg)
    stopped = (lambda: run.cancel) if run else (lambda: False)
    done = 0
    for stage in ("head", "whole", "rest"):
        whole = stage != "head"
        while time.monotonic() < deadline and not stopped():
            rows = (repo.head_pending(conn, places, smallest, 50) if stage == "head" else
                    repo.full_pending(conn, places, 20) if stage == "whole" else
                    repo.rest_pending(conn, local, smallest, 20))
            if not rows:
                break
            for row in rows:
                if time.monotonic() >= deadline or stopped():
                    break
                try:
                    got = _digest(roots[row["place"]]["backend"], row["rel"], row["size"], whole, stopped)
                except (backends.BackendError, PathError, OSError):
                    got = ("!", "")
                if got is None:
                    break
                head, full = got
                if full:
                    set_digest(conn, cfg, row, got)
                elif whole:
                    repo.set_head_hash(conn, row["id"], "!")    # no se pudo leer entero
                else:
                    repo.set_head_hash(conn, row["id"], head)
                conn.commit()
                done += 1
    return done


MAX_NOW_BYTES = 64 * 1024 * 1024     # el panel de un archivo calcula su huella al momento hasta este tamaño (disco del servidor)


def fingerprint_now(conn: Connection, cfg: dict, root: dict, rel: str, force: bool = False) -> bool:
    """La huella de un archivo, calculada ya si no la tiene (el panel de detalles del explorador): al momento si está
    en el disco del servidor y no pasa de :data:`MAX_NOW_BYTES`; con ``force`` (el botón «Calcular la huella»), siempre,
    también de una ubicación externa (es descargarlo). ``True`` si ahora la tiene."""
    if not enabled(cfg):
        return False
    row = repo.file_at(conn, place_of(root), rel)
    if row is None or row["is_dir"]:
        return False
    if row["hash"]:
        return True
    if not force and (root.get("location_uid") or row["size"] > MAX_NOW_BYTES):
        return False
    conn.commit()                    # lo que estuviera a medias, antes de leer: nadie espera a que acabe
    try:
        got = _digest(root["backend"], rel, row["size"], True, lambda: False)
    except (backends.BackendError, PathError, OSError):
        return False
    if not got or not got[1]:
        return False
    set_digest(conn, cfg, row, got)
    conn.commit()
    return True


def set_digest(conn: Connection, cfg: dict, row, got: tuple[str, str]) -> None:
    """Guarda las huellas recién leídas (:func:`_digest`) del archivo ``row`` y avisa a quien las espera."""
    repo.set_hash(conn, row["id"], got[0], got[1], now_iso())
    _hashed(conn, cfg, row["place"], row["rel"], got[1])


def _read_texts(conn: Connection, cfg: dict, roots: dict[str, dict], deadline: float, run) -> int:
    """Lee el texto de lo pendiente (de los sitios que lo guardan) hasta ``deadline``."""
    places = [p for p, r in roots.items() if text_indexed(cfg, r)]
    repo.skip_text(conn, [p for p in roots if p not in places])
    repo.unskip_text(conn, places)
    conn.commit()
    biggest = int(cfg["finder"].get("content_max_mb") or 20) * 1024 * 1024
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
            repo.set_text(conn, row["id"], fold(text)[:INDEXED_TEXT_BYTES], text[:INDEXED_TEXT_BYTES])
            conn.commit()
            read += 1
    return read


LISTING = "index|listing"          # una vuelta de listado a la vez (la tarea del índice o «Verificar la integridad»)


def list_round(conn: Connection, cfg: dict, roots: dict[str, dict], deadline: float, run) -> tuple[int, int, int, int]:
    """Lista lo cambiado primero y luego las carpetas que hace más que se listaron, hasta ``deadline`` o hasta dar la
    vuelta: lo nuevo, lo cambiado y lo que ya no está (los avisos de ``on_listed``). Devuelve ``(listadas, cambiados,
    quitados, movidos)``. Con :data:`LISTING` reservado (``claims.py``)."""
    _flush_dirty(conn)
    listed = changed = removed = moved = 0
    done: set[tuple[str, str]] = set()          # lo listado en esta vuelta (va al final de la cola: cuando sale, se acabó)
    while time.monotonic() < deadline and not run.cancel:
        batch = [row for row in repo.next_folders(conn, list(roots), 50) if (row["place"], row["rel"]) not in done]
        if not batch:
            break
        for row in batch:
            if time.monotonic() >= deadline or run.cancel:
                break
            root = roots[row["place"]]
            run.step(current_item=f"{root.get('label') or root['address']}{' / ' + row['rel'] if row['rel'] else ''}")
            c, r, m = _list_folder(conn, cfg, root, row["place"], row["rel"], text_indexed(cfg, root))
            done.add((row["place"], row["rel"]))
            listed, changed, removed, moved = listed + 1, changed + c, removed + r, moved + m
    return listed, changed, removed, moved


def prepare(conn: Connection, cfg: dict) -> dict[str, dict]:
    """Los sitios del índice (olvida los que ya no están y pide su carpeta de arriba)."""
    roots = index_roots(conn, cfg)
    for place in repo.places(conn):
        if place not in roots:
            repo.forget_place(conn, place)
    for place in roots:
        repo.want_folder(conn, place, "")
    conn.commit()
    return roots


def after_round(conn: Connection, cfg: dict, roots: dict[str, dict]) -> None:
    for fn in _AFTER_RUN:
        fn(conn, cfg, roots)


@maintenance.task("finder_index", minutes=15, order=64, cancellable=True, icon="search", topic="files",
                  details_page="finder", page="finder", needs=enabled,
                  label=_l("Search index"),
                  hint=_l("Keeps the search index up to date: lists the folders bit by bit and reads the text of what "
                          "is new or changed. Only with the index engine (System → Finder)."))
def _index_task(conn: Connection, cfg: dict, run) -> None:
    """Una vuelta: lo cambiado primero, luego las carpetas que hace más que se listaron, hasta :data:`TASK_SECONDS`
    (a mano, todo); después, el texto pendiente. Con ``run.location`` (el uid de una ubicación: «Indexar ahora» de su
    ficha), solo sus sitios."""
    roots = prepare(conn, cfg)
    if getattr(run, "location", ""):
        roots = {place: root for place, root in roots.items() if root.get("location_uid") == run.location}
    deadline = time.monotonic() + (float("inf") if run.by_hand else TASK_SECONDS)
    with claims.hold(LISTING, float("inf")):
        listed, changed, removed, moved = list_round(conn, cfg, roots, deadline, run)
    texts = _read_texts(conn, cfg, roots, deadline if not run.by_hand else float("inf"), run)
    hashed = _hash_files(conn, cfg, roots, deadline if not run.by_hand else float("inf"), run)
    moves_days = int(cfg["finder"].get("moves_keep_days", MOVES_DAYS))
    gone_hours = int(cfg["finder"].get("gone_keep_hours", GONE_HOURS))
    repo.delete_gone_before(conn, iso_ago(hours=gone_hours), iso_ago(days=moves_days) if moves_days else "")
    conn.commit()
    after_round(conn, cfg, roots)
    run.figure("listed", listed, N_("Folders looked at"))
    run.figure("changed", changed, N_("Files added or updated"), "fixed" if changed else "info")
    run.figure("removed", removed, N_("Files no longer there"), "fixed" if removed else "info")
    run.figure("texts", texts, N_("Files whose text was read"))
    run.figure("moved", moved, N_("Moved or renamed, not read again"))
    run.figure("hashed", hashed, N_("Files fingerprinted"))


class IndexBusy(Exception):
    """El índice se está rellenando ahora: no se puede vaciar hasta que acabe."""


# --- el aviso del Resumen -------------------------------------------------------------------------------------------------

STALE_ROUNDS = 3                   # vueltas seguidas sin hacerse (o una hora más, lo que sea mayor) para avisar


@alerts.source("finder_index", order=31)
def _index_alerts(ctx):
    """Con el motor de índice, que no se quede parado sin que nadie se entere: si se para, la búsqueda vuelve a ir en el
    momento (más lenta) y, sobre todo, Integridad deja de ver lo que cambia fuera. Avisa si su tarea está apagada, si
    la última vuelta falló o si hace demasiado que no termina ninguna (el programador parado o la tarea atascada)."""
    if not enabled(ctx.cfg):
        return []
    hours = maintenance.scheduled_hours(ctx.cfg, "finder_index")
    page, action = "finder", _("See the index")
    if not hours:
        return [alerts.alert("warn", "finder_index_off", _("The search index is not kept up to date"),
                             _("Its task is set to Never: what changes is not indexed and Integrity does not see "
                               "what changes outside StorageWeb."), page, action)]
    result = (ctx.maint_state.get(maintenance.RESULTS_KEY) or {}).get("finder_index") or {}
    if result.get("error"):
        return [alerts.alert("warn", "finder_index_failed", _("The search index task failed"),
                             _("The last run ended with an error: %(error)s", error=result["error"]), page, action)]
    last = ctx.maint_state.get("finder_index")
    if last:
        try:
            ago = (utcnow() - datetime.fromisoformat(last)).total_seconds() / 3600
        except (TypeError, ValueError):
            ago = 0
        if ago > max(hours * STALE_ROUNDS, hours + 1):
            return [alerts.alert("warn", "finder_index_stale", _("The search index is not being updated"),
                                 _("Its last run ended %(time)s ago, and it runs every %(num)s minutes.",
                                   time=duration_since(last), num=round(hours * 60)), page, action)]
    return []


CLEAR_BATCH = 2000                 # filas por tanda al vaciarlo (una transacción corta cada una)
CLEARING = "index|clearing"
count_rows = repo.count_rows


def clearing() -> bool:
    """Si se está vaciando ahora (la página lo dice y espera)."""
    return claims.is_taken(CLEARING)


def clear(conn: Connection, progress=None, stopped=None) -> int:
    """Vaciar el índice entero, por tandas de :data:`CLEAR_BATCH` (``progress(hechas, total)`` tras cada una;
    ``stopped()``: parar a medias, que deja el índice a medio vaciar, sin más). Se rehace en las vueltas siguientes.
    Mientras, la tarea no arranca; si ya está en marcha, :class:`IndexBusy` (vaciarlo a medias de una vuelta dejaría
    lo que esta escriba después). Devuelve cuántas filas quitó."""
    with maintenance.holding("finder_index") as held:
        if not held:
            raise IndexBusy()
        with claims.hold(CLEARING):
            _take_dirty()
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


def _prefilter(parsed: Query, with_text: bool) -> tuple[list[str], list]:
    """Lo que la base de datos puede filtrar sin cambiar el resultado: con «todas», cada condición positiva."""
    where, args = [], []
    if parsed.match != "all":
        return where, args
    for term in parsed.filters:
        if term.negate:
            continue
        if term.key == "name" and not parsed.search_content:
            where.append("f.name_fold LIKE ? ESCAPE '\\'")
            args.append(contains(term.value))
        elif term.key == "ext":
            where.append(f"f.is_dir = 0 AND f.ext IN ({', '.join('?' for _ in term.value)})")
            args += list(term.value)
        elif term.key == "kind" and "folder" not in term.value and "file" not in term.value:
            exts = sorted({e for k in term.value for e in KIND_EXTENSIONS[k]})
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
            where.append("f.id IN (SELECT rowid FROM finder_text WHERE body LIKE ? ESCAPE '\\')")
            args.append(contains(term.value))
    return where, args


def matches(conn: Connection, cfg: dict, root: dict, start: str, parsed: Query, result, stopped=None, *,
            can_download: bool):
    """Lo de ``root`` bajo ``start`` que cumple ``parsed``, del índice: cada resultado como los de la búsqueda en el
    momento (:func:`storageweb.core.finder.engine.search`), que cuenta en ``result`` lo mirado.
    ``can_download``: si quien busca puede descargar en ``root``; si no, no se mira el texto guardado ni se lee."""
    place = place_of(root)
    hidden = patterns.of(cfg)
    show_dot = cfg["storage"]["show_dotfiles"]
    wants_text = parsed.wants_text and can_download
    with_text = wants_text and text_indexed(cfg, root)
    live_text = wants_text and text_allowed(cfg, root) and not with_text
    biggest = int(cfg["finder"].get("content_max_mb") or 20) * 1024 * 1024
    where, args = _prefilter(parsed, with_text)
    now = utcnow()
    needles = parsed.words()
    ids = repo.find(conn, place, start, where, args)
    for first in range(0, len(ids), FIND_BATCH):
        for row in repo.files_by_id(conn, ids[first:first + FIND_BATCH], with_text):
            if stopped and stopped():
                return
            name, rel, is_dir = row["name"], row["rel"], bool(row["is_dir"])
            if (not show_dot and any(part.startswith(".") for part in rel.split("/"))) or hidden(rel, is_dir):
                continue
            result.files += 1
            entry = {"name": name, "is_dir": is_dir, "size": row["size"], "mtime": row["mtime"]}
            raw = ""
            verdict = parsed.check(entry, None, now)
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
                verdict = parsed.check(entry, body, now)
            if verdict:
                yield {"root": root, "rel": rel, "name": name, "is_dir": is_dir,
                       "size": row["size"], "size_text": "" if is_dir else format_size(row["size"]),
                       "mtime": row["mtime"], "mtime_text": storage.mtime_text(row["mtime"]) if row["mtime"] else "",
                       "parent_rel": backends.parent_rel(rel), "in_trash": False,
                       "snippet": content.snippet(raw, needles) if raw else None}
