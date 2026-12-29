"""Los límites que se miran y se apuntan (contraseñas, tokens, reglas de dirección), con muchos hilos a la vez: el
resultado es el mismo que de uno en uno."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import throttle, tokens
from storageweb.core.blocking import ipban
from storageweb.core.throttle import LoginThrottle
from storageweb.db.connection import connect, migrate
from storageweb.db.repositories import users


@pytest.fixture
def each(tmp_path):
    """``each(cuántos, fn)``: ``fn(conn, n)`` en otros tantos hilos a la vez, cada uno con su conexión."""
    path = str(tmp_path / "storageweb.db")
    first = connect(path)
    migrate(first)

    def run(count, fn) -> list:
        together = threading.Barrier(count)

        def one(n):
            conn = connect(path)
            try:
                together.wait()
                return fn(conn, n)
            finally:
                conn.close()
        with ThreadPoolExecutor(count) as pool:
            return list(pool.map(one, range(count)))
    run.conn = first
    yield run
    first.close()
    assert not throttle._pending


def _guess(ip: str, username: str | None, good=lambda n: False):
    """Prueba una contraseña, que tarda 20 ms en comprobarse: si llegó a probarse."""
    def attempt(conn, n):
        limiter = LoginThrottle(conn, ip_max_failures=5)
        wait, started = limiter.start(ip.format(n), username and username.format(n))
        if wait:
            return False
        try:
            time.sleep(0.02)
            if good(n):
                limiter.record_success(ip.format(n), username.format(n))
            else:
                limiter.record_failure(ip.format(n), username and username.format(n))
        finally:
            started.end()
        return True
    return attempt


@pytest.mark.parametrize("threads", [1, 8, 32])
def test_as_many_passwords_whatever_the_threads(each, threads):
    """Una cuenta: los dos fallos que no cuentan y el que ya obliga a esperar. Tres, con uno o con 32 hilos."""
    attempt = _guess("203.0.113.{}", "ana")
    tried = [ok for _ in range(max(1, 8 // threads)) for ok in each(threads, attempt)]
    assert sum(tried) == 3


@pytest.mark.parametrize("threads", [1, 8, 32])
def test_as_many_accounts_from_one_address(each, threads):
    tried = [ok for turn in range(max(1, 8 // threads))
             for ok in each(threads, _guess("203.0.113.7", f"cuenta-{turn}-{{}}"))]
    assert sum(tried) == 5


def test_a_busy_office_is_not_refused(each):
    """Treinta personas que entran a la vez, bien, por la misma dirección: ninguna se queda fuera."""
    assert all(each(30, _guess("203.0.113.7", "cuenta-{}", good=lambda n: True)))


def test_a_drive_with_many_connections_is_not_refused(each):
    """Windows abre varias a la vez con la misma cuenta."""
    assert all(each(16, _guess("203.0.113.7", "ana", good=lambda n: True)))


def test_someone_who_never_ends_does_not_keep_the_others_forever(each, monkeypatch):
    monkeypatch.setattr(throttle, "ATTEMPT_WAIT_SECONDS", 0.1)
    limiter = LoginThrottle(each.conn)
    slow = [limiter.start("203.0.113.7", "ana")[1] for _ in range(3)]
    assert limiter.start("203.0.113.7", "ana") == (1, None)
    assert limiter.start("203.0.113.8", "luis")[1].end() is None           # a otra cuenta no le afecta
    for one in slow:
        one.end()
    wait, started = limiter.start("203.0.113.7", "ana")
    assert wait == 0
    started.end()


def test_the_most_tokens_a_person_can_have(each):
    user_id = users.create(each.conn, username="ana", source="local", role="user")

    def create(conn, n):
        try:
            tokens.create(conn, users.get_by_id(conn, user_id), label=f"uno {n}", scope="read", days=0, per_user=3)
        except tokens.TokenError:
            return False
        return True
    assert sum(each(8, create)) == 3


def test_a_rule_set_while_they_are_read_counts(each, monkeypatch):
    """Otro hilo pone una regla justo después de leerlas: no se queda guardada la lista de antes."""
    ipban.invalidate()
    listed = ipban.repo.list_all

    def list_and_change(conn):
        found = listed(conn)
        monkeypatch.setattr(ipban.repo, "list_all", listed)
        ipban.ban(conn, "203.0.113.9", by="jefa")
        return found
    monkeypatch.setattr(ipban.repo, "list_all", list_and_change)
    assert not ipban.is_allowed(each.conn, "203.0.113.9")                    # las lee antes de que la pongan
    assert ipban.banned(each.conn, "203.0.113.9") is not None
    ipban.invalidate()
