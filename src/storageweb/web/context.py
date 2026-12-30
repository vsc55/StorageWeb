"""Estado por petición de la capa web: conexión a la base de datos y ajustes efectivos.

Es el único punto donde Flask (``g``/``current_app``) se une a las capas inferiores, que reciben
la conexión y la configuración como argumentos.
"""
from __future__ import annotations

from urllib.parse import quote, urlencode, urlsplit

from flask import current_app, g, request, url_for

from .. import vsix, workload
from ..core import alerts, maintenance, network, people
from ..core.throttle import LoginThrottle
from ..i18n import _, ngettext
from ..db.types import Connection
from ..db.pool import Pool
from ..settings import RuntimeSettings


def known_people() -> people.People:
    """Las personas ya buscadas en esta petición (core/people): las plantillas (``person``) y las vistas que avisan de
    toda una lista de una vez (``people_for``) comparten la misma, así cada cuenta se pide una vez por página."""
    found = g.get("sw_people")
    if found is None:
        found = g.sw_people = people.People()
    return found


def person(name: str | None = None, uid: str | None = None, id: int | None = None) -> people.Person | None:
    """Quién es la persona de una fila guardada (su nombre visible de ahora, o el guardado si la cuenta ya no está).
    Lo que no sea un uid o un id (lo que falte en lo guardado llega de la plantilla como ``Undefined``), como si no
    estuviera."""
    uid = uid if isinstance(uid, str) and uid else None
    id = id if isinstance(id, int) and not isinstance(id, bool) else None
    name = name if isinstance(name, str) and name else None
    found = known_people().need(get_db(), uids=[uid] if uid else (), ids=[id] if id is not None else ())
    return found.get(name, uid=uid, id=id)


def person_name(name: str | None = None, uid: str | None = None, id: int | None = None, empty: str = "") -> str:
    """Solo el nombre, como texto (un atributo, un título): el visible de ahora de :func:`person`, el guardado si no se
    encuentra o ``empty`` sin ninguno."""
    found = person(name, uid=uid, id=id)
    return (found.name if found is not None else "") or (name if isinstance(name, str) else "") or empty


def people_for(rows, uid_column: str | None = None, id_column: str | None = None) -> str:
    """Busca de una vez a las personas de una lista (``uid_column``/``id_column``: la columna de su cuenta) antes de pintarla fila a
    fila con ``person``. Devuelve «» para poder llamarla desde una plantilla."""
    people.of_rows(get_db(), rows, uid_column=uid_column, id_column=id_column, into=known_people())
    return ""


def begin_request() -> None:
    """La petición está en marcha (``workload.py``): parar o restaurar la esperan."""
    g.work = workload.begin(workload.REQUEST)


def end_request(_exc: BaseException | None = None) -> None:
    work = g.pop("work", None)
    if work is not None:
        workload.end(work)


def static_request() -> bool:
    """Una petición de un fichero de ``static/``: no necesita la base de datos, los ajustes, la sesión ni el idioma
    (los hooks de cada petición se la saltan; solo sus cabeceras de seguridad). Son públicos: también sin sesión."""
    return request.endpoint == "static"


def get_db() -> Connection:
    """La conexión de esta petición con la base de datos: se coge la primera vez que se pide y se devuelve al acabar
    (``db/pool.py``)."""
    if "db" not in g:
        # En desarrollo, una conexión que apunta cada consulta con su tiempo (web/devtools/, para debug.js)
        g.db = db_pool().take(current_app.config.get("SW_DB_FACTORY"))
    return g.db


def db_pool() -> Pool:
    return current_app.extensions["storageweb.db_pool"]


def close_db(_exc=None) -> None:
    """Devuelve la conexión. Si hace falta otra vez en la misma petición, :func:`get_db` coge otra."""
    db = g.pop("db", None)
    if db is not None:
        db_pool().give_back(db)


def boot_config() -> dict:
    """Configuración de arranque (solo config.json)."""
    return current_app.config["SW"]


def runtime() -> RuntimeSettings:
    return current_app.extensions["storageweb.runtime"]


def settings() -> dict:
    """Configuración efectiva (config.json + ajustes web), cacheada durante la petición."""
    cfg = g.get("sw_settings")
    if cfg is None:
        cfg = g.sw_settings = runtime().current(get_db())
    return cfg


def invalidate_settings() -> None:
    g.pop("sw_settings", None)


def login_limiter(conn: Connection | None = None) -> LoginThrottle:
    """El limitador de intentos (contraseñas, códigos, contraseñas de enlaces, la unidad de red) sobre la base de datos
    de esta petición (u otra conexión: la de solo lectura de las herramientas de desarrollo), con los ajustes de ahora:
    ``security.ip_max_failures`` fallos por IP, ``security.account_max_failures`` por cuenta y
    ``security.block_minutes`` de bloqueo."""
    sec = settings()["security"]
    return LoginThrottle(conn or get_db(), sec["ip_max_failures"], sec["block_minutes"] * 60,
                         sec["account_max_failures"], sec["account_free_failures"], sec["account_max_wait_seconds"])


def start_attempt(ip: str, username: str | None, scope: str = "") -> int:
    """Antes de comprobar una contraseña, un código o una passkey: los segundos que faltan para poder intentarlo
    (``0``, adelante). El intento cuenta como en curso (:meth:`LoginThrottle.start`) hasta que acaba la petición o, si
    va a seguir con otra cosa, hasta :func:`end_attempt`."""
    end_attempt()
    wait, g.sw_attempt = login_limiter().start(ip, username, scope)
    return wait


def end_attempt(_exc=None) -> None:
    """Cierra el intento de esta petición, si hay alguno."""
    attempt = g.pop("sw_attempt", None)
    if attempt is not None:
        attempt.end()


throttle = login_limiter       # lo frenado ahora (Seguridad → Bloqueos), con los mismos ajustes


def throttle_action(wait: int) -> str:
    """La acción de la auditoría de un intento que llega antes de tiempo: ``login_throttled`` (aviso) si es la espera de
    la cuenta tras unos fallos (alguien que se equivoca y vuelve a probar enseguida), ``login_blocked`` (crítico) si
    es un bloqueo."""
    return "login_blocked" if wait > settings()["security"]["account_max_wait_seconds"] else "login_throttled"


def throttle_message(wait: int) -> str:
    """Qué decir a quien lo intenta antes de tiempo (``wait`` de :meth:`LoginThrottle.wait`): los segundos que faltan
    si es la espera de la cuenta; si es un bloqueo, que espere unos minutos."""
    if wait > settings()["security"]["account_max_wait_seconds"]:
        return _("Too many failed attempts. Wait a few minutes.")
    return ngettext("Too many failed attempts: try again in %(num)d second.",
                    "Too many failed attempts: try again in %(num)d seconds.", wait)


def external_url(endpoint: str, **values) -> str:
    """URL absoluta para terceros (Entra ID, enlaces): usa ``network.public_url`` si está definida.

    Si la dirección pública incluye una ruta (``https://www.empresa.es/archivos``) y el proxy no
    envía ``X-Forwarded-Prefix``, la ruta se antepone aquí.
    """
    base = settings()["network"]["public_url"]
    if not base:
        return url_for(endpoint, _external=True, **values)
    parts = urlsplit(base)
    path = url_for(endpoint, **values)
    prefix = parts.path.rstrip("/")
    if prefix and (request.script_root.rstrip("/") == prefix or path.startswith(prefix + "/")):
        prefix = ""
    return f"{parts.scheme}://{parts.netloc}{prefix}{path}"


def vscode_link(action: str = "connect", **params) -> str:
    """Un enlace que abre la extensión de VS Code con este servidor (``connect``: añadirlo; ``sync`` con
    ``root_key`` —``home`` o el uid de la carpeta— y ``path``: sincronizar esa carpeta con una del equipo; ``handleUri``
    de clients/vscode)."""
    server_url = external_url("files.index").rstrip("/")
    return f"vscode://{vsix.EXTENSION_ID}/{action}?{urlencode({'server_url': server_url, **params}, quote_via=quote)}"


def network_diagnosis(cfg: dict | None = None) -> dict:
    """Diagnóstico de red de esta petición (``core.network.diagnose`` con lo que ve Flask)."""
    orig = request.environ.get("werkzeug.proxy_fix.orig", {})
    facts = {"scheme": request.scheme, "host": request.host, "prefix": request.script_root or "/",
             "client_ip": request.remote_addr or "", "peer": orig.get("REMOTE_ADDR") or request.remote_addr or "",
             "base": request.host_url.rstrip("/") + request.script_root}
    headers = {h: request.headers.get(h, "") for h in network.FORWARDED_HEADERS}
    return network.diagnose(facts, headers, cfg or settings(), boot_config())


def maintenance_state() -> dict:
    """``state:maintenance`` (lo que guardan las tareas: última copia, vulnerabilidades…), leído una vez por petición:
    lo usan los avisos de la administración y varias páginas a la vez."""
    if "sw_maintenance_state" not in g:
        g.sw_maintenance_state = maintenance.state(get_db())
    return g.sw_maintenance_state


def request_memo() -> dict:
    """Lo calculado una vez en esta petición y compartido entre la página y los avisos (``alerts.Context.memo``)."""
    if "sw_memo" not in g:
        g.sw_memo = {}
    return g.sw_memo


def admin_alerts() -> list[dict]:
    """Avisos para los administradores, con el enlace a la página donde se resuelven.

    Se calculan una vez por petición; los usan el Resumen, el número de la barra lateral y el banner. Los que este
    administrador ha pospuesto (vista «Pendientes») no están: van en :func:`admin_alerts_snoozed`.
    """
    if "admin_alerts" not in g:
        from . import nav  # noqa: PLC0415 (nav necesita el contexto de la aplicación ya creado)
        from .background import scheduler_status  # noqa: PLC0415
        # El programador nunca arranca en las pruebas: ahí no se sabe (como en la CLI)
        running = None if current_app.testing else scheduler_status(current_app)["running"]
        found = alerts.collect(settings(), boot_config(), maintenance_state(), runtime().locked(),
                               network_diagnosis(), get_db(), scheduler=running, memo=request_memo())
        found = [{**a, "url": nav.PAGES[a["page"]].url() + (f"#{a['anchor']}" if a["anchor"] else "")}
                 for a in found]
        user = g.get("user")
        snoozed = alerts.snoozed(get_db(), user["id"]) if user is not None else {}
        g.admin_alerts, g.admin_alerts_snoozed = alerts.split_snoozed(found, snoozed)
    return g.admin_alerts


def admin_alerts_snoozed() -> list[dict]:
    """Los avisos que el administrador de la petición ha pospuesto, con ``until``."""
    admin_alerts()
    return g.admin_alerts_snoozed
