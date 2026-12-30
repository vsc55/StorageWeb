"""La puerta de una ubicación (core/backends/gate.py): cuántas operaciones a la vez, y cuándo se la deja de preguntar.
Con servidores de verdad, en tests/integration/web/test_hung_locations.py."""
from __future__ import annotations

import threading
import uuid
import time
from contextlib import ExitStack

import pytest

from storageweb import metrics
from storageweb.core import slots
from storageweb.core.backends import gate
from storageweb.core.backends.base import BackendError, BusyError, Connecting, Limits, UnreachableError
from storageweb.core.backends.gate import Gate


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    slots.configure({"threads": 8, "slow_threads": 0, "listing_threads": 0})
    monkeypatch.setattr(gate, "WAIT_SECONDS", 0.05)
    monkeypatch.setattr(gate, "BACKGROUND_WAIT_SECONDS", 0.05)


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(gate.time, "monotonic", lambda: now[0])
    return now


def new(at_once: int = 0, cut_after: int = 3, cut_seconds: int = 30, uid: str = "") -> Gate:
    return Gate("NAS", Limits(1, 1, 1, 1, 1, 1, at_once, cut_after, cut_seconds), uid or uuid.uuid4().hex)


def in_thread(run):
    """Lo que hace ``run()`` en otro hilo: su resultado o su error."""
    found = []

    def body():
        try:
            found.append(run())
        except Exception as exc:  # noqa: BLE001 (es lo que se mira)
            found.append(exc)
    thread = threading.Thread(target=body)
    thread.start()
    thread.join(10)
    return found[0]


class Inside:
    """Alguien que está dentro, en su propio hilo, hasta :meth:`leave`. ``who``: de quién es su petición (sin él, algo
    en segundo plano). ``error``: con qué falla al salir."""

    def __init__(self, door: Gate, who: str = "", long: bool = False, error: Exception | None = None):
        self._left, self._ready, self.error = threading.Event(), threading.Event(), None

        def body():
            place = slots.begin(lambda: who) if who else None
            try:
                with door.operation(long=long):
                    self._ready.set()
                    self._left.wait(10)
                    if error:
                        raise error
            except BackendError as exc:
                self.error = exc
            finally:
                if place:
                    slots.end(place)
                self._ready.set()
        self._thread = threading.Thread(target=body)
        self._thread.start()
        assert self._ready.wait(10)

    def __enter__(self):
        return self

    def leave(self) -> None:
        self._left.set()
        self._thread.join(10)

    def __exit__(self, *_exc):
        self.leave()


def fail(door: Gate, exc: Exception) -> None:
    with pytest.raises(type(exc)), door.operation():
        raise exc


def silence(cause: Exception | None = None) -> UnreachableError:
    found = UnreachableError("NAS", "no contesta")
    found.__cause__ = cause
    return found


def test_short_long_and_background_leave_room_to_each_other():
    door = new()                                             # de serie, cuatro: las que caben entre todas
    assert door.at_once == slots.SLOW.limit == 4
    with ExitStack() as stack:
        assert all(stack.enter_context(Inside(door)).error is None for _ in range(2))
        third = stack.enter_context(Inside(door))            # lo que va en segundo plano, la mitad
        assert isinstance(third.error, BusyError) and "NAS" in third.error.message
        assert stack.enter_context(Inside(door, "ana", long=True)).error is None
        assert isinstance(stack.enter_context(Inside(door, "ana", long=True)).error, BusyError)
        assert stack.enter_context(Inside(door, "luis")).error is None
        assert isinstance(stack.enter_context(Inside(door, "eva")).error, BusyError)
        assert door.running == 4
    assert door.running == 0 and slots.SLOW.taken == 0


def test_a_hung_one_does_not_take_what_all_of_them_share():
    one, other = new(), new()
    with ExitStack() as stack:
        for who in ("ana", "luis", "eva", "leo"):
            stack.enter_context(Inside(one, who))
        assert one.running == slots.SLOW.taken == 3
        assert stack.enter_context(Inside(other, "ana")).error is None


def test_a_thread_that_is_inside_does_not_ask_again():
    door = new(at_once=1)
    with door.operation():
        with door.operation():
            assert door.running == 1
        held = door.keep()                                   # un archivo abierto
    assert door.running == 1
    with door.operation():                                   # leerlo
        pass
    assert isinstance(in_thread(lambda: door.operation().__enter__()), BusyError)
    in_thread(lambda: door.give_back(held))                  # lo puede cerrar otro hilo
    assert door.running == 0


def test_it_is_cut_after_several_failures_in_a_row_and_comes_back_alone(clock):
    door = new()
    fail(door, silence())
    fail(door, silence())
    fail(door, BackendError("sin permiso"))                  # ha contestado: se empieza a contar otra vez
    fail(door, FileNotFoundError("a"))
    for _ in range(3):
        assert door.cut_at is None
        fail(door, silence())
    assert door.cut_at and door.reason == "no contesta"
    clock[0] += 10
    with pytest.raises(UnreachableError) as found, door.operation():
        pytest.fail("no se le pregunta")
    assert found.value.retry_after == 20
    clock[0] += 21                                           # una sola prueba si ha vuelto
    with Inside(door) as trying:
        assert trying.error is None
        assert isinstance(in_thread(lambda: door.operation().__enter__()), UnreachableError)
    assert door.cut_at is None
    with door.operation():
        pass


def _fail_together(door: Gate, clock, cause: Exception) -> None:
    """Tres operaciones que estaban en marcha y fallan por ``cause``, una detrás de otra."""
    with ExitStack() as stack:
        going = [stack.enter_context(Inside(door, who, error=silence(cause))) for who in ("ana", "luis", "eva")]
        assert [each.error for each in going] == [None] * 3
        clock[0] += 1
        for each in going:
            each.leave()
            clock[0] += 1


def test_a_connection_lost_by_several_is_one_failure(clock):
    door = new(at_once=4)
    for _ in range(2):
        _fail_together(door, clock, ConnectionResetError())
        assert door.cut_at is None
    _fail_together(door, clock, EOFError())
    assert door.cut_at                                       # tres caídas seguidas sí


def test_a_silence_of_several_is_one_failure_each(clock):
    door = new(at_once=4)
    _fail_together(door, clock, TimeoutError())              # han esperado cada una lo suyo: no se hace esperar a más
    assert door.cut_at


def test_a_try_that_fails_cuts_it_again(clock):
    door = new(cut_after=1)
    fail(door, silence())
    since = door.cut_at
    clock[0] += 31
    fail(door, silence())
    with pytest.raises(UnreachableError), door.operation():
        pytest.fail("no se le pregunta")
    assert door.cut_at == since and metrics.total("storageweb_location_cuts_total") >= 1


def test_trying_it_by_hand_ends_the_cut(clock):
    door = new(cut_after=1)
    fail(door, silence())
    with door.operation(forced=True):
        pass
    assert door.cut_at is None


def test_a_failure_of_the_server_says_nothing_of_the_location(clock):
    door = new(cut_after=1)
    fail(door, silence())
    with pytest.raises(OSError), door.operation(forced=True):
        raise OSError("disco lleno")
    assert door.cut_at


def test_a_folder_that_was_there_a_moment_ago_is_not_asked_again(clock):
    door = new(cut_after=1)
    door.remember("smb://nas/a")
    assert door.has_seen("smb://nas/a") and not door.has_seen("smb://nas/b")
    clock[0] += gate.ANSWERED_SECONDS
    assert not door.has_seen("smb://nas/a")
    door.remember("smb://nas/a")
    fail(door, silence())
    assert not door.has_seen("smb://nas/a")                  # tras un corte, no se da nada por sabido


def test_those_who_waited_for_a_connection_share_its_failure():
    connecting, tries = Connecting(), []
    first, release = threading.Event(), threading.Event()

    def connect():
        with connecting.alone():
            tries.append(1)
            first.set()
            release.wait(10)
            raise TimeoutError("no contesta")
    found = []

    def ask():
        try:
            connect()
        except TimeoutError as exc:
            found.append(exc)
    threads = [threading.Thread(target=ask) for _ in range(5)]
    threads[0].start()
    assert first.wait(10)
    for thread in threads[1:]:
        thread.start()
    time.sleep(0.2)                                          # ya están en la cola
    release.set()
    for thread in threads:
        thread.join(10)
    assert len(found) == 5 and len(tries) == 1
    ask()                                                    # quien llega después lo intenta
    assert len(tries) == 2
