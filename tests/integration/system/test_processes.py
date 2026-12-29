"""Varios procesos sirviendo lo mismo (``core/processes.py``): dos servidores de verdad con la misma base de datos, y lo
que se empieza en uno se sigue y se para desde el otro."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from storageweb import workload
from storageweb.core import backups, jobs, processes
from storageweb.db import shared
from storageweb.db.repositories import processes as repo
from storageweb.web.context import settings
from tests.helpers import add_user, get_csrf, login, signed_in, update_settings

ROOT = Path(__file__).resolve().parents[3]
BACKUPS = "/admin/settings/backups"
SLOW = 0.05                          # lo que tarda en borrar cada archivo, para poder pararlo a medias

# Uno de los servidores. Acaba cuando se le cierra la entrada
SERVER = """
import sys, threading, time
from storageweb import create_app
from storageweb.cli.server import create_waitress
from storageweb.core import processes, trash
from storageweb.web.background import start_sharing
delete_item = trash.delete_item
trash.delete_item = lambda *args, **kwargs: (time.sleep(float(sys.argv[2])), delete_item(*args, **kwargs))[1]
app = create_app(sys.argv[1])
processes.configure(2, "prueba", app.config["SW"]["database"])
stop = start_sharing(app)
server = create_waitress(app, "127.0.0.1", 0)
threading.Thread(target=server.run, daemon=True).start()
print(server.effective_port, flush=True)
sys.stdin.read()
stop.set()
time.sleep(1)
"""


class Answer:
    def __init__(self, status: int, body: bytes, headers):
        self.status, self.text, self.headers = status, body.decode("utf-8", "replace"), headers

    @property
    def json(self):
        return json.loads(self.text)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class Server:
    """Un proceso que sirve, y cómo preguntarle con la sesión de alguien."""

    def __init__(self, config: str):
        environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        self.process = subprocess.Popen([sys.executable, "-c", SERVER, config, str(SLOW)], cwd=ROOT, env=environment,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.port = 0

    def ready(self) -> None:
        self.port = int(self.process.stdout.readline())

    def ask(self, client, path: str, *, data=None, token: str = "", form: dict | None = None,
            html: bool = False) -> Answer:
        """``client``: el cliente de pruebas con la sesión iniciada; su cookie vale en todos."""
        cookies = "; ".join(f"{c.key}={c.value}" for c in client._cookies.values())
        headers = {"Cookie": cookies, "X-CSRF-Token": token,
                   "Accept": "text/html" if html or form else "application/json"}
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
        elif data is not None:
            body, headers["Content-Type"] = json.dumps(data).encode(), "application/json"
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", body, headers)
        try:
            with urllib.request.build_opener(_Stay).open(request, timeout=60) as found:
                return Answer(found.status, found.read(), found.headers)
        except urllib.error.HTTPError as exc:
            return Answer(exc.code, exc.read(), exc.headers)

    def page(self, client, path: str, form: dict | None = None) -> Answer:
        """Como un navegador."""
        return self.ask(client, path, form=form, html=True)

    def close(self) -> None:
        self.process.stdin.close()
        self.process.wait(20)
        self.process.stdout.close()


def until(check, seconds: float = 10.0):
    """Lo que da ``check`` en cuanto vale."""
    deadline = time.monotonic() + seconds
    while not (found := check()):
        assert time.monotonic() < deadline, "no ha pasado a tiempo"
        time.sleep(0.05)
    return found


@pytest.fixture
def two(app):
    with app.app_context():
        config = settings()["_config_path"]
        shared.create(settings()["database"])
    both = [Server(config), Server(config)]
    try:
        for each in both:
            each.ready()
        yield both
    finally:
        for each in both:
            each.close()


@pytest.fixture
def ana(app):
    return signed_in(app, "ana")


def _files(home: Path, count: int) -> list[str]:
    for n in range(count):
        (home / f"f{n}.txt").write_text("x")
    return [f"f{n}.txt" for n in range(count)]


def _delete(server: Server, client, token: str, names: list[str]) -> Answer:
    return server.ask(client, "/jobs", token=token, data={"action": "delete", "address": "home", "items": names})


# --------------------------------------------------------------------------- los trabajos

def test_a_job_is_followed_and_cancelled_from_the_other_process(app, two, ana, home):
    one, other = two
    client, token = ana
    stranger, _token = signed_in(app, "luis")
    names = _files(home, 200)
    started = _delete(one, client, token, names)
    assert started.status == 202
    path = f"/jobs/{started.json['id']}"
    going = until(lambda: (found := other.ask(client, path).json)["done"] and found)
    assert going["state"] == "running" and going["total"] == 200 and going["trashed"] == going["done"]
    assert [job["id"] for job in other.ask(client, "/jobs").json["jobs"]] == [going["id"]]
    assert other.ask(stranger, path).status == 404

    assert other.ask(client, f"{path}/cancel", token=token, data={}).status == 200
    ended = until(lambda: (found := one.ask(client, path).json)["state"] == "cancelled" and found)
    assert ended["done"] < 200 and len(list(home.glob("f*.txt"))) == 200 - ended["done"]
    assert until(lambda: (found := other.ask(client, path).json)["state"] == "cancelled" and found) == ended

    # Visto en uno, no vuelve a salir en el otro
    assert other.ask(client, f"{path}/dismiss", token=token, data={}).json == {"ok": True}
    until(lambda: one.ask(client, path).status == 404)
    assert one.ask(client, "/jobs").json["jobs"] == other.ask(client, "/jobs").json["jobs"] == []


def test_the_jobs_of_one_person_count_in_all_the_processes(two, ana, home):
    one, other = two
    client, token = ana
    names = _files(home, 640)
    for server, part in zip((one, other, one), (names[:200], names[200:400], names[400:600]), strict=True):
        assert _delete(server, client, token, part).status == 202
    refused = _delete(other, client, token, names[600:])
    assert refused.status == 429 and str(jobs.MAX_RUNNING) in refused.json["error"]


# --------------------------------------------------------------------------- las búsquedas y las páginas

def test_a_search_gives_the_same_to_both(app, two, ana, home):
    one, other = two
    client, token = ana
    _files(home, 30)
    stranger, _token = signed_in(app, "luis")
    started = one.ask(client, "/search/runs", token=token, data={"q": "f1"})
    assert started.status == 201
    path = f"/search/runs/{started.json['id']}"
    here = until(lambda: (found := one.ask(client, path).json)["state"] == "done" and found)
    there = until(lambda: (found := other.ask(client, path).json)["state"] == "done" and found)
    assert here["count"] == there["count"] == 11 and here["html"] == there["html"]
    rest = other.ask(client, f"{path}?after=9").json
    assert rest["count"] == 11 and rest["html"].count("<tr") == here["html"].count("<tr") * 2 // 11
    assert other.ask(client, f"{path}?after=11").json["html"] == ""
    assert other.ask(stranger, path).status == 404
    assert other.ask(client, f"{path}/cancel", token=token, data={}).status == 200


def test_a_page_notices_what_changes_through_the_other_process(two, ana, home):
    one, other = two
    client, token = ana
    _files(home, 2)
    page = client.get("/f/home/").get_data(as_text=True)
    ids = json.loads(re.search(r'id="live-config"[^>]*>(.*?)</script>', page, re.DOTALL).group(1))["ids"]
    query = "/changes?" + urllib.parse.urlencode([("id", each) for each in ids])

    def versions() -> list[str]:
        return [server.ask(client, query).json["version"] for server in two]

    before = until(lambda: (found := versions())[0] == found[1] and found)
    assert _delete(one, client, token, ["f0.txt"]).status == 202
    after = until(lambda: (found := versions())[0] == found[1] != before[0] and found)
    assert after[0].startswith("prueba-")


# --------------------------------------------------------------------------- restaurar

def test_restoring_waits_for_the_other_process(app, two, ana, home):
    """El que restaura no empieza hasta que el otro ha parado, y el otro vuelve con lo restaurado."""
    one, other = two
    client, token = ana
    admin, _token = signed_in(app, "root", role="admin", csrf_url=None)
    update_settings(app, app_name="Antes")
    admin.post(f"{BACKUPS}/create", data={"_csrf": get_csrf(admin, BACKUPS)})
    with app.app_context():
        name = backups.list_backups(settings())[0]["name"]
    update_settings(app, app_name="Después")
    add_user(app, "nuevo")
    assert "Después" in other.page(client, "/f/home/").text
    started = _delete(other, client, token, _files(home, 200))
    assert started.status == 202
    done = one.page(admin, f"{BACKUPS}/{name}/restore",
                    {"_csrf": get_csrf(admin, BACKUPS), "confirm": "RESTAURAR"})
    assert done.status == 302, done.text
    left = len(list(home.glob("f*.txt")))
    assert 0 < left, "el borrado del otro se ha cancelado"
    until(lambda: other.page(client, "/login").status == 200)
    assert "Antes" in other.page(client, "/login").text, "con los ajustes de la copia, no los que recordaba"
    assert other.page(client, "/f/home/").status == 302, "su sesión se cerró"
    time.sleep(0.3)
    assert len(list(home.glob("f*.txt"))) == left


@pytest.fixture
def sharing(app):
    """Este proceso es uno de varios: puede hacer de los dos lados."""
    with app.app_context():
        database = settings()["database"]
    shared.create(database)
    processes.configure(2, "prueba", database)
    processes.join()
    with shared.SharedFile(database).open() as conn:
        yield conn


def test_nothing_is_restored_if_another_process_does_not_stop(app, sharing, monkeypatch):
    client, _token = signed_in(app, "root", role="admin", csrf_url=None)
    client.post(f"{BACKUPS}/create", data={"_csrf": get_csrf(client, BACKUPS)})
    monkeypatch.setattr(backups, "WAIT_SECONDS", 0.2)
    with app.app_context():
        name = backups.list_backups(settings())[0]["name"]
    repo.join(sharing, "otro", 1)
    add_user(app, "nuevo")
    form = {"_csrf": get_csrf(client, BACKUPS), "confirm": "RESTAURAR"}
    assert "Algo sigue en marcha" in client.post(f"{BACKUPS}/{name}/restore", data=form,
                                                 follow_redirects=True).get_data(as_text=True)
    assert login(app.test_client(), "nuevo").status_code == 302, "no se ha tocado nada"
    assert not repo.is_restoring(sharing)
    processes.leave("otro")                          # ha muerto: ya no se le espera
    assert client.post(f"{BACKUPS}/{name}/restore", data=form).status_code == 302


def test_only_one_process_restores_at_a_time(app, sharing):
    repo.join(sharing, "otro", 1)
    with processes.only_one_restores() as mine:
        assert mine and not repo.start_restoring(sharing, "otro")
    assert repo.start_restoring(sharing, "otro")
    with processes.only_one_restores() as mine:
        assert not mine
    processes.leave("otro")                          # murió a medias: no se queda puesto
    with processes.only_one_restores() as mine:
        assert mine


def test_a_process_that_starts_during_a_restore_does_not_answer(app, sharing):
    cleared = []
    repo.join(sharing, "otro", 1)
    repo.start_restoring(sharing, "otro")
    processes.turn(lambda: cleared.append(1))
    assert backups.restoring() and workload.stopping() and not cleared
    assert repo.writing_count(sharing, "otro") == 0, "ya puede empezar"
    assert app.test_client().get("/login").status_code == 503
    repo.end_restoring(sharing, "otro")
    processes.turn(lambda: cleared.append(1))
    assert cleared == [1] and not backups.restoring() and not workload.stopping()


def test_it_waits_for_what_is_being_written_before_saying_so(sharing):
    repo.join(sharing, "otro", 1)
    repo.start_restoring(sharing, "otro")
    saving = workload.begin("request", elsewhere=True)
    processes.turn(lambda: None)
    assert backups.restoring() and repo.writing_count(sharing, "otro") == 1
    workload.end(saving)
    processes.turn(lambda: None)
    assert repo.writing_count(sharing, "otro") == 0


# --------------------------------------------------------------------------- con uno solo

def test_with_one_process_there_is_no_file(app, home):
    client, token = signed_in(app, "ana")
    _files(home, 2)
    assert client.post("/jobs", json={"action": "delete", "address": "home", "items": ["f0.txt"]},
                       headers={"X-CSRF-Token": token}).status_code == 202
    with app.app_context():
        assert not Path(shared.shared_path(settings()["database"])).exists()
