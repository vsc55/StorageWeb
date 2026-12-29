"""Servidores de verdad en otros procesos, con la misma base de datos: lo que hace falta para probar lo que comparten
(``core/processes.py``)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from storageweb.core import processes
from storageweb.db import shared
from storageweb.web.context import settings

ROOT = Path(__file__).resolve().parents[1]

# Uno de los servidores. Acaba cuando se le cierra la entrada
SERVER = """
import sys, threading, time
from storageweb import create_app
from storageweb.cli.server import create_waitress
from storageweb.core import processes, trash, workers
from storageweb.core.backends.local import LocalBackend
from storageweb.core.notifications import delivery
from storageweb.web import background
from storageweb.web.background import start_sharing
def slower(owner, name, seconds):
    action = getattr(owner, name)
    setattr(owner, name, lambda *args, **kwargs: (time.sleep(seconds), action(*args, **kwargs))[1])
slower(trash, "delete_item", float(sys.argv[3]))
slower(LocalBackend, "store", float(sys.argv[4]))
every = float(sys.argv[5])
app = create_app(sys.argv[1])
processes.configure(int(sys.argv[2]), "prueba", app.config["SW"]["database"])
if int(sys.argv[6]):
    workers.JOBS.configure(int(sys.argv[6]))
stop = start_sharing(app)
if every:
    background.FIRST_WAIT_SECONDS = background.FOLLOW_SECONDS = background.NOTIFY_BUSY_SECONDS = every
    delivery.GATHER_SECONDS = 0
    background.start_scheduler(app, every)
server = create_waitress(app, "127.0.0.1", 0)
threading.Thread(target=server.run, daemon=True).start()
print(server.effective_port, processes.ID, flush=True)
sys.stdin.read()
background.stop_scheduler(app)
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

    def __init__(self, config: str, count: int, *, delete: float = 0, store: float = 0, every: float = 0,
                 jobs: int = 0):
        environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        self.process = subprocess.Popen(
            [sys.executable, "-c", SERVER, config, str(count), str(delete), str(store), str(every),
             str(jobs)], cwd=ROOT, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.port, self.id = 0, ""

    def ready(self) -> None:
        port, self.id = self.process.stdout.readline().split()
        self.port = int(port)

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
        return self.send("POST" if body is not None else "GET", path, body, headers)

    def send(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None) -> Answer:
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", body, headers or {}, method=method)
        try:
            with urllib.request.build_opener(_Stay).open(request, timeout=60) as found:
                return Answer(found.status, found.read(), found.headers)
        except urllib.error.HTTPError as exc:
            return Answer(exc.code, exc.read(), exc.headers)

    def page(self, client, path: str, form: dict | None = None) -> Answer:
        """Como un navegador."""
        return self.ask(client, path, form=form, html=True)

    def kill(self) -> None:
        """Muere de golpe, sin despedirse."""
        self.process.kill()
        self.process.wait(20)

    def close(self) -> None:
        if self.process.poll() is None:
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


@contextmanager
def serving(app, count: int, **options: float) -> Iterator[list[Server]]:
    """``count`` procesos con la configuración de ``app``. ``delete`` y ``store``: los segundos que tarda, a propósito,
    en borrar un archivo y en guardarlo; ``every``: cada cuántos miran si toca alguna tarea (de serie no hacen
    ninguna); ``jobs``: cuántos trabajos a la vez."""
    with app.app_context():
        config = settings()["_config_path"]
        shared.create(settings()["database"])
    started = [Server(config, count, **options) for _ in range(count)]
    try:
        for each in started:
            each.ready()
        yield started
    finally:
        for each in started:
            each.close()


@contextmanager
def one_of_many(database: str) -> Iterator:
    """Este proceso es uno de varios: puede hacer de los dos lados. Da una conexión con el archivo que comparten."""
    shared.create(database)
    processes.configure(2, "prueba", database)
    processes.join()
    try:
        with shared.SharedFile(database).open() as conn:
            yield conn
    finally:
        processes.clear_cache()
