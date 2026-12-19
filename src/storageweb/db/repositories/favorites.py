"""Favoritos del explorador (tabla ``favorites``) y lo reciente de cada usuario (de ``audit_log``)."""
from __future__ import annotations

from sqlite3 import Connection

from ... import changes
from ..connection import created, now_iso, owner_filter, subtree, updated_sql


def list_for_user(conn: Connection, user_id: int) -> list:
    return conn.execute("SELECT * FROM favorites WHERE user_id = ? ORDER BY is_dir DESC, LOWER(rel)",
                        (user_id,)).fetchall()


def is_favorite(conn: Connection, user_id: int, root: str, rel: str) -> bool:
    return conn.execute("SELECT 1 FROM favorites WHERE user_id = ? AND root = ? AND rel = ?",
                        (user_id, root, rel)).fetchone() is not None


def add(conn: Connection, user_id: int, root: str, rel: str, is_dir: bool) -> None:
    conn.execute("INSERT OR IGNORE INTO favorites (user_id, root, rel, is_dir, created_at, created_by, created_by_id) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (user_id, root, rel, 1 if is_dir else 0, now_iso(), *created().values()))
    conn.commit()
    changes.item_around(root, rel, user_id)     # la columna «Favorito» de esa carpeta, al día (para esa persona)


def remove(conn: Connection, user_id: int, root: str, rel: str) -> None:
    conn.execute("DELETE FROM favorites WHERE user_id = ? AND root = ? AND rel = ?", (user_id, root, rel))
    conn.commit()
    changes.item_around(root, rel, user_id)


def remove_all(conn: Connection, user_id: int) -> int:
    cur = conn.execute("DELETE FROM favorites WHERE user_id = ?", (user_id,))
    conn.commit()
    return cur.rowcount


def moved(conn: Connection, root: str, old: str, new_root: str, new: str, user_id: int | None = None) -> None:
    """``old`` (y lo que haya dentro) pasa a ser ``new`` (en ``new_root``)."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", old)
    stamp, values = updated_sql()
    conn.execute(f"UPDATE OR IGNORE favorites SET root = ?, rel = ? || SUBSTR(rel, ?), {stamp} "
                 f"WHERE root = ? AND {inside}{owner}", (new_root, new, len(old) + 1, *values, root, *paths, *args))
    conn.execute(f"DELETE FROM favorites WHERE root = ? AND {inside}{owner}",
                 (root, *paths, *args))   # los que chocaban con uno que ya había
    conn.commit()


def count_at(conn: Connection, root: str, rel: str, user_id: int | None = None) -> int:
    """Cuántas personas tienen ``rel`` en sus favoritos (con ``user_id``, solo si esa la tiene: 0 o 1)."""
    owner, args = owner_filter(user_id)
    return conn.execute(f"SELECT COUNT(*) FROM favorites WHERE root = ? AND rel = ?{owner}", (root, rel, *args)).fetchone()[0]


def removed(conn: Connection, root: str, rel: str, user_id: int | None = None) -> None:
    """Se borró ``rel``: fuera sus favoritos y los de lo que tenía dentro."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", rel)
    conn.execute(f"DELETE FROM favorites WHERE root = ? AND {inside}{owner}", (root, *paths, *args))
    conn.commit()
