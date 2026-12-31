"""Lo de cada petición: las consultas SQL (``TimedConnection``: su tiempo, sus parámetros y de dónde salen), lo que deja
(auditoría, notificaciones, log, textos sin traducir, el error con su traza), el resumen y guardarla; y verlas
(``/_dev/requests``, una entera con su perfil).
"""
from __future__ import annotations

import cProfile
import functools
import logging
from pathlib import Path
import pstats
import re
import sys
import time
import traceback

from flask import abort, g, jsonify, request

from ...db.types import Connection, Cursor
from ...db.connection import FinderConnection, StorageConnection
from .common import (MASKED_TABLES, MAX_SQL, PACKAGE, PROFILE_ROWS, REPEATED, SLOW_SQL_MS, _ids, _lock, _notes,
    _profiling, _recent, bp)
from .template_marks import keep


CONNECTIONS = ("db/connection.py", "db/server.py", "db/postgresql.py", "db/mysql.py")
_MASKED_SQL = re.compile(r"\b(" + "|".join(MASKED_TABLES) + r")\b", re.I)


@functools.lru_cache(maxsize=4096)
def _relative(filename: str) -> tuple[Path, str | None]:
    """El fichero de un marco y su ruta dentro del paquete (``None`` si es de fuera), una vez por fichero: ``resolve``
    toca el disco y se pedía por cada marco de cada consulta (en Windows, la mayor parte del tiempo de una página)."""
    path = Path(filename)
    try:
        return path, path.resolve().relative_to(PACKAGE).as_posix()
    except ValueError:
        return path, None


def _where(depth: int = 3) -> list[dict]:
    """De dónde sale lo que se está haciendo: los primeros ``depth`` sitios del código de StorageWeb que lo llamaron
    (sin este módulo ni la conexión), con su ruta para abrirlos."""
    out = []
    frame = sys._getframe(2)
    while frame is not None and len(out) < depth:
        path, rel = _relative(frame.f_code.co_filename)
        # sin este módulo, la conexión ni los envoltorios de los decoradores (login_required…): no dicen nada
        if rel and not rel.startswith("web/devtools/") and rel not in CONNECTIONS and frame.f_code.co_name != "wrapper":
            out.append({"place": f"{rel}:{frame.f_lineno}", "fn": frame.f_code.co_name, "file": str(path),
                        "line": frame.f_lineno})
        frame = frame.f_back
    return out


class TimedCursor(Cursor):
    """Un cursor que apunta cada consulta de la petición con lo que tarda (hasta la primera fila: el resto se lee al
    recorrer el resultado), sus parámetros y de dónde sale."""

    def execute(self, sql, parameters=()):
        started = time.perf_counter()
        try:
            return super().execute(sql, parameters)
        finally:
            _note_sql(sql, parameters, started)

    def executemany(self, sql, seq_of_parameters):
        started = time.perf_counter()
        try:
            return super().executemany(sql, seq_of_parameters)
        finally:
            _note_sql(sql, "(varias)", started)


class _Timed(Connection):
    """Todo lo que se le pide pasa por :class:`TimedCursor`."""

    def cursor(self, factory=TimedCursor):
        return super().cursor(factory)

    def execute(self, sql, parameters=()):
        self.begin_if_writes(sql)
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, seq_of_parameters):
        self.begin_if_writes(sql)
        return self.cursor().executemany(sql, seq_of_parameters)


class _TimedFinder(_Timed, FinderConnection):
    """La del índice de Buscar."""


class TimedConnection(_Timed, StorageConnection):
    """La conexión de las peticiones en desarrollo (``context.get_db``)."""

    finder_class = _TimedFinder

    @staticmethod
    def note(sql, parameters, started):
        """Lo mismo, de la conexión con un servidor."""
        _note_sql(sql, parameters, started)


def _sql_params(sql: str, parameters) -> str:
    """Los parámetros de una consulta, para el panel; los de las tablas de :data:`MASKED_TABLES` (el identificador
    de la sesión), tapados uno a uno."""
    if not _MASKED_SQL.search(sql):
        return repr(parameters)[:160]
    if isinstance(parameters, dict):
        return repr({k: "••••" for k in parameters})[:160]
    try:
        return repr(tuple("••••" for _ in parameters))[:160]
    except TypeError:
        return "••••"


def _note_sql(sql: str, parameters, started: float) -> None:
    notes = _notes()
    if notes is None or len(notes["sql"]) >= MAX_SQL:
        return
    notes["sql"].append({"sql": " ".join(str(sql).split())[:500], "params": _sql_params(str(sql), parameters),
                         "ms": round((time.perf_counter() - started) * 1000, 2), "where": _where()})


def _on_exception(_app, exception, **_extra) -> None:
    """Un error sin capturar (el 500): su traza, de fuera a dentro, cada línea con su fichero (para abrirlo)."""
    notes = _notes()
    if notes is None:
        return
    frames = []
    for frame in traceback.extract_tb(exception.__traceback__)[-30:]:
        path = Path(frame.filename)
        try:
            rel = path.resolve().relative_to(PACKAGE).as_posix()
        except (ValueError, OSError):
            rel = None
        frames.append({"place": f"{rel or path.name}:{frame.lineno}", "fn": frame.name, "file": frame.filename,
                       "line": frame.lineno, "code": (frame.line or "")[:200], "ours": bool(rel)})
    notes["error"] = {"type": type(exception).__name__, "message": str(exception)[:500], "frames": frames}


def _on_audit(conn, event: dict) -> None:
    notes = _notes()
    if notes is not None:
        notes["audit"].append({k: event.get(k) for k in ("action", "level", "username", "target", "detail")})


def _on_notification(event: str, channel: str, audience: str, user_id) -> None:
    notes = _notes()
    if notes is not None:
        notes["notify"].append({"event": event, "channel": channel, "audience": audience, "user_id": user_id})


def _on_missing(message: str) -> None:
    notes = _notes()
    if notes is not None and message not in notes["untranslated"] and len(notes["untranslated"]) < 200:
        notes["untranslated"].append(message)


class _RequestLog(logging.Handler):
    """Los mensajes del log que salen durante la petición (avisos de Python, los de StorageWeb)."""

    def emit(self, record: logging.LogRecord) -> None:
        notes = _notes()
        if notes is None or len(notes["logs"]) >= 100:
            return
        try:
            notes["logs"].append({"level": record.levelname, "logger": record.name, "message": record.getMessage()[:400]})
        except Exception:      # noqa: BLE001 (un mensaje mal formado no rompe la petición)
            pass


def _start() -> None:
    g.sw_dev = {"id": next(_ids), "t0": time.perf_counter(), "sql": [], "templates": [], "rendering": [],
                "render_ms": 0.0, "audit": [], "notify": [], "logs": [], "untranslated": [], "contexts": {},
                "error": None}
    if request.args.get("_profile") and not _dev_path() and _profiling.acquire(blocking=False):
        profiler = cProfile.Profile()
        try:
            profiler.enable()
        except ValueError:                      # otro perfilador ya activo (un depurador)
            _profiling.release()
        else:
            g.sw_dev["profiler"] = profiler


def _dev_path() -> bool:
    # ni los ficheros, ni el panel, ni lo que las páginas preguntan solas cada pocos segundos (web/live.py)
    return request.path.startswith(("/static/", "/_dev/")) or request.path in ("/favicon.ico", "/changes")


def _summary(notes: dict) -> dict:
    """Lo apuntado, para el panel: las consultas (con las repetidas y el total), las plantillas, lo que dejó."""
    sql = notes["sql"]
    counts: dict[str, int] = {}
    for q in sql:
        counts[q["sql"]] = counts.get(q["sql"], 0) + 1
    repeated = []
    for text, n in counts.items():
        if n >= REPEATED:
            # cada sitio distinto que la pidió, con cuántas veces (la misma consulta suele venir de varios)
            origins: dict[tuple, dict] = {}
            for q in sql:
                if q["sql"] == text:
                    key = tuple(w["place"] for w in q["where"])
                    origins.setdefault(key, {"times": 0, "where": q["where"]})["times"] += 1
            repeated.append({"times": n, "sql": text, "where": next(iter(origins.values()))["where"],
                             "origins": list(origins.values())})
    repeated.sort(key=lambda r: -r["times"])
    return {"sql": sql, "sql_count": len(sql), "sql_ms": round(sum(q["ms"] for q in sql), 1), "repeated": repeated,
            "slow": [q for q in sql if q["ms"] >= SLOW_SQL_MS],
            # las que aún se están pintando (la página, cuando la pide dev_info): sin tiempo todavía
            "templates": notes["templates"] + [{"name": name, "ms": None} for name, _ in reversed(notes["rendering"])],
            "render_ms": round(notes["render_ms"], 1), "audit": notes["audit"], "notify": notes["notify"],
            "logs": notes["logs"], "untranslated": notes["untranslated"], "error": notes.get("error")}


def _record(notes: dict, status: int) -> dict:
    """Guarda la petición entre las recientes (una sola vez) con lo que dejó y, si se perfiló, su perfil."""
    notes["recorded"] = True
    profiler = notes.pop("profiler", None)
    profile = None
    if profiler is not None:
        profiler.disable()
        _profiling.release()
        profile = _profile_rows(profiler)
    record = {"id": notes["id"], "at": time.strftime("%H:%M:%S"), "method": request.method,
              "path": request.full_path.rstrip("?"), "endpoint": request.endpoint or "", "status": status,
              "ms": round((time.perf_counter() - notes["t0"]) * 1000, 1), **_summary(notes)}
    record["sql"] = record["sql"][:150]
    if profile is not None:
        record["profile"] = profile
    with _lock:
        _recent.append(record)
    keep(notes["id"], notes["contexts"])            # el contexto de sus plantillas, para verlo si se pide
    return record


def _finish(response):
    notes = g.get("sw_dev")
    if notes is None or _dev_path():
        return response
    record = _record(notes, response.status_code)
    response.headers["X-StorageWeb-Debug"] = str(record["id"])
    return response


@bp.get("/_dev/requests")
def recent_requests():
    """Las últimas peticiones (``?after=<id>``: solo las nuevas)."""
    after = request.args.get("after", type=int) or 0
    with _lock:
        found = [r for r in _recent if r["id"] > after]
    return jsonify(requests=found)


@bp.get("/_dev/requests/<int:entry_id>")
def one_request(entry_id: int):
    """Una petición de las recientes, con su perfil si se pidió con ``?_profile=1``."""
    with _lock:
        found = next((r for r in _recent if r["id"] == entry_id), None)
    if found is None:
        abort(404)
    return jsonify(found)


def _profile_rows(profiler) -> list[dict]:
    """Las funciones que más tiempo se llevaron: primero las de StorageWeb."""
    stats = pstats.Stats(profiler)
    rows = []
    for (file, line, fn), (_cc, calls, own, total, _callers) in stats.stats.items():
        path = Path(file)
        try:
            rel = path.resolve().relative_to(PACKAGE).as_posix()
        except (ValueError, OSError):
            rel = None
        rows.append({"fn": fn, "place": f"{rel}:{line}" if rel else f"{path.name}:{line}", "file": file if rel else "",
                     "line": line, "calls": calls, "own_ms": round(own * 1000, 2), "total_ms": round(total * 1000, 2),
                     "ours": bool(rel) and rel != "web/devtools.py"})
    rows.sort(key=lambda r: -r["total_ms"])
    ours = [r for r in rows if r["ours"]][:PROFILE_ROWS]
    others = sorted((r for r in rows if not r["ours"]), key=lambda r: -r["own_ms"])[:PROFILE_ROWS]
    return ours + others
