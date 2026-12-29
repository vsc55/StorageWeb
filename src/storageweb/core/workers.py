"""Cuántas tareas en segundo plano se hacen a la vez, y las que esperan su turno.

Cada una necesita un hilo, y cincuenta personas copiando a la vez no pueden ser cincuenta hilos leyendo el mismo disco.
Un :class:`Lane` hace unas cuantas y deja las demás esperando, sin hilo:

- **Por turno, pero no por orden de llegada:** pasa la de quien menos tiene en marcha, y entre iguales, la más antigua.
  Quien pide muchas no deja a los demás para el final.
- **No espera cualquier número** (:data:`MAX_WAITING`): con la cola llena, :class:`QueueFullError`.
- **Cancelar una que espera es al momento** (:meth:`Lane.hurry`): pasa delante, por su propio hilo, y al empezar ve que
  tiene que acabar.

Un hilo termina en cuanto no queda nada que hacer. Si sirven varios procesos, el límite y la cola son de todos
(``seats.py``): cada uno hace las suyas, y :func:`wake` mira en cada vuelta si le toca a alguna.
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
from . import seats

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
    seat: seats.Seat | None = None       # su sitio; las canceladas acaban sin ocupar ninguno


class Lane:
    """Las tareas de una clase (``name``): ``at_once`` a la vez y las demás, esperando."""

    def __init__(self, name: str, at_once: int):
        self.name = name
        self._lock = threading.Lock()
        self._waiting: dict[str, _Task] = {}        # las de este proceso que esperan, por su sitio
        self._hurried: list[_Task] = []
        self._hurrying = False
        self.configure(at_once)

    def configure(self, at_once: int) -> None:
        """Cuántas a la vez. Las que ya están en marcha no se cortan."""
        self.at_once = max(int(at_once), 1)

    def submit(self, name: str, who: int, run: Callable[[], None], key: object) -> None:
        """Hace ``run()`` en otro hilo: ya, o cuando le toque. ``who``: la persona que la pide.
        :class:`QueueFullError` si ya esperan demasiadas."""
        task = _Task(name, who, run, key, seats.Seat(self.name, str(who)))
        with self._lock:
            with seats.change(self.name) as line:
                waiting = sum(each.is_waiting for each in line.values())
                task.seat.is_waiting = len(line) - waiting >= self.at_once
                if task.seat.is_waiting and waiting >= MAX_WAITING:
                    metrics.inc("storageweb_no_room_total", kind=self.name)
                    raise QueueFullError(_("The server already has too much waiting: try again in a moment."))
                line[task.seat.id] = task.seat
            if task.seat.is_waiting:
                self._waiting[task.seat.id] = task
                return
        self._start(task, self._next)

    def hurry(self, key: object) -> None:
        """La que espera con esa ``key`` se hace ya, aunque no le toque: se ha cancelado y acaba enseguida. Si no espera
        ninguna así, no hace nada."""
        with self._lock:
            task = next((t for t in self._waiting.values() if t.key is key), None)
            if task is None:
                return
            self._leave(task)
            if self._hurrying:
                self._hurried.append(task)
                return
            self._hurrying = True
        try:
            self._start(task, self._next_hurried)
        except RuntimeError:                       # sin más hilos: acabará cuando le toque
            with self._lock:
                self._hurrying = False
                task.seat = seats.Seat(self.name, str(task.who), is_waiting=True)
                self._waiting[task.seat.id] = task
                with seats.change(self.name) as line:
                    line[task.seat.id] = task.seat

    @property
    def running(self) -> int:
        """Cuántas hay en marcha, entre todos los procesos."""
        return sum(not each.is_waiting for each in seats.look(self.name))

    @property
    def waiting(self) -> int:
        """Cuántas esperan su turno, entre todos los procesos."""
        return sum(each.is_waiting for each in seats.look(self.name))

    def wake(self) -> None:
        """Empieza las de este proceso a las que ya les toca: ha acabado otra en otro."""
        while self._waiting and (task := self._pick()) is not None:
            self._start(task, self._next)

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
        try:
            threading.Thread(target=work, name=f"storageweb-{task.name}", daemon=True).start()
        except RuntimeError:                       # el sistema no da más hilos
            if task.seat is not None:
                seats.release(task.seat.id)
            raise

    def _next(self, done: _Task) -> _Task | None:
        seats.release(done.seat.id)
        return self._pick()

    def _pick(self) -> _Task | None:
        """La que va ahora, si hay sitio y es de este proceso; si es de otro, la empezará él."""
        with self._lock, seats.change(self.name) as line:
            running = Counter(each.who for each in line.values() if not each.is_waiting)
            waiting = [each for each in line.values() if each.is_waiting]
            if not waiting or running.total() >= self.at_once:
                return None
            seat = min(waiting, key=lambda each: running[each.who])
            task = self._waiting.pop(seat.id, None)
            if task is not None:
                seat.is_waiting = False
            return task

    def _next_hurried(self, _done: _Task) -> _Task | None:
        with self._lock:
            if self._hurried:
                return self._hurried.pop(0)
            self._hurrying = False
            return None

    def _leave(self, task: _Task) -> None:
        """Una que esperaba deja la cola (con el cerrojo cogido)."""
        del self._waiting[task.seat.id]
        seats.release(task.seat.id)
        task.seat = None


JOBS = Lane("jobs", 1)              # las tareas de archivos y de mantenimiento: create_app pone cuántas a la vez
SEARCHES = Lane("searches", 1)          # las búsquedas, aparte: una copia larga no las hace esperar


def wake() -> None:
    """Con varios procesos, en cada vuelta: puede que ahora le toque a alguna de las que esperan en este."""
    for lane in (JOBS, SEARCHES):
        lane.wake()
