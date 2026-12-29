"""Cómo va de ocupado este servidor: las conexiones, los hilos, las descargas, lo que se recibe y lo que hace en segundo
plano, cada cosa con su tope. Lo publican las métricas (:func:`families`) y lo enseña *Mantenimiento → En segundo
plano*.

Se mira al preguntar, sin apuntar nada en cada petición. Lo de Waitress solo se sabe si lo ha creado la CLI
(:func:`watch_server`): en desarrollo no está. Es de un solo proceso.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from flask import Flask

from .. import metrics
from ..core import slots, workers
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
    server = app.extensions["storageweb.server"]
    return {**(server() if server is not None else {}),
            "downloads": Usage(transfers.watched_count()),
            **{each.name: Usage(each.taken, each.limit) for each in (slots.SLOW, slots.LISTINGS)},
            **{lane.name: Usage(lane.running, lane.at_once, lane.waiting) for lane in (workers.JOBS, workers.SEARCHES)}}


def families(app: Flask) -> list[metrics.Family]:
    """Lo mismo, como métricas."""
    found = usage(app)
    return [
        metrics.Family("storageweb_in_use", "gauge", "What is in use right now, by kind.",
                       [({"kind": kind}, each.used) for kind, each in found.items()]),
        metrics.Family("storageweb_in_use_limit", "gauge", "The most there can be in use at once, by kind.",
                       [({"kind": kind}, each.limit) for kind, each in found.items() if each.limit is not None]),
        metrics.Family("storageweb_waiting", "gauge", "What waits for a free thread or for its turn, by kind.",
                       [({"kind": kind}, found[kind].waiting) for kind in ("threads", "jobs", "searches")
                        if kind in found]),
        metrics.Family("storageweb_receiving_bytes", "gauge", "Disk space held for what is being received.",
                       [({}, receiving_of(app).held())]),
    ]
