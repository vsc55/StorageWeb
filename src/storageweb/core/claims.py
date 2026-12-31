"""Reservar algo para que nadie más lo haga a la vez: guardar en un sitio (``backends.claim``), hacer una tarea de
mantenimiento, listar para el índice.

Cada cosa tiene su nombre y no estorba a las demás. Entre los hilos de este proceso es un cerrojo; si sirven varios,
además una fila en el archivo que comparten (``claims``), que desaparece con el proceso que la puso. No se puede pedir
dos veces la misma."""
from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from ..db.repositories import claims as repo
from . import processes

AGAIN_SECONDS = 0.02                 # mientras la tiene otro proceso, cada cuánto se mira
_guard = threading.Lock()
_held: dict[str, list] = {}          # clave → [cerrojo, cuántos lo usan]


def take(key: str, wait: float = 0) -> bool:
    """La reserva, esperando como mucho ``wait`` segundos a quien la tenga. ``False`` si no se consigue. La devuelve
    :func:`release`, que puede ser desde otro hilo."""
    deadline = time.monotonic() + wait
    with _guard:
        entry = _held.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    got = False
    try:
        if entry[0].acquire(timeout=wait if wait < threading.TIMEOUT_MAX else -1):
            try:
                got = _take_from_others(key, deadline)
            finally:
                if not got:
                    entry[0].release()
    finally:
        if not got:
            _drop(key)
    return got


def release(key: str) -> None:
    if not processes.alone():
        processes.surely(lambda: _give_to_others(key))
    with _guard:
        _held[key][0].release()
    _drop(key)


@contextmanager
def hold(key: str, wait: float = 0) -> Iterator[bool]:
    """La reserva mientras dura el bloque. ``False`` si no se ha conseguido."""
    if not take(key, wait):
        yield False
        return
    try:
        yield True
    finally:
        release(key)


def is_mine(key: str) -> bool:
    """Si la tiene alguien de este proceso."""
    with _guard:
        return key in _held and _held[key][0].locked()


def is_taken(key: str) -> bool:
    """Si la tiene alguien."""
    if processes.alone():
        return is_mine(key)
    with processes.open_shared() as conn:
        return repo.is_claimed(conn, key)


def taken_inside(key: str) -> bool:
    """Si alguien tiene alguna de las que empiezan por ``key`` y ``/``."""
    if processes.alone():
        with _guard:
            return any(other.startswith(key + "/") for other in _held)
    with processes.open_shared() as conn:
        return repo.is_claimed_inside(conn, key)


def _drop(key: str) -> None:
    with _guard:
        _held[key][1] -= 1
        if not _held[key][1]:
            del _held[key]


def _take_from_others(key: str, deadline: float) -> bool:
    if processes.alone():
        return True
    while True:
        with processes.open_shared() as conn:
            if repo.claim(conn, key, processes.ID):
                return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(AGAIN_SECONDS)


def _give_to_others(key: str) -> None:
    with processes.open_shared() as conn:
        repo.release(conn, key)
