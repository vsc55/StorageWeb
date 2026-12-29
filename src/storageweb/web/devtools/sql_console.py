"""La base de datos, solo para leer (``mode=ro``, ``query_only``, sin más ATTACH, como mucho unos segundos): el plan de
una consulta (``/_dev/explain``) y la consola (``/_dev/sql``).
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import re
import sqlite3
import time

from flask import current_app, jsonify, request

from ...db.connection import finder_path
from .common import CONSOLE_ROWS, CONSOLE_SECONDS, bp


def _readonly() -> sqlite3.Connection:
    """Una conexión de solo lectura a la base de datos de la aplicación y al índice de Buscar, como si fueran una sola
    (``mode=ro`` + ``query_only``), sin poder adjuntar otras ni cargar extensiones: la consola SQL y el plan de las
    consultas."""
    path = Path(current_app.config["SW"]["database"]).resolve()
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
    conn.execute("ATTACH DATABASE ? AS finder", (f"{Path(finder_path(str(path))).as_uri()}?mode=ro",))
    conn.execute("PRAGMA query_only = ON")

    def authorizer(action, *_args):
        return sqlite3.SQLITE_DENY if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH) else sqlite3.SQLITE_OK
    conn.set_authorizer(authorizer)
    deadline = time.monotonic() + CONSOLE_SECONDS
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    return conn


def _plan(conn: sqlite3.Connection, sql: str) -> list[dict]:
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


@bp.post("/_dev/explain")
def explain():
    """El plan de una consulta: si usa un índice o recorre la tabla entera."""
    sql = str((request.get_json(silent=True) or {}).get("sql") or "").strip()
    if not sql:
        return jsonify(error="falta la consulta"), 400
    try:
        with closing(_readonly()) as conn:
            plan = _plan(conn, sql)
    except sqlite3.Error as exc:
        return jsonify(error=str(exc))
    return jsonify(plan=plan, full_scans=sum(1 for p in plan if p["full_scan"]))


def _cell(value):
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "…"
    return value


@bp.post("/_dev/sql")
def console():
    """Una consulta de solo lectura (las primeras :data:`CONSOLE_ROWS` filas, :data:`CONSOLE_SECONDS` como mucho)."""
    sql = str((request.get_json(silent=True) or {}).get("sql") or "").strip().rstrip(";")
    if not sql:
        return jsonify(error="escribe una consulta"), 400
    started = time.perf_counter()
    try:
        with closing(_readonly()) as conn:
            cur = conn.execute(sql)
            rows = cur.fetchmany(CONSOLE_ROWS + 1)
            columns = [d[0] for d in cur.description or ()]
    except sqlite3.Error as exc:
        text = str(exc)
        if "interrupted" in text:
            text = f"se paró: tardaba más de {CONSOLE_SECONDS} s"
        elif "not authorized" in text or "readonly" in text:
            text = "no se puede: la consola es solo para leer"
        return jsonify(error=text)
    return jsonify(columns=columns, rows=[[_cell(v) for v in r] for r in rows[:CONSOLE_ROWS]],
                   has_more=len(rows) > CONSOLE_ROWS, ms=round((time.perf_counter() - started) * 1000, 1))
