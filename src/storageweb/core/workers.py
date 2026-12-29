"""Cuántas tareas en segundo plano se hacen a la vez, y las que esperan su turno.

Cada una necesita un hilo, y cincuenta personas copiando a la vez no pueden ser cincuenta hilos leyendo el mismo disco.
Un :class:`Lane` hace unas cuantas y deja las demás esperando, sin hilo:

- **Por turno, pero no por orden de llegada:** pasa la de quien menos tiene en marcha, y entre iguales, la más antigua.
  Quien pide muchas no deja a los demás para el final.
- **No espera cualquier número** (:data:`MAX_WAITING`): con la cola llena, :class:`QueueFullError`.
- **Cancelar una que espera es al momento** (:meth:`Lane.hurry`): pasa delante, por su propio hilo, y al empezar ve que
  tiene que acabar.

Un hilo termina en cuanto no queda nada que hacer. Es de un solo proceso.
"""
from __future__ import annotations

import contextvars
import logging
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from .. import metrics
from ..i18n import _
from ..settings.errors import UserError

_log = logging.getLogger(__name__)

MAX_WAITING = 50                 # las que pueden esperar a la vez, entre todos


class QueueFullError(UserError):
    """Ya hay demasiadas esperando."""


@dataclass(eq=False)
class _Task:
    name: str
    who: int
    run: Callable[[], None]
    key: object                  # con qué se la busca si se cancela mientras espera


class Lane:
    """Las tareas de una clase (``name``): ``at_once`` a la vez y las demás, esperando."""

    def __init__(self, name: str, at_once: int):
        self.name = name
        self._lock = threading.Lock()
        self._waiting: list[_Task] = []
        self._hurried: list[_Task] = []
        self._hurrying = False
        self._running: Counter[int] = Counter()
        self.configure(at_once)

    def configure(self, at_once: int) -> None:
        """Cuántas a la vez. Las que ya están en marcha no se cortan."""
        self.at_once = max(int(at_once), 1)

    def submit(self, name: str, who: int, run: Callable[[], None], key: object) -> None:
        """Hace ``run()`` en otro hilo: ya, o cuando le toque. ``who``: la persona que la pide.
        :class:`QueueFullError` si ya esperan demasiadas."""
        task = _Task(name, who, run, key)
        with self._lock:
            if self._running.total() >= self.at_once:
                if len(self._waiting) >= MAX_WAITING:
                    metrics.inc("storageweb_no_room_total", kind=self.name)
                    raise QueueFullError(_("The server already has too much waiting: try again in a moment."))
                self._waiting.append(task)
                return
            self._running[who] += 1
        try:
            self._start(task, self._next)
        except RuntimeError:                       # el sistema no da más hilos
            self._leave(who)
            raise

    def hurry(self, key: object) -> None:
        """La que espera con esa ``key`` se hace ya, aunque no le toque: se ha cancelado y acaba enseguida. Si no espera
        ninguna así, no hace nada."""
        with self._lock:
            task = next((t for t in self._waiting if t.key is key), None)
            if task is None:
                return
            self._waiting.remove(task)
            if self._hurrying:
                self._hurried.append(task)
                return
            self._hurrying = True
        try:
            self._start(task, self._next_hurried)
        except RuntimeError:                       # sin más hilos: acabará cuando le toque
            with self._lock:
                self._hurrying = False
                self._waiting.append(task)

    @property
    def running(self) -> int:
        """Cuántas hay en marcha."""
        with self._lock:
            return self._running.total()

    @property
    def waiting(self) -> int:
        """Cuántas esperan su turno."""
        with self._lock:
            return len(self._waiting)

    def _start(self, task: _Task, following: Callable[[_Task], _Task | None]) -> None:
        def work() -> None:
            doing: _Task | None = task
            while doing is not None:
                threading.current_thread().name = f"storageweb-{doing.name}"
                try:
                    contextvars.Context().run(doing.run)        # sin nada de la anterior (idioma, zona, quién)
                except Exception:  # noqa: BLE001 (una que falla no deja a las demás sin hilo)
                    _log.exception("The background task %s failed", doing.name)
                doing = following(doing)
        threading.Thread(target=work, name=f"storageweb-{task.name}", daemon=True).start()

    def _next(self, done: _Task) -> _Task | None:
        with self._lock:
            self._forget(done.who)
            if not self._waiting or self._running.total() >= self.at_once:
                return None
            task = min(self._waiting, key=lambda t: self._running[t.who])
            self._waiting.remove(task)
            self._running[task.who] += 1
            return task

    def _next_hurried(self, _done: _Task) -> _Task | None:
        with self._lock:
            if self._hurried:
                return self._hurried.pop(0)
            self._hurrying = False
            return None

    def _leave(self, who: int) -> None:
        with self._lock:
            self._forget(who)

    def _forget(self, who: int) -> None:
        self._running[who] -= 1
        if self._running[who] <= 0:
            del self._running[who]


JOBS = Lane("jobs", 1)              # las tareas de archivos y de mantenimiento: create_app pone cuántas a la vez
SEARCHES = Lane("searches", 1)          # las búsquedas, aparte: una copia larga no las hace esperar
