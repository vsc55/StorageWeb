"""Repositorio de lo que un proceso ve de los demás (``processes``, ``background_work``, ``search_results``,
``change_marks``, ``process_turns``, ``shown_values`` y ``process_counters``): su única puerta es core/processes.
Están en su propio archivo (``db/shared.py``), y ``conn`` es de él."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import touched_sql, write_lock


# --- los procesos

def join(conn: Connection, process_id: str, os_pid: int) -> None:
    """Este proceso ya sirve."""
    stamp, values = touched_sql()
    conn.execute(f"""INSERT INTO processes (id, os_pid) VALUES (?, ?)
                     ON CONFLICT (id) DO UPDATE SET os_pid = excluded.os_pid, is_paused = 0, {stamp}""",
                 (process_id, os_pid, *values))
    conn.commit()


def leave(conn: Connection, process_id: str) -> None:
    """Un proceso que ya no está, con lo que hacía. Lo que llevaba contado se queda: un contador nunca baja."""
    stamp, values = touched_sql()
    with write_lock(conn):
        conn.execute(f"""INSERT INTO process_counters (name, labels, process_id, value)
                         SELECT name, labels, '', value FROM process_counters WHERE process_id = ?
                         ON CONFLICT (name, labels, process_id)
                         DO UPDATE SET value = value + excluded.value, {stamp}""",
                     (process_id, *values))
        conn.execute("DELETE FROM process_counters WHERE process_id = ?", (process_id,))
        conn.execute("DELETE FROM processes WHERE id = ?", (process_id,))
        conn.commit()


def pause(conn: Connection, process_id: str, on: bool) -> None:
    """Este proceso no escribe nada mientras otro restaura una copia, o ya puede volver a hacerlo."""
    stamp, values = touched_sql()
    conn.execute(f"UPDATE processes SET is_paused = ?, {stamp} WHERE id = ?", (int(on), *values, process_id))
    conn.commit()


def start_restoring(conn: Connection, process_id: str) -> bool:
    """Este proceso va a restaurar una copia. ``False`` si ya lo hace otro."""
    stamp, values = touched_sql()
    with write_lock(conn):
        if is_restoring(conn):
            return False
        conn.execute(f"UPDATE processes SET is_restoring = 1, {stamp} WHERE id = ?", (*values, process_id))
        conn.commit()
    return True


def end_restoring(conn: Connection, process_id: str) -> None:
    stamp, values = touched_sql()
    conn.execute(f"UPDATE processes SET is_restoring = 0, {stamp} WHERE id = ?", (*values, process_id))
    conn.commit()


def is_restoring(conn: Connection) -> bool:
    return conn.execute("SELECT 1 FROM processes WHERE is_restoring = 1").fetchone() is not None


def writing_count(conn: Connection, but: str) -> int:
    """Cuántos procesos, sin contar ``but``, no han parado todavía."""
    return conn.execute("SELECT COUNT(*) FROM processes WHERE is_paused = 0 AND id <> ?", (but,)).fetchone()[0]


# --- los trabajos y las búsquedas

def add_work(conn: Connection, *, work_id: str, kind: str, process_id: str, user_id: int, value: str,
             most: int | None = None) -> bool:
    """Apunta uno que empieza. ``False`` si esa persona ya tiene ``most`` en marcha, contando los de todos."""
    with write_lock(conn):
        running = conn.execute("SELECT COUNT(*) FROM background_work WHERE kind = ? AND user_id = ? AND is_running = 1",
                               (kind, user_id)).fetchone()[0]
        if most is not None and running >= most:
            conn.rollback()
            return False
        conn.execute("INSERT INTO background_work (id, kind, process_id, user_id, value) VALUES (?, ?, ?, ?, ?)",
                     (work_id, kind, process_id, user_id, value))
        conn.commit()
    return True


def save_work(conn: Connection, rows: list[tuple[str, str, bool, int, list[str]]]) -> None:
    """Cómo van: ``(id, valor, si sigue en marcha, cuántos resultados había, los nuevos)`` de cada uno."""
    stamp, values = touched_sql()
    with write_lock(conn):
        for work_id, value, is_running, found_count, results in rows:
            kept = conn.execute(f"UPDATE background_work SET value = ?, is_running = ?, {stamp} WHERE id = ?",
                                (value, int(is_running), *values, work_id)).rowcount
            if kept:
                conn.executemany("INSERT OR IGNORE INTO search_results (work_id, position, value) VALUES (?, ?, ?)",
                                 [(work_id, found_count + i, text) for i, text in enumerate(results)])
        conn.commit()


def work(conn: Connection, kind: str, work_id: str):
    return conn.execute("SELECT * FROM background_work WHERE kind = ? AND id = ?", (kind, work_id)).fetchone()


def works(conn: Connection, kind: str, *, but: str, user_id: int | None = None) -> list:
    """Los de los demás procesos (sin ``but``), o solo los de una persona."""
    who, args = ("", ()) if user_id is None else (" AND user_id = ?", (user_id,))
    return conn.execute(f"SELECT * FROM background_work WHERE kind = ? AND process_id <> ?{who} ORDER BY created_at",
                        (kind, but, *args)).fetchall()


def state_of(conn: Connection, process_id: str) -> dict[str, bool]:
    """Los de un proceso: ``{id: si se ha pedido que acabe}``."""
    return {row["id"]: bool(row["cancel_requested"]) for row in
            conn.execute("SELECT id, cancel_requested FROM background_work WHERE process_id = ?", (process_id,))}


def request_cancel(conn: Connection, work_id: str) -> None:
    stamp, values = touched_sql()
    conn.execute(f"UPDATE background_work SET cancel_requested = 1, {stamp} WHERE id = ?", (*values, work_id))
    conn.commit()


def delete_work(conn: Connection, work_id: str) -> None:
    conn.execute("DELETE FROM background_work WHERE id = ?", (work_id,))
    conn.commit()


def results(conn: Connection, work_id: str, after: int) -> list[str]:
    """Lo encontrado por una búsqueda a partir del número ``after``."""
    return [row["value"] for row in conn.execute(
        "SELECT value FROM search_results WHERE work_id = ? AND position >= ? ORDER BY position", (work_id, after))]


# --- lo que ha cambiado

def mark(conn: Connection, watch_ids: list[str]) -> None:
    """Han cambiado: cada uno pasa a tener el número más alto."""
    with write_lock(conn):
        conn.executemany("INSERT OR REPLACE INTO change_marks (watch_id) VALUES (?)", [(each,) for each in watch_ids])
        conn.commit()


def latest_mark(conn: Connection, watch_ids: list[str]) -> int:
    """El número del último cambio de cualquiera de ellos (0: ninguno)."""
    marks = ", ".join("?" * len(watch_ids))
    return conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM change_marks WHERE watch_id IN ({marks})",
                        watch_ids).fetchone()[0]


def delete_marks(conn: Connection, before: str) -> None:
    conn.execute("DELETE FROM change_marks WHERE created_at < ?", (before,))
    conn.commit()


# --- lo que se cuenta y lo que hay ocupado, para las métricas

def save_counters(conn: Connection, process_id: str, rows: list[tuple[str, str, float]]) -> None:
    """``rows``: ``(métrica, etiquetas, lo que lleva este proceso)``."""
    stamp, values = touched_sql()
    conn.executemany(f"""INSERT INTO process_counters (name, labels, process_id, value) VALUES (?, ?, ?, ?)
                         ON CONFLICT (name, labels, process_id) DO UPDATE SET value = excluded.value, {stamp}""",
                     [(name, labels, process_id, value, *values) for name, labels, value in rows])
    conn.commit()


def counters(conn: Connection) -> list:
    """Cada uno, con lo que suman todos."""
    return conn.execute("""SELECT name, labels, SUM(value) AS value FROM process_counters
                           GROUP BY name, labels""").fetchall()


def save_in_use(conn: Connection, process_id: str, value: str) -> None:
    stamp, values = touched_sql()
    conn.execute(f"UPDATE processes SET in_use = ?, {stamp} WHERE id = ?", (value, *values, process_id))
    conn.commit()


def in_use(conn: Connection, but: str) -> list[str]:
    """Lo de los demás procesos."""
    return [row["in_use"] for row in conn.execute("SELECT in_use FROM processes WHERE id <> ? ORDER BY created_at, id",
                                                  (but,))]


# --- los turnos y lo que se enseña

def take_turn(conn: Connection, name: str, process_id: str, now_mono: float, expires_mono: float) -> bool:
    """El turno para este proceso, si es suyo, está libre o ha caducado. ``False`` si es de otro."""
    stamp, values = touched_sql()
    taken = conn.execute(f"""INSERT INTO process_turns (name, process_id, expires_mono) VALUES (?, ?, ?)
                             ON CONFLICT (name) DO UPDATE SET process_id = excluded.process_id,
                                 expires_mono = excluded.expires_mono, {stamp}
                             WHERE process_id = excluded.process_id OR expires_mono < ?""",
                         (name, process_id, expires_mono, *values, now_mono)).rowcount
    conn.commit()
    return bool(taken)


def save_value(conn: Connection, name: str, value: str) -> None:
    stamp, values = touched_sql()
    conn.execute(f"""INSERT INTO shown_values (name, value) VALUES (?, ?)
                     ON CONFLICT (name) DO UPDATE SET value = excluded.value, {stamp}""", (name, value, *values))
    conn.commit()


def value(conn: Connection, name: str) -> str | None:
    row = conn.execute("SELECT value FROM shown_values WHERE name = ?", (name,)).fetchone()
    return row["value"] if row is not None else None
