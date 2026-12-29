"""Comando ``serve``: el servidor web (Waitress, o el de desarrollo con ``--dev``)."""
from __future__ import annotations

import logging
import os
from pathlib import Path

from .. import i18n
from ..i18n import _, _l
from .common import command, config_error
from ..settings import ConfigError, default_config_path


def _serve_args(p):
    p.add_argument("--host", help=_("Overrides server.host"))
    p.add_argument("--port", type=int, help=_("Overrides server.port"))
    p.add_argument("--dev", action="store_true", help=_("Development: debugger and automatic reload"))
    p.add_argument("--no-reload", action="store_true", help=_("With --dev, without reload (for debugging)"))


# Cuántas conexiones a la vez (las de serie de Waitress): una descarga ocupa la suya mientras dura, aunque no un hilo.
# No se sube sin medir antes la memoria y el disco temporal que puede gastar cada una (docs/proyecto/plan-de-concurrencia.md)
MAX_CONNECTIONS = 100


def waitress_options(srv: dict) -> dict:
    """Opciones de Waitress para la sección ``server`` de la configuración.

    Detrás de un proxy, Waitress no debe borrar las cabeceras ``X-Forwarded-*`` (lo hace por defecto con las
    que no vienen de un ``trusted_proxy``): las valida ProxyFix con ``network.proxy_hops`` (``web/proxy.py``). Sin
    proxy se siguen borrando, y la aplicación tampoco las usaría.
    """
    return {"threads": int(srv["threads"]),
            "max_request_body_size": srv["max_request_mb"] * 1024 * 1024 + 1024 * 1024,
            "connection_limit": MAX_CONNECTIONS, "asyncore_use_poll": True,   # poll en Linux: select no pasa de 1024
            "channel_timeout": 300, "ident": "StorageWeb",
            "clear_untrusted_proxy_headers": not srv["behind_proxy"]}


def create_waitress(app, host: str | None = None, port: int | None = None):
    """El servidor Waitress de ``app`` sin arrancarlo (``.run()``), que comprueba lo que se sube antes de recibirlo
    (``web/body_check.py``). El servicio de Windows lo para desde otro hilo (``cli/service_host.py``)."""
    from waitress.server import create_server

    srv = app.config["SW"]["server"]
    server = create_server(app, host=host or srv["host"], port=srv["port"] if port is None else port,
                           **waitress_options(srv))
    check_bodies(server, app)
    return server


def check_bodies(server, app) -> bool:
    """Pone en ``server`` la comprobación de lo que se sube. Si esta versión de Waitress no deja, lo avisa y sigue sin
    ella: se comprueba después de recibirlo."""
    try:
        from ..web.body_check import install
    except (ImportError, AttributeError) as exc:       # una versión que ha cambiado por dentro
        app.logger.warning("Uploads are checked only after receiving them: this version of Waitress is not supported "
                           "(%s)", exc)
        return False
    return install(server, app)


@command("serve", _l("Start the web server"), _serve_args, needs_db=False, order=10)
def cmd_serve(args) -> int:
    """``serve``: atiende peticiones hasta que se para, con Waitress o, con ``--dev``, con el servidor de Flask y su
    recargador. ``--host`` y ``--port`` van por delante de la configuración. También arranca las tareas programadas."""
    from .. import create_app

    try:
        app = create_app(args.config)
    except ConfigError as exc:
        return config_error(exc)
    srv = app.config["SW"]["server"]
    host = args.host or srv["host"]
    port = args.port or srv["port"]

    from ..web.background import start_scheduler

    if args.dev:
        # Con el recargador, este proceso solo vigila los cambios: el que atiende es el hijo (WERKZEUG_RUN_MAIN)
        if args.no_reload or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
            start_scheduler(app)
        # Las herramientas de desarrollo del servidor (lo de cada petición para debug.js): antes de la primera petición
        from ..web.devtools import init_devtools
        app.debug = True
        init_devtools(app)
        cfg_file = Path(args.config) if args.config else default_config_path()
        templates = Path(app.root_path) / app.template_folder
        catalogs = Path(i18n.LOCALE_DIR).rglob("*.po")
        app.run(host=host, port=port, debug=True, use_reloader=not args.no_reload, reloader_type="stat",
                # Además del código Python, reinicia al cambiar la config, las plantillas o las traducciones
                extra_files=[str(cfg_file), *map(str, templates.rglob("*.html")), *map(str, catalogs)])
        return 0

    logging.getLogger("waitress").setLevel(logging.INFO)
    app.logger.info("StorageWeb listening on http://%s:%s (config: %s)", host, port,
                    app.config["SW"]["_config_path"])
    start_scheduler(app)
    create_waitress(app, host, port).run()
    return 0
