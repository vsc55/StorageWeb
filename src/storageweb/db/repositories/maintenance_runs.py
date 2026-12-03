"""Repositorio del historial de las tareas de mantenimiento (tabla ``maintenance_runs``, migración 014): una fila por
ejecución, las últimas :data:`KEEP` de cada tarea. Las reglas, en ``core/maintenance.py``."""
from __future__ import annotations

import json
from sqlite3 import Connection

from . import users

KEEP = 200          # las últimas de cada tarea (la de la monitorización va cada 10 minutos: algo más de un día)


def add(conn: Connection, task: str, started: str, finished: str, seconds: float, by: str, by_hand: bool,
        result: dict) -> None:
    """Apunta una ejecución y deja solo las últimas :data:`KEEP` de esa tarea. ``by``: quién la lanzó (su nombre, o
    «system»; su cuenta se guarda en ``by_id``)."""
    conn.execute("""INSERT INTO maintenance_runs (task, started, finished, seconds, by_user, by_id, by_hand, result)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                 (task, started, finished, round(seconds, 3), by, users.id_of(conn, by), int(by_hand),
                  json.dumps(result)))
    conn.execute("""DELETE FROM maintenance_runs WHERE task = ? AND id <= (
                        SELECT id FROM maintenance_runs WHERE task = ? ORDER BY id DESC LIMIT 1 OFFSET ?)""",
                 (task, task, KEEP))
    conn.commit()


def recent(conn: Connection, task: str, limit: int = 50) -> list[dict]:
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


def latest(conn: Connection, per: int) -> list[dict]:
    """Las últimas ``per`` de cada tarea, de todas a la vez (la más nueva primero dentro de cada una), con ``result``
    ya leído: una consulta con ``ROW_NUMBER`` por el índice de tarea e id."""
    rows = conn.execute("""SELECT task, result FROM (
                               SELECT task, result, ROW_NUMBER() OVER (PARTITION BY task ORDER BY id DESC) AS n
                               FROM maintenance_runs)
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
