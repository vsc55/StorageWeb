"""Buscar en el momento, sin índice: recorrer las carpetas de la persona, quedarse con lo que cumple la consulta
(:class:`~.query.Query`) y, si hace falta, leer el contenido (:mod:`.content`). También en la papelera, que está en
la base de datos (solo por el nombre, el tipo, el tamaño y la fecha de borrado: lo borrado no se abre).

Con límites, como siempre: resultados, segundos y carpetas recorridas (``finder.max_*``). El contenido se lee
con ``finder.content`` encendido, de los archivos de hasta ``finder.content_max_mb``, en el disco del
servidor y en las ubicaciones externas que lo permiten (``search_mode`` en su ficha: leerlo es descargarlo), y solo
en las carpetas donde quien busca puede descargar: saber qué dice un archivo es leerlo.

Quien busca en segundo plano (:mod:`.runs`) pasa ``on_hit`` (cada resultado según aparece), ``progress`` (lo que
lleva) y ``stopped`` (si hay que parar)."""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ... import patterns
from ...clock import utcnow
from ...i18n import format_datetime, format_size
from ...text import fold
from .. import backends, storage, trash
from ..permissions import effective_for_root, permissions_for
from ..safe_paths import UPLOAD_TMP_PREFIX, PathError
from . import content, index
from .query import Query


@dataclass
class Result:
    items: list[dict] = field(default_factory=list)
    truncated: bool = False          # se paró antes de recorrerlo todo
    reason: str = ""                 # limit, time, folders, stopped
    folder_count: int = 0                 # carpetas recorridas
    files: int = 0                   # archivos mirados
    read: int = 0                    # archivos cuyo contenido se leyó
    current_item: str = ""           # dónde va ahora (para el progreso)


content_allowed = index.text_allowed      # si se lee lo de dentro de los archivos de una carpeta de StorageWeb


def max_bytes(cfg: dict) -> int:
    return int(cfg["finder"].get("content_max_mb") or 20) * 1024 * 1024


def search(cfg: dict, user, places: list[tuple[dict, str]], parsed: Query, *, limit: int = 200, seconds: float = 8.0,
           max_folders: int = 20000, trash_rows: Callable[[], list[dict]] | None = None,
           on_hit: Callable[[dict], None] | None = None, progress: Callable[[Result], None] | None = None,
           stopped: Callable[[], bool] | None = None, conn=None) -> Result:
    """Lo que cumple ``parsed`` bajo esos sitios ((carpeta de StorageWeb, ruta desde la que buscar)). ``user``: quien
    busca; donde no puede descargar se busca solo por el nombre, el tamaño y la fecha, sin mirar dentro.
    ``trash_rows``: lo de la papelera ya pedido a la base de datos (:func:`trash_items`), que se mira primero. Cada
    resultado es un dict como los del explorador (``root``, ``rel``, ``name``, ``is_dir``, ``size``, ``size_text``,
    ``mtime``, ``mtime_text``, ``parent_rel``) más ``snippet`` (el trozo del contenido que coincide, si se leyó) e
    ``in_trash``. Con ``conn`` y el motor «index» (``finder.engine``), cada sitio ya indexado se busca en el índice
    (:mod:`.index`); los demás y las ubicaciones en «No buscar» (que se saltan), como siempre."""
    result = Result()
    if parsed.empty:
        return result
    now = utcnow()
    deadline = time.monotonic() + seconds
    needles = parsed.words()

    def add(item: dict) -> bool:
        result.items.append(item)
        if on_hit:
            on_hit(item)
        if len(result.items) >= limit:
            result.truncated, result.reason = True, "limit"
            return False
        return True

    if parsed.trash != "without" and trash_rows is not None:
        for item in trash_rows():
            if parsed.check(item, "", now):
                if not add(item):
                    return result
    if parsed.trash == "only":
        return result

    hidden = patterns.of(cfg)
    show_dot = cfg["storage"]["show_dotfiles"]
    biggest = max_bytes(cfg)
    last_report = 0.0
    use_index = conn is not None and index.enabled(cfg)
    perms = permissions_for(user, cfg)
    for root, start in places:
        if not index.searchable(cfg, root):
            continue
        can_download = "download" in effective_for_root(perms, root)
        if use_index and index.ready(conn, root):
            index.refresh_dirty(conn, cfg, root)
            result.current_item = root.get("label") or root["address"]
            for item in index.matches(conn, cfg, root, backends.clean_rel(start), parsed, result, stopped,
                                      can_download=can_download):
                if not add(item):
                    return result
                if time.monotonic() > deadline:
                    result.truncated, result.reason = True, "time"
                    return result
            if stopped and stopped():
                result.truncated, result.reason = True, "stopped"
                return result
            continue
        readable = parsed.wants_text and can_download and content_allowed(cfg, root)
        pending = [backends.clean_rel(start)]
        while pending:
            if stopped and stopped():
                result.truncated, result.reason = True, "stopped"
                return result
            if time.monotonic() > deadline:
                result.truncated, result.reason = True, "time"
                return result
            if result.folder_count >= max_folders:
                result.truncated, result.reason = True, "folders"
                return result
            dir_rel = pending.pop()
            result.folder_count += 1
            result.current_item = f"{root.get('label') or root['address']}{' / ' + dir_rel if dir_rel else ''}"
            try:
                children = storage.list_directory(root, dir_rel, show_dot, hidden=hidden)
            except (backends.BackendError, PermissionError, OSError, PathError):
                continue  # una carpeta que no se puede leer no para la búsqueda
            for child in children:
                if child["name"].startswith(UPLOAD_TMP_PREFIX):
                    continue
                if child["is_dir"]:
                    pending.append(child["rel"])
                else:
                    result.files += 1
                verdict = parsed.check(child, None, now)
                raw = ""
                if verdict is None:
                    if readable and not child["is_dir"] and content.readable(child["name"]):
                        if stopped and stopped():
                            result.truncated, result.reason = True, "stopped"
                            return result
                        raw = content.text_of(root["backend"], child["rel"], child["name"], child["size"], biggest)
                        result.read += 1
                    verdict = parsed.check(child, fold(raw), now)
                if verdict:
                    item = {"root": root, "rel": child["rel"], "name": child["name"], "is_dir": child["is_dir"],
                            "size": child["size"], "size_text": "" if child["is_dir"] else format_size(child["size"]),
                            "mtime": child["mtime"], "mtime_text": storage.mtime_text(child["mtime"]),
                            "parent_rel": backends.parent_rel(child["rel"]), "in_trash": False,
                            "snippet": content.snippet(raw, needles) if raw else None}
                    if not add(item):
                        return result
                if progress and time.monotonic() - last_report > 0.25:
                    last_report = time.monotonic()
                    progress(result)
    return result


def trash_items(conn, cfg: dict, user, parsed: Query, limit: int) -> list[dict]:
    """Lo de la papelera que la persona ve y cuyo nombre puede cumplir ``parsed``, como resultados: la base de datos
    filtra por la palabra más larga del nombre (si todas deben cumplirse) y :meth:`Query.check` hace el resto. Su
    fecha es la del borrado."""
    words = [t.value for t in parsed.filters if t.key == "name" and not t.negate]
    hint = max(words, key=len) if words and parsed.match == "all" and not parsed.search_content else ""
    out = []
    for row in trash.visible(conn, cfg, user, query=hint, sort="deleted", descending=True, limit=limit):
        try:
            when = datetime.fromisoformat(row["deleted_at"])
        except (TypeError, ValueError):
            when = None
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        out.append({"root": None, "rel": row["rel"], "name": row["name"], "is_dir": bool(row["is_dir"]),
                    "size": int(row["size"] or 0), "size_text": format_size(int(row["size"] or 0)) if not row["is_dir"] else "",
                    "mtime": when.timestamp() if when else None, "mtime_text": format_datetime(row["deleted_at"]),
                    "parent_rel": row["parent_rel"], "in_trash": True, "snippet": None, "uid": row["uid"],
                    "root_label": row["root_label"]})
    return out


def resolve_places(cfg: dict, parsed: Query, roots: list[dict]) -> tuple[list[tuple[dict, str]], list[str]]:
    """Dónde se busca: las carpetas de ``en:`` («Proyectos/Acme»: la carpeta de StorageWeb por su nombre visible o
    interno y la ruta dentro) o, sin ``en:``, todas las de la persona (``roots``). También qué ``en:`` no existen
    (o están ocultas para todos)."""
    if not parsed.places:
        return [(r, "") for r in roots], []
    out, missing = [], []
    for place in parsed.places:
        first, _sep, rest = place.partition("/")
        root = next((r for r in roots if r["address"] == first), None) or next(
            (r for r in roots if fold(r.get("label") or r["address"]) == fold(first)), None)
        try:
            rel = backends.clean_rel(rest) if root is not None else None
        except PathError:
            rel = None
        if root is None or rel is None or storage.is_hidden(cfg, rel):
            missing.append(place)
            continue
        out.append((root, rel))
    return out, missing
