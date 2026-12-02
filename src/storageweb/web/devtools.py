"""Herramientas de desarrollo del servidor: solo con ``serve --dev`` (Flask en depuración); en producción no se instala
nada.

Recogen lo que pasa en cada petición, para el panel de ``static/js/debug.js``:

* las consultas SQL con su tiempo, sus parámetros y **de dónde salen** (el fichero y la línea de Python que la lanzó),
  y las repetidas, que delatan una consulta por fila;
* las plantillas que se pintan, lo que tarda cada una y su fichero; con :class:`_DevTemplate`, cada plantilla y cada
  bloque dejan en el HTML una marca invisible (``<!--sw-tpl nombre-->`` … ``<!--/sw-tpl nombre-->``) para que el panel
  diga de qué plantilla sale un elemento;
* lo que deja la petición: los eventos de auditoría, las notificaciones puestas en cola y los mensajes del log;
* los textos que salen sin traducir (el idioma no es el inglés y el texto no está en el catálogo).

La página que se pinta lo lleva en ``#sw-debug`` (:func:`page_info`, desde ``templating.dev_info``); todas las peticiones
(también las acciones por detrás y los envíos que redirigen) se guardan en memoria, las últimas :data:`KEEP`, y el panel
las pide en ``/_dev/requests``. Y para probar sin montar el escenario a mano:

* «Ver como» otro idioma (``?_lang=en``), otra persona (``?_as=user:<uid>``) o un rol (``?_as=role:<clave>``): se
  recuerda en la sesión hasta ``off``; persona o rol, solo si quien está de verdad es administrador;
* el correo de prueba: las notificaciones no se envían, se guardan y el panel enseña cómo quedarían
  (``/_dev/outbox``); se puede apagar;
* simular lentitud o un fallo en las siguientes peticiones (``/_dev/simulate``) y adelantar el reloj (``/_dev/clock``);
* lo que corre por detrás (el programador, los trabajos, las tareas) y las cachés del proceso, con un botón para
  vaciarlas.

Todo lo de ``/_dev/`` contesta solo desde el propio equipo.
"""
from __future__ import annotations

import inspect
import itertools
import logging
import sqlite3
import sys
import threading
import time
from collections import deque
from datetime import timedelta
from pathlib import Path

import jinja2
import jinja2.runtime
from flask import Blueprint, Flask, abort, current_app, g, has_request_context, jsonify, request, session

from .. import clock, i18n

KEEP = 60                    # peticiones que se recuerdan
MAX_SQL = 400                # consultas que se apuntan por petición
SLOW_SQL_MS = 20             # una consulta lenta
REPEATED = 3                 # la misma consulta tantas veces: repetida
SECRET_KEYS = {"sid"}       # el identificador de la sesión (cerrarla es borrar su fila: quien lo tenga, la usa)
SECRET_WORDS = ("csrf", "token", "secret", "password", "passwd", "code", "key", "nonce", "verifier", "state", "proof")
PACKAGE = Path(__file__).resolve().parents[1]          # src/storageweb
OUTBOX_KEEP = 50

_recent: deque = deque(maxlen=KEEP)
_outbox: deque = deque(maxlen=OUTBOX_KEEP)
_ids = itertools.count(1)
_lock = threading.Lock()
_state = {"capture": True, "delay_ms": 0, "status": 0, "times": 0}
_installed: dict = {}         # lo que se cambió al instalar, para deshacerlo (uninstall, los tests)

bp = Blueprint("devtools", __name__)


# --------------------------------------------------------------------------- lo de cada petición

def _notes() -> dict | None:
    return g.get("sw_dev") if has_request_context() else None


def _where(depth: int = 3) -> list[dict]:
    """De dónde sale lo que se está haciendo: los primeros ``depth`` sitios del código de StorageWeb que lo llamaron
    (sin este módulo ni la conexión), con su ruta para abrirlos."""
    out = []
    frame = sys._getframe(2)
    while frame is not None and len(out) < depth:
        path = Path(frame.f_code.co_filename)
        try:
            rel = path.resolve().relative_to(PACKAGE).as_posix()
        except ValueError:
            rel = None
        # sin este módulo, la conexión ni los envoltorios de los decoradores (login_required…): no dicen nada
        if rel and rel not in ("web/devtools.py", "db/connection.py") and frame.f_code.co_name != "wrapper":
            out.append({"at": f"{rel}:{frame.f_lineno}", "fn": frame.f_code.co_name, "file": str(path),
                        "line": frame.f_lineno})
        frame = frame.f_back
    return out


class TimedCursor(sqlite3.Cursor):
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
                         "ms": round((time.perf_counter() - started) * 1000, 2), "where": _where()})


# --------------------------------------------------------------------------- plantillas

def _marked(func, label: str):
    """Envuelve el pintado de una plantilla o de un bloque para dejar sus marcas alrededor. Solo lo que es marcado
    HTML (empieza por «<»): no un texto (un título, el valor de un atributo, JSON). El documento entero, con la marca
    después del ``<!doctype>`` (un comentario antes pondría el navegador en modo de compatibilidad)."""
    def render(context):
        chunks = func(context)
        head = []
        for chunk in chunks:
            head.append(chunk)
            if chunk.strip():
                break
        first = "".join(head).lstrip()
        if not first.startswith("<"):
            yield from head
            yield from chunks
            return
        if first[:9].lower() == "<!doctype":
            end = first.index(">") + 1
            yield first[:end]
            yield f"<!--sw-tpl {label}-->"
            yield first[end:]
        else:
            yield f"<!--sw-tpl {label}-->"
            yield from head
        yield from chunks
        yield f"<!--/sw-tpl {label}-->"
    _WRAPPED[func] = render
    return render


_WRAPPED: dict = {}           # el pintado de cada bloque → su envoltorio con marcas (para {{ super() }})


class _DevContext(jinja2.runtime.Context):
    """``{{ super() }}`` busca el bloque que llama entre los de la plantilla, y el código compilado se nombra a sí
    mismo con la función sin envolver: se le da la envuelta."""

    def super(self, name, current):
        return super().super(name, _WRAPPED.get(current, current))


class _DevTemplate(jinja2.Template):
    """Las plantillas en desarrollo: cada una (y cada bloque) marca en el HTML dónde empieza y acaba lo suyo."""

    @classmethod
    def _from_namespace(cls, environment, namespace, globals):
        t = super()._from_namespace(environment, namespace, globals)
        name = t.name or "?"
        if name.endswith(".html"):
            t.root_render_func = _marked(t.root_render_func, name)
            t.blocks = {key: _marked(fn, f"{name}#{key}") for key, fn in t.blocks.items()}
        return t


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


_template_files: dict[str, str] = {}


def _templates_on_disk() -> dict[str, str]:
    """Cada plantilla → su fichero (para abrirla en el editor)."""
    if not _template_files:
        loader = current_app.jinja_env.loader
        for name in loader.list_templates():
            try:
                _template_files[name] = loader.get_source(current_app.jinja_env, name)[1]
            except jinja2.TemplateNotFound:
                pass
    return _template_files


# --------------------------------------------------------------------------- lo que deja la petición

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


# --------------------------------------------------------------------------- el correo de prueba

def _outbox_add(channel: str, **message) -> str:
    entry = {"id": next(_ids), "at": time.strftime("%H:%M:%S"), "channel": channel, **message}
    with _lock:
        _outbox.append(entry)
    return f"(desarrollo: no se envió; en el panel, #{entry['id']})"


def _capturing(channel: str, original, keep):
    """Envuelve el envío de un canal: con el correo de prueba encendido, guarda lo que se enviaría (``keep`` saca de
    los argumentos lo que se enseña) y no envía nada."""
    def send(*args, **kwargs):
        if not _state["capture"]:
            return original(*args, **kwargs)
        return _outbox_add(channel, **keep(*args, **kwargs))
    return send


def _install_outbox() -> None:
    from ..core.notify import channels, m365  # noqa: PLC0415
    patches = {
        (channels, "send_email"): lambda cfg, to, subject, text, html: {"to": list(to), "subject": subject,
                                                                         "text": text, "html": html},
        (m365, "send"): lambda conn, key, cfg, to, subject, html: {"to": list(to), "subject": subject, "html": html,
                                                                   "via": "Microsoft 365"},
        (channels, "send_teams"): lambda cfg, card: {"card": card},
        (channels, "send_telegram"): lambda cfg, texts, chats=None, silent=False, thread=None: {
            "to": list(chats or cfg["notifications"]["telegram"]["chats"]), "texts": list(texts), "silent": silent,
            "thread": thread},
        (channels, "send_webhook"): lambda cfg, payload: {"payload": payload},
    }
    for (module, name), keep in patches.items():
        original = getattr(module, name)
        _installed.setdefault("patches", []).append((module, name, original))
        setattr(module, name, _capturing(name.replace("send_", "") if module is channels else "m365", original, keep))


# --------------------------------------------------------------------------- antes y después de cada petición

def _start() -> None:
    g.sw_dev = {"t0": time.perf_counter(), "sql": [], "templates": [], "rendering": [], "render_ms": 0.0,
                "audit": [], "notify": [], "logs": [], "untranslated": []}


def _dev_path() -> bool:
    return request.path.startswith(("/static/", "/_dev/")) or request.path == "/favicon.ico"


def _simulate() -> None:
    """Las siguientes peticiones (no las del panel ni los ficheros estáticos), más lentas o con un fallo."""
    if _dev_path() or not _state["times"]:
        return
    with _lock:
        if not _state["times"]:
            return
        _state["times"] -= 1
        delay, status = _state["delay_ms"], _state["status"]
    if delay:
        time.sleep(delay / 1000)
    if status:
        abort(status)


def _view_as() -> None:
    """«Ver como»: ``?_lang=xx`` otro idioma; ``?_as=user:<uid>`` otra persona o ``?_as=role:<clave>`` un rol (solo si
    quien está de verdad es administrador); ``off`` lo quita. Se recuerda en la sesión. Va después de
    ``guards.load_current_user`` y ``select_locale``: cambia la persona y el idioma que eligieron."""
    wanted = request.args.get("_lang")
    if wanted == "off":
        session.pop("sw_dev_lang", None)
    elif i18n.normalize(wanted):
        session["sw_dev_lang"] = i18n.normalize(wanted)
    forced = session.get("sw_dev_lang")
    if forced and g.get("locale_token") is not None:
        i18n.reset_locale(g.locale_token)
        g.locale_token = i18n.set_locale(forced)
    real = g.get("user")
    who = request.args.get("_as")
    if who == "off":
        session.pop("sw_dev_as", None)
    elif who and real is not None and real["role"] == "admin":
        session["sw_dev_as"] = who
    spec = session.get("sw_dev_as")
    if not spec or real is None or real["role"] != "admin":
        return
    from ..db.repositories import users  # noqa: PLC0415
    from .context import get_db  # noqa: PLC0415
    kind, _, value = spec.partition(":")
    if kind == "role":
        user = dict(real)
        user["role"] = value
        label = f"rol {value}"
    else:
        found = users.get_by_uid(get_db(), value)
        if found is None:
            session.pop("sw_dev_as", None)
            return
        user, label = found, found["username"]
    g.user = user
    g.sw_dev_as = {"spec": spec, "label": label, "real": real["username"]}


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
                    key = tuple(w["at"] for w in q["where"])
                    origins.setdefault(key, {"times": 0, "where": q["where"]})["times"] += 1
            repeated.append({"times": n, "sql": text, "where": next(iter(origins.values()))["where"],
                             "origins": list(origins.values())})
    repeated.sort(key=lambda r: -r["times"])
    return {"sql": sql, "sql_count": len(sql), "sql_ms": round(sum(q["ms"] for q in sql), 1), "repeated": repeated,
            "slow": [q for q in sql if q["ms"] >= SLOW_SQL_MS],
            # las que aún se están pintando (la página, cuando la pide dev_info): sin tiempo todavía
            "templates": notes["templates"] + [{"name": name, "ms": None} for name, _ in reversed(notes["rendering"])],
            "render_ms": round(notes["render_ms"], 1), "audit": notes["audit"], "notify": notes["notify"],
            "logs": notes["logs"], "untranslated": notes["untranslated"]}


def _finish(response):
    notes = g.get("sw_dev")
    if notes is None or _dev_path():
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
    for path in fields.FIELDS:
        if fields.page_of(path) != section:
            continue
        value = cfg
        for part in path.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        rows.append({"path": path, "label": str(fields.label(path)),
                     "value": "••••" if fields.is_secret(path) and value else value,
                     "origin": origins.get(path, "default"), "locked": runtime().lock_of(path) or ""})
    return rows


def _view_source() -> dict | None:
    """El fichero y la línea de la vista de esta página (para abrirla en el editor)."""
    view = current_app.view_functions.get(request.endpoint or "")
    if view is None:
        return None
    view = inspect.unwrap(view)
    try:
        return {"file": inspect.getsourcefile(view), "line": inspect.getsourcelines(view)[1],
                "name": f"{view.__module__}.{view.__qualname__}"}
    except (OSError, TypeError):
        return None


def page_info() -> dict:
    """Lo de esta petición hasta ahora (se pinta la página): para ``#sw-debug``."""
    notes = g.get("sw_dev")
    data = _summary(notes) if notes else {}
    data["session"] = {k: _masked(k, v) for k, v in session.items() if not k.startswith("_")}
    data["settings"] = _page_settings()
    data["view_as_lang"] = session.get("sw_dev_lang")
    data["view_as"] = g.get("sw_dev_as")
    data["view_source"] = _view_source()
    data["template_files"] = _templates_on_disk()
    data["dev"] = {"capture": _state["capture"], "simulate": dict(_state), "clock_days": clock.offset().days,
                   "outbox": len(_outbox)}
    return data


# --------------------------------------------------------------------------- /_dev/

@bp.before_request
def _only_here():
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify(error="solo desde el propio equipo"), 403
    return None


@bp.get("/_dev/requests")
def recent_requests():
    """Las últimas peticiones (``?after=<id>``: solo las nuevas)."""
    after = request.args.get("after", type=int) or 0
    with _lock:
        found = [r for r in _recent if r["id"] > after]
    return jsonify(requests=found)


@bp.get("/_dev/outbox")
def outbox():
    """Lo que se habría enviado (sin el HTML: ese, en ``/_dev/outbox/<id>``)."""
    with _lock:
        found = [{k: v for k, v in m.items() if k != "html"} | {"has_html": bool(m.get("html"))} for m in _outbox]
    return jsonify(capture=_state["capture"], messages=found)


@bp.get("/_dev/outbox/<int:entry>")
def outbox_html(entry: int):
    """El correo como se vería: su HTML, con una CSP propia (los correos llevan estilos en línea)."""
    with _lock:
        found = next((m for m in _outbox if m["id"] == entry), None)
    if found is None or not found.get("html"):
        abort(404)
    response = current_app.response_class(found["html"], mimetype="text/html")
    response.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; img-src data: https:; "
                                                   "frame-ancestors 'self'")
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response


@bp.post("/_dev/outbox/capture")
def outbox_capture():
    _state["capture"] = bool((request.get_json(silent=True) or {}).get("on"))
    return jsonify(capture=_state["capture"])


@bp.post("/_dev/outbox/clear")
def outbox_clear():
    with _lock:
        _outbox.clear()
    return jsonify(ok=True)


@bp.post("/_dev/simulate")
def simulate():
    """Las siguientes ``times`` peticiones: ``delay_ms`` más lentas y, con ``status``, ese error."""
    body = request.get_json(silent=True) or {}
    with _lock:
        _state["delay_ms"] = max(0, min(int(body.get("delay_ms") or 0), 30000))
        _state["status"] = int(body.get("status") or 0) if int(body.get("status") or 0) in (400, 403, 404, 409, 500, 502, 503) else 0
        _state["times"] = max(0, min(int(body.get("times") or 0), 20))
    return jsonify(simulate=dict(_state))


@bp.post("/_dev/clock")
def shift_clock():
    """Adelanta (o atrasa) el reloj de la aplicación ``days`` días; 0 lo devuelve a la hora de verdad."""
    days = int((request.get_json(silent=True) or {}).get("days") or 0)
    clock.set_offset(timedelta(days=max(-365, min(days, 3650))))
    return jsonify(days=clock.offset().days, now=clock.now_iso())


@bp.get("/_dev/people")
def people():
    """Las personas y los roles para «Ver como»."""
    from ..core import roles  # noqa: PLC0415
    from ..db.repositories import users  # noqa: PLC0415
    from .context import get_db, settings  # noqa: PLC0415
    found = [{"uid": u["uid"], "username": u["username"], "role": u["role"], "enabled": bool(u["enabled"])}
             for u in users.list_all(get_db())][:200]
    return jsonify(people=found, roles=[{"key": k, "label": str(v)} for k, v in roles.choices(settings(), True)])


@bp.get("/_dev/background")
def background():
    """Lo que corre por detrás: el programador, los trabajos y las tareas de mantenimiento."""
    from ..core import jobs, maintenance  # noqa: PLC0415
    from .background import scheduler_status  # noqa: PLC0415
    status = scheduler_status(current_app)
    return jsonify(scheduler={k: v for k, v in status.items() if k != "last_ran"} | {"last_ran": status["last_ran"]},
                   jobs=[j.view() for j in jobs.everyone()][:50],
                   tasks=[{"name": t.name, "label": str(t.label), "minutes": t.minutes} for t in maintenance.tasks()],
                   threads=sorted(t.name for t in threading.enumerate() if t.name.startswith("storageweb")))


def _caches() -> list[dict]:
    from ..providers import telegram  # noqa: PLC0415
    from .views.settings import device_flow  # noqa: PLC0415
    info = i18n.translations.cache_info()
    flows = getattr(device_flow, "_FLOWS", None)
    return [
        {"name": "Ajustes", "what": "la configuración efectiva y los roles (se renueva sola al guardar)", "size": "—"},
        {"name": "Cuotas", "what": "lo que ocupa cada carpeta con cuota, medido", "size": "—"},
        {"name": "Bloqueos de IP", "what": "las reglas y bloqueos leídos", "size": "—"},
        {"name": "Ubicaciones", "what": "los clientes abiertos (S3, SMB…)", "size": "—"},
        {"name": "Directorios", "what": "los nombres de grupos de Entra ID y demás", "size": "—"},
        {"name": "Traducciones", "what": "los catálogos .po compilados (se releen al vaciar)", "size": str(info.currsize)},
        {"name": "Telegram", "what": "el bot y los chats recientes", "size": str(len(telegram._recent) + len(telegram._info))},
        {"name": "Inicios con Microsoft", "what": "los códigos de dispositivo a medias", "size": str(len(flows)) if flows is not None else "—"},
    ]


@bp.get("/_dev/caches")
def caches():
    return jsonify(caches=_caches())


@bp.post("/_dev/caches/clear")
def caches_clear():
    """Vacía las cachés del proceso: las de una restauración (``settings.backups.forget_caches``), las traducciones y
    Telegram."""
    from ..providers import telegram  # noqa: PLC0415
    from .views.settings.backups import forget_caches  # noqa: PLC0415
    forget_caches()
    i18n.translations.cache_clear()
    telegram.forget()
    return jsonify(caches=_caches())


# --------------------------------------------------------------------------- instalar y desinstalar

def init_devtools(app: Flask) -> None:
    """Solo en desarrollo (``serve --dev`` lo llama antes de arrancar, con ``app.debug``): los ganchos de cada
    petición, la conexión cronometrada, las marcas de las plantillas, el correo de prueba y ``/_dev/``. Los de antes
    de la petición van al final de la lista: «ver como» tiene que ir después de ``guards.load_current_user`` y
    ``select_locale``."""
    if not app.debug or app.extensions.get("storageweb.devtools"):
        return
    app.extensions["storageweb.devtools"] = True
    from flask import before_render_template, template_rendered  # noqa: PLC0415
    from ..db.repositories import audit as audit_repo  # noqa: PLC0415
    from ..db.repositories import notifications as notifications_repo  # noqa: PLC0415

    app.before_request_funcs.setdefault(None, []).insert(0, _start)    # antes que nada: lo demás ya apunta
    app.before_request(_view_as)                                       # tras load_current_user y select_locale
    app.before_request(_simulate)
    app.after_request(_finish)
    app.config["SW_DB_FACTORY"] = TimedConnection
    app.jinja_env.template_class = _DevTemplate
    app.jinja_env.context_class = _DevContext
    if app.jinja_env.cache is not None:
        app.jinja_env.cache.clear()
    before_render_template.connect(_before_template, app, weak=False)
    template_rendered.connect(_after_template, app, weak=False)
    audit_repo.listen(_on_audit)
    notifications_repo.watch(_on_notification)
    i18n.on_missing(_on_missing)
    handler = _RequestLog(level=logging.INFO)
    logging.getLogger().addHandler(handler)
    if logging.getLogger().level > logging.INFO or logging.getLogger().level == logging.NOTSET:
        logging.getLogger("storageweb").setLevel(logging.INFO)
    _installed.update(handler=handler)
    _install_outbox()
    app.register_blueprint(bp)


def uninstall() -> None:
    """Deshace lo que :func:`init_devtools` cambió fuera de la aplicación (los envíos, los avisos, el reloj): para los
    tests, que crean muchas aplicaciones en el mismo proceso."""
    from ..db.repositories import audit as audit_repo  # noqa: PLC0415
    from ..db.repositories import notifications as notifications_repo  # noqa: PLC0415
    for module, name, original in _installed.pop("patches", []):
        setattr(module, name, original)
    if _on_audit in audit_repo.LISTENERS:
        audit_repo.LISTENERS.remove(_on_audit)
    if _on_notification in notifications_repo.WATCHERS:
        notifications_repo.WATCHERS.remove(_on_notification)
    i18n.on_missing(None)
    handler = _installed.pop("handler", None)
    if handler is not None:
        logging.getLogger().removeHandler(handler)
    clock.set_offset(timedelta(0))
    _state.update(capture=True, delay_ms=0, status=0, times=0)
    with _lock:
        _outbox.clear()
