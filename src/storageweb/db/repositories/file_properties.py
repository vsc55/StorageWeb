"""Repositorio de las propiedades que los programas ponen por la unidad de red (``file_properties``): su única puerta es
core/files."""
from __future__ import annotations

from ..types import Connection
from ..connection import touched_sql
from ..sql import inside


def _at(key: str) -> tuple[str, tuple]:
    """Lo de ``key`` y lo de dentro."""
    within, paths = inside("place_key", key)
    return f"(place_key = ? OR {within})", (key, *paths)


def get(conn: Connection, key: str):
    return conn.execute("SELECT * FROM file_properties WHERE place_key = ?", (key,)).fetchone()


def of_many(conn: Connection, keys: list[str]) -> list:
    """Las de estas rutas; como mucho, unos cientos."""
    return conn.execute(f"SELECT * FROM file_properties WHERE place_key IN ({', '.join('?' * len(keys))})",
                        keys).fetchall()


def any_at(conn: Connection, key: str) -> bool:
    """Si ``key`` o algo de dentro tiene alguna."""
    where, args = _at(key)
    return conn.execute(f"SELECT 1 FROM file_properties WHERE {where} LIMIT 1", args).fetchone() is not None


def save(conn: Connection, key: str, props: str, version: str | None) -> None:
    stamp, values = touched_sql()
    conn.execute(f"""INSERT INTO file_properties (place_key, props, version) VALUES (?, ?, ?)
                     ON CONFLICT (place_key) DO UPDATE SET
                         props = excluded.props, version = excluded.version, {stamp}""",
                 (key, props, version, *values))
    conn.commit()


def delete_at(conn: Connection, key: str) -> None:
    """Las de ``key`` y las de lo que tenía dentro."""
    where, args = _at(key)
    conn.execute(f"DELETE FROM file_properties WHERE {where}", args)
    conn.commit()


def move(conn: Connection, key: str, new_key: str) -> None:
    """Las de ``key`` y las de dentro pasan a ``new_key``, en lugar de las que hubiera."""
    old, new = _at(key), _at(new_key)
    stamp, values = touched_sql()
    conn.execute(f"DELETE FROM file_properties WHERE {new[0]}", new[1])
    conn.execute(f"UPDATE file_properties SET place_key = ? || substr(place_key, ?), {stamp} WHERE {old[0]}",
                 (new_key, len(key) + 1, *values, *old[1]))
    conn.commit()


def copy(conn: Connection, key: str, new_key: str) -> None:
    """``new_key`` y lo de dentro, con las mismas que ``key``, en lugar de las que hubiera."""
    old, new = _at(key), _at(new_key)
    conn.execute(f"DELETE FROM file_properties WHERE {new[0]}", new[1])
    conn.execute(f"""INSERT INTO file_properties (place_key, props, version)
                     SELECT ? || substr(place_key, ?), props, version FROM file_properties WHERE {old[0]}""",
                 (new_key, len(key) + 1, *old[1]))
    conn.commit()


def after(conn: Connection, row_id: int, limit: int) -> list:
    """Las siguientes a ``row_id``, para recorrerlas todas a trozos."""
    return conn.execute("SELECT id, place_key FROM file_properties WHERE id > ? ORDER BY id LIMIT ?",
                        (row_id, limit)).fetchall()


def delete(conn: Connection, row_ids: list[int]) -> None:
    conn.executemany("DELETE FROM file_properties WHERE id = ?", [(i,) for i in row_ids])
    conn.commit()
