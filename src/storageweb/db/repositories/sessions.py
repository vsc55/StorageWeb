"""Repositorio de sesiones iniciadas (tabla ``sessions``). Abrir o cerrar una pone al día *Sesiones y tokens*
(``changes.SESSIONS``); usarla (:func:`touch`, cada minuto) no."""
from __future__ import annotations

from sqlite3 import Connection

from ... import changes
from ..connection import created, now_iso, updated_sql


def create(conn: Connection, session_id: str, user_id: int, ip: str | None, user_agent: str | None,
           provider_sid: str | None = None) -> None:
    now = now_iso()
    conn.execute("INSERT INTO sessions (id, user_id, created_at, last_seen_at, ip, user_agent, provider_sid, created_by, "
                 "created_by_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (session_id, user_id, now, now, ip or None, (user_agent or "")[:300] or None, provider_sid or None,
                  *created().values()))
    conn.commit()
    changes.bump(changes.SESSIONS)


def delete_by_provider_sid(conn: Connection, source: str, provider_sid: str) -> list:
    """Cierra las sesiones iniciadas con esa sesión del proveedor. Devuelve los usuarios afectados."""
    rows = conn.execute("""SELECT DISTINCT u.* FROM sessions s JOIN users u ON u.id = s.user_id
                           WHERE s.provider_sid = ? AND u.source = ?""", (provider_sid, source)).fetchall()
    conn.execute("DELETE FROM sessions WHERE provider_sid = ? AND user_id IN (SELECT id FROM users WHERE source = ?)",
                 (provider_sid, source))
    conn.commit()
    if rows:
        changes.bump(changes.SESSIONS)
    return rows


def get(conn: Connection, session_id: str):
    return conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()


def touch(conn: Connection, session_id: str, ip: str | None) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE sessions SET last_seen_at = ?, ip = ?, {stamp} WHERE id = ?", (now_iso(), ip, *values, session_id))
    conn.commit()


def _deleted(conn: Connection, cur) -> int:
    """Guarda un borrado y, si se fue alguna, pone al día la página abierta. Cuántas."""
    conn.commit()
    if cur.rowcount:
        changes.bump(changes.SESSIONS)
    return cur.rowcount


def delete(conn: Connection, session_id: str) -> None:
    _deleted(conn, conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,)))


def delete_for_user(conn: Connection, user_id: int, keep_session_id: str | None = None) -> int:
    return _deleted(conn, conn.execute("DELETE FROM sessions WHERE user_id = ? AND id != ?",
                                       (user_id, keep_session_id or "")))


def delete_all(conn: Connection) -> int:
    return _deleted(conn, conn.execute("DELETE FROM sessions"))


def delete_idle(conn: Connection, before: str, started_before: str | None = None) -> int:
    """Borra las sesiones sin actividad desde ``before`` y, con ``started_before``, las iniciadas antes de eso
    (``session.max_hours``)."""
    return _deleted(conn, conn.execute("DELETE FROM sessions WHERE last_seen_at < ? OR created_at < ?",
                                       (before, started_before or "")))


def list_all(conn: Connection, user_id: int | None = None) -> list:
    sql = """SELECT s.*, u.username, u.display_name, u.source, u.role, u.enabled, u.uid AS user_uid FROM sessions s
             JOIN users u ON u.id = s.user_id"""
    params: tuple = ()
    if user_id is not None:
        sql += " WHERE s.user_id = ?"
        params = (user_id,)
    return conn.execute(sql + " ORDER BY s.last_seen_at DESC", params).fetchall()


def count_for_user(conn: Connection, user_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ?", (user_id,)).fetchone()[0]


def count(conn: Connection) -> int:
    """Cuántas sesiones abiertas hay (todas)."""
    return conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]


def count_people_since(conn: Connection, since: str) -> int:
    """Cuántas personas han usado alguna de sus sesiones desde ``since``."""
    return conn.execute("SELECT COUNT(DISTINCT user_id) FROM sessions WHERE last_seen_at >= ?", (since,)).fetchone()[0]
