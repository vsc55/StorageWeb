"""Repositorio de los avisos pospuestos por cada administrador (tabla ``alert_snoozes``, migración 016)."""
from __future__ import annotations

from sqlite3 import Connection


def active(conn: Connection, user_id: int, now: str) -> dict[str, str]:
    """Los avisos que ``user_id`` tiene pospuestos ahora: clave → hasta cuándo."""
    return {r["key"]: r["until"] for r in conn.execute(
        "SELECT key, until FROM alert_snoozes WHERE user_id = ? AND until > ?", (user_id, now))}


def put(conn: Connection, user_id: int, key: str, until: str) -> None:
    conn.execute("INSERT INTO alert_snoozes (user_id, key, until) VALUES (?, ?, ?) "
                 "ON CONFLICT(user_id, key) DO UPDATE SET until = excluded.until", (user_id, key, until))
    conn.commit()


def delete(conn: Connection, user_id: int, key: str) -> bool:
    cur = conn.execute("DELETE FROM alert_snoozes WHERE user_id = ? AND key = ?", (user_id, key))
    conn.commit()
    return cur.rowcount > 0

