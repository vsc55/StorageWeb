"""Lo que este proceso está haciendo (peticiones, tareas en segundo plano, el programador), para poder esperar a que
acabe: antes de parar el servidor (:func:`close`) y mientras se restaura una copia de seguridad (:func:`paused`), que
cambia la base de datos entera y nadie puede escribir en medio.

- Una petición se apunta con :func:`begin` y :func:`end`: no espera (mientras se restaura, la web ya contesta 503).
- Una tarea que una petición deja en otro hilo se apunta **antes** de crearlo (``elsewhere``), y el hilo dice que es
  suya (:meth:`Work.mine`): entre las dos cosas también cuenta.
- Lo que empieza solo (el programador), dentro de ``with doing(…)``: en una pausa espera, y al parar ya no empieza.
- ``cancel`` es cómo se le pide que acabe antes; sin él, se espera a que termine.

Es de cada proceso: cuando son varios, el que restaura espera a que paren los demás (``core/processes.py``).
Solo biblioteca estándar: lo usan ``core`` y ``web``."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

REQUEST = "request"                  # el nombre de lo que apunta una petición


class ClosingError(Exception):
    """El servidor se está parando: esto ya no empieza."""


class StillRunningError(Exception):
    """No ha acabado a tiempo: ``names``, qué era."""

    def __init__(self, names: list[str]):
        self.names = names
        super().__init__(", ".join(names))


@dataclass(eq=False)
class Work:
    """Algo en marcha."""

    name: str
    thread: int
    cancel: Callable[[], None] | None = None
    reading: bool = False            # solo lee: no estorba a una restauración (:func:`only_reads`)

    def mine(self) -> None:
        """Lo hace este hilo (lo apuntó otro, con ``elsewhere``)."""
        self.thread = threading.get_ident()


_changed = threading.Condition()
_running: list[Work] = []
_paused = _closing = False


def begin(name: str, cancel: Callable[[], None] | None = None, *, elsewhere: bool = False) -> Work:
    """Apunta algo que empieza en este hilo o, con ``elsewhere``, en uno que se va a crear. Lo quita :func:`end`."""
    work = Work(name, 0 if elsewhere else threading.get_ident(), cancel)
    with _changed:
        _running.append(work)
    return work


def end(work: Work) -> None:
    with _changed:
        if work in _running:
            _running.remove(work)
        _changed.notify_all()


@contextmanager
def doing(name: str, cancel: Callable[[], None] | None = None) -> Iterator[None]:
    """Lo de dentro está en marcha. En una pausa, espera a que acabe para empezar; :class:`ClosingError` si el servidor
    se está parando. Dentro de otra cosa del mismo hilo, ni espera ni se niega: esa ya empezó."""
    me = threading.get_ident()
    with _changed:
        if not any(work.thread == me for work in _running):
            _changed.wait_for(lambda: _closing or not _paused)
            if _closing:
                raise ClosingError(name)
        work = Work(name, me, cancel)
        _running.append(work)
    try:
        yield
    finally:
        end(work)


def only_reads() -> None:
    """Lo de este hilo, desde ahora, solo lee (una descarga larga): para restaurar no se espera a que acabe."""
    me = threading.get_ident()
    with _changed:
        for work in _running:
            if work.thread == me:
                work.reading = True
        _changed.notify_all()


def stopping() -> bool:
    """Si hay que acabar cuanto antes: el servidor se para o se va a restaurar una copia. Lo mira quien hace varias
    cosas seguidas, antes de la siguiente."""
    return _paused or _closing


def closing() -> bool:
    """Si el servidor se está parando: lo que esperaba su turno ya no empieza."""
    return _closing


def names(*, but_me: bool = False, writing: bool = False) -> list[str]:
    """Qué hay en marcha. ``but_me``: sin lo de este hilo; ``writing``: sin lo que solo lee."""
    me = threading.get_ident()
    with _changed:
        return [work.name for work in _running if not (but_me and work.thread == me) and not (writing and work.reading)]


def _cancel_all() -> None:
    with _changed:
        asked = [work.cancel for work in _running if work.cancel is not None]
    for cancel in asked:
        cancel()


def writing() -> bool:
    """Si queda algo en marcha que puede escribir."""
    return bool(names(writing=True))


def hold() -> None:
    """Otro proceso va a restaurar una copia: nada empieza en segundo plano y lo que se puede cancelar acaba pronto. No
    espera (:func:`writing` dice si queda algo). Hasta :func:`resume`."""
    global _paused
    with _changed:
        _paused = True
    _cancel_all()


def resume() -> None:
    """Todo puede volver a empezar."""
    global _paused
    with _changed:
        _paused = False
        _changed.notify_all()


@contextmanager
def paused(seconds: float) -> Iterator[None]:
    """Lo de dentro, sin que nadie más escriba: pide que acabe lo que se puede cancelar y espera a lo demás hasta
    ``seconds`` segundos. Si algo no acaba, :class:`StillRunningError` y todo sigue como estaba. Lo que solo lee y lo de
    este hilo no cuenta."""
    global _paused
    with _changed:
        if _paused:
            raise StillRunningError(["pause"])
        _paused = True
    try:
        _cancel_all()
        deadline = time.monotonic() + seconds
        while left := names(but_me=True, writing=True):
            with _changed:
                if not _changed.wait(min(deadline - time.monotonic(), 0.2)) and time.monotonic() >= deadline:
                    raise StillRunningError(left)
        yield
    finally:
        resume()


def close() -> None:
    """El servidor se para: nada nuevo empieza en segundo plano, y lo que se puede cancelar acaba pronto. No espera."""
    global _closing
    with _changed:
        _closing = True
        _changed.notify_all()
    _cancel_all()


def clear_cache() -> None:
    """Como recién arrancado (los tests, que crean varios servidores en un proceso)."""
    global _closing, _paused
    with _changed:
        _closing = _paused = False
        _running.clear()
        _changed.notify_all()
