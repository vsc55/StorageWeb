"""Lo que hay en una carpeta: listarla (ordenada, sin lo oculto), el árbol de carpetas, un elemento que existe, el
espacio libre, las migas de pan y cómo se escriben la fecha y el tipo de cada fila.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Callable, Iterator

from ...i18n import _, format_datetime, format_size
from ...settings.errors import UserError
from .. import backends
from ..safe_paths import PathError, is_internal_name
from .hidden import is_hidden


class EntryError(UserError):
    """Una ruta que no vale para señalarla (un favorito, un enlace para compartir)."""


def existing_entry(cfg: dict, root: dict, rel: str):
    """``(ruta limpia, Entry o None si no hay nada)`` en ``root``, para crear algo que la señale. :class:`EntryError`
    si la ruta no es válida, está oculta para todos (``storage.hidden_patterns``) o el almacenamiento falla."""
    try:
        rel = backends.clean_rel(rel)
    except PathError as exc:
        raise EntryError(_("That path is not valid.")) from exc
    if is_hidden(cfg, rel):
        raise EntryError(_("That path is hidden for everyone (Hidden for everyone)."))
    try:
        return rel, root["backend"].stat(rel)
    except backends.BackendError as exc:
        raise EntryError(exc.message) from exc


SORT_KEYS = ("name", "size", "mtime")


def mtime_text(mtime: float) -> str:
    """La fecha de modificación de un archivo como la enseña el explorador (y *Recientes*, el visor, Buscar…): el
    instante en UTC, que :func:`~storageweb.i18n.format_datetime` pasa a la zona horaria de StorageWeb (sin zona, se
    tomaba la hora local como UTC y, en Madrid, salía una hora más tarde)."""
    return format_datetime(datetime.fromtimestamp(mtime, timezone.utc)) if mtime else ""


def ext_of(name: str, is_dir: bool = False) -> str:
    """El tipo para la columna Tipo (el explorador, la papelera): la extensión en mayúsculas («PDF»); ``""`` en una
    carpeta (la plantilla dice «Carpeta»), sin extensión o con una muy larga (más de 8)."""
    if is_dir:
        return ""
    ext = PurePosixPath(name).suffix.lstrip(".").upper()
    return ext if len(ext) <= 8 else ""


def _is_visible(rel: str, entry: backends.Entry, hidden: Callable[[str, bool], bool] | None) -> bool:
    """Si algo se enseña al listar: ni lo interno (subidas a medias y la papelera), ni lo oculto para todos, ni un
    nombre que no vale (un servidor remoto no puede colar «..» ni «a/b»)."""
    return (not is_internal_name(entry.name) and backends.is_safe_name(entry.name)
            and not (hidden and hidden(rel, entry.is_dir)))


def each_visible(root: dict, rel: str, hidden: Callable[[str, bool], bool] | None = None,
                 with_ids: bool = False) -> Iterator[tuple[str, backends.Entry]]:
    """``(ruta, Entry)`` de lo que se enseña de una carpeta, según lo da el almacenamiento: sin ordenar y sin guardar la
    lista, que puede ser muy larga. ``hidden`` y ``with_ids``, como en :func:`list_directory`."""
    base_rel = backends.clean_rel(rel)
    prefix = f"{base_rel}/" if base_rel else ""
    backend = root["backend"]
    for entry in (backend.listdir_ids(base_rel) if with_ids else backend.each(base_rel)):
        entry_rel = prefix + entry.name
        if _is_visible(entry_rel, entry, hidden):
            yield entry_rel, entry


def list_directory(root: dict, rel: str, show_dotfiles: bool, sort: str = "name",
                   descending: bool = False, hidden: Callable[[str, bool], bool] | None = None,
                   with_ids: bool = False) -> list[dict]:
    """Contenido de una carpeta: las carpetas siempre primero, luego ordenado por ``sort``. ``hidden``: lo que
    no se muestra a nadie (``patterns.of(cfg)``). Para enseñarlo faltan sus textos: :func:`with_texts`. Cada una lleva
    también lo que su almacenamiento dio gratis (``etag``, ``storage_id``, ``hash``, ``hash_kind``; ``with_ids``: el id
    aunque cueste algo más, el índice de Buscar)."""
    entries = []
    for entry_rel, entry in each_visible(root, rel, hidden, with_ids):
        if not show_dotfiles and entry.name.startswith("."):
            continue
        entries.append({
            "name": entry.name,
            "is_dir": entry.is_dir,
            "size": 0 if entry.is_dir else entry.size,
            "mtime": entry.mtime,
            "rel": entry_rel,
            "etag": entry.etag, "storage_id": entry.storage_id, "hash": entry.hash, "hash_kind": entry.hash_kind,
        })
    if sort not in SORT_KEYS:
        sort = "name"
    keys = {"name": lambda e: e["name"].lower(), "size": lambda e: e["size"], "mtime": lambda e: e["mtime"]}
    entries.sort(key=lambda e: (e["name"].lower(),))  # desempate estable por nombre
    entries.sort(key=keys[sort], reverse=descending)
    entries.sort(key=lambda e: not e["is_dir"])        # carpetas primero (sort estable)
    return entries


def with_texts(entries: list[dict]) -> list[dict]:
    """Las mismas, con lo que se enseña de cada una (``ext``, ``size_text``, ``mtime_text``). Aparte de
    :func:`list_directory`: escribir la fecha y el tamaño de cada una cuesta tanto como listarlas, y solo hacen falta
    los de las filas que se pintan."""
    for e in entries:
        e.update(ext=ext_of(e["name"], e["is_dir"]), size_text="" if e["is_dir"] else format_size(e["size"]),
                 mtime_text=mtime_text(e["mtime"]))
    return entries


MAX_WHOLE_ENTRIES = 50_000       # lo que se lista de una vez con todo lo de dentro
MAX_WHOLE_SECONDS = 15


class ListingTooLarge(Exception):
    """Con todo lo de dentro no se lista de una vez: que se pida carpeta a carpeta."""


def list_whole(root: dict, rel: str,
               hidden: Callable[[str, bool], bool] | None = None) -> list[tuple[str, backends.Entry]]:
    """``(ruta, Entry)`` de todo lo que hay en una carpeta del disco del servidor, también en sus subcarpetas, con los
    que empiezan por punto y siempre en el mismo orden. :class:`ListingTooLarge` si no está en el disco (cada
    subcarpeta sería una petición al almacenamiento) o si pasa de :data:`MAX_WHOLE_ENTRIES` o de
    :data:`MAX_WHOLE_SECONDS`. Una subcarpeta que no se puede leer es un error: callarla parecería que se ha borrado."""
    backend = root["backend"]
    if backend.local_path(rel) is None:
        raise ListingTooLarge
    found: list[tuple[str, backends.Entry]] = []
    deadline = time.monotonic() + MAX_WHOLE_SECONDS
    for child in backend.walk(rel, lambda child_rel, entry: _is_visible(child_rel, entry, hidden)):
        found.append(child)
        if len(found) > MAX_WHOLE_ENTRIES or time.monotonic() > deadline:
            raise ListingTooLarge
    return found


MAX_TREE_LEVELS = 8


def folder_tree(root: dict, rel: str, show_dotfiles: bool, hidden: Callable[[str, bool], bool] | None = None,
                current: list[dict] | None = None) -> list[dict]:
    """El árbol de carpetas del panel lateral, como el Explorador: en cada nivel del camino hasta ``rel``, todas
    sus carpetas (las hermanas también), con las del camino desplegadas. Filas en orden de pintado:
    ``{name, rel, depth, open, current}``. ``current``: el listado de ``rel`` si ya se tiene (no se repite).

    Una carpeta de encima que no se pueda listar (sin permiso, almacenamiento remoto caído) o más honda que
    MAX_TREE_LEVELS solo aporta su paso del camino."""
    parts = rel.split("/") if rel else []
    rows: list[dict] = []

    def level(dir_rel: str, depth: int) -> None:
        on_path = parts[depth - 1] if depth <= len(parts) else None   # la siguiente carpeta del camino
        dirs = None
        if depth <= MAX_TREE_LEVELS:
            try:
                listing = current if dir_rel == rel and current is not None else \
                    list_directory(root, dir_rel, show_dotfiles, hidden=hidden)
                dirs = sorted((e for e in listing if e["is_dir"]), key=lambda e: e["name"].lower())
            except (backends.BackendError, PermissionError, OSError, PathError):
                dirs = None
        if dirs is None:  # solo el camino
            dirs = [{"name": on_path, "rel": "/".join(parts[:depth])}] if on_path else []
        for e in dirs:
            opened = on_path is not None and e["name"] == on_path
            rows.append({"name": e["name"], "rel": e["rel"], "depth": depth, "open": opened,
                         "current": opened and depth == len(parts)})
            if opened and depth < len(parts) + 1:
                level(e["rel"], depth + 1)

    level("", 1)
    return rows


SPACE_WARN, SPACE_BAD = 80, 95  # % de uso a partir del que se avisa (naranja) o alarma (rojo)


def space_of(root: dict, rel: str = "") -> dict | None:
    """El espacio del almacenamiento de una carpeta, listo para mostrar: ``{"unlimited": True}`` o
    ``{"total", "free", "used", "percent", "tone", "free_text", "total_text"}``; ``None`` si no se sabe."""
    try:
        space = root["backend"].space(rel)
    except Exception:  # noqa: BLE001 (mostrar el espacio nunca debe romper la página)
        return None
    if not space:
        return None
    if space.get("unlimited"):
        return {"unlimited": True}
    total, free = space.get("total") or 0, space.get("free")
    if not total or free is None:
        return None
    used = max(total - free, 0)
    percent = min(100, round(used * 100 / total))
    return {"total": total, "free": free, "used": used, "percent": percent,
            "tone": "bad" if percent >= SPACE_BAD else "warn" if percent >= SPACE_WARN else "ok",
            "free_text": format_size(free), "total_text": format_size(total)}


def breadcrumbs(rel: str) -> list[dict]:
    crumbs, acc = [], []
    for part in rel.split("/") if rel else []:
        acc.append(part)
        crumbs.append({"name": part, "rel": "/".join(acc)})
    return crumbs
