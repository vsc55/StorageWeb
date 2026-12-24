"""Repositorio de subidas por partes en curso."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import created, now_iso, updated_sql
from ...clock import iso_ago


def create(conn: Connection, *, upload_id: str, user_id: int, root_key: str, dir_rel: str,
           staging_dir: str, filename: str, size: int) -> None:
    now = now_iso()
    conn.execute(
        """INSERT INTO uploads (id, user_id, root_key, dir_rel, staging_dir, filename, size, created_at, updated_at, created_by,
                                created_by_id, updated_by, updated_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (upload_id, user_id, root_key, dir_rel, staging_dir, filename, size, now, now, *created().values(),
         *created().values()),
    )
    conn.commit()


def get(conn: Connection, upload_id: str):
    return conn.execute("SELECT * FROM uploads WHERE id = ?", (upload_id,)).fetchone()


def touch(conn: Connection, upload_id: str) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE uploads SET {stamp} WHERE id = ?", (*values, upload_id))
    conn.commit()


def delete(conn: Connection, upload_id: str) -> None:
    conn.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
    conn.commit()


def stale(conn: Connection, max_age_hours: int) -> list:
    limit = iso_ago(hours=max_age_hours)
    return conn.execute("SELECT * FROM uploads WHERE updated_at < ?", (limit,)).fetchall()


def of_user(conn: Connection, user_id: int) -> list:
    """Las subidas a medias de una persona."""
    return conn.execute("SELECT * FROM uploads WHERE user_id = ?", (user_id,)).fetchall()


def everyone(conn: Connection) -> list:
    """Las subidas a medias de todos (*Sistema → Archivos*), la que lleva más sin avanzar primero."""
    return conn.execute("SELECT * FROM uploads ORDER BY updated_at").fetchall()

