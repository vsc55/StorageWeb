"""La base de datos, solo para leer: el plan de una consulta y la consola SQL del panel DEV (``web/devtools``)."""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path

from ..databases import SQLITE, engine_of
from .connection import StorageConnection, finder_path, server_engine


def open_readonly(database: str, seconds: float, sql: str) -> StorageConnection:
    """Una conexión de solo lectura para preguntar ``sql``. Lo que tarde más de ``seconds`` se para. Con SQLite, la base
    de datos y el índice de Buscar se ven como una sola; con un servidor, ``sql`` dice cuál de las dos hace falta."""
    index = Path(finder_path(database)).resolve()
    if engine_of(database) == SQLITE:
        return _open_files(Path(database).resolve(), index, seconds)
    if re.search(r"\bfinder_", sql):
        return _open_files(index, None, seconds)
    return server_engine(engine_of(database)).open_readonly(database, seconds)


def _open_files(path: Path, index: Path | None, seconds: float) -> StorageConnection:
    """``mode=ro`` y ``query_only``, sin poder adjuntar otras ni cargar extensiones."""
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2, factory=StorageConnection)
    if index is not None:
        conn.execute("ATTACH DATABASE ? AS finder", (f"{index.as_uri()}?mode=ro",))
    conn.execute("PRAGMA query_only = ON")

    def authorizer(action, *_args):
        return sqlite3.SQLITE_DENY if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH) else sqlite3.SQLITE_OK
    conn.set_authorizer(authorizer)
    deadline = time.monotonic() + seconds
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    return conn


def plan(conn: StorageConnection, sql: str) -> list[dict]:
    """Los pasos de una consulta tal como se apuntó (con sus ``?`` sin valor: el plan no depende de ellos)."""
    if conn.engine != SQLITE:
        return server_engine(conn.engine).plan(conn, sql)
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
