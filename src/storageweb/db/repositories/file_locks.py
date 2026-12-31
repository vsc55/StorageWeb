"""Repositorio de los bloqueos de la unidad de red (``file_locks``): su única puerta es core/files. Solo cuentan los que
no han caducado."""
from __future__ import annotations

from ... import uids
from ..types import Connection
from ..connection import now_iso, touched_sql
from ..sql import inside, insert

_SELECT = "SELECT l.*, u.username FROM file_locks l JOIN users u ON u.id = l.user_id"


def _marks(values) -> str:
    return ", ".join("?" * len(values))


def affecting(conn: Connection, key: str, above: list[str], *, member: bool, with_inside: bool) -> list:
    """Los que tocan a ``key``: el suyo, los de las carpetas de encima (``above``, de la más cercana a la primera) que
    valen para todo lo de dentro y, con ``member`` (se añade o se quita de su carpeta), el de su carpeta aunque sea solo
    de ella; con ``with_inside``, también los de lo que tiene dentro."""
    where, args = ["l.place_key = ?"], [key]
    if above:
        where.append(f"(l.whole = 1 AND l.place_key IN ({_marks(above)}))")
        args += above
        if member:
            where.append("l.place_key = ?")
            args.append(above[0])
    if with_inside:
        within, paths = inside("l.place_key", key)
        where.append(within)
        args += paths
    return conn.execute(f"{_SELECT} WHERE l.expires_at > ? AND ({' OR '.join(where)}) ORDER BY l.place_key, l.id",
                        (now_iso(), *args)).fetchall()


def add(conn: Connection, *, place_key: str, root_key: str, rel: str, shared: bool, whole: bool, user_id: int,
        client_owner: str | None, expires_at: str):
    """Crea el bloqueo y devuelve su fila."""
    row_id = insert(
        conn,
        """INSERT INTO file_locks (uid, place_key, root_key, rel, shared, whole, user_id, client_owner, expires_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uids.new(), place_key, root_key, rel, int(shared), int(whole), user_id, client_owner, expires_at))
    conn.commit()
    return conn.execute(f"{_SELECT} WHERE l.id = ?", (row_id,)).fetchone()


def get_by_uid(conn: Connection, uid: str):
    return conn.execute(f"{_SELECT} WHERE l.uid = ? AND l.expires_at > ?", (uid, now_iso())).fetchone()


def renew(conn: Connection, lock_id: int, expires_at: str) -> None:
    stamp, values = touched_sql()
    conn.execute(f"UPDATE file_locks SET expires_at = ?, {stamp} WHERE id = ?", (expires_at, *values, lock_id))
    conn.commit()


def delete(conn: Connection, lock_id: int) -> None:
    conn.execute("DELETE FROM file_locks WHERE id = ?", (lock_id,))
    conn.commit()


def delete_at(conn: Connection, key: str) -> None:
    """Los de ``key`` y los de lo que tenía dentro: ya no está ahí."""
    within, paths = inside("place_key", key)
    conn.execute(f"DELETE FROM file_locks WHERE place_key = ? OR {within}", (key, *paths))
    conn.commit()


def delete_expired(conn: Connection) -> None:
    conn.execute("DELETE FROM file_locks WHERE expires_at <= ?", (now_iso(),))
    conn.commit()


def count_of(conn: Connection, user_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM file_locks WHERE user_id = ? AND expires_at > ?",
                        (user_id, now_iso())).fetchone()[0]
