"""Los sitios ocupados de lo que tiene un límite entre todos: los trabajos en marcha y los que esperan (``workers.py``),
lo que se le pregunta a cada ubicación (``backends/gate.py``) y los intentos de inicio de sesión a medias
(``throttle.py``). Quien pone el límite decide si cabe otro; aquí solo se lleva la cuenta.

Con un solo proceso está en su memoria. Con varios, en el archivo que comparten (tabla ``seats``), y los de un proceso
que muere quedan libres. Lo que limita los hilos de un proceso (``slots.py``) no va aquí: es de cada uno."""
from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from ..db.connection import write_lock
from ..db.repositories import seats as repo
from . import processes

AGAIN_SECONDS = 0.05                 # quien espera un sitio que puede soltar otro proceso, cada cuánto mira


@dataclass
class Seat:
    """Uno, ocupado o a la espera. ``who``: de quién o de qué clase es, para repartir."""
    name: str
    who: str = ""
    is_waiting: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    since_mono: float = field(default_factory=time.monotonic)


_all: dict[str, Seat] = {}
_lock = threading.Lock()


def _of(names: tuple[str, ...]) -> dict[str, Seat]:
    return {each.id: each for each in _all.values() if each.name in names}


@contextmanager
def change(*names: str) -> Iterator[dict[str, Seat]]:
    """Los sitios con esos nombres (por su id, del más antiguo al más nuevo), para añadir, quitar o dejar de esperar:
    hasta salir de aquí nadie más los toca. Si dentro falla algo, se quedan como estaban."""
    if processes.alone():
        with _lock:
            before = _of(names)
            now = dict(before)
            yield now
            for gone in before.keys() - now.keys():
                del _all[gone]
            _all.update(now)
        return
    with processes.open_shared() as conn, write_lock(conn):
        before = _read(conn, names)
        waiting = {each.id for each in before.values() if each.is_waiting}
        now = dict(before)
        yield now
        repo.delete(conn, list(before.keys() - now.keys()))
        for each in now.values():
            if each.id not in before:
                repo.add(conn, each.id, each.name, each.who, processes.ID, each.is_waiting, each.since_mono)
            elif each.id in waiting and not each.is_waiting:
                repo.seat(conn, each.id)
        conn.commit()


def look(*names: str) -> list[Seat]:
    """Los que hay ahora con esos nombres."""
    if processes.alone():
        with _lock:
            return list(_of(names).values())
    with processes.open_shared() as conn:
        return list(_read(conn, names).values())


def release(*ids: str) -> None:
    """Deja libres esos sitios."""
    if processes.alone():
        with _lock:
            for each in ids:
                _all.pop(each, None)
        return

    def give_back() -> None:
        with processes.open_shared() as conn:
            repo.delete(conn, list(ids))
            conn.commit()
    processes.surely(give_back)


def _read(conn, names: tuple[str, ...]) -> dict[str, Seat]:
    return {row["id"]: Seat(row["name"], row["who"], bool(row["is_waiting"]), row["id"], row["since_mono"])
            for row in repo.of_names(conn, names)}


def clear_cache() -> None:
    """Como recién arrancado (los tests)."""
    with _lock:
        _all.clear()
