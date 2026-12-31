"""Parar el servidor (``cli/server.stop_server``) y restaurar una copia sin cortar ni pisar lo que está en marcha."""
from __future__ import annotations

import http.client
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

import pytest

from storageweb import workload
from storageweb.cli.service_host import Runner
from storageweb.core import backups, jobs
from storageweb.web import background
from tests.helpers import add_user, get_csrf, login, signed_in

BACKUPS = "/admin/settings/backups"


@pytest.fixture(autouse=True)
def fresh():
    workload.clear_cache()
    yield
    workload.clear_cache()


@contextmanager
def _served(app):
    """El servidor de verdad en un hilo, con ``/slow``: una petición que acaba cuando se le dice (``go``)."""
    runner = Runner(app.config["SW"]["_config_path"], port=0)
    assert runner.start()
    runner.started, runner.go = threading.Event(), threading.Event()

    def slow():
        runner.started.set()
        assert runner.go.wait(20)
        return "entera"
    runner.app.add_url_rule("/slow", "slow", slow)
    thread = threading.Thread(target=runner.run, daemon=True)
    thread.start()
    try:
        yield runner, thread
    finally:
        runner.go.set()
        runner.stop(0)
        thread.join(15)


def _get(port: int, path: str) -> tuple[int, str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        conn.request("GET", path)
        answer = conn.getresponse()
        return answer.status, answer.read().decode()
    finally:
        conn.close()


def _in_thread(run) -> tuple[threading.Thread, list]:
    out: list = []

    def work():
        try:
            out.append(run())
        except Exception as exc:  # noqa: BLE001 (lo mira la prueba)
            out.append(exc)
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread, out


def test_a_request_in_progress_ends_before_stopping(make_app):
    with _served(make_app()) as (runner, serving):
        port = runner.server.effective_port
        asking, answer = _in_thread(lambda: _get(port, "/slow"))
        assert runner.started.wait(10)
        stopping, ended = _in_thread(lambda: runner.stop(15))
        time.sleep(0.4)
        assert serving.is_alive() and not answer, "la espera"
        with pytest.raises(OSError):
            _get(port, "/healthz")                       # pero ya no entra nadie más
        runner.go.set()
        asking.join(10)
        assert answer == [(200, "entera")]
        stopping.join(10)
        serving.join(10)
        assert not serving.is_alive()


def test_what_does_not_end_in_time_is_cut(make_app):
    with _served(make_app()) as (runner, serving):
        port = runner.server.effective_port
        _asking, answer = _in_thread(lambda: _get(port, "/slow"))
        assert runner.started.wait(10)
        started = time.monotonic()
        runner.stop(0.5)
        serving.join(10)
        assert not serving.is_alive() and time.monotonic() - started < 6
        runner.go.set()
        _asking.join(10)
        assert isinstance(answer[0], Exception)


def test_a_task_in_the_background_is_asked_to_end(make_app):
    with _served(make_app()) as (runner, serving):
        runner.app.config["SW_SYNC_JOBS"] = False
        asked, seen = threading.Event(), []

        def task():
            seen.append("cancelled" if asked.wait(10) else "never")
        with runner.app.app_context():
            background.launch("copy", task, cancel=asked.set)
        runner.stop(10)
        serving.join(10)
        assert seen == ["cancelled"] and not serving.is_alive()


def test_the_signal_waits_for_what_is_arriving(make_app):
    """Un proceso de verdad con la señal que mandan systemd y Docker (en Windows, Ctrl+Pausa)."""
    app = make_app()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    windows = sys.platform == "win32"
    process = subprocess.Popen(
        [sys.executable, "-m", "storageweb", "--config", app.config["SW"]["_config_path"], "serve",
         "--host", "127.0.0.1", "--port", str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0)
    try:
        for _i in range(300):
            try:
                assert _get(port, "/healthz")[0] == 200
                break
            except OSError:
                assert process.poll() is None, process.stdout.read()
                time.sleep(0.1)
        with socket.create_connection(("127.0.0.1", port), timeout=20) as slow:
            slow.sendall(b"POST /login HTTP/1.1\r\nHost: x\r\nContent-Length: 10\r\n\r\nabcde")
            time.sleep(0.3)
            process.send_signal(signal.CTRL_BREAK_EVENT if windows else signal.SIGTERM)
            time.sleep(1.5)
            assert process.poll() is None, "espera a la petición que está llegando"
            slow.sendall(b"fghij")
            assert slow.recv(100).startswith(b"HTTP/1.1 "), "y la contesta"
        output, _err = process.communicate(timeout=20)
        assert process.returncode == 0 and "Stopping StorageWeb" in output, output
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


# --------------------------------------------------------------------------- restaurar

@pytest.fixture
def admin(make_app):
    app = make_app()
    client, _csrf = signed_in(app, "root", role="admin", csrf_url=None)
    client.post(f"{BACKUPS}/create", data={"_csrf": get_csrf(client, BACKUPS)})
    with app.app_context():
        from storageweb.web.context import boot_config
        name = backups.list_backups(boot_config())[0]["name"]
    return app, client, f"{BACKUPS}/{name}/restore"


def _has(app, username: str) -> bool:
    from storageweb.db.repositories import users
    from storageweb.web.context import get_db
    with app.app_context():
        return users.get_by_username(get_db(), username) is not None


def test_restoring_waits_for_who_is_writing(admin):
    """Una petición que ya había pasado acaba de escribir **antes** de cambiar la base de datos, no en la restaurada."""
    app, client, url = admin
    inside, go = threading.Event(), threading.Event()
    form = {"_csrf": get_csrf(client, BACKUPS), "confirm": "RESTAURAR"}

    def writing():
        work = workload.begin(workload.REQUEST)
        try:
            inside.set()
            assert go.wait(10)
            add_user(app, "tarde")
        finally:
            workload.end(work)
    writer, _out = _in_thread(writing)
    assert inside.wait(5)
    restoring, answer = _in_thread(lambda: client.post(url, data=form).status_code)
    time.sleep(0.4)
    assert not answer and app.test_client().get("/login").status_code == 503
    go.set()
    writer.join(10)
    restoring.join(30)
    assert answer == [302] and not _has(app, "tarde"), "lo que escribió se fue con la base de datos de antes"


def test_restoring_does_not_start_if_something_does_not_end(admin, monkeypatch):
    app, client, url = admin
    monkeypatch.setattr(backups, "WAIT_SECONDS", 0.2)
    add_user(app, "nuevo")
    form = {"_csrf": get_csrf(client, BACKUPS), "confirm": "RESTAURAR"}
    work = workload.begin("maintenance", elsewhere=True)
    done = client.post(url, data=form, follow_redirects=True)
    assert "Algo sigue en marcha" in done.get_data(as_text=True)
    workload.end(work)
    assert _has(app, "nuevo") and app.test_client().get("/login").status_code == 200, "no se ha tocado nada"
    assert client.post(url, data=form).status_code == 302 and not _has(app, "nuevo")


def test_restoring_stops_the_tasks_and_the_scheduler(admin, home):
    """Un borrado de muchos elementos se cancela, y el programador no trabaja hasta que acaba."""
    app, client, url = admin
    app.config["SW_SYNC_JOBS"] = False
    add_user(app, "ana")
    person = app.test_client()
    login(person, "ana")
    token = get_csrf(person, "/f/home/")                 # al entrar se crea su carpeta
    for i in range(200):
        (home / f"f{i}.txt").write_text("x")
    form = {"_csrf": get_csrf(client, BACKUPS), "confirm": "RESTAURAR"}
    names = [f"f{i}.txt" for i in range(200)]
    started = person.post("/jobs", json={"action": "delete", "address": "home", "items": names},
                          headers={"X-CSRF-Token": token})
    assert started.status_code == 202, started.get_data(as_text=True)
    assert client.post(url, data=form).status_code == 302
    (job,) = jobs.everyone()
    assert job.state == jobs.CANCELLED and job.done < 200, "no siguió borrando después de restaurar"
    left = len(list(home.glob("f*.txt")))
    time.sleep(0.3)
    assert left == 200 - job.done == len(list(home.glob("f*.txt")))
