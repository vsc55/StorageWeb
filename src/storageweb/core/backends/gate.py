"""La puerta de cada ubicación remota: cuántas operaciones le llegan a la vez y cuándo se la deja descansar (ADR 0029).

- **Un límite por ubicación** (``storage.remote_at_once``), además del de todas juntas (``slots.SLOW``, que cuenta los
  hilos de las peticiones). Lo corto (ver una carpeta) y lo largo (leer o guardar un archivo) se dejan sitio entre sí,
  y lo que va en segundo plano no pasa de la mitad.
- **Un corte:** si no responde varias veces seguidas (``storage.remote_cut_after``), sus operaciones fallan al momento
  durante ``storage.remote_cut_seconds``. Después pasa una sola; si contesta, todo vuelve a la normalidad. «No existe» o
  «no tienes permiso» no cuentan: ha contestado.

Un hilo que ya está dentro no vuelve a pedir sitio: una operación hecha de otras, o leer un archivo mientras se mira algo
más. Es de un solo proceso.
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
from .. import slots
from .base import BackendError, BusyError, Limits, TooSlowError, UnreachableError

_log = logging.getLogger(__name__)

WAIT_SECONDS = 5                   # lo que espera su sitio una petición
BACKGROUND_WAIT_SECONDS = 300      # y lo que no ocupa el hilo de una: un trabajo, una descarga que ya ha empezado
ANSWERED_SECONDS = 10              # lo que se recuerda que una carpeta está


SHORT, LONG, BACKGROUND = "short", "long", "background"


class Gate:
    """La de una ubicación (``label``: su nombre)."""

    def __init__(self, label: str, limits: Limits):
        self.label, self.limits = label, limits
        self._inside: Counter[int] = Counter()      # hilo → cuántas cosas suyas hay dentro (operaciones y archivos)
        self._kinds: dict[int, str] = {}            # y de qué clase es lo que hace
        self._busy = threading.local()              # si este hilo está ya en una operación
        self._failures = 0
        self._cut_until = 0.0                       # 0: abierta
        self._trying: int | None = None             # el hilo que prueba si ha vuelto
        self._seen: dict[str, float] = {}
        self.cut_at: str | None = None              # desde cuándo está cortada
        self.back_at: str | None = None             # y cuándo volvió la última vez
        self.reason = ""

    @property
    def at_once(self) -> int:
        """Cuántas a la vez; sin decirlo (0), las que caben entre todas las ubicaciones."""
        return self.limits.at_once or slots.SLOW.limit

    @property
    def running(self) -> int:
        with slots.changed:
            return len(self._inside)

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
        try:
            yield
        except BaseException as exc:
            self._judge(exc)
            raise
        else:
            self._judge(None)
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
                self._kinds.pop(thread, None)
                if self._trying == thread:
                    self._trying = None
            slots.changed.notify_all()

    def _enter(self, thread: int, kind: str, forced: bool) -> None:
        place = slots.here()

        def ready() -> bool:
            return self._is_cut() or (self._has_room(kind) and (place is None or place.fits()))
        with slots.changed:
            if self._inside[thread]:
                self._inside[thread] += 1
                return
            if not forced:
                if not ready():
                    if place is None:
                        slots.changed.wait_for(ready, BACKGROUND_WAIT_SECONDS)
                    else:
                        slots.wait_until(ready, WAIT_SECONDS)
                self._must_be_open()
                if not self._has_room(kind):
                    metrics.inc("storageweb_no_room_total", kind="locations")
                    raise BusyError(_("There is too much going on in the storage location %(name)s right now: try again "
                                      "in a moment.", name=self.label))
            if place is not None and not forced:
                try:
                    place.take()
                except slots.NoSlotError as exc:
                    raise BusyError(exc.message) from exc
            if self._cut_until:
                self._trying = thread
            self._inside[thread], self._kinds[thread] = 1, kind

    def _has_room(self, kind: str) -> bool:
        limit, now = self.at_once, Counter(self._kinds.values())
        most = slots.leaving_some(limit)
        if len(self._inside) >= limit:
            return False
        if kind == SHORT:
            return now[SHORT] < most
        return (now[LONG] + now[BACKGROUND] < most
                and (kind == LONG or now[BACKGROUND] < max(limit // 2, 1)))

    def _is_cut(self) -> bool:
        return bool(self._cut_until) and (time.monotonic() < self._cut_until or self._trying is not None)

    def _must_be_open(self) -> None:
        if self._is_cut():
            left = math.ceil(self._cut_until - time.monotonic())
            raise UnreachableError(self.label, self.reason, retry_after=max(left, 1))

    def _judge(self, exc: BaseException | None) -> None:
        """Lo que dice de la ubicación cómo ha acabado una operación. Un fallo del disco del servidor no dice nada."""
        if isinstance(exc, TooSlowError):           # ni responde ni deja de responder
            return
        with slots.changed:
            if isinstance(exc, UnreachableError):
                self._failures += 1
                self.reason = exc.detail
                if self._cut_until or self._failures >= self.limits.cut_after:
                    self._cut()
            elif exc is None or isinstance(exc, (FileNotFoundError, FileExistsError)) or (
                    isinstance(exc, BackendError) and not isinstance(exc, BusyError)):
                self._failures = 0
                if self._cut_until:
                    self._cut_until, self.cut_at, self.reason, self.back_at = 0.0, None, "", now_iso()
                    _log.info("The storage location %s answers again", self.label)

    def _cut(self) -> None:
        if not self._cut_until:
            self.cut_at = now_iso()
            metrics.inc("storageweb_location_cuts_total")
            _log.warning("The storage location %s does not answer (%s): it is left alone for %s s", self.label,
                         self.reason, self.limits.cut_seconds)
        self._cut_until = time.monotonic() + self.limits.cut_seconds
        self._seen.clear()

    def has_seen(self, where: str) -> bool:
        """Si la carpeta ``where`` estaba hace nada (:data:`ANSWERED_SECONDS`): no hace falta volver a preguntarlo."""
        return self._seen.get(where, 0.0) > time.monotonic()

    def remember(self, where: str) -> None:
        self._seen[where] = time.monotonic() + ANSWERED_SECONDS
