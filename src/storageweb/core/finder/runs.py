"""Búsquedas en segundo plano: la página Buscar empieza una (:func:`create` + :func:`run` en un hilo) y pregunta cada
poco qué lleva (:func:`poll`), así los resultados van saliendo mientras busca y se puede parar (:func:`cancel`).

En la memoria del proceso, como los trabajos de archivos (:mod:`storageweb.core.jobs`): cada persona tiene como mucho
:data:`MAX_RUNNING` a la vez (empezar otra para la más antigua) y, entre todas, las que diga ``server.searches_at_once``: las
demás esperan su turno (``core/workers.py``). Lo terminado se guarda :data:`KEEP_SECONDS`."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from dataclasses import dataclass, field

from ...clock import zone_of
from ...db.connection import connect
from ...i18n import get_locale, reset_locale, reset_timezone, set_locale, set_timezone
from .. import workers
from . import engine, history
from .query import Query

_log = logging.getLogger(__name__)

MAX_RUNNING = 2
KEEP_SECONDS = 600
RUNNING, DONE, FAILED = "running", "done", "failed"


@dataclass
class SearchRun:
    """Una búsqueda en marcha o terminada, con lo que lleva encontrado. La escribe el hilo que busca y la leen las
    peticiones de su dueño: los resultados se piden con :meth:`since`."""

    id: str
    user_id: int
    parsed: Query
    state: str = RUNNING
    waiting: bool = True             # aún no le ha tocado (``core/workers.py``)
    items: list[dict] = field(default_factory=list)
    folder_count: int = 0
    files: int = 0
    read: int = 0
    current_item: str = ""
    truncated: bool = False
    reason: str = ""
    cancel: bool = False
    started_mono: float = field(default_factory=time.monotonic)
    finished_mono: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def seconds(self) -> float:
        return (self.finished_mono or time.monotonic()) - self.started_mono

    def since(self, after: int) -> list[dict]:
        with self.lock:
            return list(self.items[after:])


_RUNS: dict[str, SearchRun] = {}
_LOCK = threading.Lock()


def _forget_old() -> None:
    now = time.monotonic()
    for key in [k for k, r in _RUNS.items() if r.state != RUNNING and now - r.finished_mono > KEEP_SECONDS]:
        _RUNS.pop(key, None)


def create(user, parsed: Query) -> SearchRun:
    """Reserva una búsqueda de ``user``; si ya tiene :data:`MAX_RUNNING` en marcha, para la más antigua."""
    with _LOCK:
        _forget_old()
        mine = sorted((r for r in _RUNS.values() if r.user_id == user["id"] and r.state == RUNNING),
                      key=lambda r: r.started_mono)
        for old in mine[:max(0, len(mine) - MAX_RUNNING + 1)]:
            stop(old)
        found = SearchRun(id=secrets.token_urlsafe(12), user_id=user["id"], parsed=parsed)
        _RUNS[found.id] = found
        return found


def get(user, run_id: str) -> SearchRun | None:
    with _LOCK:
        found = _RUNS.get(run_id)
    return found if found is not None and found.user_id == user["id"] else None


def cancel(user, run_id: str) -> bool:
    found = get(user, run_id)
    if found is None:
        return False
    stop(found)
    return True


def stop(found: SearchRun) -> None:
    """Que acabe en cuanto pueda; si esperaba su turno, ya."""
    found.cancel = True
    workers.SEARCHES.hurry(found)


def discard(found: SearchRun) -> None:
    """No llega a hacerse (no cabe ni esperando): como si no se hubiera pedido."""
    with _LOCK:
        _RUNS.pop(found.id, None)


def run(found: SearchRun, db_path: str, cfg: dict, user, places: list[tuple[dict, str]], *, limit: int, seconds: float,
        max_folders: int, locale: str | None = None) -> SearchRun:
    """Hace la búsqueda reservada; lo que encuentra va a ``found.items`` según aparece. ``locale``: el idioma de quien
    la empezó (un hilo nuevo empieza con el de serie)."""
    token = set_locale(locale or get_locale())
    zone = set_timezone(zone_of(cfg))
    conn = connect(db_path)
    found.waiting, found.started_mono = False, time.monotonic()
    try:
        def on_hit(item):
            with found.lock:
                found.items.append(item)

        def progress(result):
            found.folder_count, found.files, found.read, found.current_item = (result.folder_count, result.files, result.read,
                                                                    result.current_item)

        trash_rows = (lambda: engine.trash_items(conn, cfg, user, found.parsed, limit)) if user is not None else None
        result = engine.search(cfg, user, places, found.parsed, limit=limit, seconds=seconds, max_folders=max_folders,
                               trash_rows=trash_rows, on_hit=on_hit, progress=progress, stopped=lambda: found.cancel,
                               conn=conn)
        progress(result)
        found.truncated, found.reason = result.truncated, result.reason
        found.state = DONE
        if user is not None and not found.cancel:      # lo que dio, para su línea del historial
            history.found(conn, user, found.parsed, len(found.items), result.truncated)
    except Exception:  # noqa: BLE001 (un fallo inesperado no deja la búsqueda «en marcha» para siempre)
        _log.exception("The search failed")
        found.state = FAILED
    finally:
        found.current_item = ""
        found.finished_mono = time.monotonic()
        conn.close()
        reset_locale(token)
        reset_timezone(zone)
    return found


def clear_cache() -> None:
    with _LOCK:
        _RUNS.clear()
