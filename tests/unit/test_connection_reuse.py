"""Las conexiones de FTP y WebDAV que quedan libres sirven para lo siguiente, y ninguna que no esté bien se vuelve a
usar."""
from __future__ import annotations

import socket
import time

import pytest

from storageweb.core import backends
from storageweb.core.backends import BackendError, ftp, idle, webdav

from tests.remote_servers import Seen, ftp_handler, http_handler, location_of, serve

CONTENT = b"0123456789" * 100_000


@pytest.fixture(params=["ftp", "webdav"])
def remote(request, tmp_path):
    seen = Seen()
    server = serve({"ftp": ftp_handler, "webdav": http_handler}[request.param](seen), seen)
    backends.clear_cache()
    yield backends.backend_for(location_of(request.param, server.server_address[1], "ana"), "", tmp_path), seen
    backends.clear_cache()
    server.shutdown()
    server.server_close()


def _read(backend, amount: int = -1) -> bytes:
    fh, _size, _mtime = backend.open("ana-1/a.txt")
    with fh:
        return fh.read(amount)


def test_one_after_another_use_the_same(remote):
    backend, seen = remote
    for _time in range(5):
        assert backend.stat("ana-1/a.txt").size == 1
        backend.listdir("ana-1")
    assert seen.opened == 1 and len(seen.logins) in (1, 10)       # en WebDAV la contraseña va en cada petición


def test_a_refusal_does_not_spoil_it(remote):
    backend, seen = remote
    for _time in range(3):
        assert backend.stat("missing/a.txt") is None
        assert backend.stat("ana-1/a.txt").size == 1
    assert seen.opened == 1


def test_one_that_the_server_closed_is_not_used(remote):
    """Sin error: ni el usuario ni el corte de la ubicación se enteran."""
    backend, seen = remote
    backend.stat("ana-1/a.txt")
    seen.drop()
    time.sleep(0.1)
    assert backend.stat("ana-1/a.txt").size == 1
    assert seen.opened == 2


def test_after_a_whole_download_it_is_free(remote):
    backend, seen = remote
    seen.content = CONTENT
    for _time in range(3):
        assert _read(backend) == CONTENT
    assert seen.opened == 1


def test_after_half_a_download_it_is_closed(remote):
    """Lo que falta por leer llegaría como respuesta de lo siguiente."""
    backend, seen = remote
    seen.content = CONTENT
    assert _read(backend, 10) == CONTENT[:10]
    assert backend.stat("ana-1/a.txt").size == len(CONTENT)
    assert _read(backend) == CONTENT
    assert seen.opened == 2


def test_a_broken_one_takes_the_others_with_it(remote):
    backend, seen = remote
    seen.content = CONTENT
    first, second = backend.open("ana-1/a.txt")[0], backend.open("ana-1/a.txt")[0]
    for fh in (first, second):                  # dos a la vez: dos conexiones, que quedan libres
        fh.read(1)
    for fh in (first, second):
        fh.read()
        fh.close()
    assert seen.opened == 2 and len(backend.client.idle._kept) == 2
    seen.hang_up_on = "PASV" if backend.type == "ftp" else "PROPFIND"
    try:
        backend.stat("ana-1/a.txt")
    except BackendError:
        assert backend.type == "ftp"            # en WebDAV, leer se repite en una nueva
    assert len(backend.client.idle._kept) == (0 if backend.type == "ftp" else 1)


def test_what_changes_something_is_not_repeated(tmp_path):
    seen = Seen()
    server = serve(http_handler(seen), seen)
    client = backends.new_client(location_of("webdav", server.server_address[1], "ana"))
    client.send("PROPFIND", client.url("a.txt"), {})
    seen.hang_up_on = "MOVE"
    with pytest.raises((BackendError, ConnectionError)):
        client.send("MOVE", client.url("a.txt"), {"Destination": client.url("b.txt")})
    assert len(seen.asked) == 2 and seen.opened == 2          # en una nueva, y una sola vez
    server.shutdown()
    server.server_close()


def test_a_server_without_range_does_not_fill_the_memory(tmp_path, monkeypatch):
    """Lo de antes se descarta por trozos. El servidor de mentira no hace caso de ``Range``."""
    seen, asked = Seen(), []
    seen.content = CONTENT
    server = serve(http_handler(seen), seen)
    backend = backends.backend_for(location_of("webdav", server.server_address[1], "ana"), "", tmp_path)
    read = webdav.Response.read
    monkeypatch.setattr(webdav.Response, "read", lambda self, n=-1: (asked.append(n), read(self, n))[1])
    with backend.open("ana-1/a.txt")[0] as fh:
        fh.seek(900_003)
        assert fh.read(5) == b"34567"
    assert max(asked) <= webdav.SKIP_BYTES
    server.shutdown()
    server.server_close()


def test_ftp_checks_one_that_has_been_idle(tmp_path, monkeypatch):
    seen = Seen()
    server = serve(ftp_handler(seen), seen)
    client = backends.new_client(location_of("ftp", server.server_address[1], "ana"))
    monkeypatch.setattr(ftp, "SURE_SECONDS", 0)
    for hang_up_on, opened in (("", 1), ("", 1), ("NOOP", 2)):
        seen.hang_up_on = hang_up_on
        with client.session() as session:
            session.pwd = None
        assert seen.opened == opened
    server.shutdown()
    server.server_close()


# --------------------------------------------------------------------------- las que esperan

class Conn:
    def __init__(self):
        self.sock, self.other = socket.socketpair()
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self.sock.close()
        self.other.close()


def test_only_for_the_same_and_the_last_one_first():
    kept = idle.IdleConnections(Conn.close)
    first, second, elsewhere = Conn(), Conn(), Conn()
    for conn, key in ((first, "a"), (second, "a"), (elsewhere, "b")):
        kept.give(conn, key)
    assert kept.take("c") is None
    assert [kept.take("a")[0], kept.take("a")[0]] == [second, first] and kept.take("a") is None
    kept.close()
    assert elsewhere.closed
    first.close()
    second.close()


def test_no_more_than_a_few():
    kept = idle.IdleConnections(Conn.close)
    made = [Conn() for _number in range(idle.MOST_IDLE + 1)]
    for conn in made:
        kept.give(conn)
    assert [conn.closed for conn in made] == [False] * idle.MOST_IDLE + [True]
    kept.close()
    assert all(conn.closed for conn in made)


def test_they_close_by_themselves(monkeypatch):
    monkeypatch.setattr(idle, "IDLE_SECONDS", 0.1)
    kept, conn = idle.IdleConnections(Conn.close), Conn()
    kept.give(conn)
    limit = time.monotonic() + 5
    while not conn.closed and time.monotonic() < limit:
        time.sleep(0.02)
    assert conn.closed and kept.take() is None
