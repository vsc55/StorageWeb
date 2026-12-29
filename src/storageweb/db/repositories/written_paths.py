"""Repositorio de lo que ha escrito StorageWeb cuando sirven varios procesos (``written_paths``): su única puerta es
core/finder/index. Está en el archivo que comparten (``db/shared.py``), y ``conn`` es de él."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import touched_sql, write_lock


def add(conn: Connection, place: str, rel: str, now_mono: float) -> None:
    stamp, values = touched_sql()
    conn.execute(f"""INSERT INTO written_paths (place, rel, written_mono) VALUES (?, ?, ?)
                     ON CONFLICT (place, rel) DO UPDATE SET is_pending = 1, written_mono = excluded.written_mono,
                         {stamp}""", (place, rel, now_mono, *values))
    conn.commit()


def any_since(conn: Connection, place: str, rels: list[str], since_mono: float) -> bool:
    """Si alguna de esas rutas se ha escrito desde entonces."""
    marks = ", ".join("?" * len(rels))
    return conn.execute(f"""SELECT 1 FROM written_paths WHERE place = ? AND rel IN ({marks}) AND written_mono >= ?
                            LIMIT 1""",
                        (place, *rels, since_mono)).fetchone() is not None


def take_pending(conn: Connection, place: str | None, before_mono: float) -> list:
    """Las que el índice no ha repasado (de ``place`` o de todos), que dejan de estar pendientes. Las de antes de
    ``before_mono`` ya no hacen falta."""
    where, args = ("", ()) if place is None else (" AND place = ?", (place,))
    with write_lock(conn):
        rows = conn.execute(f"SELECT place, rel FROM written_paths WHERE is_pending = 1{where}", args).fetchall()
        if rows:
            stamp, values = touched_sql()
            conn.execute(f"UPDATE written_paths SET is_pending = 0, {stamp} WHERE is_pending = 1{where}", (*values, *args))
            conn.execute("DELETE FROM written_paths WHERE is_pending = 0 AND written_mono < ?", (before_mono,))
        conn.commit()
    return rows
