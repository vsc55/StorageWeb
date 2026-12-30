"""Copiar una base de datos entera a otro archivo, aunque se esté usando, y saber si una está sana: lo que necesitan las
copias de seguridad (``core/backups``). La copia es siempre un archivo de SQLite, también la de un servidor
(``transfer.py``)."""
from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable
from contextlib import closing, nullcontext
from pathlib import Path

from ..databases import SQLITE, engine_of
from .connection import StorageConnection, connect, integrity_ok, schema_version, table_names

READ_SECONDS, WRITE_SECONDS = 30, 60          # lo que se espera a quien la esté usando


class DamagedDatabaseError(Exception):
    """La base de datos no pasa la comprobación de SQLite."""


def copy(source_path: str, target_path: Path, clean: Callable[[sqlite3.Connection], None] | None = None) -> int:
    """Una copia de ``source_path`` tal como está en este momento. ``clean``: lo que se quita de ella. Devuelve la
    versión del esquema; :class:`DamagedDatabaseError` si la copia no está sana."""
    if engine_of(source_path) != SQLITE:
        from . import transfer  # noqa: PLC0415 (carga la biblioteca de PostgreSQL)
        with closing(connect(source_path)) as server:
            transfer.save_to_file(server, target_path)
    else:
        with closing(sqlite3.connect(source_path, timeout=READ_SECONDS)) as source, \
                closing(sqlite3.connect(target_path)) as target:
            source.backup(target)
    with closing(sqlite3.connect(target_path, factory=StorageConnection)) as target:
        if clean is not None:
            clean(target)
        if not integrity_ok(target):
            raise DamagedDatabaseError
        return schema_version(target)


def overwrite(source_path: Path, target_path: str) -> None:
    """El contenido de una base de datos, en lugar del de otra que se está usando."""
    if engine_of(target_path) != SQLITE:
        from . import transfer  # noqa: PLC0415 (carga la biblioteca de PostgreSQL)
        with closing(connect(target_path)) as server:
            transfer.load_from_file(source_path, server)
        return
    with closing(sqlite3.connect(source_path)) as source, \
            closing(sqlite3.connect(target_path, timeout=WRITE_SECONDS)) as target:
        source.backup(target)


def different_tables(path: Path, database: str) -> list[str]:
    """Las tablas de ``database`` que no tienen las mismas filas que las del archivo ``path``, en el orden que sea."""
    with closing(connect(str(path))) as one, closing(connect(database)) as other:
        columns = {name: [row["name"] for row in one.execute(f"PRAGMA table_info({name})")]
                   for name in table_names(one)}
        return [name for name, mine in columns.items() if _sum_of(one, name, mine) != _sum_of(other, name, mine)]


def _sum_of(conn: StorageConnection, table: str, columns: list[str]) -> tuple[int, int]:
    """Cuántas filas tiene y la suma de la huella de cada una."""
    count = total = 0
    with conn.frozen() if conn.engine != SQLITE else nullcontext():
        rows = (conn.read_rows(table, columns) if conn.engine != SQLITE
                else conn.execute(f"SELECT {', '.join(columns)} FROM {table}"))
        for row in rows:
            count += 1
            total += int.from_bytes(hashlib.blake2b(repr(tuple(row)).encode(), digest_size=16).digest())
    return count, total


def is_healthy(path: Path) -> bool:
    """Si la base de datos de ``path`` pasa la comprobación de SQLite."""
    with closing(sqlite3.connect(path)) as conn:
        return integrity_ok(conn)
