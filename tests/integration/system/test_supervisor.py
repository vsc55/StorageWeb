"""Servir con varios procesos (``cli/supervisor.py``), con ``server.processes`` y servidores de verdad: lo que pasa al
arrancar, al parar y cuando muere uno de ellos o quien los vigila."""
from __future__ import annotations

import http.client
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from storageweb.cli.service_host import Runner, make_runner
from storageweb.cli.supervisor import Supervisor
from storageweb.db.shared import SharedFile
from storageweb.settings import ConfigError
from tests import other_engine
from tests.helpers import api_token, basic_auth, cli_env, signed_in
from tests.servers import Server, until

COUNT = 3


@pytest.fixture
def several(make_app):
    """La aplicación, con quien pregunta ya dentro: este proceso no sirve, y no cuenta sus intentos con los demás."""
    app = make_app({"server": {"processes": COUNT}, "metrics": {"enabled": True}})
    app.ana = signed_in(app, "ana")
    app.root = signed_in(app, "root", role="admin", csrf_url=None)
    app.metrics_token = api_token(app, "root", scope="read", name="prometheus")
    return app


def _config(app) -> str:
    return app.config["SW"]["_config_path"]


class Running(Server):
    """El supervisor en un hilo de aquí, con sus procesos de verdad. Se le pregunta como a un servidor."""

    def __init__(self, app):                    # sin el proceso de Server: los pone el supervisor
        self.records: list[logging.LogRecord] = []
        handler = logging.Handler()
        handler.emit = self.records.append
        self.supervisor = Supervisor(_config(app), COUNT, "127.0.0.1", 0, records=[handler])
        self.shared = SharedFile(app.config["SW"]["database"])
        assert self.supervisor.start()
        self.port = self.supervisor.effective_port
        self.thread = threading.Thread(target=self.supervisor.run)
        self.thread.start()

    def places(self) -> dict[str, object]:
        """Los que atienden: el proceso de cada id."""
        return {place.process_id: place.process for place in self.supervisor._places if place.process_id}

    def kill_the_one(self, process_id: str) -> None:
        process = self.places()[process_id]
        process.kill()
        until(lambda: not process.is_alive())

    def all_there(self) -> bool:
        return len(self.places()) == COUNT and all(process is not None for process in self.places().values())

    def value(self, sql: str):
        with self.shared.open() as conn:
            row = conn.execute(sql).fetchone()
        return row and row[0]

    def close(self) -> None:
        serving = [process for process in self.places().values() if process is not None and process.is_alive()]
        self.supervisor.stop(5)
        self.thread.join(20)
        self.shared.close()
        assert [process.exitcode for process in serving] == [0] * len(serving), "alguno no ha sabido parar"


@pytest.fixture
def running(several):
    found = Running(several)
    yield found
    found.close()


def _counted(server: Running, token: str) -> float:
    text = server.send("GET", "/metrics", headers={"Authorization": f"Bearer {token}"}).text
    return sum(float(line.rpartition(" ")[2]) for line in text.splitlines()
               if line.startswith("storageweb_http_requests_total{"))


# --------------------------------------------------------------------------- lo normal

def test_all_of_them_answer_and_count_together(several, running):
    assert len({process.pid for process in running.places().values()}) == COUNT
    token = several.metrics_token
    before = seen = _counted(running, token)
    for _i in range(40):
        assert running.send("GET", "/login").status == 200
        now = _counted(running, token)
        assert now >= seen, "un contador nunca baja, lo diga el proceso que lo diga"
        seen = now
    until(lambda: _counted(running, token) >= before + 80)


def test_none_of_them_waits_for_what_another_took(running):
    """En Windows, un proceso se quedaba parado al aceptar una conexión que ya se había llevado otro, hasta que llegaba
    la siguiente: entretanto no contestaba por las que ya tenía abiertas."""
    def ask(conn: http.client.HTTPConnection) -> int:
        conn.request("GET", "/healthz")
        with conn.getresponse() as response:
            response.read()
            return response.status

    def ask_once(_n: int) -> int:
        with closing(http.client.HTTPConnection("127.0.0.1", running.port, timeout=10)) as conn:
            return ask(conn)

    kept = [http.client.HTTPConnection("127.0.0.1", running.port, timeout=10) for _n in range(5 * COUNT)]
    try:
        with ThreadPoolExecutor(len(kept)) as pool:
            for _round in range(20):
                assert set(pool.map(ask_once, range(2 * len(kept)))) == {200}
                assert set(pool.map(ask, kept)) == {200}          # y ahora no llega ninguna nueva
    finally:
        for conn in kept:
            conn.close()


def test_what_they_write_goes_to_one_log(running):
    running.close()
    assert len([r for r in running.records if r.getMessage() == "Stopping StorageWeb"]) == COUNT


def test_the_page_says_which_one_answers(several, running):
    text = running.page(several.root[0], "/admin/settings/about").text
    assert re.search(rf"PID \d+ · [1-{COUNT}] de {COUNT}", text)


# --------------------------------------------------------------------------- uno muere

def test_another_takes_the_place_of_a_dead_one(several, running):
    token = several.metrics_token
    for _i in range(20):
        running.send("GET", "/healthz")
    seen = _counted(running, token)
    dead = next(iter(running.places()))
    running.kill_the_one(dead)
    assert {running.send("GET", "/healthz").status for _i in range(30)} == {200}, "los demás siguen"
    until(lambda: dead not in running.places() and running.all_there(), 30)
    assert _counted(running, token) > seen, "lo que contó el que murió no se pierde"
    until(lambda: running.value("SELECT COUNT(*) FROM processes") == COUNT)


def test_an_upload_cut_by_a_death_can_be_sent_again(several, running, home):
    headers = {**basic_auth("ana", api_token(several)), "Content-Length": str(4 * 1024 * 1024)}
    with closing(http.client.HTTPConnection("127.0.0.1", running.port, timeout=30)) as half:
        half.putrequest("PUT", "/dav/home/video.bin")
        for name, value in headers.items():
            half.putheader(name, value)
        half.endheaders()
        half.send(bytes(1024 * 1024))

        def receiving() -> str:
            with running.shared.open() as conn:
                rows = conn.execute("SELECT id, in_use FROM processes").fetchall()
            return next((row["id"] for row in rows if json.loads(row["in_use"]).get("receiving_bytes")), "")
        running.kill_the_one(until(receiving))
        with pytest.raises((OSError, http.client.HTTPException)):
            half.send(bytes(3 * 1024 * 1024))
            half.getresponse()
    assert not (home / "video.bin").exists()
    until(lambda: not receiving(), 30)                      # el sitio que tenía apartado vuelve
    assert running.send("PUT", "/dav/home/video.bin", bytes(4 * 1024 * 1024), headers).status == 201
    assert (home / "video.bin").stat().st_size == 4 * 1024 * 1024


def test_a_job_cut_by_a_death_leaves_its_place(several, running, home):
    client, token = several.ana
    names = [f"f{n}.txt" for n in range(160)]
    for name in names:
        (home / name).write_text("x")
    order = {"action": "delete", "address": "home", "items": names}
    started = running.ask(client, "/jobs", token=token, data=order)
    assert started.status == 202
    path = f"/jobs/{started.json['id']}"
    whose = until(lambda: running.value("SELECT process_id FROM background_work"))
    # En el disco se ve al momento; preguntando por el trabajo, cuando puede haber acabado
    until(lambda: not all((home / name).exists() for name in names[:5]))
    running.kill_the_one(whose)
    until(lambda: running.ask(client, path).status == 404, 20)
    assert running.ask(client, "/jobs").json["jobs"] == []
    left = len(list(home.glob("f*.txt")))
    assert 0 < left < len(names)

    # Cada archivo está en su sitio o en la papelera, y se puede volver a pedir
    until(running.all_there, 30)
    order["items"] = [name for name in names if (home / name).exists()]
    again = running.ask(client, "/jobs", token=token, data=order)
    assert again.status == 202
    until(lambda: running.ask(client, f"/jobs/{again.json['id']}").json["state"] != "running", 60)
    assert not list(home.glob("f*.txt"))
    from storageweb.web.context import get_db
    with several.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM trash_items").fetchone()[0] >= len(names) - 1  # el que se cortó, luego


def test_the_tasks_pass_to_another(running):
    turn = "SELECT process_id FROM process_turns WHERE name = 'tasks'"
    first = until(lambda: running.value(turn), 60)
    running.kill_the_one(first)
    until(lambda: (now := running.value(turn)) and now != first, 90)


# --------------------------------------------------------------------------- parar y no arrancar

def test_stopping_leaves_nobody(several, running):
    processes = list(running.places().values())
    running.close()
    assert not running.thread.is_alive() and not any(process.is_alive() for process in processes)
    with pytest.raises(OSError):
        running.send("GET", "/healthz")


def test_if_who_starts_them_dies_they_stop(several):
    code = ("import os, sys\nfrom storageweb.cli.supervisor import Supervisor\n"
            "if __name__ == '__main__':\n"
            "    one = Supervisor(sys.argv[1], 2, '127.0.0.1', 0)\n"
            "    one.start()\n    print(one.effective_port, os.getpid(), flush=True)\n    one.run()\n")
    parent = subprocess.Popen([sys.executable, "-c", code, _config(several)], stdout=subprocess.PIPE, text=True,
                              env=cli_env())
    try:
        port, who = map(int, parent.stdout.readline().split())        # en Windows, el de un entorno arranca otro
        _ask(port)
        with SharedFile(several.config["SW"]["database"]).open() as conn:
            assert conn.execute("SELECT COUNT(*) FROM processes").fetchone()[0] == 2
        os.kill(who, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)       # de golpe en los dos
    finally:
        parent.kill()
        parent.wait(20)
        parent.stdout.close()

    def nobody() -> bool:
        try:
            _ask(port)
        except OSError:
            return True
        return False
    until(nobody, 20)


def _ask(port: int) -> None:
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
        conn.request("GET", "/healthz")
        assert conn.getresponse().status == 200


def test_a_wrong_configuration_is_said_at_the_start(several):
    from storageweb.db import connect
    with closing(connect(several.config["SW"]["database"])) as conn:
        other_engine.set_schema_version(conn, 999)
    supervisor = Supervisor(_config(several), COUNT, "127.0.0.1", 0)
    with pytest.raises(ConfigError, match="999"):
        supervisor.start()
    assert all(place.process is None for place in supervisor._places)


def test_a_port_in_use_is_said_at_the_start(several):
    with socket.socket() as busy:
        if sys.platform == "win32":
            busy.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        with pytest.raises(OSError):
            Supervisor(_config(several), COUNT, "127.0.0.1", busy.getsockname()[1]).start()


def test_the_windows_service_starts_several(several, tmp_path):
    assert isinstance(make_runner(_config(several)), Supervisor)
    assert isinstance(make_runner(str(tmp_path / "no-existe.json")), Runner)
