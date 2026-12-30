"""Repositorio de los tokens de API por recoger: los que un administrador deja preparados para una persona (migración 004). La
fila no lleva ningún secreto: se genera al recogerlo, y entonces la fila se borra."""
from __future__ import annotations

from ..sql import insert
from ..types import Connection
from ..connection import created, now_iso

_SELECT = """SELECT o.id, o.user_id, u.uid AS user_uid, u.username, u.display_name, u.role, u.enabled, o.label, o.scope, o.expires_at,
                    o.expiry_locked, o.note, o.collect_until, o.created_at, o.created_by, o.created_by_id, o.updated_at, o.updated_by,
                    o.updated_by_id
             FROM api_token_offers o JOIN users u ON u.id = o.user_id"""


def create(conn: Connection, *, user_id: int, label: str, scope: str, expires_at: str | None, expiry_locked: bool, note: str | None,
           collect_until: str) -> int:
    row_id = insert(
        conn,
        """INSERT INTO api_token_offers (user_id, label, scope, expires_at, expiry_locked, note, collect_until, created_at, created_by,
                                         created_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (user_id, label, scope, expires_at, int(expiry_locked), note or None, collect_until, now_iso(), *created().values()))
    conn.commit()
    return row_id


def get_by_id(conn: Connection, offer_id: int):
    """Uno, con su persona."""
    return conn.execute(f"{_SELECT} WHERE o.id = ?", (offer_id,)).fetchone()


def list_waiting(conn: Connection, now: str, user_id: int | None = None) -> list:
    """Los que se pueden recoger en ``now``, el más nuevo primero: los de todos o los de una persona."""
    mine, values = (" AND o.user_id = ?", (user_id,)) if user_id is not None else ("", ())
    return conn.execute(f"{_SELECT} WHERE o.collect_until > ?{mine} ORDER BY o.created_at DESC, o.id DESC", (now, *values)).fetchall()


def list_late(conn: Connection, now: str) -> list:
    """Los que nadie recogió a tiempo."""
    return conn.execute(f"{_SELECT} WHERE o.collect_until <= ? ORDER BY o.id", (now,)).fetchall()


def delete(conn: Connection, offer_id: int) -> bool:
    """``False`` si ya no estaba: dos peticiones a la vez no lo recogen dos veces."""
    cur = conn.execute("DELETE FROM api_token_offers WHERE id = ?", (offer_id,))
    conn.commit()
    return cur.rowcount > 0
