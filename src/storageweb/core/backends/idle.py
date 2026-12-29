"""Las conexiones ya abiertas de una ubicación que no está usando nadie, para la operación siguiente: en FTP y WebDAV,
abrir una cuesta más que usarla (la contraseña, el cifrado…).

Son de **un** cliente, y un cliente es de una ubicación con sus datos: nunca pasan a otra. Se coge una de estas antes de
abrir otra, así que nunca hay más que las que se han usado a la vez.
"""
from __future__ import annotations

import selectors
import threading
import time
from collections.abc import Callable, Hashable
from typing import NamedTuple

IDLE_SECONDS = 20        # menos de lo que tarda un servidor o un cortafuegos en olvidarse de ella
MOST_IDLE = 8


class _Kept(NamedTuple):
    key: Hashable
    conn: object
    since: float


def _quiet(sock) -> bool:
    """Si en ``sock`` no hay nada esperando. Lo que llega sin haber preguntado es que el servidor se ha despedido."""
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(sock, selectors.EVENT_READ)
            return not selector.select(0)
    except (OSError, ValueError):
        return False


class IdleConnections:
    """``hang_up(conn)`` cierra una sin esperar a nadie; ``conn.sock`` es su conexión de red. ``key``: a dónde lleva y
    con qué certificados se comprobó; solo sirve para lo mismo."""

    def __init__(self, hang_up: Callable[[object], object]):
        self._hang_up = hang_up
        self._lock = threading.Lock()
        self._kept: list[_Kept] = []
        self._timer: threading.Timer | None = None

    def take(self, key: Hashable = None) -> tuple[object, float] | None:
        """La última que se dejó, si sigue viva, y los segundos que lleva parada. ``None``: hay que abrir una."""
        while True:
            with self._lock:
                self._drop_old()
                found = next((each for each in reversed(self._kept) if each.key == key), None)
                if found is None:
                    return None
                self._kept.remove(found)
            if _quiet(found.conn.sock):
                return found.conn, time.monotonic() - found.since
            self._hang_up(found.conn)

    def give(self, conn, key: Hashable = None) -> None:
        """Se ha acabado con ``conn``, y está como para seguir."""
        with self._lock:
            keep = len(self._kept) < MOST_IDLE
            if keep:
                self._kept.append(_Kept(key, conn, time.monotonic()))
                if self._timer is None:
                    self._later()
        if not keep:
            self._hang_up(conn)

    def close(self) -> None:
        """Cierra las que no usa nadie: ya no hacen falta, o una ha fallado y las demás estarán igual."""
        with self._lock:
            kept, self._kept = self._kept, []
        for each in kept:
            self._hang_up(each.conn)

    def _drop_old(self) -> None:
        limit = time.monotonic() - IDLE_SECONDS
        old = [each for each in self._kept if each.since <= limit]
        self._kept = [each for each in self._kept if each.since > limit]
        for each in old:
            self._hang_up(each.conn)

    def _later(self) -> None:
        """Aunque nadie vuelva a usar la ubicación, no se queda ninguna abierta."""
        self._timer = threading.Timer(IDLE_SECONDS, self._tick)
        self._timer.daemon = True
        self._timer.start()

    def _tick(self) -> None:
        with self._lock:
            self._drop_old()
            self._timer = None
            if self._kept:
                self._later()
