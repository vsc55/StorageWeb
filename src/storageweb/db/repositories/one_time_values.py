"""Repositorio de lo que vale una sola vez (``one_time_values``): su única puerta es core/one_time.py.

Lo que se borra se borra también del espacio libre del archivo (``secure_delete``): una copia de seguridad se lo lleva,
y va con la clave de cifrado."""
from __future__ import annotations

from ..types import Connection
from ..connection import erasing, touched_sql, write_lock


def put(conn: Connection, *, kind: str, key_hash: str, user_id: int | None, value_enc: str, expires_at: str, now: str,
        most: int, each: int):
    """Guarda uno en lugar del que hubiera con esa clave, que devuelve. Quita los caducados y, si pasan de ``most`` (o
    de ``each`` los de ``user_id``), los más antiguos de su clase."""
    stamp, values = touched_sql()
    with erasing(conn), write_lock(conn, "one_time_values"):
        before = get(conn, kind, key_hash)
        conn.execute("DELETE FROM one_time_values WHERE expires_at <= ?", (now,))
        conn.execute(f"""INSERT INTO one_time_values (kind, key_hash, user_id, value_enc, expires_at)
                         VALUES (?, ?, ?, ?, ?)
                         ON CONFLICT (kind, key_hash) DO UPDATE SET user_id = excluded.user_id,
                             value_enc = excluded.value_enc, expires_at = excluded.expires_at, {stamp}""",
                     (kind, key_hash, user_id, value_enc, expires_at, *values))
        _keep_last(conn, "kind = ?", (kind,), most)
        if user_id is not None:
            _keep_last(conn, "kind = ? AND user_id = ?", (kind, user_id), each)
        conn.commit()
    return before


def _keep_last(conn: Connection, which: str, args: tuple, most: int) -> None:
    """De las que cumplen ``which``, solo las ``most`` últimas."""
    conn.execute(f"""DELETE FROM one_time_values WHERE {which} AND id <= (
                         SELECT id FROM (SELECT id FROM one_time_values WHERE {which}
                                         ORDER BY id DESC LIMIT 1 OFFSET ?) next)""",
                 (*args, *args, most))


def mark(conn: Connection, kind: str, key_hash: str, expires_at: str, now: str) -> bool:
    """Apunta que se ha usado. ``False`` si ya lo estaba: de varios a la vez, solo uno recibe ``True``."""
    with erasing(conn), write_lock(conn, "one_time_values"):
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
    with erasing(conn), write_lock(conn, "one_time_values"):
        row = get(conn, kind, key_hash)
        if row is not None:
            conn.execute("DELETE FROM one_time_values WHERE id = ?", (row["id"],))
        conn.commit()
    return row


def of_user(conn: Connection, kind: str, user_id: int, now: str) -> list:
    """Las que siguen valiendo de esa persona, de la más nueva a la más antigua."""
    return conn.execute("""SELECT * FROM one_time_values WHERE kind = ? AND user_id = ? AND expires_at > ?
                           ORDER BY id DESC""", (kind, user_id, now)).fetchall()


def delete_expired(conn: Connection, now: str) -> int:
    with erasing(conn):
        gone = conn.execute("DELETE FROM one_time_values WHERE expires_at <= ?", (now,)).rowcount
        conn.commit()
    return gone


def delete_all(conn: Connection) -> None:
    with erasing(conn):
        conn.execute("DELETE FROM one_time_values")
        conn.commit()


def count(conn: Connection, kind: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM one_time_values WHERE kind = ?", (kind,)).fetchone()[0]
