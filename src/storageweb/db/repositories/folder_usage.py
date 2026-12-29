"""Repositorio de la cuenta de las cuotas cuando sirven varios procesos (``folder_usage``, ``quota_reservations`` y
``quota_measures``): su única puerta es core/quota_ledger. Están en el archivo que comparten (``db/shared.py``), y
``conn`` es de él. Los ``save_*`` y ``delete_*`` de una carpeta van juntos en la transacción de quien los llama."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import touched_sql


def usage(conn: Connection, folder_key: str):
    return conn.execute("SELECT * FROM folder_usage WHERE folder_key = ?", (folder_key,)).fetchone()


def usages(conn: Connection) -> list:
    return conn.execute("SELECT * FROM folder_usage").fetchall()


def save_usage(conn: Connection, folder_key: str, *, used_bytes: int, size_complete: bool, is_stale: bool,
               is_unknown: bool, measured_mono: float, measured_at: str, retry_mono: float) -> None:
    stamp, values = touched_sql()
    conn.execute(f"""INSERT INTO folder_usage (folder_key, used_bytes, size_complete, is_stale, is_unknown,
                                               measured_mono, measured_at, retry_mono)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                     ON CONFLICT (folder_key) DO UPDATE SET used_bytes = excluded.used_bytes,
                         size_complete = excluded.size_complete, is_stale = excluded.is_stale,
                         is_unknown = excluded.is_unknown, measured_mono = excluded.measured_mono,
                         measured_at = excluded.measured_at, retry_mono = excluded.retry_mono, {stamp}""",
                 (folder_key, used_bytes, int(size_complete), int(is_stale), int(is_unknown), measured_mono,
                  measured_at, retry_mono, *values))


def delete_usages(conn: Connection) -> None:
    conn.execute("DELETE FROM folder_usage")
    conn.commit()


def reservations(conn: Connection, folder_key: str) -> list:
    return conn.execute("SELECT id, held_bytes FROM quota_reservations WHERE folder_key = ?", (folder_key,)).fetchall()


def save_reservation(conn: Connection, reservation_id: str, folder_key: str, process_id: str, held_bytes: int) -> None:
    stamp, values = touched_sql()
    conn.execute(f"""INSERT INTO quota_reservations (id, folder_key, process_id, held_bytes) VALUES (?, ?, ?, ?)
                     ON CONFLICT (id) DO UPDATE SET held_bytes = excluded.held_bytes, {stamp}""",
                 (reservation_id, folder_key, process_id, held_bytes, *values))


def delete_reservations(conn: Connection, ids: list[str]) -> None:
    conn.executemany("DELETE FROM quota_reservations WHERE id = ?", [(each,) for each in ids])


def measures(conn: Connection, folder_key: str) -> list:
    return conn.execute("SELECT * FROM quota_measures WHERE folder_key = ?", (folder_key,)).fetchall()


def save_measure(conn: Connection, measure_id: str, folder_key: str, process_id: str, added_bytes: int,
                 removed_bytes: int, is_doubtful: bool) -> None:
    stamp, values = touched_sql()
    conn.execute(f"""INSERT INTO quota_measures (id, folder_key, process_id, added_bytes, removed_bytes, is_doubtful)
                     VALUES (?, ?, ?, ?, ?, ?)
                     ON CONFLICT (id) DO UPDATE SET added_bytes = excluded.added_bytes,
                         removed_bytes = excluded.removed_bytes, is_doubtful = excluded.is_doubtful, {stamp}""",
                 (measure_id, folder_key, process_id, added_bytes, removed_bytes, int(is_doubtful), *values))


def delete_measures(conn: Connection, ids: list[str]) -> None:
    conn.executemany("DELETE FROM quota_measures WHERE id = ?", [(each,) for each in ids])
