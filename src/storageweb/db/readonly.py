"""La base de datos, solo para leer: el plan de una consulta y la consola SQL del panel DEV (``web/devtools``)."""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

from .connection import finder_path


def open_readonly(db_path: str, seconds: float) -> sqlite3.Connection:
    """Una conexión de solo lectura a la base de datos y al índice de Buscar, como si fueran una sola (``mode=ro`` +
    ``query_only``), sin poder adjuntar otras ni cargar extensiones. Lo que tarde más de ``seconds`` se para."""
    path = Path(db_path).resolve()
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
    conn.execute("ATTACH DATABASE ? AS finder", (f"{Path(finder_path(str(path))).as_uri()}?mode=ro",))
    conn.execute("PRAGMA query_only = ON")

    def authorizer(action, *_args):
        return sqlite3.SQLITE_DENY if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH) else sqlite3.SQLITE_OK
    conn.set_authorizer(authorizer)
    deadline = time.monotonic() + seconds
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    return conn


def plan(conn: sqlite3.Connection, sql: str) -> list[dict]:
    """``EXPLAIN QUERY PLAN`` de una consulta tal como se apuntó (con sus ``?`` sin valor: el plan no depende de
    ellos)."""
    params: tuple | dict = ()
    for _ in range(30):
        try:
            rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
            break
        except sqlite3.ProgrammingError as exc:
            text = str(exc)
            many = re.search(r"uses (\d+)", text)
            named = re.search(r"binding parameter :(\w+)", text)
            if "is a named parameter" in text:                 # «:nombre»: van en un diccionario
                params = {}
            elif many:
                params = (None,) * int(many.group(1))
            elif named:
                params = dict(params) if isinstance(params, dict) else {}
                params[named.group(1)] = None
            else:
                raise
    else:
        raise sqlite3.ProgrammingError("demasiados parámetros")
    out = []
    for row in rows:
        detail = row[3]
        # «SCAN tabla» sin índice = recorre la tabla entera; con «USING INDEX» recorre el índice (mejor, pero entero)
        full = detail.startswith("SCAN ") and " USING " not in detail and "CONSTANT ROW" not in detail
        out.append({"id": row[0], "parent": row[1], "detail": detail, "full_scan": full,
                    "temp": "USE TEMP B-TREE" in detail})
    return out
