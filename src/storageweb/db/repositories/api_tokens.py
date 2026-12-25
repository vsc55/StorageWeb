"""Repositorio de tokens de API personales."""
from __future__ import annotations

from sqlite3 import Connection

from ...clock import iso_ago
from ..connection import created, now_iso, updated_sql


def create(conn: Connection, *, user_id: int, label: str, token_hash: str, prefix: str, scope: str,
           expires_at: str | None) -> int:
    cur = conn.execute(
        """INSERT INTO api_tokens (user_id, label, token_hash, prefix, scope, created_at, expires_at, created_by,
                                   created_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (user_id, label, token_hash, prefix, scope, now_iso(), expires_at, *created().values()))
    conn.commit()
    return cur.lastrowid


def get_by_hash(conn: Connection, token_hash: str):
    return conn.execute("SELECT * FROM api_tokens WHERE token_hash = ?", (token_hash,)).fetchone()


def get_by_id(conn: Connection, token_id: int):
    return conn.execute("SELECT * FROM api_tokens WHERE id = ?", (token_id,)).fetchone()


def list_for_user(conn: Connection, user_id: int) -> list:
    return conn.execute("SELECT * FROM api_tokens WHERE user_id = ? ORDER BY created_at DESC", (user_id,)).fetchall()


def list_all(conn: Connection) -> list:
    return conn.execute("""SELECT t.*, u.username, u.display_name, u.uid AS user_uid FROM api_tokens t
                           JOIN users u ON u.id = t.user_id
                           ORDER BY t.created_at DESC""").fetchall()


def unused_for(conn: Connection, days: int) -> int:
    """Tokens vigentes que nadie usa desde hace más de ``days`` días (o, sin usar nunca, creados antes): olvidados."""
    return conn.execute("""SELECT COUNT(*) FROM api_tokens
                           WHERE COALESCE(last_used_at, created_at) < ?
                             AND (expires_at IS NULL OR expires_at > ?)""",
                        (iso_ago(days=days), now_iso())).fetchone()[0]


def touch(conn: Connection, token_id: int, ip: str | None, user_agent: str | None = None) -> None:
    """Apunta el último uso: cuándo, desde dónde y con qué programa (``user_agent``; sin él, se queda el que había)."""
    stamp, values = updated_sql()
    conn.execute(f"UPDATE api_tokens SET last_used_at = ?, last_ip = ?, last_user_agent = COALESCE(?, last_user_agent), {stamp} "
                 "WHERE id = ?", (now_iso(), ip or None, user_agent or None, *values, token_id))
    conn.commit()


def delete(conn: Connection, token_id: int) -> None:
    conn.execute("DELETE FROM api_tokens WHERE id = ?", (token_id,))
    conn.commit()


def delete_for_user(conn: Connection, user_id: int) -> int:
    cur = conn.execute("DELETE FROM api_tokens WHERE user_id = ?", (user_id,))
    conn.commit()
    return cur.rowcount


def count_admin(conn: Connection, now_iso: str) -> int:
    """Cuántos tokens de administración valen (no han caducado por su fecha) y son de cuentas activas."""
    return conn.execute(
        """SELECT COUNT(*) FROM api_tokens t JOIN users u ON u.id = t.user_id
           WHERE t.scope = 'admin' AND u.enabled = 1 AND (t.expires_at IS NULL OR t.expires_at > ?)""",
        (now_iso,)).fetchone()[0]


def count_valid_for(conn: Connection, user_id: int, now_iso: str) -> int:
    """Cuántos tokens vigentes (por su fecha) tiene una persona, sin los de administración: el máximo por persona."""
    return conn.execute("""SELECT COUNT(*) FROM api_tokens WHERE user_id = ? AND scope <> 'admin'
                           AND (expires_at IS NULL OR expires_at > ?)""", (user_id, now_iso)).fetchone()[0]


def used_since(conn: Connection, since: str) -> list:
    """Los tokens usados desde ``since``, con su persona: con qué programa se conectan (API y WebDAV → Ahora)."""
    return conn.execute("""SELECT t.*, u.username, u.uid AS user_uid FROM api_tokens t JOIN users u ON u.id = t.user_id
                           WHERE t.last_used_at >= ? ORDER BY t.last_used_at DESC""", (since,)).fetchall()


def count_valid(conn: Connection) -> int:
    """Cuántos tokens no han caducado (sin fecha o con ella por delante)."""
    return conn.execute("SELECT COUNT(*) FROM api_tokens WHERE expires_at IS NULL OR expires_at > ?",
                        (now_iso(),)).fetchone()[0]
