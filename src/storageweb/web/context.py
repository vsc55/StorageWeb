"""Estado por petición de la capa web: conexión a la base de datos y ajustes efectivos.

Es el único punto donde Flask (``g``/``current_app``) se une a las capas inferiores, que reciben
la conexión y la configuración como argumentos.
"""
from __future__ import annotations

from sqlite3 import Connection

from flask import current_app, g, request

from ..core import alerts, maintenance, network
from ..core.security import LoginThrottle
from ..i18n import _, ngettext
from ..db import connect
from ..settings import RuntimeSettings


def get_db() -> Connection:
    if "db" not in g:
        g.db = connect(current_app.config["SW"]["database"])
        if current_app.debug:
            g.db.set_trace_callback(_note_sql)      # en desarrollo, las consultas de la petición (debug.js)
    return g.db


def _note_sql(statement: str) -> None:
    found = g.setdefault("sw_sql", [])
    if len(found) < 300:
        found.append(" ".join(statement.split())[:400])


def close_db(_exc=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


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


def throttle() -> LoginThrottle:
    return current_app.extensions["storageweb.throttle"]


def login_limiter() -> LoginThrottle:
    """El limitador de intentos (contraseñas, códigos, contraseñas de enlaces, la unidad de red) con los ajustes de
    ahora: ``security.max_login_failures`` fallos por IP, ``security.account_lockout_failures`` por cuenta y
    ``security.lockout_minutes`` de bloqueo."""
    sec = settings()["security"]
    limiter = throttle()
    limiter.configure(sec["max_login_failures"], sec["lockout_minutes"] * 60, sec["account_lockout_failures"],
                      sec["account_free_failures"], sec["account_max_wait_seconds"])
    return limiter


def throttle_action(wait: int) -> str:
    """La acción de la auditoría de un intento que llega antes de tiempo: ``login_wait`` (aviso) si es la espera de
    la cuenta tras unos fallos (alguien que se equivoca y vuelve a probar enseguida), ``login_blocked`` (crítico) si
    es un bloqueo."""
    return "login_blocked" if wait > throttle().max_delay else "login_wait"


def throttle_message(wait: int) -> str:
    """Qué decir a quien lo intenta antes de tiempo (``wait`` de :meth:`LoginThrottle.wait`): los segundos que faltan
    si es la espera de la cuenta; si es un bloqueo, que espere unos minutos."""
    if wait > throttle().max_delay:
        return _("Too many failed attempts. Wait a few minutes.")
    return ngettext("Too many failed attempts: try again in %(num)d second.",
                    "Too many failed attempts: try again in %(num)d seconds.", wait)


def external_url(endpoint: str, **values) -> str:
    """URL absoluta para terceros (Entra ID, enlaces): usa ``network.public_url`` si está definida.

    Si la dirección pública incluye una ruta (``https://www.empresa.es/archivos``) y el proxy no
    envía ``X-Forwarded-Prefix``, la ruta se antepone aquí.
    """
    from urllib.parse import urlsplit

    from flask import request, url_for

    base = settings()["network"]["public_url"]
    if not base:
        return url_for(endpoint, _external=True, **values)
    parts = urlsplit(base)
    path = url_for(endpoint, **values)
    prefix = parts.path.rstrip("/")
    if prefix and (request.script_root.rstrip("/") == prefix or path.startswith(prefix + "/")):
        prefix = ""
    return f"{parts.scheme}://{parts.netloc}{prefix}{path}"


def network_diagnosis(cfg: dict | None = None) -> dict:
    """Diagnóstico de red de esta petición (``core.network.diagnose`` con lo que ve Flask)."""
    orig = request.environ.get("werkzeug.proxy_fix.orig", {})
    facts = {"scheme": request.scheme, "host": request.host, "prefix": request.script_root or "/",
             "client": request.remote_addr or "", "peer": orig.get("REMOTE_ADDR") or request.remote_addr or "",
             "base": request.host_url.rstrip("/") + request.script_root}
    headers = {h: request.headers.get(h, "") for h in network.FORWARDED_HEADERS}
    return network.diagnose(facts, headers, cfg or settings(), boot_config())


def maintenance_state() -> dict:
    """``maintenance_state`` (lo que guardan las tareas: última copia, vulnerabilidades…), leído una vez por petición:
    lo usan los avisos de la administración y varias páginas a la vez."""
    if "sw_maintenance_state" not in g:
        g.sw_maintenance_state = maintenance.state(get_db())
    return g.sw_maintenance_state


def admin_alerts() -> list[dict]:
    """Avisos para los administradores, con el enlace a la página donde se resuelven.

    Se calculan una vez por petición; los usan el Resumen, el número de la barra lateral y el banner. Los que este
    administrador ha pospuesto (vista «Pendientes») no están: van en :func:`admin_alerts_snoozed`.
    """
    if "admin_alerts" not in g:
        from . import nav  # noqa: PLC0415 (nav necesita el contexto de la aplicación ya creado)
        found = alerts.collect(settings(), boot_config(), maintenance_state(), runtime().locked(),
                               network_diagnosis())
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
