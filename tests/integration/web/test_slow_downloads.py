"""Las descargas que ocupan un hilo (los ZIP y las ubicaciones remotas): cuántas a la vez y a quién se le dice que
espere (core/slots.py, web/downloads.py). Las del disco, en test_transfers.py."""
from __future__ import annotations

import http.client
import socket
import time
from contextlib import contextmanager

import pytest

from storageweb.cli.server import waitress_options
from storageweb.core import slots, storage
from storageweb.core.backends import gate
from storageweb.web import downloads
from storageweb.web.context import settings
from tests.helpers import (L, S, add_user, api_token, basic_auth, get_user, last_audit, serve_in_thread, signed_in,
                           update_settings)

ZIP, REMOTE = "/api/v1/zip/home/", "/dav/nube/grande.bin"
SMALL = "/dav/nube/corto.txt"
BIG = 40 * 1024 * 1024           # más de lo que Waitress guarda en memoria de una respuesta (16 MB)
STORAGE = {"locations": [{"uid": L("s3"), "label": "Bucket", "type": "s3", "bucket": "bucket", "prefix": "",
                          "access_key": "a", "secret_key": "b"}],
           "shares": [{"uid": S("nube"), "address": "nube", "label": "Nube", "location_uid": L("s3"), "path": ""}]}


@pytest.fixture
def slow(make_app, s3, home, monkeypatch):
    """Un Waitress con cuatro hilos, dos para lo lento, y algo grande en la carpeta de ana y en S3."""
    monkeypatch.setattr(gate, "WAIT_SECONDS", 0.05)
    app = make_app({"server": {"threads": 4, "slow_threads": 2}, "storage": STORAGE})
    home.mkdir(parents=True)
    with open(home / "grande.mp4", "wb") as file:            # .mp4: en el ZIP va sin comprimir
        file.truncate(BIG)
    s3.put("grande.bin", bytes(BIG))
    s3.put("corto.txt", b"0123456789")
    people = {}
    for name in ("ana", "luis", "eva"):
        add_user(app, name)
        token = api_token(app, name)
        people[name] = {ZIP: {"Authorization": f"Bearer {token}"}, REMOTE: basic_auth(name, token)}
    with serve_in_thread(app, **waitress_options(app.config["SW"]["server"])) as port:
        yield app, port, people
    _wait_for(lambda: slots.SLOW.taken == 0)


def test_a_response_left_half_sent_does_not_end_the_request_of_another(app, logged, home):
    """Python la recoge cuando quiere, también en mitad de otra petición del mismo hilo: esa perdería su sitio y, al
    preguntar a una ubicación, esperaría como si no hubiera nadie delante."""
    client, _token = logged
    (home / "a").mkdir()
    (home / "a" / "b.txt").write_bytes(b"x")
    half = client.get("/zip/home/a", buffered=False)
    assert half.status_code == 200 and slots.SLOW.taken == 1
    other = slots.begin(lambda: "luis")
    half.close()
    assert slots.here() is other and slots.SLOW.taken == 0
    slots.end(other)
    assert slots.here() is None


def _wait_for(what) -> None:
    deadline = time.monotonic() + 10
    while not what():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def _ask(port: int, path: str, headers: dict):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        return resp, resp.read()
    finally:
        conn.close()


@contextmanager
def _started(port: int, path: str, headers: dict):
    """Una descarga de la que solo se ha leído el principio."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        lines = [f"{name}: {value}" for name, value in headers.items()]
        sock.sendall("\r\n".join([f"GET {path} HTTP/1.1", "Host: localhost", *lines, "", ""]).encode())
        assert sock.recv(4096).startswith(b"HTTP/1.1 200")
        yield


def test_with_every_slow_place_taken_the_web_still_answers(slow):
    app, port, people = slow
    with _started(port, ZIP, people["ana"][ZIP]), _started(port, REMOTE, people["luis"][REMOTE]):
        assert slots.SLOW.taken == 2
        began = time.monotonic()
        assert _ask(port, "/login", {})[0].status == 200
        assert _ask(port, "/dav/home/grande.mp4", {**people["ana"][REMOTE], "Range": "bytes=0-9"})[0].status == 206
        assert time.monotonic() - began < 5
        for path, headers in ((ZIP, people["eva"][ZIP]), (SMALL, people["eva"][REMOTE])):
            resp, body = _ask(port, path, headers)
            assert resp.status == 503 and int(resp.headers["Retry-After"]) > 0, body
        assert last_audit(app, "download")["username"] != "eva"                # lo que no sale no se apunta
    _wait_for(lambda: slots.SLOW.taken == 0)                                    # quien se va deja su sitio
    assert _ask(port, SMALL, people["eva"][REMOTE])[1] == b"0123456789"


def test_one_person_does_not_take_every_place(slow):
    _app, port, people = slow
    with _started(port, REMOTE, people["ana"][REMOTE]):
        assert _ask(port, SMALL, people["ana"][REMOTE])[0].status == 503
        assert _ask(port, SMALL, people["luis"][REMOTE])[0].status == 200


def test_a_place_is_left_whatever_happens(make_app, s3):
    app = make_app({"storage": STORAGE})
    s3.put("corto.txt", b"0123456789")
    client, _token = signed_in(app, "ana")
    assert client.get("/download/nube/corto.txt").data == b"0123456789" and slots.SLOW.taken == 0
    assert client.head("/download/nube/corto.txt").status_code == 200 and slots.SLOW.taken == 0
    assert client.get("/download/nube/corto.txt", headers={"Range": "bytes=50-"}).status_code == 416
    assert slots.SLOW.taken == 0


def test_a_link_with_a_limit_does_not_lose_a_download_without_a_place(make_app, s3):
    app = make_app({"storage": STORAGE})
    s3.put("corto.txt", b"0123456789")
    update_settings(app, permissions={"user": {"download": True, "share_links": True}})
    client, token = signed_in(app, "ana")
    made = client.post("/links", data={"address": "nube", "path": "corto.txt", "max_downloads": "1"},
                       headers={"X-CSRF-Token": token, "Accept": "application/json"}).get_json()
    url = f"/s/{made['url'].rsplit('/s/', 1)[1]}/download"
    visitor = app.test_client()
    slots.SLOW.configure(1)
    taken = slots.SLOW.take("other")
    page = visitor.get(url)
    assert page.status_code == 503 and "El servidor está ocupado" in page.get_data(as_text=True)
    taken.release()
    assert visitor.get(url).data == b"0123456789"
    assert visitor.get(url).status_code == 410


def test_a_remote_file_is_never_read_in_the_network_thread(make_app, s3):
    """Lo que se da a Waitress con ``wsgi.file_wrapper`` lo lee su hilo de red, que es de todos: solo los archivos del
    disco. También sin nadie que la vigile (la papelera)."""
    app = make_app({"storage": STORAGE})
    s3.put("corto.txt", b"0123456789")
    add_user(app, "ana")

    class Wrapper:
        def __init__(self, file, _size=8192):
            self.file, self.close = file, file.close

        def __iter__(self):
            return iter(lambda: self.file.read(4), b"")

    with app.test_request_context("/", environ_overrides={"wsgi.file_wrapper": Wrapper}):
        root = storage.root_at(get_user(app, "ana"), settings(), "nube")
        for guard in (None, lambda: ""):
            rv = downloads.send_entry(root, "corto.txt", root["backend"].stat("corto.txt"), guard=guard)
            assert not isinstance(rv.response, Wrapper) and b"".join(rv.response) == b"0123456789"


@pytest.mark.parametrize("threads, asked, limit", [(8, 0, 4), (8, 2, 2), (8, 50, 7), (3, 0, 1), (1, 0, 1), (1, 5, 1)])
def test_something_is_always_left_for_the_rest(threads, asked, limit):
    assert slots.slow_limit({"threads": threads, "slow_threads": asked}) == limit


def test_places_are_counted_by_person():
    places = slots.Slots("slow", 4, "no")
    mine = [places.take("ana") for _ in range(3)]
    with pytest.raises(slots.NoSlotError):
        places.take("ana")
    other = places.take("luis")
    with pytest.raises(slots.NoSlotError):
        places.take("eva")
    other.release()
    other.release()                          # dos veces es una
    assert places.taken == 3
    places.take("eva")
    for slot in mine:
        slot.release()
    assert places.taken == 1
