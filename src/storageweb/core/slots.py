"""Cuántos hilos puede ocupar a la vez lo que tarda: mandar un ZIP o un archivo de una ubicación remota.

Cada petición ocupa un hilo hasta que se envía entera, y los hilos son pocos y de todos: con unas cuantas descargas
lentas, la web dejaría de contestar. Lo lento pide sitio aquí (:meth:`Slots.take`) y lo suelta al acabar
(:meth:`Slot.release`); el resto de los hilos queda para lo demás. Las descargas del disco del servidor no lo piden: las
manda Waitress sin ocupar un hilo (``web/transfers.py``).

- **Sin sitio no se espera** (:class:`NoSlotError`): quien espera ocupa un hilo igual.
- **Nadie se lo queda todo:** una persona (o una dirección, en un enlace para compartir) deja siempre algo a los demás.

Es de un solo proceso. No sabe de la petición.
"""
from __future__ import annotations

import threading
from collections import Counter

from .. import metrics
from ..i18n import _
from ..settings.errors import UserError


class NoSlotError(UserError):
    """Ahora mismo hay demasiado en marcha."""


class Slot:
    """Un sitio ocupado. Soltarlo dos veces no hace nada."""

    def __init__(self, slots: Slots, who: str):
        self._slots, self.who = slots, who

    def release(self) -> None:
        slots, self._slots = self._slots, None
        if slots is not None:
            slots._give_back(self.who)


class Slots:
    def __init__(self, limit: int):
        self._lock = threading.Lock()
        self._taken: Counter[str] = Counter()
        self.configure(limit)

    def configure(self, limit: int) -> None:
        """``limit``: cuántos a la vez entre todos. Lo ya ocupado no se corta."""
        self.limit = max(int(limit), 1)
        self.limit_each = max(self.limit * 3 // 4, 1)

    def take(self, who: str) -> Slot:
        """Un sitio para ``who`` (de quién es: su cuenta o su dirección). :class:`NoSlotError` si no queda."""
        with self._lock:
            if self._taken.total() >= self.limit or self._taken[who] >= self.limit_each:
                metrics.inc("storageweb_no_room_total", kind="slow_downloads")
                raise NoSlotError(_("There are too many slow downloads right now: try again in a moment."))
            self._taken[who] += 1
        return Slot(self, who)

    def _give_back(self, who: str) -> None:
        with self._lock:
            self._taken[who] -= 1
            if self._taken[who] <= 0:
                del self._taken[who]

    @property
    def taken(self) -> int:
        """Cuántos hay ocupados."""
        with self._lock:
            return self._taken.total()


def limit_for(server: dict) -> int:
    """Cuántos hilos puede ocupar lo lento con los ajustes ``server``: ``slow_threads`` o, sin decirlo (0), la mitad de
    los que hay. Siempre queda alguno para lo demás, salvo que solo haya uno."""
    threads = server["threads"]
    return max(min(server["slow_threads"] or threads // 2, threads - 1), 1)


SLOW = Slots(1)                  # las de este servidor: create_app pone cuántas
