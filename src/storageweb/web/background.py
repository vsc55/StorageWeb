"""Tareas en segundo plano: el programador del mantenimiento (retención de la auditoría, limpiezas, copias…) y lo
que vive en el proceso y toma los ajustes de cada petición."""
from __future__ import annotations

import threading
import time

from flask import current_app

from .. import audit_levels, i18n, siem
from ..clock import now_iso, zone_of
from ..core import maintenance, quota
from ..db import connect

SCHEDULER_SECONDS = 60       # cada cuánto mira el programador qué tareas tocan, sin ajuste (maintenance.scheduler_seconds)
FIRST_WAIT = 15              # la primera vuelta, poco después de arrancar (sin frenar el arranque)


def apply_process_settings() -> None:
    """Lo que vive en el proceso y no en cada petición toma los ajustes efectivos (barato si no cambiaron): el
    reenvío de la auditoría al SIEM y cada cuánto se reconcilia el uso de las cuotas. Va antes de todo lo que pueda auditar (bloqueos de IP, inicios de sesión)."""
    from .context import settings
    try:
        siem.configure(settings()["audit"])
        audit_levels.configure(settings()["audit"]["min_level"])
        quota.configure(quota.refresh_minutes(settings()), settings()["storage"]["quota_warn_percent"])
    except Exception:  # noqa: BLE001 (nunca puede tumbar una petición)
        current_app.logger.exception("Could not apply the audit forwarding settings")


def start_scheduler(app, every: float | None = None) -> threading.Thread | None:
    """El programador del mantenimiento: un hilo del servicio que cada ``maintenance.scheduler_seconds`` segundos (o
    ``every``, fijo: los tests) ejecuta las tareas que tocan (``maintenance.run_due``: cada una según su intervalo),
    haya peticiones o no; el ajuste se vuelve a leer en cada vuelta. Lo arrancan ``serve`` y el servicio de Windows
    (nunca los tests ni los comandos de la CLI); una sola vez por aplicación. Una tarea larga retrasa la siguiente
    vuelta, nunca la deja a medias."""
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
                wait = FIRST_WAIT if not state.get("ran") else state["every"]
                state["next"] = time.time() + wait
                if stop.wait(wait):
                    break
                state["ran"] = True
                state["last"], state["last_ran"] = now_iso(), []
                conn = connect(database)
                try:
                    cfg = runtime_settings.current(conn)
                    if every is None:
                        state["every"] = int(cfg["maintenance"].get("scheduler_seconds") or SCHEDULER_SECONDS)
                    siem.configure(cfg["audit"])                # lo que auditen las tareas, también al SIEM
                    i18n.set_timezone(zone_of(cfg))             # las fechas de lo que cuenten, en la de StorageWeb
                    audit_levels.configure(cfg["audit"]["min_level"])
                    state["last_ran"] = maintenance.run_due(conn, cfg)
                except Exception:  # noqa: BLE001 (un fallo de mantenimiento no debe tumbar el programador)
                    logger.exception("Maintenance task failed")
                finally:
                    conn.close()
                    state["last_end"] = now_iso()

        thread = threading.Thread(target=loop, name="storageweb-scheduler", daemon=True)
        state["thread"], state["stop"], state["started"] = thread, stop, now_iso()
        state["every"] = every or SCHEDULER_SECONDS
    thread.start()
    return thread


def scheduler_status(app) -> dict:
    """Cómo va el programador (Sistema → Mantenimiento → En segundo plano): si está en marcha en este proceso, cuándo
    arrancó, la última vuelta (cuándo, cuánto tardó y qué tareas hizo) y cuándo toca la siguiente."""
    state = app.extensions["storageweb.maintenance"]
    thread = state.get("thread")
    return {"running": bool(thread is not None and thread.is_alive() and not state["stop"].is_set()),
            "started": state.get("started"), "last": state.get("last"), "last_end": state.get("last_end"),
            "last_ran": list(state.get("last_ran") or []), "next": state.get("next"),
            "every": state.get("every") or SCHEDULER_SECONDS}


def stop_scheduler(app) -> None:
    """Para el programador (al terminar el servicio; los tests): no empieza otra vuelta."""
    state = app.extensions["storageweb.maintenance"]
    stop = state.get("stop")
    if stop is not None:
        stop.set()
