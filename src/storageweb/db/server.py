"""Lo que tienen en común las conexiones con un servidor de base de datos (``postgresql.py`` y ``mysql.py``, ADR 0026).
Se usan igual que la de SQLite: las mismas funciones, las mismas filas y los mismos errores.

- **Transacciones:** como en ``sqlite3``, una lectura no abre ninguna y la primera escritura sí. Así, una petición que
  solo lee no deja nada abierto en el servidor.
- **Errores:** si la orden que falla era la primera, la transacción se deshace sola. Si no, depende del motor.
- **Bloqueos:** SQLite para a todos los que escriben. Aquí ``write_lock`` para solo a quien pide el mismo."""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager

from .. import metrics
from .connection import FinderConnection, finder_path, open_finder

CONNECT_SECONDS = 10
ROWS_AT_ONCE = 2000                  # cuántas filas se traen en cada viaje al leer una tabla entera
OWN_TABLES = ("schema_version", "named_locks")       # las que lleva cada motor para lo suyo, y SQLite no tiene
_WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE")


class OldServerError(sqlite3.OperationalError):
    """El servidor es más antiguo que lo que sirve."""


class ServerConnection:
    """Una conexión con el servidor de ``url``, y la del índice de Buscar, que sigue siendo un archivo de SQLite. Cada
    motor pone lo que falta."""

    engine = ""
    file = "main"
    finder_class: type[FinderConnection] = FinderConnection

    def __init__(self, url: str):
        self.db_path = url
        # Se le dice cada consulta: qué, con qué valores y desde cuándo
        self.note: Callable[[str, object, float], None] | None = None
        self.came_from: tuple = ()
        self._finder: FinderConnection | None = None
        self._trace: Callable[[str], object] | None = None

    # ---- lo que hace cada motor a su manera

    in_transaction: bool

    def _errors(self) -> AbstractContextManager[None]:
        """Dentro, los errores de su biblioteca salen con los nombres de ``db/types.py``."""
        raise NotImplementedError

    def _begin(self, lock: str) -> None:
        """Abre la transacción, si no lo está, y espera al bloqueo ``lock`` si lo hay. Si falla, no deja abierta la que
        ha abierto."""
        raise NotImplementedError

    def _is_broken(self) -> bool:
        """Si la transacción ha perdido algo y ya no puede guardarse."""
        raise NotImplementedError

    def _end(self, saving: bool) -> None:
        """``COMMIT`` o ``ROLLBACK``."""
        raise NotImplementedError

    def _close(self) -> None:
        raise NotImplementedError

    def is_alive(self) -> bool:
        """Si el servidor sigue al otro lado, sin preguntárselo: si se ha ido, hay algo que leer y es su adiós."""
        raise NotImplementedError

    def frozen(self) -> AbstractContextManager[None]:
        """Lo que se lee dentro es de un mismo momento."""
        raise NotImplementedError

    def read_rows(self, table: str, columns: list[str]) -> Iterator[tuple]:
        """Las filas de una tabla, sin traerlas todas a la memoria. Dentro de :meth:`frozen`."""
        raise NotImplementedError

    def replace_rows(self, tables: Iterable[tuple[str, list[str], Iterable[tuple]]]) -> None:
        """Vacía la base de datos y la llena con ``tables`` (tabla, columnas y filas): todo o nada."""
        raise NotImplementedError

    # ---- consultas

    def _run(self, sql: str, values, call: Callable, times: int = 1):
        """Ejecuta ``call`` y, antes, abre la transacción si ``sql`` escribe."""
        for _ in range(times if self._trace is not None else 0):
            self._trace(sql)
        opened = not self.in_transaction and sql.lstrip()[:7].rstrip().upper() in _WRITES
        if opened:
            self.begin_to_write()
        started = time.perf_counter()
        try:
            with self._errors():
                return call()
        except sqlite3.Error:
            if opened and self.in_transaction:
                self._end(False)
            raise
        finally:
            if self.note is not None:
                self.note(sql, values, started)

    def set_trace_callback(self, trace: Callable[[str], object] | None) -> None:
        """A ``trace`` se le dice cada consulta, como en ``sqlite3`` (aquí, sin sus valores)."""
        self._trace = trace

    # ---- transacciones

    def begin_to_write(self, lock: str = "") -> None:
        """Empieza a escribir. Con ``lock``, y nadie más con el mismo hasta el ``commit``: ``BusyDatabaseError`` si no
        llega el turno."""
        started = time.perf_counter()
        try:
            self._begin(lock)
        finally:
            if lock:
                metrics.inc("storageweb_db_wait_seconds_sum", time.perf_counter() - started, file=self.file)
                metrics.inc("storageweb_db_wait_seconds_count", file=self.file)

    def commit(self) -> None:
        """Si algo de la transacción se ha perdido, no se guarda nada y falla."""
        if self._is_broken():
            self.rollback()
            raise sqlite3.OperationalError("nothing was saved: a statement of this transaction had failed")
        if self._trace is not None and self.in_transaction:
            self._trace("COMMIT")
        self._end(True)
        if self._finder is not None:
            self._finder.commit()

    def rollback(self) -> None:
        self._end(False)
        if self._finder is not None:
            self._finder.rollback()

    # ---- el índice de Buscar

    def finder(self, *, writing: bool = False) -> FinderConnection:
        """La conexión con el índice. Para escribir (``writing``), antes que en la base de datos, como en SQLite: el
        archivo lo escribe uno solo cada vez, y dos se esperarían la una a la otra."""
        if self._finder is None:
            self._finder = open_finder(finder_path(self.db_path), self.finder_class, True)
        if writing and self.in_transaction and not self._finder.in_transaction:
            raise RuntimeError("Se escribe primero en el índice de Buscar y después en la base de datos")
        return self._finder

    def opened(self) -> list:
        return [self] if self._finder is None else [self, self._finder]

    def close_finder(self) -> None:
        if self._finder is not None:
            self._finder.close()
            self._finder = None

    def close(self) -> None:
        self.close_finder()
        self._close()
