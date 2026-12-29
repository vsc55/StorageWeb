"""Repositorio de las operaciones con archivos que están en marcha (``pending_operations``): su única puerta es
core/files. Una fila se borra al acabar; la que queda es de un servidor que se cortó a mitad."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import touched_sql


def add(conn: Connection, *, action: str, user_id: int, root_key: str, rel: str, new_root_key: str | None,
        new_rel: str | None, incoming_rel: str | None, aside_rel: str | None):
    """Apunta una operación que va a empezar y devuelve su fila."""
    row_id = conn.execute(
        """INSERT INTO pending_operations (action, user_id, root_key, rel, new_root_key, new_rel, incoming_rel,
                                           aside_rel)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (action, user_id, root_key, rel, new_root_key, new_rel, incoming_rel, aside_rel)).lastrowid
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


def delete(conn: Connection, row_id: int) -> None:
    conn.execute("DELETE FROM pending_operations WHERE id = ?", (row_id,))
    conn.commit()
