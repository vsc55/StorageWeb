"""Repositorio del resumen por tarea y hora del mantenimiento (tabla ``maintenance_hours``): cuántas
veces se ejecutó cada tarea en cada hora y cómo fue, los últimos días (``maintenance.summary_keep_days``). Lo cuenta todo, también lo que
el historial (``maintenance_runs``) no guarda. Las reglas, en ``core/maintenance.py``."""
from __future__ import annotations

import json
from datetime import timezone

from ..types import Connection
from ...clock import iso_ago, parse_iso

KEEP_DAYS = 90               # de serie (el ajuste maintenance.summary_keep_days; 0 = siempre)
OUTCOMES = ("ok", "fixed", "warn", "failed")        # de mejor a peor


def add(conn: Connection, task: str, hour: str, outcome: str, by_hand: bool, duration_seconds: float,
        figures: dict[str, int], keep_days: int = KEEP_DAYS) -> None:
    """Suma una ejecución de ``task`` a su ``hour`` (ISO en UTC, en punto): ``outcome`` (uno de :data:`OUTCOMES`),
    si fue a mano, lo que tardó y lo que contó cada cifra que no es solo información (``figures``: «clase:clave» →
    valor, p. ej. ``fixed:changed``). Borra lo de hace más de
    ``keep_days`` días (0 = nada)."""
    row = conn.execute("SELECT figures FROM maintenance_hours WHERE task = ? AND hour = ?", (task, hour)).fetchone()
    merged = _figures(row[0]) if row else {}
    for key, value in figures.items():
        merged[key] = merged.get(key, 0) + value
    conn.execute("""INSERT INTO maintenance_hours (task, hour, runs, fixed, warn, failed, manual_runs, duration_seconds, figures)
                    VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (task, hour) DO UPDATE SET
                        runs = maintenance_hours.runs + 1,
                        fixed = maintenance_hours.fixed + excluded.fixed,
                        warn = maintenance_hours.warn + excluded.warn,
                        failed = maintenance_hours.failed + excluded.failed,
                        manual_runs = maintenance_hours.manual_runs + excluded.manual_runs,
                        duration_seconds = maintenance_hours.duration_seconds + excluded.duration_seconds,
                        figures = excluded.figures, updated_at = excluded.created_at""",
                 (task, hour, int(outcome == "fixed"), int(outcome == "warn"), int(outcome == "failed"), int(by_hand),
                  round(duration_seconds, 3), json.dumps(merged)))
    if keep_days:
        conn.execute("DELETE FROM maintenance_hours WHERE hour < ?", (iso_ago(days=keep_days),))
    conn.commit()


def since(conn: Connection, since: str | None) -> list[dict]:
    """Las horas desde ``since`` (ISO; None = todas las que se guardan), de la más antigua a la más nueva, con
    ``figures`` ya leído."""
    if since:
        rows = conn.execute("SELECT * FROM maintenance_hours WHERE hour >= ? ORDER BY hour", (_hour_of(since),))
    else:
        rows = conn.execute("SELECT * FROM maintenance_hours ORDER BY hour")
    return [{**dict(row), "figures": _figures(row["figures"])} for row in rows]


def oldest(conn: Connection) -> str | None:
    """La hora más antigua que se guarda (None: ninguna)."""
    return conn.execute("SELECT MIN(hour) FROM maintenance_hours").fetchone()[0]


def last_failed(conn: Connection) -> str | None:
    """La última hora con alguna ejecución fallida (None: ninguna en lo que se guarda)."""
    return conn.execute("SELECT MAX(hour) FROM maintenance_hours WHERE failed > 0").fetchone()[0]


def _hour_of(at: str) -> str:
    """La hora en punto de ``at`` (ISO, en cualquier zona) en UTC, para comparar con ``hour``: la hora en que empieza
    cuenta entera."""
    return parse_iso(at).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00:00+00:00")


def _figures(text: str | None) -> dict[str, int]:
    try:
        found = json.loads(text or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}
