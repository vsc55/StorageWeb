"""La base de datos, solo para leer y como mucho unos segundos (``db/readonly.py``): el plan de una consulta
(``/_dev/explain``) y la consola (``/_dev/sql``).
"""
from __future__ import annotations

from contextlib import closing
import time

from flask import current_app, jsonify, request

from ...db.readonly import open_readonly, plan
from ...db.types import Connection, DatabaseError
from .common import CONSOLE_ROWS, CONSOLE_SECONDS, bp


def _readonly(sql: str = "") -> Connection:
    return open_readonly(current_app.config["SW"]["database"], CONSOLE_SECONDS, sql)


@bp.post("/_dev/explain")
def explain():
    """El plan de una consulta: si usa un índice o recorre la tabla entera."""
    sql = str((request.get_json(silent=True) or {}).get("sql") or "").strip()
    if not sql:
        return jsonify(error="falta la consulta"), 400
    try:
        with closing(_readonly(sql)) as conn:
            steps = plan(conn, sql)
    except DatabaseError as exc:
        return jsonify(error=str(exc))
    return jsonify(plan=steps, full_scans=sum(1 for p in steps if p["full_scan"]))


def _cell(value):
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, str) and len(value) > 300:
        return value[:300] + "…"
    return value if isinstance(value, (str, int, float, type(None))) else str(value)


@bp.post("/_dev/sql")
def console():
    """Una consulta de solo lectura (las primeras :data:`CONSOLE_ROWS` filas, :data:`CONSOLE_SECONDS` como mucho)."""
    sql = str((request.get_json(silent=True) or {}).get("sql") or "").strip().rstrip(";")
    if not sql:
        return jsonify(error="escribe una consulta"), 400
    started = time.perf_counter()
    try:
        with closing(_readonly(sql)) as conn:
            cur = conn.execute(sql)
            rows = cur.fetchmany(CONSOLE_ROWS + 1)
            columns = [d[0] for d in cur.description or ()]
    except DatabaseError as exc:
        text = str(exc)
        if "interrupted" in text:
            text = f"se paró: tardaba más de {CONSOLE_SECONDS} s"
        elif "not authorized" in text or "readonly" in text:
            text = "no se puede: la consola es solo para leer"
        return jsonify(error=text)
    return jsonify(columns=columns, rows=[[_cell(v) for v in r] for r in rows[:CONSOLE_ROWS]],
                   has_more=len(rows) > CONSOLE_ROWS, ms=round((time.perf_counter() - started) * 1000, 1))
