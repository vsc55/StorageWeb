"""Repositorio de lo que vale una sola vez (``one_time_values``): su única puerta es core/one_time.py.

Lo que se borra se borra también del espacio libre del archivo (``secure_delete``): una copia de seguridad se lo lleva,
y va con la clave de cifrado."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from sqlite3 import Connection

from ..connection import touched_sql, write_lock


@contextmanager
def _erasing(conn: Connection) -> Iterator[None]:
    before = conn.execute("PRAGMA secure_delete").fetchone()[0]
    conn.execute("PRAGMA secure_delete = 1").fetchone()
    try:
        yield
    finally:
        conn.execute(f"PRAGMA secure_delete = {'FAST' if before == 2 else int(before)}").fetchone()


def put(conn: Connection, *, kind: str, key_hash: str, user_id: int | None, value_enc: str, expires_at: str, now: str,
        most: int, each: int):
    """Guarda uno en lugar del que hubiera con esa clave, que devuelve. Quita los caducados y, si pasan de ``most`` (o
    de ``each`` los de ``user_id``), los más antiguos de su clase."""
    stamp, values = touched_sql()
    with _erasing(conn), write_lock(conn):
        before = get(conn, kind, key_hash)
        conn.execute("DELETE FROM one_time_values WHERE expires_at <= ?", (now,))
        conn.execute(f"""INSERT INTO one_time_values (kind, key_hash, user_id, value_enc, expires_at)
                         VALUES (?, ?, ?, ?, ?)
                         ON CONFLICT (kind, key_hash) DO UPDATE SET user_id = excluded.user_id,
                             value_enc = excluded.value_enc, expires_at = excluded.expires_at, {stamp}""",
                     (kind, key_hash, user_id, value_enc, expires_at, *values))
        oldest = "SELECT id FROM one_time_values WHERE kind = ?{who} ORDER BY id DESC LIMIT -1 OFFSET ?"
        conn.execute(f"DELETE FROM one_time_values WHERE id IN ({oldest.format(who='')})", (kind, most))
        if user_id is not None:
            conn.execute(f"DELETE FROM one_time_values WHERE id IN ({oldest.format(who=' AND user_id = ?')})",
                         (kind, user_id, each))
        conn.commit()
    return before


def mark(conn: Connection, kind: str, key_hash: str, expires_at: str, now: str) -> bool:
    """Apunta que se ha usado. ``False`` si ya lo estaba: de varios a la vez, solo uno recibe ``True``."""
    with _erasing(conn), write_lock(conn):
        conn.execute("DELETE FROM one_time_values WHERE expires_at <= ? AND NOT (kind = ? AND key_hash = ?)",
                     (now, kind, key_hash))
        first = conn.execute("""INSERT INTO one_time_values (kind, key_hash, expires_at) VALUES (?, ?, ?)
                                ON CONFLICT (kind, key_hash) DO NOTHING""", (kind, key_hash, expires_at)).rowcount == 1
        conn.commit()
    return first


def get(conn: Connection, kind: str, key_hash: str):
    return conn.execute("SELECT * FROM one_time_values WHERE kind = ? AND key_hash = ?", (kind, key_hash)).fetchone()


def take(conn: Connection, kind: str, key_hash: str):
    """La saca: la fila, que ya no está, o ``None``. De varios a la vez, solo uno se la lleva."""
    with _erasing(conn):
        row = conn.execute("DELETE FROM one_time_values WHERE kind = ? AND key_hash = ? RETURNING *",
                           (kind, key_hash)).fetchone()
        conn.commit()
    return row


def of_user(conn: Connection, kind: str, user_id: int, now: str) -> list:
    """Las que siguen valiendo de esa persona, de la más nueva a la más antigua."""
    return conn.execute("""SELECT * FROM one_time_values WHERE kind = ? AND user_id = ? AND expires_at > ?
                           ORDER BY id DESC""", (kind, user_id, now)).fetchall()


def delete_expired(conn: Connection, now: str) -> int:
    with _erasing(conn):
        gone = conn.execute("DELETE FROM one_time_values WHERE expires_at <= ?", (now,)).rowcount
        conn.commit()
    return gone


def delete_all(conn: Connection) -> None:
    with _erasing(conn):
        conn.execute("DELETE FROM one_time_values")
        conn.commit()


def is_there(conn: Connection) -> bool:
    """Si la base de datos ya tiene la tabla (una copia se puede hacer antes de actualizarla)."""
    found = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'one_time_values'").fetchone()
    return found is not None


def count(conn: Connection, kind: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM one_time_values WHERE kind = ?", (kind,)).fetchone()[0]
