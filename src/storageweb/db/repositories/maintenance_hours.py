"""Repositorio del resumen por tarea y hora del mantenimiento (tabla ``maintenance_hours``): cuántas
veces se ejecutó cada tarea en cada hora y cómo fue, los últimos días (``maintenance.summary_days``). Lo cuenta todo, también lo que
el historial (``maintenance_runs``) no guarda. Las reglas, en ``core/maintenance.py``."""
from __future__ import annotations

import json
from datetime import timezone
from sqlite3 import Connection

from ...clock import iso_ago, parse_iso

KEEP_DAYS = 90               # de serie (el ajuste maintenance.summary_days; 0 = siempre)
OUTCOMES = ("ok", "fixed", "warn", "failed")


def add(conn: Connection, task: str, hour: str, outcome: str, by_hand: bool, seconds: float,
        figures: dict[str, int], keep_days: int = KEEP_DAYS) -> None:
    """Suma una ejecución de ``task`` a su ``hour`` (ISO en UTC, en punto): ``outcome`` (uno de :data:`OUTCOMES`),
    si fue a mano, lo que tardó y lo que contó cada cifra que no es solo información (``figures``: «clase:clave» →
    valor, p. ej. ``fixed:changed``). Borra lo de hace más de
    ``keep_days`` días (0 = nada)."""
    row = conn.execute("SELECT figures FROM maintenance_hours WHERE task = ? AND hour = ?", (task, hour)).fetchone()
    merged = _figures(row[0]) if row else {}
    for key, value in figures.items():
        merged[key] = merged.get(key, 0) + value
    conn.execute("""INSERT INTO maintenance_hours (task, hour, runs, fixed, warn, failed, by_hand, seconds, figures)
                    VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (task, hour) DO UPDATE SET runs = runs + 1, fixed = fixed + excluded.fixed,
                        warn = warn + excluded.warn, failed = failed + excluded.failed,
                        by_hand = by_hand + excluded.by_hand, seconds = seconds + excluded.seconds,
                        figures = excluded.figures, updated_at = excluded.created_at""",
                 (task, hour, int(outcome == "fixed"), int(outcome == "warn"), int(outcome == "failed"), int(by_hand),
                  round(seconds, 3), json.dumps(merged)))
    if keep_days:
        conn.execute("DELETE FROM maintenance_hours WHERE hour < ?", (iso_ago(days=keep_days),))
    conn.commit()


def since(conn: Connection, when: str | None) -> list[dict]:
    """Las horas desde ``when`` (ISO; None = todas las que se guardan), de la más antigua a la más nueva, con
    ``figures`` ya leído."""
    if when:
        rows = conn.execute("SELECT * FROM maintenance_hours WHERE hour >= ? ORDER BY hour", (_hour_of(when),))
    else:
        rows = conn.execute("SELECT * FROM maintenance_hours ORDER BY hour")
    return [{**dict(row), "figures": _figures(row["figures"])} for row in rows]


def oldest(conn: Connection) -> str | None:
    """La hora más antigua que se guarda (None: ninguna)."""
    return conn.execute("SELECT MIN(hour) FROM maintenance_hours").fetchone()[0]


def last_failed(conn: Connection) -> str | None:
    """La última hora con alguna ejecución fallida (None: ninguna en lo que se guarda)."""
    return conn.execute("SELECT MAX(hour) FROM maintenance_hours WHERE failed > 0").fetchone()[0]


def _hour_of(when: str) -> str:
    """La hora en punto de ``when`` (ISO, en cualquier zona) en UTC, para comparar con ``hour``: la hora en que empieza
    cuenta entera."""
    return parse_iso(when).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:00:00+00:00")


def _figures(text: str | None) -> dict[str, int]:
    try:
        found = json.loads(text or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}
