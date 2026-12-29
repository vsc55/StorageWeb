"""Favoritos del explorador (tabla ``favorites``) y lo reciente de cada usuario (de ``audit_log``)."""
from __future__ import annotations

from sqlite3 import Connection

from ... import changes
from ..connection import created, now_iso, owner_filter, subtree, updated_sql


def list_for_user(conn: Connection, user_id: int) -> list:
    return conn.execute("SELECT * FROM favorites WHERE user_id = ? ORDER BY is_dir DESC, LOWER(rel)",
                        (user_id,)).fetchall()


def is_favorite(conn: Connection, user_id: int, root_key: str, rel: str) -> bool:
    return conn.execute("SELECT 1 FROM favorites WHERE user_id = ? AND root_key = ? AND rel = ?",
                        (user_id, root_key, rel)).fetchone() is not None


def add(conn: Connection, user_id: int, root_key: str, rel: str, is_dir: bool) -> None:
    conn.execute("INSERT OR IGNORE INTO favorites (user_id, root_key, rel, is_dir, created_at, created_by, created_by_id) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (user_id, root_key, rel, 1 if is_dir else 0, now_iso(), *created().values()))
    conn.commit()
    changes.item_around(root_key, rel, user_id)     # la columna «Favorito» de esa carpeta, al día (para esa persona)


def remove(conn: Connection, user_id: int, root_key: str, rel: str) -> None:
    conn.execute("DELETE FROM favorites WHERE user_id = ? AND root_key = ? AND rel = ?", (user_id, root_key, rel))
    conn.commit()
    changes.item_around(root_key, rel, user_id)


def clear(conn: Connection, user_id: int) -> int:
    cur = conn.execute("DELETE FROM favorites WHERE user_id = ?", (user_id,))
    conn.commit()
    return cur.rowcount


def moved(conn: Connection, root_key: str, rel: str, new_root_key: str, new_rel: str, user_id: int | None = None) -> None:
    """``rel`` (y lo que haya dentro) pasa a ser ``new_rel`` (en ``new_root_key``)."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", rel)
    stamp, values = updated_sql()
    conn.execute(f"UPDATE OR IGNORE favorites SET root_key = ?, rel = ? || SUBSTR(rel, ?), {stamp} "
                 f"WHERE root_key = ? AND {inside}{owner}", (new_root_key, new_rel, len(rel) + 1, *values, root_key, *paths, *args))
    conn.execute(f"DELETE FROM favorites WHERE root_key = ? AND {inside}{owner}",
                 (root_key, *paths, *args))   # los que chocaban con uno que ya había
    conn.commit()


def rels_under(conn: Connection, root_key: str, rel: str, user_id: int | None = None) -> set[str]:
    """Las rutas de ``rel`` y de lo que tiene dentro que están en los favoritos de alguien."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", rel)
    rows = conn.execute(f"SELECT DISTINCT rel FROM favorites WHERE root_key = ? AND {inside}{owner}",
                        (root_key, *paths, *args))
    return {row["rel"] for row in rows}


def count_at(conn: Connection, root_key: str, rel: str, user_id: int | None = None) -> int:
    """Cuántas personas tienen ``rel`` en sus favoritos (con ``user_id``, solo si esa la tiene: 0 o 1)."""
    owner, args = owner_filter(user_id)
    return conn.execute(f"SELECT COUNT(*) FROM favorites WHERE root_key = ? AND rel = ?{owner}", (root_key, rel, *args)).fetchone()[0]


def deleted(conn: Connection, root_key: str, rel: str, user_id: int | None = None) -> None:
    """Se borró ``rel``: fuera sus favoritos y los de lo que tenía dentro."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", rel)
    conn.execute(f"DELETE FROM favorites WHERE root_key = ? AND {inside}{owner}", (root_key, *paths, *args))
    conn.commit()
