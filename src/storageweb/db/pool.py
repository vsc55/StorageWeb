"""Las conexiones con la base de datos que se quedan abiertas de una petición para la siguiente. Abrir una cuesta unos
5 ms (el archivo, el esquema y, al cerrar la última, vaciar el diario); reutilizarla, dos décimas.

Una conexión la usa una sola petición a la vez, y vuelve como recién abierta: lo que se dejó sin confirmar se deshace, y
si queda una consulta a medias se cierra (seguiría viendo los datos de entonces)."""
from __future__ import annotations

import os
import sqlite3
import threading

from ..databases import SQLITE, engine_of
from .connection import StorageConnection, connect, is_free


class Pool:
    """Las de una base de datos: hasta ``size`` esperando (las que se usan a la vez no tienen tope aquí)."""

    def __init__(self, path: str, size: int):
        self.path, self.size = path, size
        self._lock = threading.Lock()
        self._idle: list[StorageConnection] = []
        self._round = 0                  # sube al vaciarlo: las que estaban en uso ya no vuelven

    def _place(self) -> tuple:
        """De qué archivo son las de ahora: si lo cambian por otro, las de antes seguirían leyendo el viejo."""
        if engine_of(self.path) != SQLITE:
            return self._round, self.path
        stat = os.stat(self.path)
        return self._round, stat.st_dev, stat.st_ino

    def take(self, factory: type[StorageConnection] | None = None) -> StorageConnection:
        """Una conexión para quien la pide, hasta :meth:`give_back`. ``factory``: su clase (``connection.connect``)."""
        factory = factory or StorageConnection
        while True:
            with self._lock:
                conn = self._idle.pop() if self._idle else None
            if conn is None:
                break
            usable = type(conn) is factory if conn.engine == SQLITE else conn.is_alive()
            if usable and conn.came_from == self._place():
                conn.note = factory.note
                return conn
            conn.close()
        conn = connect(self.path, factory, any_thread=True)      # cada petición, en su hilo
        conn.came_from = self._place()
        return conn

    def give_back(self, conn: StorageConnection) -> None:
        """Ya no se usa: se queda para otra petición o se cierra."""
        try:
            conn.rollback()
            keep = all(is_free(each) for each in conn.opened() if each.engine == SQLITE)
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
