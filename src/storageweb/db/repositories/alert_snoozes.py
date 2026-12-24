"""Repositorio de los avisos pospuestos por cada administrador (tabla ``alert_snoozes``)."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import created, updated_sql


def active(conn: Connection, user_id: int, now_iso: str) -> dict[str, str]:
    """Los avisos que ``user_id`` tiene pospuestos ahora: clave → hasta cuándo."""
    return {r["key"]: r["snoozed_until"] for r in conn.execute(
        "SELECT key, snoozed_until FROM alert_snoozes WHERE user_id = ? AND snoozed_until > ?", (user_id, now_iso))}


def put(conn: Connection, user_id: int, key: str, until: str) -> None:
    who, (stamp, values) = created(), updated_sql()
    conn.execute(f"INSERT INTO alert_snoozes (user_id, key, snoozed_until, created_by, created_by_id) VALUES (?, ?, ?, ?, ?) "
                 f"ON CONFLICT(user_id, key) DO UPDATE SET snoozed_until = excluded.snoozed_until, {stamp}",
                 (user_id, key, until, who["created_by"], who["created_by_id"], *values))
    conn.commit()


def delete(conn: Connection, user_id: int, key: str) -> bool:
    cur = conn.execute("DELETE FROM alert_snoozes WHERE user_id = ? AND key = ?", (user_id, key))
    conn.commit()
    return cur.rowcount > 0

