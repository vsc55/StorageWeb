"""Herramientas de desarrollo del servidor: solo con ``serve --dev`` (Flask en depuración); en producción no se instala
nada.

Recogen lo que pasa en cada petición, para el panel de ``static/js/debug.js``:

* las consultas SQL con su tiempo y sus parámetros (una conexión que las cronometra, :class:`TimedConnection`), y las
  repetidas, que delatan una consulta por fila;
* las plantillas que se pintan y lo que tarda cada una;
* lo que deja la petición: los eventos de auditoría, las notificaciones puestas en cola y los mensajes del log;
* los textos que salen sin traducir (el idioma no es el inglés y el texto no está en el catálogo).

La página que se pinta lo lleva en ``#sw-debug`` (:func:`page_info`, desde ``templating.dev_info``); todas las peticiones
(también las acciones por detrás y los envíos que redirigen) se guardan en memoria, las últimas :data:`KEEP`, y el panel
las pide en ``/_dev/requests`` (solo desde el propio equipo).

«Ver como» en otro idioma sin tocar la configuración: ``?_lang=en`` (se recuerda en la sesión; ``?_lang=off`` lo quita).
"""
from __future__ import annotations

import itertools
import logging
import sqlite3
import threading
import time
from collections import deque

from flask import Blueprint, Flask, g, has_request_context, jsonify, request, session

from .. import i18n

KEEP = 60                    # peticiones que se recuerdan
MAX_SQL = 400                # consultas que se apuntan por petición
SLOW_SQL_MS = 20             # una consulta lenta
REPEATED = 3                 # la misma consulta tantas veces: repetida
SECRET_KEYS = {"sid"}       # el identificador de la sesión (cerrarla es borrar su fila: quien lo tenga, la usa)
SECRET_WORDS = ("csrf", "token", "secret", "password", "passwd", "code", "key", "nonce", "verifier", "state", "proof")

_recent: deque = deque(maxlen=KEEP)
_ids = itertools.count(1)
_lock = threading.Lock()

bp = Blueprint("devtools", __name__)


# --------------------------------------------------------------------------- lo de cada petición

def _notes() -> dict | None:
    return g.get("sw_dev") if has_request_context() else None


class TimedCursor(sqlite3.Cursor):
    """Un cursor que apunta cada consulta de la petición con lo que tarda (hasta la primera fila: el resto se lee al
    recorrer el resultado) y sus parámetros."""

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


class TimedConnection(sqlite3.Connection):
    """La conexión de las peticiones en desarrollo (``context.get_db``): todo pasa por :class:`TimedCursor`."""

    def cursor(self, factory=TimedCursor):
        return super().cursor(factory)

    def execute(self, sql, parameters=()):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, seq_of_parameters):
        return self.cursor().executemany(sql, seq_of_parameters)


def _note_sql(sql: str, parameters, started: float) -> None:
    notes = _notes()
    if notes is None or len(notes["sql"]) >= MAX_SQL:
        return
    notes["sql"].append({"sql": " ".join(str(sql).split())[:500], "params": repr(parameters)[:160],
                         "ms": round((time.perf_counter() - started) * 1000, 2)})


def _before_template(_app, template, context):
    notes = _notes()
    if notes is not None:
        notes["rendering"].append((template.name, time.perf_counter()))


def _after_template(_app, template, context):
    notes = _notes()
    if notes is None or not notes["rendering"]:
        return
    name, started = notes["rendering"].pop()
    took = round((time.perf_counter() - started) * 1000, 1)
    notes["templates"].append({"name": name, "ms": took})
    if not notes["rendering"]:                     # solo la de fuera: las incluidas ya están dentro de su tiempo
        notes["render_ms"] += took


def _on_audit(conn, event: dict) -> None:
    notes = _notes()
    if notes is not None:
        notes["audit"].append({k: event.get(k) for k in ("action", "level", "user", "target", "detail")})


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
    g.sw_dev = {"t0": time.perf_counter(), "sql": [], "templates": [], "rendering": [], "render_ms": 0.0,
                "audit": [], "notify": [], "logs": [], "untranslated": []}


def _view_as_language() -> None:
    """``?_lang=xx``: la página en ese idioma (se recuerda en la sesión); ``?_lang=off`` vuelve al de siempre. Va
    después de ``guards.select_locale``: cambia el idioma que eligió."""
    wanted = request.args.get("_lang")
    if wanted == "off":
        session.pop("sw_dev_lang", None)
    elif i18n.normalize(wanted):
        session["sw_dev_lang"] = i18n.normalize(wanted)
    forced = session.get("sw_dev_lang")
    if forced and g.get("locale_token") is not None:
        i18n.reset_locale(g.locale_token)
        g.locale_token = i18n.set_locale(forced)


def _summary(notes: dict) -> dict:
    """Lo apuntado, para el panel: las consultas (con las repetidas y el total), las plantillas, lo que dejó."""
    sql = notes["sql"]
    counts: dict[str, int] = {}
    for q in sql:
        counts[q["sql"]] = counts.get(q["sql"], 0) + 1
    repeated = sorted(({"times": n, "sql": text} for text, n in counts.items() if n >= REPEATED),
                      key=lambda r: -r["times"])
    sql_ms = round(sum(q["ms"] for q in sql), 1)
    return {"sql": sql, "sql_count": len(sql), "sql_ms": sql_ms, "repeated": repeated,
            "slow": [q for q in sql if q["ms"] >= SLOW_SQL_MS],
            # las que aún se están pintando (la página, cuando la pide dev_info): sin tiempo todavía
            "templates": notes["templates"] + [{"name": name, "ms": None} for name, _ in reversed(notes["rendering"])],
            "render_ms": round(notes["render_ms"], 1), "audit": notes["audit"], "notify": notes["notify"],
            "logs": notes["logs"], "untranslated": notes["untranslated"]}


def _finish(response):
    notes = g.get("sw_dev")
    path = request.path
    if notes is None or path.startswith(("/static/", "/_dev/")) or path == "/favicon.ico":
        return response
    record = {"id": next(_ids), "at": time.strftime("%H:%M:%S"), "method": request.method,
              "path": request.full_path.rstrip("?"), "endpoint": request.endpoint or "", "status": response.status_code,
              "ms": round((time.perf_counter() - notes["t0"]) * 1000, 1), **_summary(notes)}
    record["sql"] = record["sql"][:150]
    with _lock:
        _recent.append(record)
    response.headers["X-SW-Debug"] = str(record["id"])
    return response


# --------------------------------------------------------------------------- lo de la página que se pinta

def _masked(key: str, value) -> object:
    if key.lower() in SECRET_KEYS or any(word in key.lower() for word in SECRET_WORDS):
        return "••••"
    text = value if isinstance(value, (str, int, float, bool)) or value is None else repr(value)
    return text[:300] if isinstance(text, str) else text


def _page_settings() -> list[dict]:
    """En una página de ajustes, cada campo de la página con su valor (los secretos, tapados), su origen y si está
    bloqueado (config.json o el entorno)."""
    if request.endpoint != "settings.section":
        return []
    from ..settings import fields  # noqa: PLC0415
    from .context import get_db, runtime, settings  # noqa: PLC0415
    section = (request.view_args or {}).get("name")
    cfg = settings()
    origins = runtime().origins(get_db())
    rows = []
    for path, field in fields.FIELDS.items():
        if fields.page_of(path) != section:
            continue
        value = cfg
        for part in path.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        rows.append({"path": path, "label": str(fields.label(path)),
                     "value": "••••" if fields.is_secret(path) and value else value,
                     "origin": origins.get(path, "default"), "locked": runtime().lock_of(path) or ""})
    return rows


def page_info() -> dict:
    """Lo de esta petición hasta ahora (se pinta la página): para ``#sw-debug``."""
    notes = g.get("sw_dev")
    data = _summary(notes) if notes else {}
    data["session"] = {k: _masked(k, v) for k, v in session.items() if not k.startswith("_")}
    data["settings"] = _page_settings()
    data["view_as_lang"] = session.get("sw_dev_lang")
    return data


@bp.get("/_dev/requests")
def recent_requests():
    """Las últimas peticiones (``?after=<id>``: solo las nuevas). Solo desde el propio equipo."""
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify(error="solo desde el propio equipo"), 403
    after = request.args.get("after", type=int) or 0
    with _lock:
        found = [r for r in _recent if r["id"] > after]
    return jsonify(requests=found)


# --------------------------------------------------------------------------- instalar

def init_devtools(app: Flask) -> None:
    """Solo en desarrollo (``serve --dev`` lo llama antes de arrancar, con ``app.debug``): los ganchos de cada
    petición, la conexión cronometrada y ``/_dev/requests``. Los de antes de la petición van al final de la lista: el
    de «ver como» en otro idioma tiene que ir después de ``guards.select_locale``."""
    if not app.debug or app.extensions.get("storageweb.devtools"):
        return
    app.extensions["storageweb.devtools"] = True
    from flask import before_render_template, template_rendered  # noqa: PLC0415
    from ..db.repositories import audit as audit_repo  # noqa: PLC0415
    from ..db.repositories import notifications as notifications_repo  # noqa: PLC0415

    app.before_request_funcs.setdefault(None, []).insert(0, _start)    # antes que nada: lo demás ya apunta
    app.before_request(_view_as_language)                              # tras guards.select_locale
    app.after_request(_finish)
    app.config["SW_DB_FACTORY"] = TimedConnection
    before_render_template.connect(_before_template, app, weak=False)
    template_rendered.connect(_after_template, app, weak=False)
    audit_repo.listen(_on_audit)
    notifications_repo.watch(_on_notification)
    i18n.on_missing(_on_missing)
    handler = _RequestLog(level=logging.INFO)
    logging.getLogger().addHandler(handler)
    if logging.getLogger().level > logging.INFO or logging.getLogger().level == logging.NOTSET:
        logging.getLogger("storageweb").setLevel(logging.INFO)
    app.register_blueprint(bp)
