"""Punto de ensamblado de la aplicación Flask: configuración de arranque, ajustes por capas y capa web."""
from __future__ import annotations

import logging
import threading
from datetime import timedelta

from flask import Flask

from .core.throttle import LoginThrottle
from .db import init_db
from .settings import ensure_secret_key, fields
from .settings.runtime import open_runtime
from .web import init_web


def create_app(config_path: str | None = None) -> Flask:
    # Configuración de arranque (config.json + entorno, sin ajustes web: servidor, BD, sesión) y los ajustes por
    # capas, con la clave de los secretos guardados (con ella se descifran también los de config.json y entorno)
    runtime, cfg = open_runtime(config_path)

    app = Flask(__name__, template_folder="web/templates", static_folder="web/static",
                static_url_path="/static")
    app.config["SW"] = cfg
    app.config.update(
        SECRET_KEY=ensure_secret_key(cfg),
        MAX_CONTENT_LENGTH=cfg["server"]["max_upload_mb"] * 1024 * 1024,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=cfg["session"]["lifetime_hours"]),
        SESSION_COOKIE_NAME="storageweb_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=bool(cfg["session"]["cookie_secure"]),
        # Lax es necesario para que la cookie llegue en la redirección de vuelta desde Entra ID
        SESSION_COOKIE_SAMESITE="Lax",
    )
    runtime.labeler = fields.label
    app.extensions["storageweb.runtime"] = runtime
    app.extensions["storageweb.maintenance"] = {"next": 0.0, "lock": threading.Lock()}
    app.extensions["storageweb.throttle"] = LoginThrottle(cfg["security"]["max_login_failures"],
                                                          cfg["security"]["lockout_minutes"] * 60,
                                                          cfg["security"]["account_lockout_failures"],
                                                          cfg["security"]["account_free_failures"],
                                                          cfg["security"]["account_max_wait_seconds"])

    if cfg["server"]["behind_proxy"]:
        # X-Forwarded-*, solo de network.trusted_proxies; los valores efectivos se ponen abajo (los guardados desde
        # la web) y los renueva web/background.apply_process_settings en cada petición
        from .web.proxy import TrustedProxyFix
        app.wsgi_app = TrustedProxyFix(app.wsgi_app, cfg["network"]["proxy_hops"], cfg["network"]["trusted_proxies"])
        app.extensions["storageweb.proxy_fix"] = app.wsgi_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    applied = init_db(cfg["database"])
    if applied:
        app.logger.info("Applied migrations: %s", ", ".join(f"{v:03d}" for v in applied))
    # El identificador de este servidor (core/identity.py): va en las respuestas de la unidad de red
    from .core import identity
    from .db.connection import connect
    conn = connect(cfg["database"])
    try:
        app.config["SW_SERVER_ID"] = identity.server_id(conn, cfg)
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

    init_web(app)
    return app
