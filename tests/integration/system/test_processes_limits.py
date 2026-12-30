"""Los límites con varios procesos son de todos juntos: los intentos de inicio de sesión, los trabajos en marcha y lo
que se le pregunta a cada ubicación. Con cuatro no se puede hacer cuatro veces más que con uno."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import processes, seats, workers
from storageweb.core.backends.base import BusyError, Limits, UnreachableError
from storageweb.core.backends.gate import Gate
from storageweb.db.repositories import processes as repo
from storageweb.web.context import get_db

from tests.helpers import add_user, basic_auth, signed_in, update_settings
from tests.servers import one_of_many, serving, until


@pytest.fixture
def sharing(app):
    with one_of_many(app.config["SW"]["database"]) as shared_conn:
        repo.join(shared_conn, "otro", 1)
        yield shared_conn


@pytest.fixture
def as_other(monkeypatch):
    """Lo de dentro lo hace otro proceso."""
    def run(action, *args, **kwargs):
        with monkeypatch.context() as other:
            other.setattr(processes, "ID", "otro")
            return action(*args, **kwargs)
    return run


# --------------------------------------------------------------------------- cuatro servidores de verdad

def test_many_passwords_at_once_do_not_pass_the_limit(app):
    """Cuarenta a la vez contra cuatro procesos: se prueban las mismas que con uno. A las demás se les contesta igual,
    sin mirarlas, y no se apuntan."""
    update_settings(app, security={"ip_max_failures": 5, "webdav_passwords_enabled": True})
    add_user(app, "ana")
    with serving(app, 4) as four:
        def attempt(n: int) -> int:
            return four[n % 4].send("PROPFIND", "/dav/", headers={**basic_auth(f"persona-{n}", "mala"),
                                                                  "Depth": "0"}).status
        with ThreadPoolExecutor(40) as pool:
            assert set(pool.map(attempt, range(40))) == {401}
    with app.app_context():
        tried = get_db().execute("SELECT COUNT(*) FROM login_failures WHERE key LIKE '%ip:%'").fetchone()[0]
    assert tried == 5


def test_the_jobs_of_all_the_processes_have_one_limit(app, home):
    """Uno a la vez (``server.jobs_at_once``): el que se pide en otro proceso espera y empieza al acabar el primero."""
    client, token = signed_in(app, "ana")
    names = [f"f{n}.txt" for n in range(60)]
    for name in names:
        (home / name).write_text("x")
    with serving(app, 2, delete=0.05, jobs=1) as (one, other):
        started = [server.ask(client, "/jobs", token=token, data={"action": "delete", "address": "home", "items": part})
                   for server, part in ((one, names[:30]), (other, names[30:]))]
        assert [each.status for each in started] == [202, 202]
        first, second = (f"/jobs/{each.json['id']}" for each in started)
        seen = []

        def ended() -> bool:
            # El segundo, antes: si ya ha empezado, del primero no puede quedar nada en el disco. Lo que dice el otro
            # proceso del primero no sirve: se lo cuentan cada medio segundo
            jobs = [other.ask(client, path).json for path in (second, first)]
            seen.append((jobs[0]["done"], sum((home / name).exists() for name in names[:30])))
            return all(job["state"] == "done" for job in jobs)
        until(ended, 30)
    assert all(done == 0 or left == 0 for done, left in seen), f"iban a la vez: {seen}"


# --------------------------------------------------------------------------- los sitios

def test_two_never_take_the_last_place(sharing):
    """Mirar si cabe y ocuparlo es un solo paso: entre medias no se cuela nadie, aunque se tarde."""
    def take(n: int) -> bool:
        with seats.change("jobs") as line:
            if len(line) >= 3:
                return False
            time.sleep(0.005)
            seat = seats.Seat("jobs", str(n))
            line[seat.id] = seat
        return True
    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(take, range(12))) == 3
    assert len(seats.look("jobs")) == 3


# --------------------------------------------------------------------------- la cola

def _lane(at_once: int) -> workers.Lane:
    return workers.Lane("jobs", at_once)


def test_whose_turn_it_is_counts_all_the_processes(sharing, as_other):
    """Ana ya tiene uno en marcha en otro proceso: al quedar un sitio, va antes el de Luis, que llegó después."""
    mine, theirs, order, go_on = _lane(2), _lane(2), [], []

    def job(name: str):
        def run() -> None:
            order.append(name)
            while name not in go_on:
                time.sleep(0.01)
        return run
    as_other(theirs.submit, "job", 1, job("ana-1"), "a1")
    mine.submit("job", 3, job("eva-1"), "e1")
    mine.submit("job", 1, job("ana-2"), "a2")
    as_other(theirs.submit, "job", 2, job("luis-1"), "l1")
    until(lambda: len(order) == 2)
    assert (mine.running, mine.waiting) == (theirs.running, theirs.waiting) == (2, 2)
    go_on.append("eva-1")
    until(lambda: mine.running == 1)
    assert order == ["ana-1", "eva-1"], "le toca al otro proceso, que lo verá en su vuelta"
    theirs.wake()
    until(lambda: len(order) == 3)
    go_on += ["ana-1", "luis-1", "ana-2"]
    until(lambda: theirs.running == 0)
    mine.wake()
    until(lambda: not mine.running)
    assert order == ["ana-1", "eva-1", "luis-1", "ana-2"] and not seats.look("jobs")


def test_what_a_dead_process_was_doing_leaves_its_place(sharing, as_other):
    with seats.change("jobs") as line:
        pass
    as_other(_occupy, "jobs")
    lane, done = _lane(1), []
    lane.submit("job", 1, lambda: done.append(1), "a")
    lane.wake()
    assert not done and lane.waiting == 1
    processes.leave("otro")
    lane.wake()
    until(lambda: done)
    assert line == {}


def _occupy(name: str, who: str = "") -> None:
    with seats.change(name) as taken:
        seat = seats.Seat(name, who)
        taken[seat.id] = seat


# --------------------------------------------------------------------------- las ubicaciones

def _gate(at_once: int) -> Gate:
    return Gate("NAS", Limits(1, 1, 1, 1, 1, 1, at_once, 2, 30), "nas")


def test_a_location_is_asked_the_same_by_all_of_them(sharing, as_other, monkeypatch):
    monkeypatch.setattr("storageweb.core.backends.gate.BACKGROUND_WAIT_SECONDS", 0.2)
    door = _gate(1)
    as_other(_occupy, "location|nas", "long")
    assert door.running == 1
    with pytest.raises(BusyError):
        with door.operation():
            pass
    processes.leave("otro")
    with door.operation():
        assert door.running == 1
    assert door.running == 0


def test_a_cut_is_known_by_all_of_them(sharing):
    """Lo ve uno y los demás dejan de preguntar; y al volver, lo mismo."""
    one, other = _gate(4), _gate(4)

    def fail() -> None:
        with one.operation():
            raise UnreachableError("NAS", "no contesta")
    for _ in range(2):
        with pytest.raises(UnreachableError):
            fail()
    assert one.cut_at and other.cut_at == one.cut_at and other.reason == "no contesta"
    with pytest.raises(UnreachableError):
        with other.operation():
            pytest.fail("no se le pregunta")
    with other.operation(forced=True):
        pass
    assert other.cut_at is None and one.cut_at is None and one.back_at == other.back_at
    with one.operation():
        pass
