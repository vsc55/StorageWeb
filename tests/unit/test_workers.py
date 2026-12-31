"""Los turnos de lo que se hace en segundo plano (core/workers.py): cuántas a la vez, a quién le toca y qué pasa al
cancelar una que espera."""
from __future__ import annotations

import re
import threading
import time

import pytest

from storageweb.core import workers

ANA, LUIS = 1, 2


class Task:
    """Una tarea que no acaba hasta que se le dice."""

    def __init__(self, started: list[str], name: str):
        self.name, self.go, self.began, self._started = name, threading.Event(), threading.Event(), started

    def __call__(self) -> None:
        self._started.append(self.name)
        self.began.set()
        assert self.go.wait(10)


@pytest.fixture
def bench():
    """Un turno de dos a la vez, y cómo pedirle tareas; al acabar, no queda ninguna."""
    lane, started, tasks = workers.Lane("jobs", 2), [], {}

    def submit(name: str, who: int) -> Task:
        task = tasks[name] = Task(started, name)
        lane.submit(name, who, task, task)
        return task
    yield lane, started, submit
    for task in tasks.values():
        task.go.set()
    _until(lambda: not lane.running and not lane.waiting and not _threads())


def _threads() -> int:
    """Los hilos que hacen estas tareas, que se llaman como ellas: no cuentan los que dejan otras pruebas."""
    return sum(bool(re.fullmatch(r"storageweb-\d+", each.name)) for each in threading.enumerate())


def _until(done) -> None:
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline, "no llegó a pasar"
        time.sleep(0.005)


def test_no_more_than_its_number_at_once(bench):
    lane, started, submit = bench
    first, second = submit("1", ANA), submit("2", ANA)
    for number in range(3, 40):
        submit(str(number), ANA)
    assert first.began.wait(10) and second.began.wait(10)
    assert (lane.running, lane.waiting) == (2, 37)
    assert _threads() == 2, "las que esperan no tienen hilo"
    first.go.set()
    _until(lambda: len(started) == 3)
    assert started[2] == "3" and (lane.running, lane.waiting) == (2, 36), "entre las de una persona, la más antigua"


def test_the_one_with_fewest_goes_first(bench):
    """Ana ha pedido muchas y Luis llega el último: la suya no espera a que acaben todas las de Ana."""
    lane, started, submit = bench
    first = submit("ana 1", ANA)
    submit("ana 2", ANA)
    submit("ana 3", ANA)
    submit("ana 4", ANA)
    submit("luis", LUIS)
    first.go.set()
    _until(lambda: len(started) == 3)
    assert started[2] == "luis"


def test_what_does_not_fit_even_waiting(bench, monkeypatch):
    lane, _started, submit = bench
    monkeypatch.setattr(workers, "MAX_WAITING", 1)
    submit("1", ANA)
    submit("2", ANA)
    submit("3", ANA)
    with pytest.raises(workers.QueueFullError):
        submit("4", LUIS)
    assert lane.waiting == 1


def test_a_cancelled_one_does_not_wait_for_its_turn(bench):
    """Con todo ocupado, las que se cancelan se hacen ya, y entre todas por un solo hilo de más."""
    lane, _started, submit = bench
    busy = [submit("1", ANA), submit("2", ANA)]
    waiting = [submit(str(number), LUIS) for number in range(3, 8)]
    assert all(task.began.wait(10) for task in busy)
    for task in waiting:
        lane.hurry(task)
    assert waiting[0].began.wait(10) and not lane.waiting
    assert _threads() == 3 and lane.running == 2
    for task in waiting:
        task.go.set()
    assert all(task.began.wait(10) for task in waiting)
    lane.hurry(busy[0])                                      # una que ya está en marcha: nada


def test_one_that_fails_does_not_keep_the_place(bench):
    lane, started, submit = bench

    def broken():
        raise ValueError("no")
    lane.submit("rota", ANA, broken, None)
    _until(lambda: not lane.running)
    submit("1", ANA)
    submit("2", ANA)
    _until(lambda: len(started) == 2)


def test_without_threads_the_place_is_given_back(bench, monkeypatch):
    lane, _started, submit = bench

    def refuse(self):
        raise RuntimeError("can't start new thread")
    with monkeypatch.context() as patched:
        patched.setattr(threading.Thread, "start", refuse)
        with pytest.raises(RuntimeError):
            submit("1", ANA)
    assert lane.running == 0
