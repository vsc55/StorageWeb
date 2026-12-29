"""Capa web (Flask).

* ``views/``: páginas HTML (auth, files, admin/, groups, access, profile, settings/)
* ``api/``: API JSON (subidas por partes, /healthz)
* ``context``: conexión a BD, ajustes, avisos y diagnóstico de red por petición
* ``guards``: sesión, CSRF, control de acceso y cabeceras de seguridad
* ``nav``, ``search``: mapa de la administración y buscador
* ``templating``, ``errors``, ``background``: plantillas, páginas de error y mantenimiento periódico
* ``templates/`` y ``static/``: frontend
"""
from __future__ import annotations

from flask import Flask, g, has_request_context


def request_actor():
    """Quién actúa en esta petición (las columnas de autoría, db/connection): la persona cargada por la sesión, un token
    o WebDAV; ``None`` si no hay ninguna (una página pública, el inicio de sesión antes de entrar)."""
    if not has_request_context():
        return None
    user = g.get("user")
    return (user["id"], user["username"]) if user else None


def init_web(app: Flask) -> None:
    """Conecta la capa web a la aplicación: hooks de cada petición, plantillas, errores y blueprints."""
    from .background import apply_process_settings, init_background
    from .context import begin_request, close_db, end_attempt, end_request
    from .downloads import init_downloads
    from .occupancy import init_occupancy
    from .errors import register_error_handlers
    from .guards import (check_csrf, ip_gate, load_current_user, maintenance_gate, reset_request_locale,
                         select_locale, service_gate, set_security_headers)
    from .templating import init_templating
    from .receiving import check_body, init_receiving
    from .static_files import init_static
    from .views.metrics import note_request, start_timer
    from ..db.connection import set_actor_source

    set_actor_source(request_actor)

    # El orden importa: primero el usuario y su idioma, para que hasta el error de CSRF salga traducido
    app.before_request(begin_request)       # antes de mirar si se restaura: quien pasa, ya cuenta
    app.before_request(start_timer)
    app.before_request(maintenance_gate)
    app.before_request(apply_process_settings)
    app.before_request(ip_gate)
    app.before_request(service_gate)        # antes de autenticar: un servicio cerrado no comprueba contraseñas
    app.before_request(load_current_user)
    app.before_request(select_locale)
    app.before_request(check_body)          # antes de recibir un cuerpo grande, y del CSRF, que puede ir dentro
    app.before_request(check_csrf)
    app.after_request(set_security_headers)
    app.after_request(note_request)
    app.teardown_request(reset_request_locale)
    app.teardown_request(end_attempt)
    app.teardown_request(end_request)
    app.teardown_appcontext(close_db)
    init_templating(app)
    init_static(app)          # ?v= en las direcciones de static/ y guardarlos en el navegador
    init_receiving(app)       # lo que se sube, a una carpeta de StorageWeb y comprobado antes de recibirlo
    init_downloads(app)       # cuántas descargas lentas a la vez
    init_background(app)      # cuántas tareas y cuántas búsquedas a la vez
    init_occupancy(app)       # cuánto hay ocupado de todo eso: las métricas y Mantenimiento
    register_error_handlers(app)
    register_blueprints(app)


def register_blueprints(app: Flask) -> None:
    from .api import health, uploads, v1
    from .views import (access, admin, api_docs, auth, branding, connect, credentials, dav, files, groups, jobs, links, locations,
                        home, metrics, mfa, profile, roles, settings, trash)

    for module in (auth, mfa, files, admin, groups, access, locations, credentials, settings, branding, profile, connect, uploads,
                   health, v1, dav, metrics, links, roles, trash, jobs, api_docs, home):
        app.register_blueprint(module.bp)
    app.register_blueprint(v1.admin_bp)
    from . import live
    app.register_blueprint(live.bp)
