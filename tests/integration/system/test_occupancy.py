"""Cómo va de ocupado el servidor (web/occupancy.py): en las métricas y en Mantenimiento → En segundo plano."""
from __future__ import annotations

import socket
import threading
import time

import pytest

from storageweb import metrics
from storageweb.cli.server import MAX_CONNECTIONS, create_waitress
from storageweb.core import slots, workers
from storageweb.db import connect
from storageweb.db.connection import write_lock
from storageweb.web import occupancy
from tests.helpers import signed_in
from tests.other_engine import only_sqlite

BACKGROUND = "/admin/settings/maintenance?tab=background"


@pytest.fixture(autouse=True)
def from_zero():
    metrics.clear_cache()
    yield
    metrics.clear_cache()


def _until(done) -> None:
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline, "no llegó a pasar"
        time.sleep(0.01)


def _published(app) -> dict[str, dict[str, float]]:
    """Lo que se publica de lo ocupado: métrica → clase → valor."""
    return {family.name: {labels.get("kind", ""): value for labels, value in family.samples}
            for family in occupancy.families(app)}


def test_connections_threads_and_what_waits(make_app):
    """Con sus dos hilos ocupados, las otras dos peticiones esperan; y se ve."""
    app = make_app({"server": {"threads": 2}})
    go, inside = threading.Event(), threading.Semaphore(0)

    @app.route("/hold")
    def hold():
        inside.release()
        assert go.wait(10)
        return "ya"
    server = create_waitress(app, port=0)
    serving = threading.Thread(target=server.run, daemon=True)
    serving.start()
    clients = [socket.create_connection(("127.0.0.1", server.effective_port), timeout=10) for _ in range(4)]
    try:
        for client in clients:
            client.sendall(b"GET /hold HTTP/1.1\r\nHost: localhost\r\n\r\n")
        assert inside.acquire(timeout=10) and inside.acquire(timeout=10)
        _until(lambda: occupancy.usage(app)["threads"].waiting == 2)
        now = occupancy.usage(app)
        assert now["connections"] == occupancy.Usage(4, MAX_CONNECTIONS) and now["threads"] == occupancy.Usage(2, 2, 2)
        published = _published(app)
        assert published["storageweb_in_use"]["connections"] == 4
        assert published["storageweb_in_use_limit"]["threads"] == 2
        assert published["storageweb_waiting"] == {"threads": 2, "jobs": 0, "searches": 0}
        go.set()
        _until(lambda: occupancy.usage(app)["threads"] == occupancy.Usage(0, 2))
    finally:
        go.set()
        for client in clients:
            client.close()
        server.close()
        serving.join(10)


def test_what_finds_no_room_is_counted(app):
    slow, lane = slots.Slots("slow", 1, "no"), workers.Lane("jobs", 1)
    place = slow.take("ana")
    with pytest.raises(slots.NoSlotError):
        slow.take("luis")
    place.release()
    go = threading.Event()
    lane.submit("copy", 1, go.wait, None)
    for _each in range(workers.MAX_WAITING):
        lane.submit("copy", 1, go.wait, None)
    with pytest.raises(workers.QueueFullError):
        lane.submit("copy", 1, go.wait, None)
    go.set()
    _until(lambda: not lane.running)
    found = {family.name: family.samples for family in metrics.counters()}
    assert found["storageweb_no_room_total"] == [({"kind": "jobs"}, 1), ({"kind": "slow"}, 1)]


@only_sqlite
def test_what_a_change_waits_for_the_database(app):
    """Uno escribe y otro espera a que acabe: lo que esperó se suma, también si no usa ``write_lock``."""
    database = app.config["SW"]["database"]
    first = connect(database)
    metrics.clear_cache()
    with write_lock(first):
        def second():
            conn = connect(database)
            conn.execute("DELETE FROM recent_items WHERE user_id = -1")
            conn.commit()
            conn.close()
        waiting = threading.Thread(target=second)
        waiting.start()
        time.sleep(0.3)
    waiting.join(10)
    first.close()
    assert metrics.total("storageweb_db_wait_seconds_count") == 2
    assert 0.2 < metrics.total("storageweb_db_wait_seconds_sum") < 5


def test_maintenance_shows_it(app):
    client, _token = signed_in(app, "root", role="admin", csrf_url="/admin/")
    page = client.get(BACKGROUND).get_data(as_text=True)
    assert "En uso ahora" in page and "nadie se ha quedado sin sitio" in page
    assert "Peticiones que se atienden" not in page
    occupancy.watch_server(app, lambda: 90, 100, type("Dispatcher", (), {"active_count": 8, "threads": range(8),
                                                                      "queue": range(3)})())
    metrics.inc("storageweb_no_room_total", 2, kind="jobs")
    page = client.get(BACKGROUND).get_data(as_text=True)
    assert "90 de 100" in page and "8 de 8" in page and "3 esperando" in page
    assert "2 peticiones se han quedado sin sitio" in page
