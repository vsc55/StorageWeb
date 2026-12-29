"""Las conexiones con la base de datos que se quedan abiertas de una petición para la siguiente. Abrir una cuesta unos
5 ms (el archivo, el esquema y, al cerrar la última, vaciar el diario); reutilizarla, dos décimas.

Una conexión la usa una sola petición a la vez, y vuelve como recién abierta: lo que se dejó sin confirmar se deshace, y
si queda una consulta a medias se cierra (seguiría viendo los datos de entonces)."""
from __future__ import annotations

import os
import sqlite3
import threading

from .connection import connect


class PooledConnection(sqlite3.Connection):
    """La clase de serie: una de Python, para poder apuntar en ella ``came_from``."""


def _nothing() -> None:
    """La función ``sw_free`` de SQL: no hace nada (:func:`_is_free`)."""


def _is_free(conn: sqlite3.Connection) -> bool:
    """Si no tiene ninguna consulta a medias. SQLite no lo dice, pero se niega a cambiar una función mientras la haya."""
    try:
        conn.create_function("sw_free", 0, _nothing)
        return True
    except sqlite3.Error:
        return False


class Pool:
    """Las de una base de datos: hasta ``size`` esperando (las que se usan a la vez no tienen tope aquí)."""

    def __init__(self, path: str, size: int):
        self.path, self.size = path, size
        self._lock = threading.Lock()
        self._idle: list[sqlite3.Connection] = []
        self._round = 0                  # sube al vaciarlo: las que estaban en uso ya no vuelven

    def _place(self) -> tuple:
        """De qué archivo son las de ahora: si lo cambian por otro, las de antes seguirían leyendo el viejo."""
        stat = os.stat(self.path)
        return self._round, stat.st_dev, stat.st_ino

    def take(self, factory: type[sqlite3.Connection] | None = None) -> sqlite3.Connection:
        """Una conexión para quien la pide, hasta :meth:`give_back`. ``factory``: su clase (``connection.connect``)."""
        factory = factory or PooledConnection
        while True:
            with self._lock:
                conn = self._idle.pop() if self._idle else None
            if conn is None:
                break
            if type(conn) is factory and conn.came_from == self._place():
                return conn
            conn.close()
        conn = connect(self.path, factory, any_thread=True)      # cada petición, en su hilo
        conn.came_from = self._place()
        _is_free(conn)                                           # la primera vez solo la crea
        return conn

    def give_back(self, conn: sqlite3.Connection) -> None:
        """Ya no se usa: se queda para otra petición o se cierra."""
        try:
            if conn.in_transaction:
                conn.rollback()
            keep = _is_free(conn)
        except sqlite3.Error:
            keep = False
        with self._lock:
            keep = keep and conn.came_from[0] == self._round and len(self._idle) < self.size
            if keep:
                self._idle.append(conn)
        if not keep:
            conn.close()

    def clear(self) -> None:
        """Cierra las que esperan; las que están en uso se cerrarán al devolverlas."""
        with self._lock:
            self._round += 1
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()
