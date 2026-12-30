"""Repositorio de subidas por partes en curso."""
from __future__ import annotations

from ..connection import created, now_iso, updated_sql
from ..types import Connection
from ...clock import iso_ago


def create(conn: Connection, *, upload_id: str, user_id: int, root_key: str, dir_rel: str,
           staging_dir: str, name: str, size: int) -> None:
    now = now_iso()
    conn.execute(
        """INSERT INTO uploads (id, user_id, root_key, dir_rel, staging_dir, name, size, created_at, updated_at, created_by,
                                created_by_id, updated_by, updated_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (upload_id, user_id, root_key, dir_rel, staging_dir, name, size, now, now, *created().values(),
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


def list_for_user(conn: Connection, user_id: int) -> list:
    """Las subidas a medias de una persona."""
    return conn.execute("SELECT * FROM uploads WHERE user_id = ?", (user_id,)).fetchall()


def waiting(conn: Connection, root_key: str, user_id: int, others_since: str | None) -> int:
    """Lo que suman las subidas a medias de una carpeta: las de esa persona y, con ``others_since``, las de las demás
    que han avanzado desde entonces."""
    others, args = (" OR updated_at >= ?", (others_since,)) if others_since else ("", ())
    return conn.execute(f"SELECT COALESCE(SUM(size), 0) FROM uploads WHERE root_key = ? AND (user_id = ?{others})",
                        (root_key, user_id, *args)).fetchone()[0]


def list_all(conn: Connection) -> list:
    """Las subidas a medias de todos (*Sistema → Archivos*), la que lleva más sin avanzar primero."""
    return conn.execute("SELECT * FROM uploads ORDER BY updated_at").fetchall()

