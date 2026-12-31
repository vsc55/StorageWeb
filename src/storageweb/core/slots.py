"""Cuántos hilos puede ocupar a la vez lo que tarda: mandar un ZIP, todo lo que va a una ubicación remota, y listar una
carpeta enorme por la unidad de red.

Cada petición ocupa un hilo hasta que se envía entera, y los hilos son pocos y de todos: con unas cuantas descargas
lentas, la web dejaría de contestar. Lo lento pide sitio aquí (:meth:`Slots.take`) y lo suelta al acabar
(:meth:`Slot.release`); el resto de los hilos queda para lo demás. Las descargas del disco del servidor no lo piden: las
manda Waitress sin ocupar un hilo (``web/transfers.py``).

- **Sin sitio no se espera, o muy poco** (:class:`NoSlotError`): quien espera ocupa un hilo igual. Entre lo que hay en
  marcha y lo que espera, siempre queda un hilo (:func:`configure`).
- **Nadie se lo queda todo:** una persona (o una dirección, en un enlace para compartir) deja siempre algo a los demás,
  y las descargas, algo para lo corto.

Es de cada proceso, porque lo son sus hilos: si sirven varios, cada uno guarda sitio en los suyos. No sabe de la
petición.
"""
from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Callable

from .. import metrics
from ..i18n import N_, _
from ..settings.errors import UserError
from . import processes, seats


class NoSlotError(UserError):
    """Ahora mismo hay demasiado en marcha."""


def leaving_some(limit: int) -> int:
    """Lo que puede ocupar una clase de cosas (lo corto, lo largo) de ``limit`` sitios: uno de cada cuatro es para las
    demás."""
    return limit - limit // 4


# De todas las clases, y de las puertas de las ubicaciones: los hilos son los mismos
changed = threading.Condition()
_all: list[Slots] = []
_waiting = 0
_most_threads = 1                       # los que pueden ocupar entre todas, con las que esperan


def wait_until(ready: Callable[[], bool], seconds: float) -> bool:
    """Espera a ``ready()`` en el hilo de una petición, con :data:`changed` cogido. ``False`` si no llega, o si con uno
    más esperando no quedaría ningún hilo."""
    global _waiting
    if sum(each._taken.total() for each in _all) + _waiting >= _most_threads:
        return False
    _waiting += 1
    try:
        return wait_for(ready, seconds)
    finally:
        _waiting -= 1


def wait_for(ready: Callable[[], bool], seconds: float) -> bool:
    """``changed.wait_for``, también si el sitio puede soltarlo otro proceso."""
    if processes.alone():
        return changed.wait_for(ready, seconds)
    until = time.monotonic() + seconds
    while not (found := ready()) and (left := until - time.monotonic()) > 0:
        changed.wait(min(left, seats.AGAIN_SECONDS))
    return found


class Slot:
    """Un sitio ocupado. Soltarlo dos veces no hace nada."""

    def __init__(self, slots: Slots, who: str):
        self._slots, self.who, self.long = slots, who, False

    def release(self) -> None:
        slots, self._slots = self._slots, None
        if slots is not None:
            slots._give_back(self)


class Slots:
    """Los sitios de una clase (``name``). ``message``: lo que se le dice a quien no encuentra (marcado con ``N_``)."""

    def __init__(self, name: str, limit: int, message: str):
        self.name, self._message = name, message
        self._taken: Counter[str] = Counter()
        self._long = 0
        self.configure(limit)

    def configure(self, limit: int) -> None:
        """``limit``: cuántos a la vez entre todos. Lo ya ocupado no se corta."""
        self.limit = max(int(limit), 1)
        self.limit_each = max(self.limit * 3 // 4, 1)

    def take(self, who: str, wait: float = 0) -> Slot:
        """Un sitio para ``who`` (de quién es: su cuenta o su dirección), esperándolo ``wait`` segundos si hace falta.
        :class:`NoSlotError` si no queda."""
        with changed:
            if not (self.has_room(who) or (wait and wait_until(lambda: self.has_room(who), wait))):
                metrics.inc("storageweb_no_room_total", kind=self.name)
                raise NoSlotError(_(self._message))
            self._taken[who] += 1
        return Slot(self, who)

    def lengthen(self, slot: Slot) -> None:
        """``slot`` va a durar lo que tarde en enviarse algo: :class:`NoSlotError` si ya solo queda sitio para lo
        corto."""
        with changed:
            if slot.long:
                return
            if self._long >= leaving_some(self.limit):
                metrics.inc("storageweb_no_room_total", kind=self.name)
                raise NoSlotError(_(self._message))
            slot.long = True
            self._long += 1

    def has_room(self, who: str) -> bool:
        return self._taken.total() < self.limit and self._taken[who] < self.limit_each

    def _give_back(self, slot: Slot) -> None:
        who = slot.who
        with changed:
            self._long -= slot.long
            self._taken[who] -= 1
            if self._taken[who] <= 0:
                del self._taken[who]
            changed.notify_all()

    @property
    def taken(self) -> int:
        """Cuántos hay ocupados."""
        with changed:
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
SLOW = Slots("slow", 1, N_("There are too many slow operations right now: try again in a moment."))
LISTINGS = Slots("listings", 1, N_("Too many big folders are being listed right now: try again in a moment."))
_all += [SLOW, LISTINGS]


def configure(server: dict) -> None:
    """Cuántos hay de cada clase con los ajustes ``server``."""
    global _most_threads
    SLOW.configure(slow_limit(server))
    LISTINGS.configure(listing_limit(server))
    _most_threads = server["threads"] - 1


class Place:
    """El sitio de una petición en :data:`SLOW`: lo pide lo primero lento que hace y vale para lo demás."""

    def __init__(self, who: Callable[[], str]):
        self._who = who
        self._slot: Slot | None = None

    def fits(self) -> bool:
        """Si ya lo tiene o cabe, con :data:`changed` cogido."""
        return self._slot is not None or SLOW.has_room(self._who())

    def take(self, *, long: bool = False) -> None:
        """:class:`NoSlotError` si no queda. ``long``: hasta que se envíe algo entero (:meth:`Slots.lengthen`)."""
        if self._slot is None:
            self._slot = SLOW.take(self._who())
        if long:
            SLOW.lengthen(self._slot)

    def hand_over(self) -> Slot | None:
        """El sitio, que deja de ser de la petición: lo suelta quien se lo queda."""
        slot, self._slot = self._slot, None
        return slot


_thread = threading.local()


def begin(who: Callable[[], str]) -> Place:
    """Empieza una petición en este hilo. ``who()``: de quién es, si llega a hacer falta. Al acabar, :func:`end` con lo
    que devuelve."""
    _thread.place = Place(who)
    return _thread.place


def end(place: Place) -> None:
    """Acaba la petición de ``place``, y solo esa: una respuesta que se quedó a medias puede acabar en el hilo de
    otra."""
    if here() is place:
        _thread.place = None
    slot = place.hand_over()
    if slot is not None:
        slot.release()


def here() -> Place | None:
    """El de la petición de este hilo; ``None`` en segundo plano y mientras se envía una respuesta."""
    return getattr(_thread, "place", None)
