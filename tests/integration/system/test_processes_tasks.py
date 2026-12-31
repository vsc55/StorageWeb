"""Las tareas de mantenimiento y las notificaciones con varios procesos: las hace uno, no se repite ninguna, y si ese
falta sigue otro. Lo que apunta un proceso (lo escrito, una comprobación en marcha) lo ve quien hace la tarea."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from storageweb.core import advisories, claims, maintenance, notifications, processes
from storageweb.core.backends.local import LocalBackend
from storageweb.core.finder import index
from storageweb.db import connect, shared
from storageweb.db.repositories import processes as repo
from storageweb.web import background
from storageweb.web.context import settings

from tests.helpers import signed_in, update_settings
from tests.servers import one_of_many, serving, until


@pytest.fixture
def database(app) -> str:
    return app.config["SW"]["database"]


@pytest.fixture
def conn(database):
    found = connect(database)
    yield found
    found.close()


@pytest.fixture
def sharing(database):
    with one_of_many(database) as shared_conn:
        yield shared_conn


@pytest.fixture
def as_other(sharing, monkeypatch):
    """Lo que se hace dentro lo hace otro proceso."""
    repo.join(sharing, "otro", 1)

    def become(name: str = "otro"):
        monkeypatch.setattr(processes, "ID", name)
    return become


# --------------------------------------------------------------------------- dos servidores de verdad

def _counts(conn) -> dict[str, int]:
    """Cuántas veces se ha hecho cada tarea."""
    conn.rollback()
    return {row["task"]: row["count"] for row in
            conn.execute("SELECT task, SUM(runs) AS count FROM maintenance_hours GROUP BY task")}


def test_each_task_is_done_once_and_another_follows(app, conn, database):
    """Los dos miran cada medio segundo si toca algo. Se mata al que las hace y sigue el otro."""
    with app.app_context():
        due = {t.name for t in maintenance.tasks() if t.due(app.config["SW"], None, maintenance.utcnow())}
    assert len(due) > 15
    with serving(app, 2, every=0.5) as both, shared.SharedFile(database).open() as common:
        def turn() -> str:
            row = common.execute("SELECT process_id FROM process_turns WHERE name = 'tasks'").fetchone()
            return row["process_id"] if row else ""
        until(lambda: set(_counts(conn)) >= due - {"vulnerability_check"}, 60)
        time.sleep(2)                                # varias vueltas más de los dos
        assert {task: n for task, n in _counts(conn).items() if n != 1} == {}
        doing = next(server for server in both if server.id == turn())
        other = next(server for server in both if server is not doing)

        # Los dos cuentan lo mismo de cómo van, lo haga quien lo haga
        admin, _token = signed_in(app, "root", role="admin", csrf_url=None)
        pages = [server.page(admin, "/admin/settings/maintenance?tab=background") for server in both]
        assert [page.status for page in pages] == [200, 200]

        doing.kill()
        with maintenance.write_lock(conn):
            current = maintenance.state(conn)
            current["session_cleanup"] = "2020-01-01T00:00:00+00:00"
            maintenance._save(conn, current)
            conn.commit()
        repo.leave(common, doing.id)                 # quien los vigila ve que ha muerto
        until(lambda: _counts(conn)["session_cleanup"] == 2, 20)
        assert turn() == other.id
        time.sleep(1)
        assert _counts(conn)["session_cleanup"] == 2


class _Hook(BaseHTTPRequestHandler):
    got: list[dict] = []

    def do_POST(self):  # http.server
        body = self.rfile.read(int(self.headers["Content-Length"]))
        time.sleep(0.3)                              # el otro tiene tiempo de mirar la cola
        type(self).got.append(json.loads(body))
        self.send_response(202)
        self.end_headers()

    def log_message(self, *args):
        pass


def test_a_notification_is_sent_once(app, conn):
    _Hook.got = []
    hook = HTTPServer(("127.0.0.1", 0), _Hook)
    threading.Thread(target=hook.serve_forever, daemon=True).start()
    update_settings(app, notifications={
        "webhook": {"enabled": True, "url": f"http://127.0.0.1:{hook.server_address[1]}/"},
        "events": {"user_created": ["webhook"]}})
    try:
        with serving(app, 2, every=0.2):
            with app.app_context():
                notifications.configure(settings())
            for n in range(5):
                notifications.notify_admins(conn, "user_created", {"target": f"nuevo-{n}"})
                until(lambda n=n: len(_Hook.got) > n, 20)
            time.sleep(1)
        assert len(_Hook.got) == 5
    finally:
        hook.shutdown()
        hook.server_close()


# --------------------------------------------------------------------------- el turno

def test_the_turn_passes_when_it_is_not_renewed(sharing, as_other, monkeypatch):
    mine = processes.ID
    assert processes.has_turn("tasks")
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + processes.TURN_LASTS_SECONDS / 2)
    processes.turn(lambda: None)                     # se renueva solo en la vuelta
    as_other()
    monkeypatch.setattr(time, "monotonic", lambda: now + processes.TURN_LASTS_SECONDS * 1.4)
    assert not processes.has_turn("tasks")
    monkeypatch.setattr(time, "monotonic", lambda: now + processes.TURN_LASTS_SECONDS * 1.6)
    assert processes.has_turn("tasks")
    as_other(mine)
    assert not processes.has_turn("tasks")


def test_a_task_in_another_process_is_not_repeated(app, conn, sharing):
    """Ni aunque el turno haya cambiado a la mitad: cada tarea está reservada mientras se hace."""
    task = maintenance.find_task("session_cleanup")
    repo.join(sharing, "otro", 1)
    assert not maintenance.is_running(task.name)
    sharing.execute("INSERT INTO claims (claim_key, process_id) VALUES ('task|session_cleanup', 'otro')")
    sharing.commit()
    assert maintenance.is_running(task.name)
    assert maintenance.run_task(conn, app.config["SW"], task) is None
    processes.leave("otro")                          # murió a medias: se puede hacer otra vez
    assert maintenance.run_task(conn, app.config["SW"], task) is not None
    assert maintenance.run_task(conn, app.config["SW"], task, if_due=True) is None, "la acaba de hacer otro"


def test_the_scheduler_of_another_process_is_shown(app, sharing):
    processes.show(background.TASKS_TURN, {"last_run_at": "2026-12-29T10:00:00+00:00", "last_tasks": ["trash_check"],
                                           "interval_seconds": 30, "rounds": [[1.0, ["trash_check"]]]})
    status = background.scheduler_status(app)
    assert status["last_tasks"] == ["trash_check"] and status["interval_seconds"] == 30
    assert status["rounds"] == [[1.0, ["trash_check"]]]


# --------------------------------------------------------------------------- lo que apunta otro

def test_the_index_knows_what_another_process_wrote(app, conn, sharing, as_other, tmp_path):
    (tmp_path / "files" / "docs").mkdir(parents=True)
    backend = LocalBackend(tmp_path / "files", tmp_path / "staging")
    place = index.place_of({"backend": backend})
    mine = processes.ID
    as_other()
    backend.mkdir("docs/nueva")
    as_other(mine)
    assert index.written(place, "docs/nueva") and index.written(place, "docs/nueva/dentro.txt")
    assert not index.written(place, "docs") and not index.written("otro sitio", "docs/nueva")
    assert index._take_dirty("otro sitio") == set()
    assert index._take_dirty(place) == {(place, "docs")}
    assert index._take_dirty() == set(), "una vez"
    assert index.written(place, "docs/nueva"), "y sigue siendo de StorageWeb"
    backend.mkdir("docs/nueva/otra")
    assert index._take_dirty() == {(place, "docs/nueva")}


def test_the_check_of_vulnerabilities_is_seen_from_any(sharing, as_other, monkeypatch):
    monkeypatch.setattr("storageweb.core.advisories.job._JOB", {"running": False})      # no queda «en marcha» para otras
    mine = processes.ID
    as_other()
    assert advisories.try_start("root", 40)
    as_other(mine)
    status = advisories.job_status()
    assert status["running"] and status["started_by"] == "root" and status["total"] == 40
    assert claims.is_taken("vulnerabilities")
    processes.leave("otro")                          # murió a medias: no se queda «en marcha» para siempre
    assert not advisories.job_status()["running"]
    claims.release("vulnerabilities")
