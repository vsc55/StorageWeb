"""Cuántos hilos puede ocupar a la vez lo que tarda: mandar un ZIP o un archivo de una ubicación remota, y listar una
carpeta enorme por la unidad de red.

Cada petición ocupa un hilo hasta que se envía entera, y los hilos son pocos y de todos: con unas cuantas descargas
lentas, la web dejaría de contestar. Lo lento pide sitio aquí (:meth:`Slots.take`) y lo suelta al acabar
(:meth:`Slot.release`); el resto de los hilos queda para lo demás. Las descargas del disco del servidor no lo piden: las
manda Waitress sin ocupar un hilo (``web/transfers.py``).

- **Sin sitio no se espera, o muy poco** (:class:`NoSlotError`): quien espera ocupa un hilo igual. Entre lo que hay en
  marcha y lo que espera, siempre queda un hilo (:func:`configure`).
- **Nadie se lo queda todo:** una persona (o una dirección, en un enlace para compartir) deja siempre algo a los demás.

Es de un solo proceso. No sabe de la petición.
"""
from __future__ import annotations

import threading
from collections import Counter

from .. import metrics
from ..i18n import N_, _
from ..settings.errors import UserError


class NoSlotError(UserError):
    """Ahora mismo hay demasiado en marcha."""


_changed = threading.Condition()         # de todas las clases: los hilos son los mismos
_all: list[Slots] = []
_waiting = 0
_most_threads = 1                       # los que pueden ocupar entre todas, con las que esperan


class Slot:
    """Un sitio ocupado. Soltarlo dos veces no hace nada."""

    def __init__(self, slots: Slots, who: str):
        self._slots, self.who = slots, who

    def release(self) -> None:
        slots, self._slots = self._slots, None
        if slots is not None:
            slots._give_back(self.who)


class Slots:
    """Los sitios de una clase (``name``). ``message``: lo que se le dice a quien no encuentra (marcado con ``N_``)."""

    def __init__(self, name: str, limit: int, message: str):
        self.name, self._message = name, message
        self._taken: Counter[str] = Counter()
        self.configure(limit)

    def configure(self, limit: int) -> None:
        """``limit``: cuántos a la vez entre todos. Lo ya ocupado no se corta."""
        self.limit = max(int(limit), 1)
        self.limit_each = max(self.limit * 3 // 4, 1)

    def take(self, who: str, wait: float = 0) -> Slot:
        """Un sitio para ``who`` (de quién es: su cuenta o su dirección), esperándolo ``wait`` segundos si hace falta.
        :class:`NoSlotError` si no queda."""
        with _changed:
            if not (self._has_room(who) or (wait and self._wait_for_room(who, wait))):
                metrics.inc("storageweb_no_room_total", kind=self.name)
                raise NoSlotError(_(self._message))
            self._taken[who] += 1
        return Slot(self, who)

    def _has_room(self, who: str) -> bool:
        return self._taken.total() < self.limit and self._taken[who] < self.limit_each

    def _wait_for_room(self, who: str, seconds: float) -> bool:
        global _waiting
        if sum(each._taken.total() for each in _all) + _waiting >= _most_threads:
            return False                                # con uno más esperando no quedaría ningún hilo
        _waiting += 1
        try:
            return _changed.wait_for(lambda: self._has_room(who), seconds)
        finally:
            _waiting -= 1

    def _give_back(self, who: str) -> None:
        with _changed:
            self._taken[who] -= 1
            if self._taken[who] <= 0:
                del self._taken[who]
            _changed.notify_all()

    @property
    def taken(self) -> int:
        """Cuántos hay ocupados."""
        with _changed:
            return self._taken.total()


def slow_limit(server: dict) -> int:
    """Cuántos hilos puede ocupar lo lento con los ajustes ``server``: ``slow_threads`` o, sin decirlo (0), la mitad de
    los que hay. Siempre queda alguno para lo demás, salvo que solo haya uno."""
    threads = server["threads"]
    return max(min(server["slow_threads"] or threads // 2, threads - 1), 1)


def listing_limit(server: dict) -> int:
    """Cuántas carpetas grandes se listan a la vez: ``listing_threads`` o, sin decirlo (0), una por cada cuatro
    hilos."""
    threads = server["threads"]
    return max(min(server["listing_threads"] or threads // 4, threads - 1), 1)


# Los de este servidor: configure pone cuántos
SLOW = Slots("slow_downloads", 1, N_("There are too many slow downloads right now: try again in a moment."))
LISTINGS = Slots("listings", 1, N_("Too many big folders are being listed right now: try again in a moment."))
_all += [SLOW, LISTINGS]


def configure(server: dict) -> None:
    """Cuántos hay de cada clase con los ajustes ``server``."""
    global _most_threads
    SLOW.configure(slow_limit(server))
    LISTINGS.configure(listing_limit(server))
    _most_threads = server["threads"] - 1
