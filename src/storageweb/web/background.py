"""Tareas en segundo plano: el programador del mantenimiento (retención de la auditoría, limpiezas, copias…) y lo
que vive en el proceso y toma los ajustes de cada petición."""
from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from flask import Flask, current_app, url_for

from .. import audit_levels, i18n, providers, siem, workload
from ..clock import now_iso, zone_of
from ..core import blocking, claims, files, maintenance, notifications, processes, quota, workers
from ..core.notifications import delivery
from ..db import connect

SCHEDULER_SECONDS = 60       # cada cuánto mira el programador qué tareas tocan, sin ajuste (maintenance.scheduler_seconds)
FIRST_WAIT_SECONDS = 15              # la primera vuelta, poco después de arrancar (sin frenar el arranque)
NOTIFY_IDLE_SECONDS = 60             # el hilo de las notificaciones, sin nada pendiente: mira la cola (lo de la CLI) cada tanto
NOTIFY_BUSY_SECONDS = 5              # con algo esperando a juntarse o a su reintento
FOLLOW_SECONDS = 5                   # el proceso que no hace las tareas: cada cuánto mira si le toca hacerlas
TASKS_TURN = "tasks"                 # el turno de las tareas (``processes.has_turn``), y donde se ve cómo van
NOTIFICATIONS_TURN = "notifications"
ROUNDS_KEPT = 400            # las últimas vueltas del programador (Mantenimiento → En segundo plano: la última hora)


def apply_process_settings() -> None:
    """Lo que vive en el proceso y no en cada petición toma los ajustes efectivos (barato si no cambiaron): el
    reenvío de la auditoría al SIEM, cada cuánto se reconcilia el uso de las cuotas y los métodos de inicio de sesión de las familias
    (los proveedores OAuth2 / OIDC). Va antes de todo lo que pueda auditar (bloqueos de IP, inicios de sesión)."""
    from .context import settings, static_request  # noqa: PLC0415 (context importa de aquí)
    if static_request():
        return
    try:
        siem.configure(settings()["audit"])
        audit_levels.configure(settings()["audit"]["min_level"])
        notifications.configure(settings())
        blocking.configure(settings())     # reincidentes, probar nombres y nombres trampa (core/blocking)
        quota.configure(quota.refresh_minutes(settings()), settings()["quotas"]["warn_percent"])
        providers.sync(settings())      # los proveedores OAuth2 / OIDC dados de alta: un método de inicio de sesión cada uno
        # Los saltos y los proxies de confianza (Red y HTTPS): valen sin reiniciar, desde la petición siguiente
        fix = current_app.extensions.get("storageweb.proxy_fix")
        if fix is not None:
            fix.configure(settings()["network"]["proxy_hops"], settings()["network"]["trusted_proxies"])
    except Exception:  # nunca puede tumbar una petición
        current_app.logger.exception("Could not apply the audit forwarding settings")


def init_background(app: Flask) -> None:
    """Cuántas tareas y cuántas búsquedas a la vez (``server.jobs_at_once`` y ``server.searches_at_once``)."""
    server = app.config["SW"]["server"]
    workers.JOBS.configure(server["jobs_at_once"])
    workers.SEARCHES.configure(server["searches_at_once"])


@dataclass(frozen=True)
class Turn:
    """El sitio de algo que espera su turno: en qué cola (``core/workers.py``), de quién es y qué es (para
    encontrarlo si se cancela)."""

    lane: workers.Lane
    who: int
    key: object


def launch(name: str, run: Callable, *args, cancel: Callable[[], None] | None = None, turn: Turn | None = None,
           **kwargs) -> None:
    """Hace ``run(…)`` en su hilo y vuelve enseguida (en los tests, de una vez: nada queda corriendo entre uno y otro).
    Queda apuntado en ``workload.py``: parar el servidor o restaurar una copia lo esperan. ``cancel``: cómo pedirle que
    acabe antes. ``turn``: no empieza hasta que le toca; :class:`workers.QueueFullError` si no cabe ni esperando."""
    work = workload.begin(name, cancel, elsewhere=True)

    def in_thread() -> None:
        work.mine()
        try:
            if turn is None or not workload.closing():     # al parar el servidor, lo que esperaba ya no empieza
                run(*args, **kwargs)
        finally:
            workload.end(work)
    if current_app.config.get("SW_SYNC_JOBS", current_app.testing):
        in_thread()
        return
    try:
        if turn is None:
            threading.Thread(target=in_thread, name=f"storageweb-{name}", daemon=True).start()
        else:
            turn.lane.submit(name, turn.who, in_thread, turn.key)
    except Exception:                       # no llega a empezar: que nadie lo espere
        workload.end(work)
        raise


def start_scheduler(app, every: float | None = None) -> threading.Thread | None:
    """El programador del mantenimiento: un hilo del servicio que cada ``maintenance.scheduler_seconds`` segundos (o
    ``every``, fijo: los tests) ejecuta las tareas que tocan (``maintenance.run_due``: cada una según su intervalo),
    haya peticiones o no; el ajuste se vuelve a leer en cada vuelta. Lo arrancan ``serve`` y el servicio de Windows
    (nunca los tests ni los comandos de la CLI); una sola vez por aplicación. Si sirven varios procesos, todos lo
    arrancan y las tareas las hace uno: los demás esperan por si falta. Una tarea larga retrasa la siguiente
    vuelta; solo se le pide que acabe antes si el servidor se para o se restaura una copia (``workload.py``)."""
    state = app.extensions["storageweb.maintenance"]
    with state["lock"]:
        if state.get("thread") is not None:
            return None
        stop = threading.Event()
        runtime_settings = app.extensions["storageweb.runtime"]
        database = app.config["SW"]["database"]
        logger = app.logger

        def loop():
            while True:
                wait = FIRST_WAIT_SECONDS if not state.get("ran") else state["interval_seconds"]
                state["next_ts"] = time.time() + wait
                if stop.wait(wait) or not _wait_for_turn(TASKS_TURN, stop, logger):
                    break
                try:
                    with workload.doing("scheduler"):       # no mientras se restaura una copia
                        one_round()
                except workload.ClosingError:
                    break

        def one_round():
            if not processes.alone():                       # lo que hizo quien tenía el turno antes
                before = processes.shown(TASKS_TURN)
                state["rounds"] = deque(map(tuple, before.get("rounds", ())), maxlen=ROUNDS_KEPT)
            state["ran"] = True
            state["last_run_at"], state["last_tasks"] = now_iso(), []
            conn = connect(database)
            try:
                cfg = runtime_settings.current(conn)
                if every is None:
                    state["interval_seconds"] = int(cfg["maintenance"].get("scheduler_seconds") or SCHEDULER_SECONDS)
                providers.sync(cfg)                         # sus proveedores (OIDC, SAML), como cada petición
                siem.configure(cfg["audit"])                # lo que auditen las tareas, también al SIEM
                notifications.configure(cfg)                       # y a las notificaciones
                i18n.set_timezone(zone_of(cfg))             # las fechas de lo que cuenten, en la de StorageWeb
                audit_levels.configure(cfg["audit"]["min_level"])
                files.finish_pending(conn, cfg)             # lo que quedó a medias al cortarse un servidor
                state["last_tasks"] = maintenance.run_due(conn, cfg)
            except Exception:  # un fallo de mantenimiento no debe tumbar el programador
                logger.exception("Maintenance task failed")
            finally:
                conn.close()
                state["last_ended_at"] = now_iso()
                # Cada vuelta, con lo que hizo (en memoria: el pulso de la última hora)
                state["rounds"].append((time.time(), tuple(state["last_tasks"])))
                if not processes.alone():
                    state["next_ts"] = time.time() + state["interval_seconds"]
                    shown = {key: state[key] for key in _SHOWN}
                    processes.surely(lambda: processes.show(TASKS_TURN, {**shown, "rounds": list(state["rounds"])}))

        thread = threading.Thread(target=loop, name="storageweb-scheduler", daemon=True)
        state["thread"], state["stop"], state["started_at"] = thread, stop, now_iso()
        state["interval_seconds"] = every or SCHEDULER_SECONDS
        state["rounds"] = deque(maxlen=ROUNDS_KEPT)
        notifier = threading.Thread(target=_notifier_loop, args=(app, stop), name="storageweb-notify", daemon=True)
        state["notifier"] = notifier
    thread.start()
    notifier.start()
    return thread


_SHOWN = ("last_run_at", "last_ended_at", "last_tasks", "next_ts", "interval_seconds")


def _wait_for_turn(name: str, stop: threading.Event, logger) -> bool:
    """Espera a que le toque a este proceso hacer ``name``. ``False`` si antes hay que parar."""
    while not stop.is_set():
        try:
            if processes.has_turn(name):
                return True
        except Exception:  # el archivo que comparten no contesta: se vuelve a mirar
            logger.exception("Could not tell which process does the tasks")
        stop.wait(FOLLOW_SECONDS)
    return False


def start_sharing(app) -> threading.Event | None:
    """Si son varios los procesos que sirven, el hilo con el que este se entera de lo de los demás y cuenta lo suyo
    (``core/processes.turn``). La primera vuelta va aquí: si otro está restaurando una copia, no se empieza a atender.
    Se para con el ``Event`` que devuelve. Cuando el proceso ya no hace nada, quien lo arrancó lo quita
    (``processes.leave``)."""
    if processes.alone():
        return None
    from .views.settings.backups_actions import clear_caches  # noqa: PLC0415 (las vistas importan de aquí)
    stop = threading.Event()

    def on_restored() -> None:
        with app.app_context():
            clear_caches()

    def one_turn() -> None:
        try:
            processes.turn(on_restored)
            workers.wake()
        except Exception:  # un fallo no deja a este proceso sin saber de los demás: se reintenta en la siguiente
            app.logger.exception("Sharing with the other processes failed")

    def loop() -> None:
        while not stop.wait(processes.TURN_SECONDS):
            one_turn()

    processes.join()
    one_turn()
    threading.Thread(target=loop, name="storageweb-sharing", daemon=True).start()
    return stop


def notify_links(app, cfg: dict):
    """Cómo se enlaza una página en un aviso (``page`` de ``web/nav.py`` o ``profile:<apartado>``): la dirección
    pública (``network.public_url``); sin ella, ``None`` (los avisos van sin enlace)."""
    from . import nav  # noqa: PLC0415 (nav necesita la aplicación creada)
    base = (cfg.get("network") or {}).get("public_url") or ""

    def link(page: str, anchor: str = "") -> str | None:
        if not base or not page:
            return None
        with app.test_request_context("/", base_url=base):
            if page.startswith("profile:"):
                part = page.partition(":")[2]
                url = url_for("profile.page", page_key=part, _external=True)
            elif page in nav.PAGES:
                url = nav.PAGES[page].url(_external=True)
            elif page == "overview":
                url = nav.OVERVIEW.url(_external=True)
            else:
                return None
        return url + (f"#{anchor}" if anchor else "")
    return link


def _notifier_loop(app, stop: threading.Event) -> None:
    """El hilo que envía las notificaciones (``core/notifications/delivery.deliver``): despierta al apuntarse algo en este
    proceso y, si no, cada :data:`NOTIFY_IDLE_SECONDS` segundos (lo que apunta la CLI). Vive y para con el programador."""
    runtime_settings = app.extensions["storageweb.runtime"]
    database = app.config["SW"]["database"]
    wait = FIRST_WAIT_SECONDS
    while not stop.is_set():
        notifications.wait(wait)
        if stop.is_set() or not _wait_for_turn(NOTIFICATIONS_TURN, stop, app.logger):
            break
        try:
            with workload.doing("notifications"), claims.hold(NOTIFICATIONS_TURN) as held:
                wait = _notify_once(app, runtime_settings, database) if held else NOTIFY_BUSY_SECONDS
        except workload.ClosingError:
            break
        if not processes.alone():              # las que apunta otro proceso no lo despiertan
            wait = min(wait, NOTIFY_BUSY_SECONDS)


def _notify_once(app, runtime_settings, database: str) -> int:
    """Una vuelta: envía lo que toca. Cuánto esperar hasta la siguiente."""
    conn = connect(database)
    try:
        cfg = runtime_settings.current(conn)
        notifications.configure(cfg)
        done = delivery.deliver(conn, cfg, notify_links(app, cfg), encryption_key=runtime_settings.encryption_key)
        return NOTIFY_BUSY_SECONDS if done["waiting"] or done["retry"] else NOTIFY_IDLE_SECONDS
    except Exception:  # un fallo al enviar no tumba el hilo: se reintenta en la siguiente vuelta
        app.logger.exception("Sending notifications failed")
        return NOTIFY_IDLE_SECONDS
    finally:
        conn.close()


def scheduler_status(app) -> dict:
    """Cómo va el programador (Sistema → Mantenimiento → En segundo plano): si está en marcha en este proceso, cuándo
    arrancó, la última vuelta (cuándo, cuánto tardó y qué tareas hizo), cuándo toca la siguiente y las últimas vueltas
    (``rounds``: ``(cuándo, tareas)``, para el pulso de la última hora)."""
    state = app.extensions["storageweb.maintenance"]
    thread = state.get("thread")
    if not processes.alone():
        state = {**state, **processes.shown(TASKS_TURN)}          # las tareas las puede hacer otro proceso
    return {"running": bool(thread is not None and thread.is_alive() and not state["stop"].is_set()),
            "started_at": state.get("started_at"), "last_run_at": state.get("last_run_at"), "last_ended_at": state.get("last_ended_at"),
            "last_tasks": list(state.get("last_tasks") or []), "next_ts": state.get("next_ts"),
            "interval_seconds": state.get("interval_seconds") or SCHEDULER_SECONDS, "rounds": list(state.get("rounds") or ())}


def stop_scheduler(app) -> None:
    """Para el programador (al terminar el servicio; los tests): no empieza otra vuelta."""
    state = app.extensions["storageweb.maintenance"]
    stop = state.get("stop")
    if stop is not None:
        stop.set()
        notifications.wake()               # que el hilo de las notificaciones lo vea ya
