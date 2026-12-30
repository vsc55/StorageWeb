"""Repositorio de las operaciones con archivos que están en marcha (``pending_operations``): su única puerta es
core/files. Una fila se borra al acabar; la que queda es de un servidor que se cortó a mitad."""
from __future__ import annotations

from ..types import Connection
from ..connection import touched_sql
from ..sql import inside, insert


def add(conn: Connection, *, action: str, user_id: int, root_key: str, rel: str, new_root_key: str | None,
        new_rel: str | None, incoming_rel: str | None, aside_rel: str | None, place_key: str,
        new_place_key: str | None):
    """Apunta una operación que va a empezar y devuelve su fila."""
    row_id = insert(
        conn,
        """INSERT INTO pending_operations (action, user_id, root_key, rel, new_root_key, new_rel, incoming_rel,
                                           aside_rel, place_key, new_place_key)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (action, user_id, root_key, rel, new_root_key, new_rel, incoming_rel, aside_rel, place_key,
         new_place_key))
    conn.commit()
    return conn.execute("SELECT * FROM pending_operations WHERE id = ?", (row_id,)).fetchone()


def touch(conn: Connection, row_ids: list[int]) -> None:
    """Siguen en marcha."""
    stamp, values = touched_sql()
    conn.executemany(f"UPDATE pending_operations SET {stamp} WHERE id = ?", [(*values, i) for i in row_ids])
    conn.commit()


def abandoned(conn: Connection, before: str) -> list:
    """Las que nadie renueva desde ``before``, de la más antigua a la más nueva."""
    return conn.execute("SELECT * FROM pending_operations WHERE COALESCE(updated_at, created_at) < ? ORDER BY id",
                        (before,)).fetchall()


def touching(conn: Connection, key: str, above: list[str]) -> bool:
    """Si hay alguna en marcha sobre ``key``, algo de dentro o una carpeta de encima (``above``)."""
    marks = ", ".join("?" * (len(above) + 1))
    where, args = [], []
    for column in ("place_key", "new_place_key"):
        within, paths = inside(column, key)
        where.append(f"{column} IN ({marks}) OR {within}")
        args += [key, *above, *paths]
    return conn.execute(f"SELECT 1 FROM pending_operations WHERE {' OR '.join(where)} LIMIT 1",
                        args).fetchone() is not None


def delete(conn: Connection, row_id: int) -> None:
    conn.execute("DELETE FROM pending_operations WHERE id = ?", (row_id,))
    conn.commit()
