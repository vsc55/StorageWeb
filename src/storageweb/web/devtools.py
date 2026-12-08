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
* simular vulnerabilidades conocidas (CVE) y versiones nuevas en varias bibliotecas (``/_dev/advisories``): en las
  comprobaciones que se hagan mientras está encendido y, al momento, en el último resultado guardado (y quitarlas);
* simular uno o varios proxies inversos delante (``/_dev/proxy``, :class:`_ProxySim`): cada petición llega como si
  pasara por ellos, para probar *Red y HTTPS → Comprobar*, la IP real y los bloqueos sin montar un nginx;
* lo que corre por detrás (el programador, los trabajos, las tareas) y las cachés del proceso, con un botón para
  vaciarlas.

Todo lo de ``/_dev/`` contesta solo desde el propio equipo.
"""
from __future__ import annotations

import cProfile
import hmac
import inspect
import ipaddress
import itertools
import json
import logging
import pstats
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
from collections import deque
from contextlib import closing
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
# Lo que se tapa en el panel, por las palabras del nombre de la clave (enteras: «mfa_proof», «csrf_token»,
# «new_secret:entra»), a cualquier nivel. «key» sola no (es el identificador de algo: la clave de una comprobación);
# con otra palabra que la hace secreta, sí («api_key», «secret_key», «secretsKey»)
SECRET_WORDS = {"csrf", "token", "tokens", "secret", "secrets", "password", "passwd", "pwd", "code", "nonce",
                "verifier", "state", "proof", "otp", "cookie", "credential", "credentials", "hash", "challenge"}
KEY_OWNERS = {"api", "private", "access", "encryption", "signing", "client", "session", "auth"}
# Las consultas a estas tablas llevan en sus parámetros el identificador de una sesión: se tapan en el panel
MASKED_TABLES = ("sessions",)
_MASKED_SQL = re.compile(r"\b(" + "|".join(MASKED_TABLES) + r")\b", re.I)
PACKAGE = Path(__file__).resolve().parents[1]          # src/storageweb
OUTBOX_KEEP = 50
CONSOLE_ROWS = 200           # la consola SQL: filas que devuelve
CONSOLE_SECONDS = 3          # … y lo que puede tardar
PROFILE_ROWS = 40            # el perfil: funciones de StorageWeb (y otras tantas del resto)
CONTEXT_KEYS = 80            # el contexto de una plantilla: variables que se enseñan
JSON_ITEMS = 60              # un valor con forma (sesión, contexto): elementos por nivel…
JSON_DEPTH = 5               # … y niveles
UNMASK_SECONDS = 15 * 60     # ver lo tapado: lo que dura el desbloqueo
UNLOCK_TRIES = 5             # códigos mal escritos seguidos antes de esperar…
UNLOCK_WAIT = 60             # … tantos segundos

_recent: deque = deque(maxlen=KEEP)
_outbox: deque = deque(maxlen=OUTBOX_KEEP)
_ids = itertools.count(1)
_lock = threading.Lock()
_state = {"capture": True, "delay_ms": 0, "status": 0, "times": 0}
_installed: dict = {}         # lo que se cambió al instalar, para deshacerlo (uninstall, los tests)
# Vulnerabilidades simuladas: ``on`` las pone en cada comprobación; ``saved``, el último resultado real antes de
# ponérselas a mano (para quitarlas)
_adv_sim: dict = {"on": False, "saved": None}
_profiling = threading.Lock()  # un perfil a la vez (el perfilador de Python es uno por proceso)
# Ver lo tapado: el código que se escribe en la terminal al arrancar (quien lo lee está delante del servidor)
_unlock = {"code": "", "fails": 0, "until": 0.0}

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
        if template.name not in notes["contexts"]:
            notes["contexts"][template.name] = _context_of(context)


def _plain(value) -> str:
    """Un valor para leerlo: los textos traducibles (``_l``) y lo que sabe escribirse, como texto; lo demás, su repr."""
    if type(value).__str__ is not object.__str__:
        return str(value)
    if isinstance(value, sqlite3.Row):
        return json.dumps(dict(value), ensure_ascii=False, default=str)
    return repr(value)


def _context_of(context: dict) -> dict:
    """Las variables que recibe una plantilla (no las funciones ni los módulos), con su forma y los secretos
    tapados."""
    out = {}
    for key in sorted(context):
        value = context[key]
        if key.startswith("_") or callable(value) or inspect.ismodule(value):
            continue
        if len(out) >= CONTEXT_KEYS:
            out["…"] = f"{len(context) - CONTEXT_KEYS} más"
            break
        out[key] = _masked(key, value)
    return out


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
        frames.append({"at": f"{rel or path.name}:{frame.lineno}", "fn": frame.name, "file": frame.filename,
                       "line": frame.lineno, "code": (frame.line or "")[:200], "ours": bool(rel)})
    notes["error"] = {"type": type(exception).__name__, "message": str(exception)[:500], "frames": frames}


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
    """Guarda el mensaje en el correo de prueba. Devuelve lo que diría el envío de verdad (a quién iba) y que no se
    envió: «Notificación de prueba enviada a ana@example.com (desarrollo: …)»."""
    entry = {"id": next(_ids), "at": time.strftime("%H:%M:%S"), "channel": channel, **message}
    with _lock:
        _outbox.append(entry)
    to = ", ".join(str(t) for t in message.get("to") or [])
    return f"{to} (desarrollo: no se envió; en el panel, #{entry['id']})".lstrip()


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
        (channels, "send_teams"): lambda cfg, card: {"to": ["Teams"], "card": card},
        (channels, "send_telegram"): lambda cfg, texts, chats=None, silent=False, thread=None: {
            "to": list(chats or cfg["notifications"]["telegram"]["chats"]), "texts": list(texts), "silent": silent,
            "thread": thread},
        (channels, "send_webhook"): lambda cfg, payload: {
            "to": [urllib.parse.urlsplit(cfg["notifications"]["webhook"]["url"]).hostname or "webhook"],
            "payload": payload},
    }
    for (module, name), keep in patches.items():
        original = getattr(module, name)
        _installed.setdefault("patches", []).append((module, name, original))
        setattr(module, name, _capturing(name.replace("send_", "") if module is channels else "m365", original, keep))


# --------------------------------------------------------------------------- vulnerabilidades simuladas

# Varias bibliotecas, de orígenes distintos (lo que pide StorageWeb, un extra, una dependencia de otra, una de
# JavaScript), cada una con una gravedad: para ver la página, el árbol, el diagrama, el Resumen y el modal con CVE
_SIM_PICKS = ("required", "optional", "other", "javascript", "other")
_SIM_GRADES = (("critical", 9.8), ("high", 8.1), ("moderate", 5.3), ("low", 3.1), ("high", 7.5))
SIM_NEWER = 4             # las bibliotecas con una versión nueva inventada (otras que las de las vulnerabilidades)


def _bumped(version: str) -> str:
    """La versión siguiente a ``version`` (su última parte numérica, uno más; lo de detrás, fuera): la «más nueva»
    inventada. ``2.9.0.post0`` → ``2.9.1``."""
    parts = str(version or "0").split(".")
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].isdigit():
            return ".".join([*parts[:i], str(int(parts[i]) + 1)])
    return f"{version}.1"


def _pick(rows: list[dict], taken: list[dict]) -> list[dict]:
    """Una biblioteca de cada origen de ``_SIM_PICKS`` (una dependencia de otra, de las que alguien pide), sin repetir
    ninguna de ``taken``."""
    chosen: list[dict] = []
    for group in _SIM_PICKS:
        found = next((r for r in rows if r.get("group") == group and r not in chosen and r not in taken
                      and (group != "other" or r.get("required_by"))), None)
        if found is not None:
            chosen.append(found)
    return chosen


def _with_fake_vulns(result: dict) -> dict:
    """Una copia de un resultado de la comprobación con vulnerabilidades (``SIM-…``, con su CVE) y versiones nuevas
    inventadas, cada cosa en varias bibliotecas de orígenes distintos, y sus cifras rehechas (``advisories.totals``)."""
    from ..core import advisories  # noqa: PLC0415
    from ..providers import osv  # noqa: PLC0415
    rows = [dict(r, vulns=list(r.get("vulns") or [])) for r in result.get("rows") or []]
    chosen = _pick(rows, [])
    # Versiones nuevas en otras (con la página de esa versión, como las de verdad)
    for row in _pick(rows, chosen)[:SIM_NEWER]:
        row["latest"] = _bumped(row.get("installed"))
        row["state"] = "behind"
        row["url"] = advisories.project_url(row.get("ecosystem", ""), row.get("name", ""), row["latest"])
    for n, row in enumerate(chosen):
        severity, score = _SIM_GRADES[n % len(_SIM_GRADES)]
        cve = f"CVE-2026-9{n:04d}"
        row["vulns"].append({"id": f"SIM-2026-{n + 1:04d}", "url": "https://osv.dev/", "aliases": [cve],
                             "cve": cve, "cve_url": osv.cve_url(cve),
                             "severity": severity, "score": score, "published": True,
                             "summary": "Vulnerabilidad simulada (herramientas de desarrollo)"})
        row["risk"] = advisories.RATINGS.index(severity) * 1000 + len(row["vulns"])
    rows.sort(key=lambda r: (not r["vulns"], r.get("state") != "behind", str(r.get("name")).lower()))
    return {**result, "rows": rows, "vulns_ok": True, "vulns_error": "", **advisories.totals(rows)}


def _install_advisories_sim() -> None:
    """Con el simulador encendido, cada comprobación (el botón y la tarea) sale con las vulnerabilidades inventadas."""
    from ..core import advisories  # noqa: PLC0415
    original = advisories.check

    def check(*args, **kwargs):
        result = original(*args, **kwargs)
        return _with_fake_vulns(result) if _adv_sim["on"] else result

    _installed.setdefault("patches", []).append((advisories, "check", original))
    advisories.check = check


# --------------------------------------------------------------------------- antes y después de cada petición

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


# --------------------------------------------------------------------------- proxies inversos simulados

_PROXY_DEFAULT = {"on": False, "client": "203.0.113.50", "proxies": [{"name": "nginx", "ip": "127.0.0.1"}],
                  "spoof": "", "https": False, "behind": True}
_proxy_sim = dict(_PROXY_DEFAULT)


class _ProxySim:
    """WSGI, el primero de todos (solo ``serve --dev``): con la simulación activa, cada petición del propio equipo llega
    como si pasara por los proxies de ``_proxy_sim`` (de fuera hacia dentro): quien conecta es el último, en
    ``X-Forwarded-For`` van el usuario y los proxies de antes (con una dirección falsa delante si ``spoof``: lo que
    mandaría un navegador tramposo) y ``X-Forwarded-Proto``/``Host`` llevan un valor por proxy (el esquema de verdad,
    o ``https``, y el host de verdad, para que los enlaces sigan funcionando). Las del panel (``/_dev/``) y los
    ficheros, tal cual. Si se arrancó sin ``server.behind_proxy``, con ``behind`` pasa por un filtro de cabeceras
    propio (:func:`_proxy_behind`): como si estuviera activado, solo en este proceso."""

    def __init__(self, app, real_behind: bool):
        self.inner = app
        self.real_behind = real_behind
        self.fix = None

    def __call__(self, environ, start_response):
        state = _proxy_sim
        if (not state["on"] or not state["proxies"] or environ.get("PATH_INFO", "").startswith(("/_dev/", "/static/"))
                or environ.get("REMOTE_ADDR") not in ("127.0.0.1", "::1")):
            return self.inner(environ, start_response)
        environ.update(_proxy_headers(state, environ.get("wsgi.url_scheme", "http"), environ.get("HTTP_HOST", "")))
        fix = self.fix
        return (fix if fix is not None else self.inner)(environ, start_response)


def _proxy_headers(state: dict, scheme: str, host: str) -> dict:
    """Lo que cambia en cada petición simulada (``environ``): quien conecta y las cabeceras ``X-Forwarded-*``."""
    proxies = state["proxies"]
    hops = len(proxies)
    forwarded = ([state["spoof"]] if state["spoof"] else []) + [state["client"]] + [p["ip"] for p in proxies[:-1]]
    return {"REMOTE_ADDR": proxies[-1]["ip"], "HTTP_X_FORWARDED_FOR": ", ".join(forwarded),
            "HTTP_X_FORWARDED_PROTO": ", ".join(["https" if state["https"] else scheme] * hops),
            "HTTP_X_FORWARDED_HOST": ", ".join([host] * hops)}


def _proxy_behind(want: bool) -> None:
    """Como si ``server.behind_proxy`` estuviera activado (o no), solo en este proceso, cuando se arrancó sin él: un
    filtro de cabeceras propio (lo reconfigura ``apply_process_settings`` como el de verdad) y la configuración de
    arranque en memoria, para que *Red y HTTPS* lo vea. Con ``behind_proxy`` de verdad, nada que hacer."""
    sim = current_app.extensions.get("storageweb.dev_proxy")
    if sim is None or sim.real_behind:
        return
    from .context import boot_config, settings  # noqa: PLC0415
    if want and sim.fix is None:
        from .proxy import TrustedProxyFix  # noqa: PLC0415
        net = settings()["network"]
        sim.fix = TrustedProxyFix(sim.inner, net["proxy_hops"], net["trusted_proxies"])
        current_app.extensions["storageweb.proxy_fix"] = sim.fix
    elif not want and sim.fix is not None:
        if current_app.extensions.get("storageweb.proxy_fix") is sim.fix:
            current_app.extensions.pop("storageweb.proxy_fix")
        sim.fix = None
    boot_config()["server"]["behind_proxy"] = bool(want)


def _proxy_status() -> dict:
    from .context import settings  # noqa: PLC0415
    sim = current_app.extensions.get("storageweb.dev_proxy")
    net = settings()["network"]
    return {**_proxy_sim, "real_behind": bool(sim and sim.real_behind),
            "behind_now": bool(current_app.config["SW"]["server"]["behind_proxy"]),
            "hops": net["proxy_hops"], "trusted": net["trusted_proxies"],
            "preview": _proxy_headers(_proxy_sim, request.scheme, request.host) if _proxy_sim["proxies"] else {}}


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
    elif wanted == "pseudo":
        session["sw_dev_lang"] = "pseudo"
    forced = session.get("sw_dev_lang")
    if forced and g.get("locale_token") is not None:
        i18n.reset_locale(g.locale_token)
        # el pseudo-idioma: los textos del inglés, cambiados (se ve lo que no pasa por la traducción)
        g.locale_token = i18n.set_locale("en" if forced == "pseudo" else forced)
        if forced == "pseudo":
            g.sw_pseudo = i18n.set_pseudo(True)
    real = g.get("user")
    who = request.args.get("_as")
    if who == "off":
        session.pop("sw_dev_as", None)
    elif who and real is not None and real["role"] == "admin":
        session["sw_dev_as"] = who
    spec = session.get("sw_dev_as")
    if not spec or real is None or real["role"] != "admin":
        return
    from ..core import people as people_core  # noqa: PLC0415
    from .context import get_db  # noqa: PLC0415
    kind, _, value = spec.partition(":")
    if kind == "role":
        user = dict(real)
        user["role"] = value
        label = f"rol {value}"
    else:
        found = people_core.get_by_uid(get_db(), value)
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
    return record


def _finish(response):
    notes = g.get("sw_dev")
    if notes is None or _dev_path():
        return response
    record = _record(notes, response.status_code)
    response.headers["X-SW-Debug"] = str(record["id"])
    return response


# --------------------------------------------------------------------------- lo de la página que se pinta

def _secret(key: str) -> bool:
    """Si el valor de una clave se tapa: por las palabras enteras de su nombre (``a_b``, ``a-b``, ``a:b``, ``aB``)."""
    words = [w for w in re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower()) if w]
    if key.lower() in SECRET_KEYS or any(w in SECRET_WORDS for w in words):
        return True
    return "key" in words and any(w in KEY_OWNERS for w in words)


def _masked(key: str, value, depth: int = 0) -> object:
    """Un valor para el panel, con su forma (diccionarios y listas, para el árbol de debug.js) y los secretos tapados
    a cualquier nivel por el nombre de su clave. Un número, un sí/no o un nulo no es un secreto aunque lo diga el
    nombre («new_secret:entra» guarda cuándo se creó)."""
    plain = isinstance(value, (bool, int, float)) or value is None
    return "••••" if _secret(key) and not plain else _jsonable(value, depth)


def _jsonable(value, depth: int = 0):
    """Lo que se puede enseñar como JSON: los diccionarios y las listas (hasta :data:`JSON_DEPTH` niveles y
    :data:`JSON_ITEMS` elementos), las filas de SQLite como diccionarios, los textos traducibles como texto y lo
    demás como su texto o su repr."""
    if isinstance(value, sqlite3.Row):
        value = dict(value)
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str):
        return value if len(value) <= 300 else value[:300] + "…"
    if isinstance(value, dict):
        if depth >= JSON_DEPTH:
            return f"{{… {len(value)} claves}}"
        out = {str(k): _masked(str(k), v, depth + 1) for k, v in list(value.items())[:JSON_ITEMS]}
        if len(value) > JSON_ITEMS:
            out["…"] = f"{len(value) - JSON_ITEMS} más"
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        if depth >= JSON_DEPTH:
            return f"[… {len(items)}]"
        out = [_jsonable(v, depth + 1) for v in items[:JSON_ITEMS]]
        if len(items) > JSON_ITEMS:
            out.append(f"… {len(items) - JSON_ITEMS} más")
        return out
    text = _plain(value)
    return text if len(text) <= 300 else text[:300] + "…"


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
    data["request_id"] = notes["id"] if notes else None
    data["contexts"] = notes["contexts"] if notes else {}
    data["profiling"] = bool(notes and notes.get("profiler"))
    data["dev"] = {"capture": _state["capture"], "simulate": dict(_state), "clock_days": clock.offset().days,
                   "proxy": {"on": _proxy_sim["on"], "count": len(_proxy_sim["proxies"]), "behind": _proxy_sim["behind"]},
                   "outbox": len(_outbox), "unmasked_until": _unmasked_until(),
                   "advisories": {"on": _adv_sim["on"], "applied": _adv_sim["saved"] is not None},
                   "pam": _pam_status()["on"]}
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


@bp.post("/_dev/end-session")
def end_session():
    """Cierra la sesión de esta pestaña de verdad (su fila de ``sessions``, como al cerrarla un administrador): la
    siguiente petición de la página recibe el 401 ``signed_out`` y sale el aviso «Tu sesión ha terminado» (para
    probarlo; pestaña Sesión del panel)."""
    from ..core import sessions  # noqa: PLC0415
    from .context import get_db  # noqa: PLC0415
    sid = session.get("sid")
    if sid:
        sessions.delete(get_db(), sid)
    return jsonify(ok=bool(sid))


@bp.post("/_dev/simulate")
def simulate():
    """Las siguientes ``times`` peticiones: ``delay_ms`` más lentas y, con ``status``, ese error."""
    body = request.get_json(silent=True) or {}
    with _lock:
        _state["delay_ms"] = max(0, min(int(body.get("delay_ms") or 0), 30000))
        _state["status"] = int(body.get("status") or 0) if int(body.get("status") or 0) in (400, 403, 404, 409, 500, 502, 503) else 0
        _state["times"] = max(0, min(int(body.get("times") or 0), 20))
    return jsonify(simulate=dict(_state))


PAM_MARK = "dev-pam-simulated"     # en data_dir: la simulación de PAM sigue tras reiniciar (el recargador de --dev)


def _pam_mark(app: Flask) -> Path:
    return Path(app.config["SW"]["data_dir"]) / PAM_MARK


def _pam_status() -> dict:
    from ..providers import pam  # noqa: PLC0415
    return {"on": pam.simulated(), "accounts": [{"name": name, "password": a["password"], "groups": a["groups"]}
                                                for name, a in pam.SIMULATED_ACCOUNTS.items()]}


@bp.route("/_dev/pam", methods=["GET", "POST"])
def pam_sim():
    """PAM simulado (``providers.pam.simulate``): ``{"on": bool}``. Encendido, PAM cuenta como disponible en este
    servidor (también en Windows) y responden las cuentas de ejemplo; se recuerda en ``data_dir`` para que siga tras
    reiniciar. Al apagarlo, si PAM estaba encendido desde la web se apaga antes: en Windows ya no sería válido y los
    ajustes de la web dejarían de leerse."""
    from ..providers import pam  # noqa: PLC0415
    from .context import runtime, settings  # noqa: PLC0415
    from .views.settings.common import save_partial  # noqa: PLC0415
    if request.method == "POST":
        on = bool((request.get_json(silent=True) or {}).get("on"))
        mark = _pam_mark(current_app)
        if not on and pam.simulated() and settings()["auth"].get("pam", {}).get("enabled"):
            _draft, error = save_partial(lambda: {"auth": {"pam": {"enabled": False}}}, actor="system")
            if error is not None:
                return jsonify(error=error.message, **_pam_status())
        pam.simulate(on)
        if on:
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.write_text("on\n", encoding="utf-8")
        else:
            mark.unlink(missing_ok=True)
        runtime().forget()
    return jsonify(_pam_status())


@bp.post("/_dev/advisories")
def advisories_sim():
    """Vulnerabilidades simuladas: ``{"on": bool}`` en las comprobaciones siguientes; ``{"apply": true}`` las pone ya en
    el último resultado guardado (se guarda el real); ``{"apply": false}`` lo devuelve como era."""
    from ..core import advisories, maintenance  # noqa: PLC0415
    from .context import get_db  # noqa: PLC0415
    body = request.get_json(silent=True) or {}
    if "on" in body:
        _adv_sim["on"] = bool(body["on"])
    if "apply" in body:
        conn = get_db()
        last = maintenance.state(conn).get(advisories.STATE_KEY)
        if body["apply"] and last:
            if _adv_sim["saved"] is None:
                _adv_sim["saved"] = last
            maintenance.put_state(conn, advisories.STATE_KEY, _with_fake_vulns(_adv_sim["saved"]))
        elif not body["apply"] and _adv_sim["saved"] is not None:
            maintenance.put_state(conn, advisories.STATE_KEY, _adv_sim["saved"])
            _adv_sim["saved"] = None
        conn.commit()
    return jsonify(advisories={"on": _adv_sim["on"], "applied": _adv_sim["saved"] is not None})


@bp.route("/_dev/proxy", methods=["GET", "POST"])
def proxy_sim():
    """Los proxies simulados (:class:`_ProxySim`): ``on``, ``client`` (la IP del usuario), ``proxies`` ``[{name, ip}]``
    de fuera hacia dentro (como mucho 6), ``spoof`` (una dirección falsa que «manda el navegador»), ``https`` y
    ``behind`` (como si ``server.behind_proxy`` estuviera activado). Un error, 200 con ``error``."""
    if request.method == "POST":
        body = {**_proxy_sim, **(request.get_json(silent=True) or {})}    # lo que no venga, como está
        try:
            proxies = [{"name": str(p.get("name") or "proxy").strip()[:40] or "proxy", "ip": _an_ip(p.get("ip"))}
                       for p in (body.get("proxies") or [])[:6]]
            client = _an_ip(body.get("client"))
            spoof = _an_ip(body["spoof"]) if body.get("spoof") else ""
        except ValueError as exc:
            return jsonify(error=str(exc), **_proxy_status())
        with _lock:
            _proxy_sim.update(on=bool(body.get("on")) and bool(proxies), client=client, proxies=proxies, spoof=spoof,
                              https=bool(body.get("https")), behind=bool(body.get("behind")))
        _proxy_behind(_proxy_sim["on"] and _proxy_sim["behind"])
    return jsonify(_proxy_status())


def _an_ip(value) -> str:
    text = str(value or "").strip()
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        raise ValueError(f"«{text}» no es una dirección IP") from None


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
    from ..core import people as people_core  # noqa: PLC0415
    from .context import get_db, settings  # noqa: PLC0415
    found = [{"uid": u["uid"], "username": u["username"], "role": u["role"], "enabled": bool(u["enabled"])}
             for u in people_core.list_all(get_db())][:200]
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


# --------------------------------------------------------------------------- la base de datos, solo para leer

def _readonly() -> sqlite3.Connection:
    """Una conexión de solo lectura a la base de datos de la aplicación (``mode=ro`` + ``query_only``), sin poder
    adjuntar otras bases ni cargar extensiones: la consola SQL y el plan de las consultas."""
    path = Path(current_app.config["SW"]["database"]).resolve()
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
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
                   more=len(rows) > CONSOLE_ROWS, ms=round((time.perf_counter() - started) * 1000, 1))


# --------------------------------------------------------------------------- una petición entera y su perfil

@bp.get("/_dev/requests/<int:entry>")
def one_request(entry: int):
    """Una petición de las recientes, con su perfil si se pidió con ``?_profile=1``."""
    with _lock:
        found = next((r for r in _recent if r["id"] == entry), None)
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
        rows.append({"fn": fn, "at": f"{rel}:{line}" if rel else f"{path.name}:{line}", "file": file if rel else "",
                     "line": line, "calls": calls, "own_ms": round(own * 1000, 2), "total_ms": round(total * 1000, 2),
                     "ours": bool(rel) and rel != "web/devtools.py"})
    rows.sort(key=lambda r: -r["total_ms"])
    ours = [r for r in rows if r["ours"]][:PROFILE_ROWS]
    others = sorted((r for r in rows if not r["ours"]), key=lambda r: -r["own_ms"])[:PROFILE_ROWS]
    return ours + others


# --------------------------------------------------------------------------- el CSS en vivo

@bp.get("/_dev/css-version")
def css_version():
    """La hora del último cambio en las hojas de estilo: el panel recarga el CSS cuando cambia."""
    folder = Path(current_app.static_folder or "") / "css"
    newest = max((p.stat().st_mtime for p in folder.rglob("*.css")), default=0)
    return jsonify(version=newest)


# --------------------------------------------------------------------------- una notificación de ejemplo

def _sample_row(event, user) -> dict:
    """Una fila de la cola como la que dejaría ``event`` de verdad, con datos de ejemplo."""
    from ..audit_levels import level_of  # noqa: PLC0415
    now = clock.now_iso()
    who = user["username"] if user is not None else "ana"
    if event.key in ("alert", "alert_resolved"):
        payload = {"kind": "alert", "state": "resolved" if event.key == "alert_resolved" else "new",
                   "title": "Ejemplo: la copia automática lleva 3 días sin hacerse", "level": "warning",
                   "detail": "Revisa la carpeta de copias.", "page": "backups", "since": now, "at": now}
    elif event.key == "link_expiring":
        payload = {"kind": "link_expiring", "name": "Informe 2026.pdf", "expires": clock.iso_in(days=2), "at": now,
                   "uid": "ejemplo"}
    elif event.key == "quota_near":
        payload = {"kind": "quota_near", "percent": 92, "used": 9_420_000_000, "limit": 10_240_000_000, "at": now}
    else:
        action = event.actions[0] if event.actions else event.key
        payload = {"kind": "audit", "event": {"ts": now, "level": level_of(action, ""), "user": who, "action": action,
                                              "target": "home:/Proyectos/informe.pdf", "ip": "192.0.2.10",
                                              "detail": "ejemplo"}}
    return {"id": 0, "event": event.key, "audience": "user" if event.personal else "admin", "user_id": None,
            "tries": 0, "created_at": now, "payload": payload}


@bp.get("/_dev/notify")
def notify_events():
    from ..core.notify.events import EVENTS  # noqa: PLC0415
    return jsonify(events=[{"key": e.key, "label": str(e.admin_label), "personal": e.personal} for e in EVENTS],
                   capture=_state["capture"])


@bp.post("/_dev/notify")
def notify_sample():
    """Escribe el aviso de ejemplo de un evento por cada canal y lo deja en el correo de prueba (sin enviar nada)."""
    from ..core.notify import delivery  # noqa: PLC0415
    from ..core.notify.events import BY_KEY  # noqa: PLC0415
    from .background import notify_links  # noqa: PLC0415
    from .context import get_db, settings  # noqa: PLC0415
    if not _state["capture"]:
        return jsonify(error="enciende el correo de prueba: si no, se enviaría de verdad"), 409
    event = BY_KEY.get(str((request.get_json(silent=True) or {}).get("event") or ""))
    if event is None:
        return jsonify(error="ese aviso no existe"), 404
    cfg = settings()
    row = _sample_row(event, g.get("user"))
    done, failed = [], {}
    for channel in ("email", "telegram", "teams", "webhook"):
        try:
            delivery.send(get_db(), cfg, channel, [row], notify_links(current_app, cfg),
                          to=["ejemplo@localhost"] if channel == "email" else None, kind="notification")
            done.append(channel)
        except Exception as exc:  # noqa: BLE001 (un canal que no sabe escribirlo no para los demás)
            failed[channel] = str(exc)[:200]
    return jsonify(done=done, failed=failed)


# --------------------------------------------------------------------------- ver lo tapado

def unmask_code() -> str:
    """El código de esta ejecución (``serve --dev`` lo escribe en la terminal)."""
    return _unlock["code"]


def _unmasked_until() -> float:
    until = float(session.get("sw_dev_unmask") or 0)
    return until if until > time.time() else 0.0


@bp.post("/_dev/unlock")
def unlock():
    """Con el código de la terminal, este navegador puede ver lo tapado (:data:`UNMASK_SECONDS`). Tras
    :data:`UNLOCK_TRIES` intentos mal, hay que esperar :data:`UNLOCK_WAIT` s."""
    now = time.time()
    if _unlock["until"] > now:
        return jsonify(error=f"demasiados intentos: espera {int(_unlock['until'] - now) + 1} s"), 429
    typed = str((request.get_json(silent=True) or {}).get("code") or "").strip().lower().replace("-", "")
    if not _unlock["code"] or not hmac.compare_digest(typed, _unlock["code"].replace("-", "")):
        _unlock["fails"] += 1
        if _unlock["fails"] >= UNLOCK_TRIES:
            _unlock.update(fails=0, until=now + UNLOCK_WAIT)
        return jsonify(error="ese no es (es el «Debugger PIN» de la terminal donde arrancaste serve --dev)"), 403
    _unlock["fails"] = 0
    session["sw_dev_unmask"] = now + UNMASK_SECONDS
    return jsonify(until=session["sw_dev_unmask"])


@bp.post("/_dev/lock")
def lock():
    session.pop("sw_dev_unmask", None)
    return jsonify(ok=True)


def _walk(root, path: str):
    """El valor en ``path`` (``a.b[2].c``; la primera parte puede llevar puntos o «:» si es una clave entera)."""
    if isinstance(root, dict) and path in root:
        return root[path]
    value = root
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if part.startswith("["):
            value = value[int(part[1:-1])]
        else:
            value = value[part]
    return value


@bp.post("/_dev/reveal")
def reveal():
    """Un valor tapado, tal cual: de la sesión de este navegador o de un ajuste (descifrado). Solo desbloqueado; no
    se guarda en la página (se pide al pulsarlo)."""
    if not _unmasked_until():
        return jsonify(locked=True), 403
    body = request.get_json(silent=True) or {}
    source, path = str(body.get("source") or ""), str(body.get("path") or "")
    try:
        if source == "session":
            value = _walk(dict(session), path)
        elif source == "settings":
            from .context import settings  # noqa: PLC0415
            value = settings()
            for part in path.split("."):
                value = value[part]
        else:
            return jsonify(error="de ahí no se puede"), 400
    except (KeyError, IndexError, TypeError, ValueError):
        return jsonify(error="ya no está (la sesión o el ajuste cambiaron)"), 404
    return jsonify(value=_jsonable(value))


# --------------------------------------------------------------------------- las páginas al día (storageweb/changes.py)

def _live_ids() -> list[str]:
    body = request.get_json(silent=True) or {}
    ids = body.get("ids") if request.method == "POST" else request.args.getlist("w")
    return [str(i) for i in (ids or [])][:8]


@bp.get("/_dev/live")
def live_state():
    """Lo que sabe el contador de lo que vigila la página (``?w=``): su último cambio y la última mirada por fuera."""
    from .. import changes  # noqa: PLC0415
    return jsonify(changes.inspect(_live_ids()))


@bp.post("/_dev/live/bump")
def live_bump():
    """Simular un cambio en lo que vigila la página: la próxima pregunta la pone al día (o avisa)."""
    from .. import changes  # noqa: PLC0415
    ids = _live_ids()
    changes.bump_ids(ids)
    return jsonify(changes.inspect(ids))


@bp.post("/_dev/live/rescan")
def live_rescan():
    """Que la próxima pregunta mire ya el disco por fuera, sin esperar a ``storage.live_scan_seconds``."""
    from .. import changes  # noqa: PLC0415
    ids = _live_ids()
    changes.rescan(ids)
    return jsonify(changes.inspect(ids))

# --------------------------------------------------------------------------- instalar y desinstalar

def _teardown(exc=None) -> None:
    """Al acabar la petición: deshace el pseudo-idioma y, si un error sin capturar se saltó ``after_request`` (en
    desarrollo Flask lo deja pasar al depurador de Werkzeug), la guarda igual, con su traza, como un 500."""
    token = g.pop("sw_pseudo", None)
    if token is not None:
        i18n.reset_pseudo(token)
    notes = g.get("sw_dev")
    if notes is not None and not notes.get("recorded") and not _dev_path():
        if exc is not None and notes.get("error") is None:
            _on_exception(None, exc)
        _record(notes, 500)


def init_devtools(app: Flask) -> None:
    """Solo en desarrollo (``serve --dev`` lo llama antes de arrancar, con ``app.debug``): los ganchos de cada
    petición, la conexión cronometrada, las marcas de las plantillas, el correo de prueba y ``/_dev/``. Los de antes
    de la petición van al final de la lista: «ver como» tiene que ir después de ``guards.load_current_user`` y
    ``select_locale``."""
    if not app.debug or app.extensions.get("storageweb.devtools"):
        return
    app.extensions["storageweb.devtools"] = True
    from flask import before_render_template, got_request_exception, template_rendered  # noqa: PLC0415
    from ..core import audit  # noqa: PLC0415
    from ..core import notify  # noqa: PLC0415

    app.before_request_funcs.setdefault(None, []).insert(0, _start)    # antes que nada: lo demás ya apunta
    app.before_request(_view_as)                                       # tras load_current_user y select_locale
    app.before_request(_simulate)
    app.after_request(_finish)
    app.config["SW_DB_FACTORY"] = TimedConnection
    app.jinja_env.template_class = _DevTemplate
    app.jinja_env.context_class = _DevContext
    if app.jinja_env.cache is not None:
        app.jinja_env.cache.clear()
    got_request_exception.connect(_on_exception, app, weak=False)
    app.teardown_request(_teardown)
    before_render_template.connect(_before_template, app, weak=False)
    template_rendered.connect(_after_template, app, weak=False)
    audit.listen(_on_audit)
    notify.watch(_on_notification)
    i18n.on_missing(_on_missing)
    handler = _RequestLog(level=logging.INFO)
    logging.getLogger().addHandler(handler)
    if logging.getLogger().level > logging.INFO or logging.getLogger().level == logging.NOTSET:
        logging.getLogger("storageweb").setLevel(logging.INFO)
    _installed.update(handler=handler)
    _install_outbox()
    _install_advisories_sim()
    if _pam_mark(app).exists():                 # la simulación de PAM estaba encendida antes de reiniciar
        from ..providers import pam  # noqa: PLC0415
        pam.simulate(True)
        app.extensions["storageweb.runtime"].forget()
    app.register_blueprint(bp)
    # El simulador de proxies, el primero de todos (antes que el filtro de cabeceras de verdad, si lo hay)
    sim = _ProxySim(app.wsgi_app, bool(app.config["SW"]["server"]["behind_proxy"]))
    app.wsgi_app = sim
    app.extensions["storageweb.dev_proxy"] = sim
    _unlock.update(code=_unlock_code(app), fails=0, until=0.0)


def _unlock_code(app: Flask) -> str:
    """El código para ver lo tapado: el PIN del depurador de Werkzeug (el que sale en la terminal como «Debugger
    PIN»: quien lo tiene ya puede ejecutar código en el servidor desde su consola, así que no da nada más) y, si está
    desactivado (``WERKZEUG_DEBUG_PIN=off``), uno propio, escrito en la terminal."""
    try:
        from werkzeug.debug import get_pin_and_cookie_name  # noqa: PLC0415
        pin = get_pin_and_cookie_name(app)[0]
    except Exception:  # noqa: BLE001 (sin el PIN, el código propio)
        pin = None
    if pin:
        print("\n  Panel DEV · para ver lo tapado, el «Debugger PIN» de Werkzeug (sale aquí mismo)\n", flush=True)
        return pin
    raw = secrets.token_hex(3)
    code = f"{raw[:3]}-{raw[3:]}"
    print(f"\n  Panel DEV · código para ver lo tapado: {code}\n", flush=True)
    return code


def uninstall() -> None:
    """Deshace lo que :func:`init_devtools` cambió fuera de la aplicación (los envíos, los avisos, el reloj): para los
    tests, que crean muchas aplicaciones en el mismo proceso."""
    from ..core import audit  # noqa: PLC0415
    from ..core import notify  # noqa: PLC0415
    for module, name, original in _installed.pop("patches", []):
        setattr(module, name, original)
    audit.unlisten(_on_audit)
    notify.unwatch(_on_notification)
    i18n.on_missing(None)
    handler = _installed.pop("handler", None)
    if handler is not None:
        logging.getLogger().removeHandler(handler)
    clock.set_offset(timedelta(0))
    _state.update(capture=True, delay_ms=0, status=0, times=0)
    _adv_sim.update(on=False, saved=None)
    from ..providers import pam  # noqa: PLC0415
    pam.simulate(False)
    _proxy_sim.clear()
    _proxy_sim.update(_PROXY_DEFAULT, proxies=[dict(p) for p in _PROXY_DEFAULT["proxies"]])
    _unlock.update(code="", fails=0, until=0.0)
    with _lock:
        _outbox.clear()
