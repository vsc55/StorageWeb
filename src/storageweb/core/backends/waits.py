"""Cuánto se espera a una ubicación, según lo que se le está pidiendo (ADR 0029).

- **Consultar** (ver una carpeta, mirar un archivo, crear una carpeta) mientras alguien espera la página: poco, y con un
  máximo para la operación entera (``query_seconds``, ``total_seconds``).
- **Leer** un archivo, y consultar en segundo plano (``read_seconds``).
- **Escribir**: guardar, mover y borrar, que un servidor puede hacer sin decir nada hasta el final (``write_seconds``).

Los tres primeros son del silencio: lo que avanza no se corta. El máximo de la operación no vale para leer ni para
escribir un archivo, que tardan lo que tarden, ni en segundo plano: una carpeta enorme se puede indexar.

:meth:`RemoteBackend.asking` dice qué se hace en este hilo y cada cliente pregunta aquí cuánto espera
(:func:`seconds`), antes de cada cosa que manda.
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import Limits

QUERY, READ, WRITE = "query", "read", "write"
# Lo que el sistema puede tener escrito y sin mandar todavía. Linux guarda varios megas: por una línea lenta, StorageWeb
# creería que ya ha mandado el archivo y contaría como silencio lo que aún está saliendo. Es ``TCP_NOTSENT_LOWAT``, que
# no todos los Python traen con su nombre. Windows no lo tiene, y guarda poco
UNSENT_OPTION = (socket.IPPROTO_TCP, 25, 128 * 1024) if sys.platform == "linux" else None


class _Now(threading.local):
    """Lo que está haciendo este hilo. Uno que abre una biblioteca (las partes de una subida) no dice nada: lee."""
    kind = READ
    until: float | None = None


_now = _Now()


class TotalError(TimeoutError):
    """Se ha acabado el tiempo de la operación entera, aunque la ubicación vaya contestando."""


@contextmanager
def waiting(kind: str, total_seconds: int | None = None) -> Iterator[None]:
    """Lo que se hace en el bloque. Una operación hecha de otras: cada una espera lo suyo, y el máximo es el de la de
    fuera."""
    before = _now.kind, _now.until
    _now.kind = kind
    if total_seconds is not None and _now.until is None:
        _now.until = time.monotonic() + total_seconds
    try:
        yield
    finally:
        _now.kind, _now.until = before


def kind() -> str:
    return _now.kind


def is_over() -> bool:
    return _now.until is not None and time.monotonic() >= _now.until


def go_on(**_event) -> None:
    """:class:`TotalError` si ya no queda tiempo: se llama entre una pregunta y otra de la misma operación."""
    if is_over():
        raise TotalError("the operation took too long")


def silence(limits: Limits, what: str) -> int:
    """Los segundos sin recibir nada que se aguantan al hacer ``what``."""
    return {QUERY: limits.query_seconds, READ: limits.read_seconds, WRITE: limits.write_seconds}[what]


def seconds(limits: Limits) -> float:
    """Cuánto esperar la próxima respuesta: lo de lo que se está haciendo, sin pasarse del máximo."""
    go_on()
    wait = silence(limits, _now.kind)
    return wait if _now.until is None else min(wait, max(_now.until - time.monotonic(), 0.1))


def tell_when_sent(sock: socket.socket) -> socket.socket:
    """Que escribir en ``sock`` espere a que salga lo de antes (:data:`UNSENT_OPTION`). No lo hace más lento."""
    if UNSENT_OPTION:
        sock.setsockopt(*UNSENT_OPTION)
    return sock


class ByKind:
    """Un cliente de una biblioteca que fija la espera al crearlo: uno para cada cosa, hecho cuando hace falta
    (``make(kind)``). Se usa como si fuera uno solo."""

    def __init__(self, make: Callable[[str], object]):
        self._make, self._made = make, {}
        self._lock = threading.Lock()

    def __getattr__(self, name: str):
        return getattr(self._of(_now.kind), name)

    def _of(self, what: str):
        with self._lock:
            if what not in self._made:
                self._made[what] = self._make(what)
            return self._made[what]

    def close(self) -> None:
        with self._lock:
            made, self._made = self._made, {}
        for client in made.values():
            client.close()
