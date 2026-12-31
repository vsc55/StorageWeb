"""Repositorio de las lecturas de ``/metrics`` (tabla ``metrics_reads``): cuántas llegaron cada hora desde cada
dirección y cómo entraron. Las reglas, en ``core/monitoring/reads.py``."""
from __future__ import annotations

from ..types import Connection



def add(conn: Connection, hour: str, ip: str, access_method: str, reason: str, duration_seconds: float, size: int, user_agent: str,
        at: str) -> None:
    """Suma una lectura a su hora (``hour``: ISO en UTC, en punto), dirección y forma de entrar."""
    conn.execute("""INSERT INTO metrics_reads (hour, ip, access_method, reason, reads, duration_seconds, bytes, user_agent, last_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
                    ON CONFLICT (hour, ip, access_method, reason) DO UPDATE SET
                        reads = metrics_reads.reads + 1,
                        duration_seconds = metrics_reads.duration_seconds + excluded.duration_seconds,
                        bytes = metrics_reads.bytes + excluded.bytes, user_agent = excluded.user_agent,
                        last_at = excluded.last_at, updated_at = excluded.created_at""",
                 (hour, ip, access_method, reason, round(duration_seconds, 4), size, user_agent or None, at))
    conn.commit()


def since(conn: Connection, hour: str | None) -> list[dict]:
    """Las filas desde ``hour`` (ISO en UTC, en punto; None = todas), de la más antigua a la más nueva."""
    if hour:
        rows = conn.execute("SELECT * FROM metrics_reads WHERE hour >= ? ORDER BY hour", (hour,))
    else:
        rows = conn.execute("SELECT * FROM metrics_reads ORDER BY hour")
    return [dict(row) for row in rows]


def oldest(conn: Connection) -> str | None:
    """La hora más antigua que se guarda (None: ninguna)."""
    return conn.execute("SELECT MIN(hour) FROM metrics_reads").fetchone()[0]


def latest(conn: Connection, refused: bool = False) -> dict | None:
    """La última lectura que entró (o, con ``refused``, la última rechazada) de lo que se guarda."""
    row = conn.execute(f"SELECT * FROM metrics_reads WHERE access_method {'=' if refused else '!='} 'refused' "
                       "ORDER BY last_at DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def delete_before(conn: Connection, hour: str) -> int:
    """Borra las horas anteriores a ``hour`` (ISO en UTC). Devuelve cuántas filas."""
    gone = conn.execute("DELETE FROM metrics_reads WHERE hour < ?", (hour,)).rowcount
    conn.commit()
    return gone
