"""Con las ubicaciones sin responder, lo demás va igual: cuántas operaciones le llegan a cada una, cuándo se la deja de
preguntar y cómo vuelve (core/backends/gate.py). Lo que hace cada biblioteca, en test_silent_locations.py."""
from __future__ import annotations

import http.client
import http.server
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.cli.server import waitress_options
from storageweb.core import backends, slots
from storageweb.core.backends import gate
from tests.helpers import L, S, add_user, api_token, basic_auth, serve_in_thread, signed_in

PEOPLE = ("ana", "luis", "eva", "leo")
CUT_SECONDS = [2, 60, 60]            # la primera vuelve enseguida


class Folder(http.server.BaseHTTPRequestHandler):
    """Un WebDAV con una carpeta vacía que, mientras ``server.hung``, acepta la petición y no contesta."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_PROPFIND(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.asked += 1
        if self.server.hung:
            self.server.released.wait(30)
            self.close_connection = True
            return
        body = (f'<d:multistatus xmlns:d="DAV:"><d:response><d:href>{self.path}</d:href><d:propstat><d:prop>'
                "<d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>"
                "</d:multistatus>").encode()
        self.send_response(207)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def hung(make_app, home):
    """Tres carpetas, cada una en su ubicación, y las tres sin responder: la aplicación y sus servidores."""
    servers = []
    for _number in range(3):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Folder)
        server.daemon_threads = True
        server.hung, server.asked, server.released = True, 0, threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    app = make_app({"server": {"threads": 8}, "storage": {
        "locations": [{"uid": L(f"nas{n}"), "label": f"NAS {n}", "type": "webdav", "timeout_seconds": 3,
                       "url": f"http://127.0.0.1:{server.server_address[1]}/dav/", "cut_seconds": CUT_SECONDS[n]}
                      for n, server in enumerate(servers)],
        "shares": [{"uid": S(f"n{n}"), "address": f"n{n}", "label": f"N{n}", "location_uid": L(f"nas{n}"), "path": ""}
                   for n in range(3)]}})
    yield app, servers
    for server in servers:
        server.released.set()
        server.shutdown()
        server.server_close()
    backends.clear_cache()


@pytest.fixture
def places(hung, home):
    """Lo mismo, en un Waitress con ocho hilos: su puerto, con qué entra cada persona y los servidores."""
    app, servers = hung
    home.mkdir(parents=True)
    (home / "nota.txt").write_text("hola")
    people = {}
    for name in PEOPLE:
        add_user(app, name)
        people[name] = basic_auth(name, api_token(app, name))
    with serve_in_thread(app, **waitress_options(app.config["SW"]["server"])) as port:
        yield port, people, servers
        for server in servers:
            server.released.set()


def _ask(port: int, path: str, headers: dict, method: str = "PROPFIND"):
    """El código, lo que ha tardado y ``Retry-After``."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    began = time.monotonic()
    try:
        conn.request(method, path, headers={**headers, "Depth": "1"})
        resp = conn.getresponse()
        resp.read()
        return resp.status, time.monotonic() - began, int(resp.headers.get("Retry-After") or 0)
    finally:
        conn.close()


def test_with_every_location_hung_the_rest_goes_on(places):
    port, people, servers = places
    with ThreadPoolExecutor(40) as pool:
        hung = [pool.submit(_ask, port, f"/dav/n{n % 3}/", people[PEOPLE[n % 4]]) for n in range(30)]
        time.sleep(0.5)                                       # ya han llegado, y ninguna contesta
        for _round in range(20):
            assert _ask(port, "/login", {}, "GET")[:2] < (201, 1)
            status, seconds, _retry = _ask(port, "/dav/home/", people["ana"])
            assert status == 207 and seconds < 1
            assert _ask(port, "/dav/home/nota.txt", people["luis"], "GET")[1] < 1
        assert {each.result()[0] for each in hung} == {503}
    # Tras tres fallos seguidos se corta: se contesta al momento, sin preguntarle, y se dice cuándo volver
    for n in (1, 2):
        while not backends.gates()[L(f"nas{n}")].cut_at:
            assert _ask(port, f"/dav/n{n}/", people["ana"])[0] == 503
        asked = servers[n].asked
        status, seconds, retry = _ask(port, f"/dav/n{n}/", people["ana"])
        assert status == 503 and seconds < 1 and 1 <= retry <= CUT_SECONDS[n]
        assert servers[n].asked == asked <= 10


def test_a_page_that_is_open_does_not_ask_the_location(hung):
    """Cada pestaña pregunta cada pocos segundos si hay cambios."""
    app, servers = hung
    client, _token = signed_in(app, "ana", csrf_url=None)
    assert client.get("/changes?id=x&address=n0&path=").status_code == 200
    assert client.get("/changes?id=x&address=n9&path=").status_code == 404
    assert servers[0].asked == 0


def test_a_folder_seen_a_moment_ago_is_asked_only_once(places):
    port, people, servers = places
    servers[0].hung = False
    assert _ask(port, "/dav/n0/", people["ana"])[0] == 207
    first = servers[0].asked
    assert _ask(port, "/dav/n0/", people["ana"])[0] == 207
    assert servers[0].asked - first == first - 1             # si está o no la carpeta, ya se sabe


def test_one_that_answers_again_is_used_without_restarting(places):
    port, people, servers = places
    with ThreadPoolExecutor(8) as pool:
        assert {status for status, *_rest in pool.map(
            lambda name: _ask(port, "/dav/n0/", people[name]), PEOPLE)} == {503}
    assert backends.gates()[L("nas0")].cut_at
    servers[0].hung = False
    deadline = time.monotonic() + CUT_SECONDS[0] + 10
    while _ask(port, "/dav/n0/", people["ana"])[0] != 207:
        assert time.monotonic() < deadline
        time.sleep(0.2)
    assert not backends.gates()[L("nas0")].cut_at
    assert _ask(port, "/dav/n0/", people["eva"])[0] == 207


def test_a_hung_one_leaves_room_for_the_others(places):
    """Antes de cortarla: la que no contesta no se queda con todo lo que hay para las ubicaciones remotas."""
    port, people, servers = places
    servers[1].hung = False
    with ThreadPoolExecutor(8) as pool:
        hung = [pool.submit(_ask, port, "/dav/n0/", people[PEOPLE[n % 4]]) for n in range(8)]
        time.sleep(0.5)
        status, seconds, _retry = _ask(port, "/dav/n1/", people["ana"])
        assert status == 207 and seconds < 2
        assert slots.SLOW.limit == 4 and servers[0].asked == 3
        assert {each.result()[0] for each in hung} == {503}
    assert gate.WAIT_SECONDS > 3 and servers[0].asked < 8
