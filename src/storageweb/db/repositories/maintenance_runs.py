"""Repositorio del historial de las tareas de mantenimiento (tabla ``maintenance_runs``): una fila por
ejecución, las últimas de cada tarea (``maintenance.max_history_runs``). Las reglas, en ``core/maintenance.py``."""
from __future__ import annotations

import json

from ..types import Connection
from . import users

RUNS_KEPT = 200          # las últimas de cada tarea, de serie (el ajuste maintenance.max_history_runs; 0 = todas)


def add(conn: Connection, task: str, started_at: str, finished_at: str, duration_seconds: float, by: str, by_hand: bool,
        result: dict, keep: int = RUNS_KEPT) -> None:
    """Apunta una ejecución y deja solo las últimas ``keep`` de esa tarea (0 = todas). ``by``: quién la lanzó (su
    nombre, o «system»; su cuenta se guarda en ``created_by_id``)."""
    conn.execute("""INSERT INTO maintenance_runs (task, started_at, finished_at, duration_seconds, created_by, created_by_id, by_hand,
                                                  result)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                 (task, started_at, finished_at, round(duration_seconds, 3), by, users.id_of(conn, by), int(by_hand),
                  json.dumps(result)))
    if keep:
        conn.execute("""DELETE FROM maintenance_runs WHERE task = ? AND id <= (
                            SELECT id FROM (SELECT id FROM maintenance_runs WHERE task = ?
                                            ORDER BY id DESC LIMIT 1 OFFSET ?) next)""",
                     (task, task, keep))
    conn.commit()


def recent_of(conn: Connection, task: str, limit: int = 50) -> list[dict]:
    """Las últimas ``limit`` de ``task``, la más nueva primero, con ``result`` ya leído."""
    rows = conn.execute("""SELECT * FROM maintenance_runs WHERE task = ? ORDER BY id DESC LIMIT ?""",
                        (task, limit)).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["result"] = json.loads(item["result"] or "{}")
        except ValueError:
            item["result"] = {}
        out.append(item)
    return out


def since(conn: Connection, since: str | None, limit: int) -> list[dict]:
    """Las ejecuciones desde ``since`` (ISO; None = todas), la más nueva primero, como mucho ``limit``, con ``result`` ya
    leído."""
    if since:
        rows = conn.execute("SELECT * FROM maintenance_runs WHERE started_at >= ? ORDER BY id DESC LIMIT ?", (since, limit))
    else:
        rows = conn.execute("SELECT * FROM maintenance_runs ORDER BY id DESC LIMIT ?", (limit,))
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["result"] = json.loads(item["result"] or "{}")
        except ValueError:
            item["result"] = {}
        out.append(item)
    return out


def last_per_task(conn: Connection, tasks) -> list[dict]:
    """La última de cada una de ``tasks``, de una vez, con ``result`` ya leído."""
    tasks = list(tasks)
    if not tasks:
        return []
    marks = ",".join("?" * len(tasks))
    rows = conn.execute(f"""SELECT * FROM maintenance_runs WHERE id IN (
                               SELECT MAX(id) FROM maintenance_runs WHERE task IN ({marks}) GROUP BY task)""",
                        tasks).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["result"] = json.loads(item["result"] or "{}")
        except ValueError:
            item["result"] = {}
        out.append(item)
    return out


def recent_per_task(conn: Connection, per: int) -> list[dict]:
    """Las últimas ``per`` de cada tarea, de todas a la vez (la más nueva primero dentro de cada una), con ``result``
    ya leído: una consulta con ``ROW_NUMBER`` por el índice de tarea e id."""
    rows = conn.execute("""SELECT task, result FROM (
                               SELECT task, result, ROW_NUMBER() OVER (PARTITION BY task ORDER BY id DESC) AS n
                               FROM maintenance_runs) numbered
                           WHERE n <= ? ORDER BY task, n""", (per,)).fetchall()
    out = []
    for row in rows:
        try:
            result = json.loads(row["result"] or "{}")
        except ValueError:
            result = {}
        out.append({"task": row["task"], "result": result})
    return out


def count(conn: Connection, task: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM maintenance_runs WHERE task = ?", (task,)).fetchone()[0]
