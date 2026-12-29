"""Repositorio de los sitios ocupados cuando sirven varios procesos (``seats``): su única puerta es core/seats. Está en
el archivo que comparten (``db/shared.py``), y ``conn`` es de él. Los cambios van en la transacción de quien llama."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import touched_sql


def of_names(conn: Connection, names: tuple[str, ...]) -> list:
    marks = ", ".join("?" * len(names))
    return conn.execute(f"SELECT * FROM seats WHERE name IN ({marks}) ORDER BY since_mono", names).fetchall()


def add(conn: Connection, seat_id: str, name: str, who: str, process_id: str, is_waiting: bool,
        since_mono: float) -> None:
    conn.execute("INSERT INTO seats (id, name, who, process_id, is_waiting, since_mono) VALUES (?, ?, ?, ?, ?, ?)",
                 (seat_id, name, who, process_id, int(is_waiting), since_mono))


def seat(conn: Connection, seat_id: str) -> None:
    """Deja de esperar."""
    stamp, values = touched_sql()
    conn.execute(f"UPDATE seats SET is_waiting = 0, {stamp} WHERE id = ?", (*values, seat_id))


def delete(conn: Connection, ids: list[str]) -> None:
    conn.executemany("DELETE FROM seats WHERE id = ?", [(each,) for each in ids])
