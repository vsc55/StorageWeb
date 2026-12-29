"""Las descargas que manda Waitress por su cuenta (web/transfers.py), con un servidor de verdad: no ocupan un hilo cada
una y se cortan si quien descarga deja de poder hacerlo."""
from __future__ import annotations

import http.client
import socket
import time
from contextlib import contextmanager

import pytest

from storageweb.cli.server import waitress_options
from storageweb.core import accounts, people
from storageweb.core.backends.local import LocalBackend
from storageweb.web import transfers
from storageweb.web.context import get_db
from tests.helpers import add_user, api_token, basic_auth, last_audit, serve_in_thread

THREADS = 2
BIG = 40 * 1024 * 1024           # más de lo que Waitress guarda en memoria de una respuesta (16 MB)


@pytest.fixture
def server(app, home):
    """Un Waitress con las opciones de ``serve`` y dos hilos; ``grande.bin`` en la carpeta de ana."""
    home.mkdir(parents=True)
    with open(home / "grande.bin", "wb") as file:
        file.truncate(BIG)
    (home / "corto.txt").write_bytes(b"0123456789")
    add_user(app, "ana")
    headers = basic_auth("ana", api_token(app, "ana"))
    with serve_in_thread(app, **{**waitress_options(app.config["SW"]["server"]), "threads": THREADS}) as port:
        yield port, headers


def _ask(port: int, path: str, headers=None, method: str = "GET"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, headers=headers or {})
        resp = conn.getresponse()
        return resp, resp.read()
    finally:
        conn.close()


@contextmanager
def _slow_download(port: int, headers: dict):
    """Una descarga de ``grande.bin`` de la que solo se ha leído el principio."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        lines = [f"{name}: {value}" for name, value in headers.items()]
        sock.sendall("\r\n".join(["GET /dav/home/grande.bin HTTP/1.1", "Host: localhost", *lines, "", ""]).encode())
        assert sock.recv(4096).startswith(b"HTTP/1.1 200")
        yield sock


def _rest(sock: socket.socket) -> int:
    """Cuánto más llega hasta el final o hasta que se corta."""
    total = 0
    try:
        while total < BIG - 65536 and (chunk := sock.recv(65536)):
            total += len(chunk)
    except ConnectionError:
        pass
    return total


def _wait_for(what) -> None:
    deadline = time.monotonic() + 10
    while not what():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_slow_downloads_do_not_leave_the_others_without_an_answer(server):
    port, headers = server
    with _slow_download(port, headers), _slow_download(port, headers), _slow_download(port, headers) as last:
        _wait_for(lambda: transfers.watched_count() == 3)               # más que hilos, y ninguna ha terminado
        assert _ask(port, "/login")[0].status == 200
        resp, data = _ask(port, "/dav/home/corto.txt", headers)
        assert resp.status == 200 and data == b"0123456789"
        transfers.review_all()                                          # pueden seguir: nadie las corta
        assert _rest(last) >= BIG - 65536
    _wait_for(lambda: transfers.watched_count() == 0)                   # al irse, no queda ningún archivo abierto


def test_ranges_and_headers_are_the_same_as_always(server):
    port, headers = server
    resp, data = _ask(port, "/dav/home/corto.txt", {**headers, "Range": "bytes=3-6"})
    assert (resp.status, data, resp.headers["Content-Range"]) == (206, b"3456", "bytes 3-6/10")
    resp, data = _ask(port, "/dav/home/corto.txt", {**headers, "Range": "bytes=-2"})
    assert (resp.status, data) == (206, b"89")
    assert _ask(port, "/dav/home/corto.txt", {**headers, "Range": "bytes=50-"})[0].status == 416
    resp, data = _ask(port, "/dav/home/corto.txt", headers, "HEAD")
    assert (resp.status, resp.headers["Content-Length"], data) == (200, "10", b"")
    etag = resp.headers["ETag"]
    assert _ask(port, "/dav/home/corto.txt", {**headers, "If-None-Match": etag})[0].status == 304
    assert transfers.watched_count() == 0


def test_a_download_is_cut_when_the_account_is_disabled(app, server, caplog):
    port, headers = server
    with _slow_download(port, headers) as sock:
        with app.app_context():
            accounts.set_enabled(get_db(), people.get_by_username(get_db(), "ana"), None, False)
        transfers.review_all()
        assert _rest(sock) < BIG - 65536                                # el cliente sabe que no la tiene entera
    event = last_audit(app, "download_cut")
    assert (event["username"], event["target"]) == ("ana", "home:/grande.bin")
    assert event["detail"] == 'reason=account_disabled via=webdav token="dav"'
    assert not caplog.records                                           # un corte no es un fallo del servidor
    transfers.review_all()                                              # y se apunta una sola vez
    with app.app_context():
        assert get_db().execute("SELECT count(*) FROM audit_log WHERE action = 'download_cut'").fetchone()[0] == 1


def test_a_download_that_cannot_be_checked_is_cut(server, monkeypatch, caplog):
    port, headers = server
    with _slow_download(port, headers) as sock:
        monkeypatch.setattr(people, "get_by_id", lambda *args: 1 / 0)
        transfers.review_all()
        assert _rest(sock) < BIG - 65536
    assert "Could not check a download in progress" in caplog.text


def test_a_file_that_shrinks_closes_the_connection(app, home, monkeypatch):
    """Sin lo que anunció, Waitress preguntaría sin fin por el resto."""
    (home).mkdir(parents=True)
    path = home / "a.bin"
    path.write_bytes(b"x" * 10)
    with app.test_request_context("/"), open(path, "rb") as file:
        watched = transfers.watch(file, lambda: "")
        assert watched.read(10) == b"x" * 10
        with pytest.raises(transfers.DownloadCut):
            watched.read(10)
        watched.close()


def test_a_remote_file_is_still_read_in_its_thread(server, monkeypatch):
    port, headers = server
    monkeypatch.setattr(LocalBackend, "local_path", lambda self, rel: None)
    monkeypatch.setattr(transfers, "watch", lambda *args: pytest.fail("no está en el disco"))
    resp, data = _ask(port, "/dav/home/corto.txt", headers)
    assert resp.status == 200 and data == b"0123456789"
