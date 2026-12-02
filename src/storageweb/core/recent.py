"""«Recientes»: lo último que cada persona abrió, descargó, subió o editó desde la web (tabla ``recent``).

- **Qué se apunta** (:func:`note`, lo llama ``web/guards.audit_path``): abrir en el visor, descargar, subir y editar
  un archivo desde la web; no lo de la unidad de red ni lo hecho con un token (la sincronización de VS Code lo
  llenaría), ni las descargas en ZIP ni lo descargado de la papelera.
- **Qué se enseña** (:func:`page`): por páginas y con buscador, solo lo de carpetas de StorageWeb que la persona puede
  abrir ahora y no oculto (``storage.hidden``). Lo que está en la papelera sale en gris con *Restaurar*; lo eliminado
  para siempre ya no (``core/trash/recent.py``).
- **Al día**: renombrar o mover lo arrastra (:func:`moved`), eliminar para siempre lo quita (:func:`deleted`); como
  los favoritos, en la carpeta personal solo las filas de su dueño.
- **Quitar uno o limpiar la lista** (:func:`remove`, :func:`clear`) es solo de la lista: el archivo y la auditoría no se tocan.
"""
from __future__ import annotations

import time
from datetime import datetime
from sqlite3 import Connection

from ..clock import now_iso
from ..db.repositories import recent as repo
from ..text import fold
from . import backends, storage

ACTIONS = ("download", "upload", "edit")


def note(conn: Connection, user, root: str, rel: str, action: str) -> None:
    """``user`` acaba de abrir, descargar, subir o editar ``rel`` en la carpeta de StorageWeb ``root``."""
    rel = (rel or "").strip("/")
    if user is None or action not in ACTIONS or not rel:
        return
    repo.touch(conn, user["id"], root, rel, fold(rel), action, now_iso())


def count(conn: Connection, user, cfg: dict, query: str = "") -> int:
    """Cuántos recientes tiene ``user`` en las carpetas que puede abrir ahora (con ``query``: los que casan)."""
    roots = {r["name"] for r in storage.available_roots(user, cfg)}
    return repo.count(conn, user["id"], roots, _queries(query))


def _queries(query: str) -> tuple[str, ...]:
    """Lo que se busca: sin acentos ni mayúsculas y, para lo traído de la auditoría al instalar (la migración solo
    sabe pasarlo a minúsculas), también en minúsculas tal cual."""
    query = (query or "").strip()
    return (fold(query), query.lower()) if query else ()


def page(conn: Connection, user, cfg: dict, query: str = "", limit: int = 30, offset: int = 0) -> list[dict]:
    """Un trozo de los recientes de ``user`` (lo más nuevo primero) en las carpetas que puede abrir ahora; ``query``
    busca en la ruta sin mirar acentos ni mayúsculas. Cada elemento: ``{root, root_label, rel, name, folder, ts,
    action}``."""
    roots = {r["name"]: r for r in storage.available_roots(user, cfg)}
    items = []
    for row in repo.page(conn, user["id"], roots, _queries(query), limit, offset):
        if storage.is_hidden(cfg, row["rel"]):
            continue                    # oculto para todos desde que se apuntó: ni se enseña
        items.append({"root": row["root"], "root_label": roots[row["root"]]["label"], "rel": row["rel"],
                      "name": backends.name_of(row["rel"]), "folder": backends.parent_rel(row["rel"]),
                      "ts": row["ts"], "action": row["action"]})
    return items


CHANGED_SLACK = 5          # segundos: subir o editar deja la fecha del archivo casi a la vez que se apunta
STAT_BUDGET = 1.0          # segundos para mirar las fechas en almacenamiento remoto (lo que no da tiempo, sin marca)


def marks(cfg: dict, user, items: list[dict], now: float | None = None) -> None:
    """Pone en cada elemento de :func:`page` su marca (``mark``): ``changed`` si el archivo cambió después de que la
    persona lo usara por última vez (lo que tiene en la mano ya no es lo último) y, si no, ``recent`` si se modificó
    en las últimas ``storage.recent_hours``; y su fecha (``mtime``). Mira la fecha de cada uno: en disco local,
    siempre; en almacenamiento remoto, mientras quede :data:`STAT_BUDGET`. Nada con ``recent_hours`` a 0."""
    hours = cfg["storage"].get("recent_hours") or 0
    if not hours or not items:
        return
    now = time.time() if now is None else now
    roots = {r["name"]: r for r in storage.available_roots(user, cfg)}
    deadline = time.monotonic() + STAT_BUDGET
    for item in items:
        root = roots.get(item["root"])
        if item.get("trash") or root is None:
            continue
        backend = root["backend"]
        if backend.local_path("") is None and time.monotonic() > deadline:
            continue
        try:
            entry = backend.stat(item["rel"])
        except Exception:  # noqa: BLE001 (una ubicación que no responde: sin marca)
            continue
        if entry is None or entry.is_dir or not entry.mtime:
            continue
        item["mtime"] = storage.mtime_text(entry.mtime)
        used = datetime.fromisoformat(item["ts"]).timestamp()
        if entry.mtime > used + CHANGED_SLACK:
            item["mark"] = "changed"
        elif entry.mtime >= now - hours * 3600:
            item["mark"] = "recent"


def remove(conn: Connection, user, root: str, rel: str) -> bool:
    return repo.remove(conn, user["id"], root, (rel or "").strip("/")) > 0


def remove_many(conn: Connection, user, items) -> int:
    """Quita de la lista de ``user`` varios ``(root, rel)`` de una vez."""
    return repo.remove_many(conn, user["id"], items)


def clear(conn: Connection, user) -> int:
    return repo.clear(conn, user["id"])


def moved(conn: Connection, user, root: str, rel: str, new_root: str, new_rel: str) -> None:
    repo.moved(conn, root, rel, new_root, new_rel, fold, storage.home_owner(user, root, new_root))


def deleted(conn: Connection, user, root: str, rel: str) -> None:
    """Eliminado para siempre ``rel`` de ``root`` (``user``: quien lo hace; en la carpeta personal, su dueño)."""
    repo.removed(conn, root, rel, storage.home_owner(user, root))


def purged(conn: Connection, root: str, owner_id: int | None, rel: str) -> None:
    """Lo mismo que :func:`deleted` desde la papelera, donde se sabe el dueño de la carpeta personal pero no hay cuenta
    (la limpieza, la comprobación)."""
    repo.removed(conn, root, rel, owner_id if root == storage.HOME else None)
