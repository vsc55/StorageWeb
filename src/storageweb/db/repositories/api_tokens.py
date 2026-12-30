"""Repositorio de tokens de API personales. Uno revocado o caducado no se borra: queda en el histórico (``revoked_*``,
``expired_at``: migración 002) hasta que la limpieza lo quita, y no vuelve a valer."""
from __future__ import annotations

from ...clock import iso_ago
from ..sql import insert
from ..types import Connection
from ..connection import actor, created, now_iso, updated_sql

# Los que no han terminado. Uno cuya fecha ya pasó cuenta aquí hasta que la tarea lo apunta: quien los lee mira también su
# caducidad (core/tokens.valid)
_OPEN = "revoked_at IS NULL AND expired_at IS NULL"
# … y además no están en pausa: los que de verdad dejan entrar
_WORKING = f"{_OPEN} AND disabled_at IS NULL"
# Con su persona: su nombre de ahora o, si se eliminó la cuenta, el que tenía
_SELECT = """SELECT t.id, t.user_id, COALESCE(u.username, t.username) AS username, t.user_uid, u.display_name, u.role, u.source, u.enabled,
                    t.label, t.token_hash, t.prefix, t.scope, t.created_at, t.last_used_at, t.last_ip, t.last_user_agent,
                    t.expires_at, t.expiry_locked, t.expired_at, t.revoked_at, t.revoked_by, t.revoked_by_id, t.revoke_reason, t.revoke_note,
                    t.disabled_at, t.disabled_by, t.disabled_by_id, t.disable_note,
                    t.updated_at, t.created_by, t.created_by_id, t.updated_by, t.updated_by_id
             FROM api_tokens t LEFT JOIN users u ON u.id = t.user_id"""


def create(conn: Connection, *, user, label: str, token_hash: str, prefix: str, scope: str,
           expires_at: str | None, expiry_locked: bool = False) -> int:
    row_id = insert(
        conn,
        """INSERT INTO api_tokens (user_id, username, user_uid, label, token_hash, prefix, scope, created_at, expires_at,
                                   expiry_locked, created_by, created_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (user["id"], user["username"], user["uid"], label, token_hash, prefix, scope, now_iso(), expires_at, int(expiry_locked),
         *created().values()))
    conn.commit()
    return row_id


def get_by_hash(conn: Connection, token_hash: str):
    return conn.execute("SELECT * FROM api_tokens WHERE token_hash = ?", (token_hash,)).fetchone()


def get_by_id(conn: Connection, token_id: int):
    """Un token con su persona, haya terminado o no."""
    return conn.execute(f"{_SELECT} WHERE t.id = ?", (token_id,)).fetchone()


def list_for_user(conn: Connection, user_id: int, *, ended: bool = False) -> list:
    """Los de una persona, el más nuevo primero; con ``ended``, también los que ya terminaron."""
    return conn.execute(f"{_SELECT} WHERE t.user_id = ?{'' if ended else f' AND {_OPEN}'} ORDER BY t.created_at DESC",
                        (user_id,)).fetchall()


def list_all(conn: Connection, *, ended: bool = False) -> list:
    """Los de todos, con su persona; con ``ended``, también los que ya terminaron (y los de cuentas eliminadas)."""
    return conn.execute(f"{_SELECT}{'' if ended else f' WHERE {_OPEN}'} ORDER BY t.created_at DESC").fetchall()


def count_ended(conn: Connection) -> int:
    """Cuántos hay en el histórico."""
    return conn.execute(f"SELECT COUNT(*) FROM api_tokens WHERE NOT ({_OPEN})").fetchone()[0]


def unused_for(conn: Connection, days: int) -> int:
    """Tokens vigentes que nadie usa desde hace más de ``days`` días (o, sin usar nunca, creados antes): olvidados."""
    return conn.execute(f"""SELECT COUNT(*) FROM api_tokens
                            WHERE {_WORKING} AND COALESCE(last_used_at, created_at) < ?
                              AND (expires_at IS NULL OR expires_at > ?)""",
                        (iso_ago(days=days), now_iso())).fetchone()[0]


def touch(conn: Connection, token_id: int, ip: str | None, user_agent: str | None = None) -> None:
    """Apunta el último uso: cuándo, desde dónde y con qué programa (``user_agent``; sin él, se queda el que había)."""
    stamp, values = updated_sql()
    conn.execute(f"UPDATE api_tokens SET last_used_at = ?, last_ip = ?, last_user_agent = COALESCE(?, last_user_agent), {stamp} "
                 "WHERE id = ?", (now_iso(), ip or None, user_agent or None, *values, token_id))
    conn.commit()


def revoke(conn: Connection, token_id: int, reason: str, note: str | None) -> bool:
    """Lo deja sin valor sin borrarlo: cuándo, quién (quien actúa: ``connection.actor``), por qué (``reason``) y el motivo
    que escribió (``note``). ``False`` si ya había terminado."""
    now, (who_id, who) = now_iso(), actor()
    stamp, values = updated_sql()
    cur = conn.execute(f"UPDATE api_tokens SET revoked_at = ?, revoked_by = ?, revoked_by_id = ?, revoke_reason = ?, "
                       f"revoke_note = ?, {stamp} WHERE id = ? AND {_OPEN}",
                       (now, who, who_id, reason, note or None, *values, token_id))
    conn.commit()
    return cur.rowcount > 0


def set_expiry(conn: Connection, token_id: int, expires_at: str | None, locked: bool) -> bool:
    """Cambia cuándo caduca (``None``: nunca) y si está fijado (``locked``: su dueño no lo cambia al renovarlo). ``False`` si
    ya había terminado."""
    stamp, values = updated_sql()
    cur = conn.execute(f"UPDATE api_tokens SET expires_at = ?, expiry_locked = ?, {stamp} WHERE id = ? AND {_OPEN}",
                       (expires_at, int(locked), *values, token_id))
    conn.commit()
    return cur.rowcount > 0


def set_disabled(conn: Connection, token_id: int, disabled: bool, note: str | None = None) -> bool:
    """Lo deja en pausa (cuándo, quién —quien actúa— y ``note``, el motivo) o lo vuelve a activar. ``False`` si ya estaba así o
    si ya había terminado."""
    who_id, who = actor()
    now, by, by_id, why = (now_iso(), who, who_id, note or None) if disabled else (None, None, None, None)
    stamp, values = updated_sql()
    cur = conn.execute(f"UPDATE api_tokens SET disabled_at = ?, disabled_by = ?, disabled_by_id = ?, disable_note = ?, {stamp} "
                       f"WHERE id = ? AND {_OPEN} AND disabled_at IS {'NULL' if disabled else 'NOT NULL'}",
                       (now, by, by_id, why, *values, token_id))
    conn.commit()
    return cur.rowcount > 0


def set_expired(conn: Connection, token_id: int, at: str) -> bool:
    """Apunta que caducó (``at``: cuándo dejó de valer). ``False`` si ya había terminado."""
    stamp, values = updated_sql()
    cur = conn.execute(f"UPDATE api_tokens SET expired_at = ?, {stamp} WHERE id = ? AND {_OPEN}", (at, *values, token_id))
    conn.commit()
    return cur.rowcount > 0


def keep_username(conn: Connection, user) -> None:
    """El nombre que tiene ahora la cuenta, en todos sus tokens: con él se quedan al eliminarla (``user_id`` se vacía)."""
    stamp, values = updated_sql()
    conn.execute(f"UPDATE api_tokens SET username = ?, {stamp} WHERE user_id = ?", (user["username"], *values, user["id"]))
    conn.commit()


def delete_ended_before(conn: Connection, before: str) -> int:
    """Borra del histórico los que terminaron antes de ``before`` (ISO). Cuántos."""
    cur = conn.execute("DELETE FROM api_tokens WHERE COALESCE(revoked_at, expired_at) < ?", (before,))
    conn.commit()
    return cur.rowcount


def count_admin(conn: Connection, now_iso: str) -> int:
    """Cuántos tokens de administración valen (no han caducado por su fecha) y son de cuentas activas."""
    return conn.execute(
        """SELECT COUNT(*) FROM api_tokens t JOIN users u ON u.id = t.user_id
           WHERE t.revoked_at IS NULL AND t.expired_at IS NULL AND t.disabled_at IS NULL AND t.scope = 'admin' AND u.enabled = 1
             AND (t.expires_at IS NULL OR t.expires_at > ?)""",
        (now_iso,)).fetchone()[0]


def count_valid_for(conn: Connection, user_id: int, now_iso: str) -> int:
    """Cuántos tokens vigentes (por su fecha) tiene una persona, sin los de administración: el máximo por persona."""
    return conn.execute(f"""SELECT COUNT(*) FROM api_tokens WHERE {_OPEN} AND user_id = ? AND scope <> 'admin'
                            AND (expires_at IS NULL OR expires_at > ?)""", (user_id, now_iso)).fetchone()[0]


def used_since(conn: Connection, since: str) -> list:
    """Los tokens sin revocar usados desde ``since``, con su persona: con qué programa se conectan (API y WebDAV → Ahora)."""
    return conn.execute(f"{_SELECT} WHERE t.revoked_at IS NULL AND t.last_used_at >= ? ORDER BY t.last_used_at DESC",
                        (since,)).fetchall()


def count_valid(conn: Connection) -> int:
    """Cuántos tokens valen: ni terminados, ni caducados (sin fecha o con ella por delante), ni desactivados."""
    return conn.execute(f"SELECT COUNT(*) FROM api_tokens WHERE {_WORKING} AND (expires_at IS NULL OR expires_at > ?)",
                        (now_iso(),)).fetchone()[0]
