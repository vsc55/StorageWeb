"""La puerta de cada ubicación remota: cuántas operaciones le llegan a la vez y cuándo se la deja descansar (ADR 0029).

- **Un límite por ubicación** (``storage.remote_at_once``), además del de todas juntas (``slots.SLOW``, que cuenta los
  hilos de las peticiones). Lo corto (ver una carpeta) y lo largo (leer o guardar un archivo) se dejan sitio entre sí,
  y lo que va en segundo plano no pasa de la mitad.
- **Un corte:** si no responde varias veces seguidas (``storage.remote_cut_after``), sus operaciones fallan al momento
  durante ``storage.remote_cut_seconds``. Después pasa una sola; si contesta, todo vuelve a la normalidad. «No existe» o
  «no tienes permiso» no cuentan: ha contestado. Una conexión que se cae con varias operaciones en marcha es un solo
  fallo.

Un hilo que ya está dentro no vuelve a pedir sitio: una operación hecha de otras, o leer un archivo mientras se mira algo
más. Si sirven varios procesos, el límite es de todos (``seats.py``) y el corte también: en cuanto uno ve que no
responde, los demás dejan de preguntar.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager

from ... import metrics
from ...clock import now_iso
from ...i18n import _
from .. import processes, seats, slots
from .answers import lost_connection
from .base import BackendError, BusyError, Limits, TooSlowError, UnreachableError

_log = logging.getLogger(__name__)

WAIT_SECONDS = 5                   # lo que espera su sitio una petición
BACKGROUND_WAIT_SECONDS = 300      # y lo que no ocupa el hilo de una: un trabajo, una descarga que ya ha empezado
ANSWERED_SECONDS = 10              # lo que se recuerda que una carpeta está


SHORT, LONG, BACKGROUND = "short", "long", "background"


class Gate:
    """La de una ubicación (``label``: su nombre; ``uid``: cuál es, en todos los procesos)."""

    def __init__(self, label: str, limits: Limits, uid: str):
        self.label, self.limits = label, limits
        self._name = f"location|{uid}"
        self._inside: Counter[int] = Counter()      # hilo → cuántas cosas suyas hay dentro (operaciones y archivos)
        self._seat_ids: dict[int, str] = {}         # y el sitio que ocupa (``seats.py``)
        self._busy = threading.local()              # si este hilo está ya en una operación
        self._failures = 0
        self._failed_at = 0.0                       # cuándo se contó el último
        self._cut_until = 0.0                       # 0: abierta
        self._trying: int | None = None             # el hilo que prueba si ha vuelto
        self._seen: dict[str, float] = {}
        self._cut_at: str | None = None
        self._back_at: str | None = None
        self._reason = ""

    @property
    def cut_at(self) -> str | None:
        """Desde cuándo está cortada."""
        self._follow()
        return self._cut_at

    @property
    def back_at(self) -> str | None:
        """Cuándo volvió la última vez."""
        self._follow()
        return self._back_at

    @property
    def reason(self) -> str:
        self._follow()
        return self._reason

    @property
    def at_once(self) -> int:
        """Cuántas a la vez; sin decirlo (0), las que caben entre todas las ubicaciones."""
        return self.limits.at_once or slots.SLOW.limit * processes.count()

    @property
    def running(self) -> int:
        return len(seats.look(self._name))

    @contextmanager
    def operation(self, *, long: bool = False, forced: bool = False) -> Iterator[None]:
        """Mientras se le pregunta algo. :class:`UnreachableError` si está cortada y :class:`BusyError` si no queda
        sitio. ``forced``: aunque lo esté (probarla a mano); si contesta, se acaba el corte."""
        if getattr(self._busy, "yes", False):
            yield
            return
        thread = threading.get_ident()
        self._enter(thread, BACKGROUND if slots.here() is None else LONG if long else SHORT, forced)
        self._busy.yes = True
        begun = time.monotonic()
        try:
            yield
        except BaseException as exc:
            self._judge(exc, begun)
            raise
        else:
            self._judge(None, begun)
        finally:
            self._busy.yes = False
            self.give_back(thread)

    def keep(self) -> int:
        """Se queda el sitio al acabar la operación (un archivo abierto), hasta :meth:`give_back` con lo que devuelve."""
        thread = threading.get_ident()
        with slots.changed:
            self._inside[thread] += 1
        return thread

    def give_back(self, thread: int) -> None:
        with slots.changed:
            self._inside[thread] -= 1
            if self._inside[thread] <= 0:
                del self._inside[thread]
                if seat := self._seat_ids.pop(thread, None):
                    seats.release(seat)
                if self._trying == thread:
                    self._trying = None
            slots.changed.notify_all()

    def _enter(self, thread: int, kind: str, forced: bool) -> None:
        place = slots.here()
        seat: str | None = None

        def ready() -> bool:
            nonlocal seat
            if self._is_cut():
                return True
            if place is None or place.fits():
                seat = self._take_seat(kind)
            return seat is not None
        with slots.changed:
            if self._inside[thread]:
                self._inside[thread] += 1
                return
            if forced:
                seat = self._take_seat(kind, forced=True)
            else:
                if not ready():
                    if place is None:
                        slots.wait_for(ready, BACKGROUND_WAIT_SECONDS)
                    else:
                        slots.wait_until(ready, WAIT_SECONDS)
                if seat is None:
                    self._must_be_open()
                    metrics.inc("storageweb_no_room_total", kind="locations")
                    raise BusyError(_("There is too much going on in the storage location %(name)s right now: try again "
                                      "in a moment.", name=self.label))
                if place is not None:
                    try:
                        place.take()
                    except slots.NoSlotError as exc:
                        seats.release(seat)
                        raise BusyError(exc.message) from exc
            if self._cut_until:
                self._trying = thread
                self._tell(time.monotonic() + self.limits.cut_seconds)     # los demás esperan a ver qué dice
            self._inside[thread], self._seat_ids[thread] = 1, seat

    def _take_seat(self, kind: str, forced: bool = False) -> str | None:
        with seats.change(self._name) as taken:
            if not forced and not self._has_room(kind, Counter(each.who for each in taken.values())):
                return None
            mine = seats.Seat(self._name, kind)
            taken[mine.id] = mine
        return mine.id

    def _has_room(self, kind: str, now: Counter[str]) -> bool:
        limit = self.at_once
        most = slots.leaving_some(limit)
        if now.total() >= limit:
            return False
        if kind == SHORT:
            return now[SHORT] < most
        return (now[LONG] + now[BACKGROUND] < most
                and (kind == LONG or now[BACKGROUND] < max(limit // 2, 1)))

    def _tell(self, cut_until: float) -> None:
        """Que los demás procesos sepan hasta cuándo está cortada (0: ya no), y por qué."""
        if not processes.alone():
            told = {"cut_until": cut_until, "cut_at": self._cut_at, "back_at": self._back_at, "reason": self._reason}
            processes.surely(lambda: processes.show(self._name, told))

    def _follow(self) -> None:
        """Lo que ha visto otro proceso. Quien está probando si ha vuelto no lo necesita."""
        if processes.alone() or self._trying is not None:
            return
        told = processes.shown(self._name)
        if told and (told["cut_until"], told["cut_at"], told["back_at"]) != (
                self._cut_until, self._cut_at, self._back_at):
            self._cut_until, self._cut_at = told["cut_until"], told["cut_at"]
            self._back_at, self._reason = told["back_at"], told["reason"]
            self._failures = 0
            self._seen.clear()

    def _is_cut(self) -> bool:
        self._follow()
        return bool(self._cut_until) and (time.monotonic() < self._cut_until or self._trying is not None)

    def _must_be_open(self) -> None:
        if self._is_cut():
            left = math.ceil(self._cut_until - time.monotonic())
            raise UnreachableError(self.label, self._reason, retry_after=max(left, 1))

    def _judge(self, exc: BaseException | None, begun: float) -> None:
        """Lo que dice de la ubicación cómo ha acabado una operación, que empezó en ``begun``. Un fallo del disco del
        servidor no dice nada."""
        if isinstance(exc, TooSlowError):           # ni responde ni deja de responder
            return
        with slots.changed:
            if isinstance(exc, UnreachableError):
                if begun < self._failed_at and lost_connection(exc):
                    return                          # la misma caída, que ya contó otra operación
                self._failures, self._failed_at = self._failures + 1, time.monotonic()
                self._reason = exc.detail
                if self._cut_until or self._failures >= self.limits.cut_after:
                    self._cut()
            elif exc is None or isinstance(exc, (FileNotFoundError, FileExistsError)) or (
                    isinstance(exc, BackendError) and not isinstance(exc, BusyError)):
                self._failures = 0
                if self._cut_until:
                    self._cut_until, self._cut_at, self._reason, self._back_at = 0.0, None, "", now_iso()
                    self._tell(0.0)
                    _log.info("The storage location %s answers again", self.label)

    def _cut(self) -> None:
        if not self._cut_until:
            self._cut_at = now_iso()
            metrics.inc("storageweb_location_cuts_total")
            _log.warning("The storage location %s does not answer (%s): it is left alone for %s s", self.label,
                         self._reason, self.limits.cut_seconds)
        self._cut_until = time.monotonic() + self.limits.cut_seconds
        self._tell(self._cut_until)
        self._seen.clear()

    def has_seen(self, where: str) -> bool:
        """Si la carpeta ``where`` estaba hace nada (:data:`ANSWERED_SECONDS`): no hace falta volver a preguntarlo."""
        return self._seen.get(where, 0.0) > time.monotonic()

    def remember(self, where: str) -> None:
        self._seen[where] = time.monotonic() + ANSWERED_SECONDS
