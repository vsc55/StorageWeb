"""Copiar una base de datos entera a otro archivo, aunque se esté usando, y saber si una está sana: lo que necesitan las
copias de seguridad (``core/backups``)."""
from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from .connection import integrity_ok, schema_version

READ_SECONDS, WRITE_SECONDS = 30, 60          # lo que se espera a quien la esté usando


class DamagedDatabaseError(Exception):
    """La base de datos no pasa la comprobación de SQLite."""


def copy(source_path: str, target_path: Path, clean: Callable[[sqlite3.Connection], None] | None = None) -> int:
    """Una copia de ``source_path`` tal como está en este momento. ``clean``: lo que se quita de ella. Devuelve la
    versión del esquema; :class:`DamagedDatabaseError` si la copia no está sana."""
    with closing(sqlite3.connect(source_path, timeout=READ_SECONDS)) as source, \
            closing(sqlite3.connect(target_path)) as target:
        source.backup(target)
        if clean is not None:
            clean(target)
        if not integrity_ok(target):
            raise DamagedDatabaseError
        return schema_version(target)


def overwrite(source_path: Path, target_path: Path) -> None:
    """El contenido de una base de datos, en lugar del de otra que se está usando."""
    with closing(sqlite3.connect(source_path)) as source, \
            closing(sqlite3.connect(target_path, timeout=WRITE_SECONDS)) as target:
        source.backup(target)


def is_healthy(path: Path) -> bool:
    """Si la base de datos de ``path`` pasa la comprobación de SQLite."""
    with closing(sqlite3.connect(path)) as conn:
        return integrity_ok(conn)
