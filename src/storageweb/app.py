"""Punto de ensamblado de la aplicación Flask: configuración de arranque, ajustes por capas y capa web."""
from __future__ import annotations

import logging
import threading
from datetime import timedelta

from flask import Flask

from .db.pool import Pool
from .settings import ensure_secret_key, fields, read_config_file
from .settings.runtime import open_runtime, prepare_database
from .settings.unknown import unknown_settings
from .web import init_web


def create_app(config_path: str | None = None) -> Flask:
    """Monta la aplicación: lee la configuración, pone la base de datos al día y registra la capa web.

    ``config_path``: el ``config.json`` (sin él, ``default_config_path``). Al montarla se aplican las migraciones que
    falten y, si no existen, se crean la clave de sesión y el identificador del servidor. No arranca las tareas
    programadas: eso lo hace quien la sirve (``start_scheduler``). ``ConfigError`` si la configuración no vale."""
    # Configuración de arranque (config.json + entorno, sin ajustes web: servidor, BD, sesión) y los ajustes por
    # capas, con la clave de cifrado (con ella se descifran también los de config.json y entorno)
    runtime, cfg = open_runtime(config_path)

    app = Flask(__name__, template_folder="web/templates", static_folder="web/static",
                static_url_path="/static")
    app.config["SW"] = cfg
    app.config.update(
        SECRET_KEY=ensure_secret_key(cfg),
        MAX_CONTENT_LENGTH=cfg["server"]["max_request_mb"] * 1024 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=cfg["session"]["idle_hours"]),
        SESSION_COOKIE_NAME="storageweb_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=bool(cfg["session"]["cookie_secure"]),
        # Lax es necesario para que la cookie llegue en la redirección de vuelta desde Entra ID
        SESSION_COOKIE_SAMESITE="Lax",
    )
    runtime.labeler = fields.label
    app.extensions["storageweb.runtime"] = runtime
    app.extensions["storageweb.maintenance"] = {"next_ts": 0.0, "lock": threading.Lock()}

    if cfg["server"]["behind_proxy"]:
        # X-Forwarded-*, solo de network.trusted_proxies; los valores efectivos se ponen abajo (los guardados desde
        # la web) y los renueva web/background.apply_process_settings en cada petición
        from .web.proxy import TrustedProxyFix
        app.wsgi_app = TrustedProxyFix(app.wsgi_app, cfg["network"]["proxy_hops"], cfg["network"]["trusted_proxies"])
        app.extensions["storageweb.proxy_fix"] = app.wsgi_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for name, similar in unknown_settings(read_config_file(cfg["_config_path"])[0]):
        app.logger.warning("Unknown setting, ignored: %s%s", name, f" (did you mean {similar}?)" if similar else "")
    applied = prepare_database(cfg)
    if applied:
        app.logger.info("Applied migrations: %s", ", ".join(f"{v:03d}" for v in applied))
    # El identificador de este servidor (core/server_id.py): va en las respuestas de la unidad de red
    from .core import server_id
    from .db.connection import connect
    conn = connect(cfg["database"])
    try:
        app.config["SW_SERVER_ID"] = server_id.server_id(conn, cfg)
        effective = runtime.current(conn)
        fix = app.extensions.get("storageweb.proxy_fix")
        if fix is not None:           # los saltos y los proxies de confianza, con lo guardado desde la web
            fix.configure(effective["network"]["proxy_hops"], effective["network"]["trusted_proxies"])
        # Los proveedores de las listas (OIDC, Entra ID, SAML), ya desde el arranque: lo que se haga sin una petición
        # (las tareas programadas, la CLI dentro de la aplicación) los ve; cada petición los pone al día
        from . import providers
        providers.sync(effective)
    finally:
        conn.close()

    # Tantas como hilos atienden: con todos ocupados, ninguno abre la suya (db/pool.py)
    app.extensions["storageweb.db_pool"] = Pool(cfg["database"], cfg["server"]["threads"])
    init_web(app)
    return app
