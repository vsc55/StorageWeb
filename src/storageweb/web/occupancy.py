"""Cómo va de ocupado este servidor: las conexiones, los hilos, las descargas, lo que se recibe y lo que hace en segundo
plano, cada cosa con su tope. Lo publican las métricas (:func:`families`) y lo enseña *Mantenimiento → En segundo
plano*.

Se mira al preguntar, sin apuntar nada en cada petición. Lo de Waitress solo se sabe si lo ha creado la CLI
(:func:`watch_server`): en desarrollo no está. Si sirven varios procesos, es la suma de todos: cada uno cuenta lo suyo
en su vuelta (``core/processes.report_in_use``).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import astuple, dataclass

from flask import Flask

from .. import metrics
from ..core import processes, slots, workers
from ..core.monitoring import process
from . import transfers
from .receiving import receiving_of


@dataclass(frozen=True)
class Usage:
    """Cuánto hay ocupado de algo, su tope (``None``: no tiene) y cuánto espera."""

    used: int
    limit: int | None = None
    waiting: int = 0


def init_occupancy(app: Flask) -> None:
    app.extensions["storageweb.server"] = None
    metrics.add_source("occupancy", lambda: families(app))
    processes.report_in_use(lambda: {"kinds": {kind: astuple(each) for kind, each in _here(app).items()},
                                     "receiving_bytes": receiving_of(app).held(),
                                     "receiving_pending": receiving_of(app).pending(), "process": process.read()})


def watch_server(app: Flask, connections: Callable[[], int], limit: int, dispatcher) -> None:
    """El servidor que atiende a ``app``: cómo saber cuántas conexiones tiene abiertas, su tope y quién reparte las
    peticiones entre los hilos."""
    app.extensions["storageweb.server"] = lambda: {
        "connections": Usage(connections(), limit),
        "threads": Usage(min(dispatcher.active_count, len(dispatcher.threads)), len(dispatcher.threads),
                         len(dispatcher.queue))}


def usage(app: Flask) -> dict[str, Usage]:
    """Lo ocupado ahora: ``connections`` y ``threads`` (si se sabe), ``downloads`` (las del disco, sin tope),
    ``slow`` (los ZIP y las ubicaciones remotas), ``listings`` (carpetas grandes), ``jobs`` y ``searches``."""
    return _usage(app, processes.others_in_use())


def _here(app: Flask) -> dict[str, Usage]:
    """Lo que es de cada proceso. Los trabajos y las búsquedas no: su cola es de todos."""
    server = app.extensions["storageweb.server"]
    return {**(server() if server is not None else {}),
            "downloads": Usage(transfers.watched_count()),
            **{each.name: Usage(each.taken, each.limit) for each in (slots.SLOW, slots.LISTINGS)}}


def _usage(app: Flask, others: list[dict]) -> dict[str, Usage]:
    found = _here(app)
    for other in others:
        for kind, values in other.get("kinds", {}).items():
            found[kind] = _sum(found[kind], Usage(*values)) if kind in found else Usage(*values)
    return {**found, **{lane.name: Usage(lane.running, lane.at_once, lane.waiting)
                        for lane in (workers.JOBS, workers.SEARCHES)}}


def _sum(one: Usage, other: Usage) -> Usage:
    limit = None if one.limit is None or other.limit is None else one.limit + other.limit
    return Usage(one.used + other.used, limit, one.waiting + other.waiting)


def families(app: Flask) -> list[metrics.Family]:
    """Lo mismo, como métricas."""
    others = processes.others_in_use()
    found = _usage(app, others)
    return [
        metrics.Family("storageweb_in_use", "gauge", "What is in use right now, by kind.",
                       [({"kind": kind}, each.used) for kind, each in found.items()]),
        metrics.Family("storageweb_in_use_limit", "gauge", "The most there can be in use at once, by kind.",
                       [({"kind": kind}, each.limit) for kind, each in found.items() if each.limit is not None]),
        metrics.Family("storageweb_waiting", "gauge", "What waits for a free thread or for its turn, by kind.",
                       [({"kind": kind}, found[kind].waiting) for kind in ("threads", "jobs", "searches")
                        if kind in found]),
        metrics.Family("storageweb_receiving_bytes", "gauge", "Disk space held for what is being received.",
                       [({}, receiving_of(app).held() + sum(each.get("receiving_bytes", 0) for each in others))]),
    ]
