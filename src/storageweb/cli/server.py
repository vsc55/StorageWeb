"""Comando ``serve``: el servidor web (Waitress, o el de desarrollo con ``--dev``)."""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .. import i18n, siem, workload
from ..i18n import _, _l
from .common import command, config_error
from ..settings import ConfigError, default_config_path, load_config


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


def listen(srv: dict, host: str | None = None, port: int | None = None) -> list[socket.socket]:
    """Los puertos de ``srv`` (la sección ``server``), ya abiertos, para repartirlos entre varios procesos. Las mismas
    direcciones que abriría Waitress."""
    from waitress.adjustments import Adjustments

    wanted = Adjustments(host=host or srv["host"], port=srv["port"] if port is None else port)
    found: list[socket.socket] = []
    try:
        for family, kind, proto, address in wanted.listen:
            each = socket.socket(family, kind, proto)
            found.append(each)
            each.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6:
                each.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            each.bind(address)
            each.listen(wanted.backlog)
    except OSError:
        for each in found:
            each.close()
        raise
    return found


def create_waitress(app, host: str | None = None, port: int | None = None, sockets: list | None = None):
    """El servidor Waitress de ``app`` sin arrancarlo (``.run()``), que comprueba lo que se sube antes de recibirlo
    (``web/body_check.py``). El servicio de Windows lo para desde otro hilo (``cli/service_host.py``). ``sockets``: los
    de :func:`listen`, en vez de abrir los suyos."""
    from waitress.server import create_server

    from ..web.occupancy import watch_server

    srv = app.config["SW"]["server"]
    where = {"sockets": sockets} if sockets else {"host": host or srv["host"],
                                                  "port": srv["port"] if port is None else port}
    server = create_server(app, **where, **waitress_options(srv))
    check_bodies(server, app)
    watch_server(app, lambda: len(_channels(server)), MAX_CONNECTIONS, server.task_dispatcher)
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


# --------------------------------------------------------------------------- parar
# Waitress no sabe parar esperando: ``close()`` corta lo que haya. Lo de aquí usa, de sus clases internas, el mapa de
# conexiones, su ``trigger`` (hacer algo en el hilo de la red) y tres datos de cada conexión (``requests``, ``request``
# y ``total_outbufs_len``: lo que atiende, lo que recibe y lo que le queda por enviar)

FLUSH_SECONDS = 1.0                  # lo que se espera a que salga la auditoría que va al SIEM
SWEEP_SECONDS = 0.05                 # cada cuánto se mira si ya ha acabado todo


def stop_server(server, app, seconds: float | None = None) -> bool:
    """Para el servidor desde otro hilo: deja de aceptar conexiones, cierra las que no piden nada, espera hasta
    ``seconds`` (sin él, ``server.stop_seconds``) a que acabe lo que está en marcha y cierra. ``run()`` termina
    entonces. ``True`` si acabó todo."""
    from ..web.background import stop_scheduler

    deadline = time.monotonic() + (app.config["SW"]["server"]["stop_seconds"] if seconds is None else seconds)
    app.logger.info("Stopping StorageWeb")
    stop_scheduler(app)
    workload.close()
    in_loop(server, lambda: _stop_listening(server))
    while (left := _in_progress(server)) and time.monotonic() < deadline:
        in_loop(server, lambda: _close_idle(server))
        time.sleep(SWEEP_SECONDS)
    if left:
        app.logger.warning("Stopped without waiting any longer for: %s", ", ".join(sorted(set(left))))
    siem.FORWARDER.flush(FLUSH_SECONDS)
    in_loop(server, lambda: close_all(server))
    app.extensions["storageweb.db_pool"].clear()
    return not left


def _map(server) -> dict:
    """El mapa de Waitress: sus sockets de escucha, sus conexiones y su ``trigger``."""
    found = getattr(server, "_map", None)
    return server.map if found is None else found        # con varias direcciones, otra clase y otro nombre


def in_loop(server, act: Callable[[], None]) -> None:
    """Hace ``act`` en el hilo de la red: desde otro no es seguro tocar sus sockets."""
    trigger = next((item for item in list(_map(server).values()) if hasattr(item, "pull_trigger")), None)
    if trigger is None:                                  # ya está cerrado
        return
    try:
        trigger.pull_trigger(act)
    except OSError:                                      # se cierra ahora mismo
        pass


def _stop_listening(server) -> None:
    for item in list(_map(server).values()):
        if getattr(item, "accepting", False):
            item.del_channel()                           # su close() cerraría también el trigger
            item.socket.close()


def _channels(server) -> list:
    from waitress.channel import HTTPChannel
    return [item for item in list(_map(server).values()) if isinstance(item, HTTPChannel)]


def _is_busy(channel) -> bool:
    return bool(channel.requests or channel.request is not None or channel.total_outbufs_len)


def _close_idle(server) -> None:
    for channel in _channels(server):
        if not _is_busy(channel):
            channel.handle_close()


def _in_progress(server) -> list[str]:
    """Lo que queda por acabar: las conexiones que atienden algo y lo que hay en segundo plano."""
    return ["connection"] * len(_channels(server)) + workload.names()


def close_all(server) -> None:
    from waitress import wasyncore
    wasyncore.close_all(_map(server), ignore_all=True)


def run_until_stopped(server, app) -> None:
    """Atiende peticiones hasta que llega una señal de parada (``SIGTERM``, la de systemd y Docker; Ctrl+C) y se para
    bien. Con una segunda, corta ya."""
    stopping = threading.Event()

    def ask(_signum, _frame) -> None:
        if stopping.is_set():
            in_loop(server, lambda: close_all(server))
            return
        stopping.set()
        threading.Thread(target=stop_server, args=(server, app), name="storageweb-stop").start()

    on_stop_signals(ask)
    run_server(server)


def on_stop_signals(act) -> None:
    """Qué hacer con las señales de parada: ``SIGTERM`` (systemd, Docker), Ctrl+C y, en Windows, ``SIGBREAK``."""
    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), act)


def port_of(server) -> int:
    """El puerto en el que escucha. Con varias direcciones, Waitress usa otra clase, que lo dice de otra forma."""
    return server.effective_port if hasattr(server, "effective_port") else server.effective_listen[0][1]


def run_server(server) -> None:
    """El bucle de Waitress, hasta que se cierra, y el final de sus hilos."""
    try:
        server.run()
    finally:
        server.task_dispatcher.shutdown(timeout=1)


class Served:
    """La aplicación en uno de varios procesos (``supervisor.py``), en los ``sockets`` que comparten. ``share`` recibe
    la base de datos y dice cuál es este (``core/processes.configure``)."""

    def __init__(self, config_path: str | None, sockets: list, share: Callable[[str], None]):
        from .. import create_app
        from ..web.background import start_scheduler, start_sharing

        self.app = create_app(config_path)
        share(self.app.config["SW"]["database"])
        self._sharing = start_sharing(self.app)
        self.server = create_waitress(self.app, sockets=sockets)
        start_scheduler(self.app)

    def run(self) -> None:
        """Atiende hasta que se para."""
        run_server(self.server)
        self._sharing.set()

    def stop(self, seconds: float | None) -> None:
        stop_server(self.server, self.app, seconds)

    def cut(self) -> None:
        in_loop(self.server, lambda: close_all(self.server))


@command("serve", _l("Start the web server"), _serve_args, needs_db=False, order=10)
def cmd_serve(args) -> int:
    """``serve``: atiende peticiones hasta que se para, con Waitress o, con ``--dev``, con el servidor de Flask y su
    recargador. ``--host`` y ``--port`` van por delante de la configuración. También arranca las tareas programadas. Con
    ``server.processes`` mayor que 1 lo hace ``supervisor.py``, salvo en desarrollo."""
    from .. import create_app

    try:
        if not args.dev and (count := load_config(args.config)["server"]["processes"]) > 1:
            return _serve_with(count, args)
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
    run_until_stopped(create_waitress(app, host, port), app)
    return 0


def _serve_with(count: int, args) -> int:
    from .supervisor import Supervisor, run_until_stopped as run_until_all_stopped

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run_until_all_stopped(Supervisor(args.config, count, args.host, args.port))
    return 0
