"""Pasar todas las filas de una base de datos a otra de otro motor. El esquema es el mismo en todos (``schema.py``), así
que las copias de seguridad de un servidor son un archivo de SQLite como las demás, y una copia hecha con un motor se
puede restaurar en otro (``copies.py``)."""
from __future__ import annotations

from collections.abc import Iterator
from itertools import islice
from pathlib import Path

from .connection import StorageConnection, connect, migrate, much_memory, table_names
from .postgresql import PostgresConnection

# De quién son las filas de las demás tablas: van antes. ``trash_usage``, que se llena sola con ``trash_items``, después
FIRST = ("users", "groups", "shares", "locations", "trash_items")
BATCH = 2000


def ordered_tables(conn) -> list[str]:
    names = table_names(conn)
    return [name for name in FIRST if name in names] + [name for name in names if name not in FIRST]


def _columns(conn: StorageConnection, table: str) -> list[str]:
    return [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]


def save_to_file(server: PostgresConnection, path: Path) -> None:
    """Las filas del servidor, como estaban en un mismo momento aunque alguien siga escribiendo, en un archivo nuevo."""
    target = connect(str(path))
    try:
        migrate(target)
        target.execute("PRAGMA foreign_keys=OFF")
        with server.frozen(), much_memory(target):
            for table in ordered_tables(target):
                names = _columns(target, table)
                target.execute(f"DELETE FROM {table}")       # lo de las migraciones y lo que cuentan los disparadores
                into = f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})"
                rows = server.read_rows(table, names)
                while batch := list(islice(rows, BATCH)):
                    target.executemany(into, batch)
        target.commit()
        target.execute("PRAGMA journal_mode=DELETE")         # todo en un solo archivo
    finally:
        target.close()


def load_from_file(path: Path, server: PostgresConnection) -> None:
    """Las filas del archivo, en lugar de las que haya en el servidor: todas o ninguna. Quien esté leyendo espera."""
    source = connect(str(path))
    try:
        migrate(source)

        def rows() -> Iterator[tuple[str, list[str], Iterator]]:
            for table in ordered_tables(source):
                names = _columns(source, table)
                yield table, names, (tuple(row) for row in source.execute(f"SELECT {', '.join(names)} FROM {table}"))
        server.replace_rows(rows())
    finally:
        source.close()
