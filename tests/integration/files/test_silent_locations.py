"""Una ubicación que no responde (``core/backends``): cada tipo, con su biblioteca de verdad, contra un servidor que
acepta la conexión y no dice nada, que la cierra o que no está. Siempre es el mismo error, y enseguida."""
from __future__ import annotations

import http.server
import socket
import threading
import time
from pathlib import Path

import pytest

from storageweb.core import backends
from storageweb.core.backends import UnreachableError
from storageweb.core.storage import roots
from tests.helpers import L, S, add_user, api_token, basic_auth, signed_in

FAST = {"connect_seconds": 1, "timeout_seconds": 1}
KINDS = ("ftp", "sftp", "webdav", "smb", "s3", "azure")


def location(kind: str, port: int) -> dict:
    own = {"ftp": {"host": "127.0.0.1", "port": port, "tls": False},
           "sftp": {"host": "127.0.0.1", "port": port, "username": "ana", "password": "x"},
           "webdav": {"url": f"http://127.0.0.1:{port}/dav/"},
           "smb": {"host": "127.0.0.1", "port": port, "share": "datos", "username": "ana", "password": "x"},
           "s3": {"bucket": "datos", "endpoint_url": f"http://127.0.0.1:{port}", "region": "x", "access_key": "x",
                  "secret_key": "x", "path_style": True},
           "azure": {"account": "cuenta", "container": "datos", "endpoint_url": f"http://127.0.0.1:{port}/cuenta",
                     "account_key": "eA=="}}[kind]
    return {"uid": f"{kind}-{port}", "label": "NAS", "type": kind, **own, **FAST}


@pytest.fixture
def server():
    """``server(what)``: un servidor que acepta y luego no contesta (``mute``) o cuelga (``closes``); su puerto."""
    listening, taken = [], []

    def start(what: str) -> int:
        sock = socket.create_server(("127.0.0.1", 0))
        listening.append(sock)

        def serve():
            while True:
                try:
                    conn, _addr = sock.accept()
                except OSError:
                    return
                if what == "closes":
                    conn.close()
                else:
                    taken.append(conn)
        threading.Thread(target=serve, daemon=True).start()
        return sock.getsockname()[1]
    yield start
    for sock in listening + taken:
        sock.close()
    backends.clear_cache()


def closed_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as sock:
        return sock.getsockname()[1]


def operations(tmp_path: Path):
    local = tmp_path / "nuevo.txt"
    local.write_text("hola")
    yield "stat", lambda b: b.stat("a.txt")
    yield "listdir", lambda b: b.listdir("")
    yield "open", lambda b: b.open("a.txt")
    yield "store", lambda b: b.store(local, "a.txt")
    yield "check", lambda b: b.check()


@pytest.mark.parametrize("what", ["mute", "closes", "nobody"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_location_that_does_not_answer(kind, what, server, tmp_path):
    port = closed_port() if what == "nobody" else server(what)
    backends.new_client(location(kind, port))                      # importar la biblioteca no cuenta
    for name, run in operations(tmp_path):
        started = time.monotonic()
        with pytest.raises(UnreachableError) as found:
            run(backends.backend_for(location(kind, port), "", tmp_path))
        # Conectar y esperar la respuesta, un segundo cada uno; y como mucho un reintento
        assert time.monotonic() - started < 8, f"{kind}: {name}"
        assert "NAS" in found.value.message and found.value.detail and found.value.status == 503
        assert "127.0.0.1" not in found.value.message              # a quien usa la carpeta no se le dice dónde está


# --------------------------------------------------------------------------- qué se contesta

@pytest.fixture
def down(make_app, server, monkeypatch):
    """Un servidor con la carpeta «nube» en una ubicación que no responde, y ana, que también tiene la suya."""
    port = server("closes")
    monkeypatch.setattr(roots, "_WARNED", {})
    app = make_app({"storage": {
        "locations": [{**location("webdav", port), "uid": L("nas"), "label": "NAS"}],
        "shares": [{"uid": S("nube"), "address": "nube", "label": "Nube", "location_uid": L("nas"), "path": "",
                    "users": ["*"]}]}})
    add_user(app, "ana")
    return app


def test_it_is_never_a_folder_that_does_not_exist(down):
    """404 le diría a quien sincroniza que se ha borrado."""
    client, token = down.test_client(), api_token(down, "ana")
    for method, path, headers in (
            ("PROPFIND", "/dav/nube/", basic_auth("ana", token)), ("PUT", "/dav/nube/a.txt", basic_auth("ana", token)),
            ("DELETE", "/dav/nube/a.txt", basic_auth("ana", token)), ("GET", "/dav/nube/a.txt", basic_auth("ana", token)),
            ("GET", "/api/v1/files/nube/", {"Authorization": f"Bearer {token}"})):
        answer = client.open(path, method=method, headers=headers, data=b"x" if method == "PUT" else None)
        assert answer.status_code == 503, f"{method} {path}"
        assert int(answer.headers["Retry-After"]) > 0
        assert answer.headers["X-StorageWeb-Reason"] == "location_unreachable"
        assert "NAS" in answer.get_data(as_text=True) and "127.0.0.1" not in answer.get_data(as_text=True)
    mine = client.open("/dav/home/", method="PROPFIND", headers={**basic_auth("ana", token), "Depth": "1"})
    assert mine.status_code == 207


def test_the_page_says_it_and_the_log_says_why(down, caplog):
    client, _token = signed_in(down, "ana", create=False)
    page = client.get("/f/nube/")
    text = page.get_data(as_text=True)
    assert page.status_code == 503 and "Esta carpeta no está disponible ahora" in text and "NAS" in text
    assert "127.0.0.1" not in text
    assert any("cannot be opened" in r.getMessage() and "WebDAV" in r.getMessage() for r in caplog.records)
    assert client.get("/f/home/").status_code == 200


# --------------------------------------------------------------------------- lo lento no es lo mudo

SIZE = 3 * 1024 * 1024
PIECES = 48
SILENCE = {"connect_seconds": 2, "timeout_seconds": 2}


class SlowServer(http.server.BaseHTTPRequestHandler):
    """Un WebDAV, un S3 y un Azure con un archivo de :data:`SIZE`, que manda y recibe en :data:`PIECES` trozos con una
    pausa menor que el tiempo máximo, y en total mucho más."""

    protocol_version = "HTTP/1.1"
    PAUSE = 0.1

    def log_message(self, *_args):
        pass

    def _reply(self, status: int, body: bytes = b"", **headers):
        self.send_response(status)
        for name, value in {"Content-Length": str(len(body)), "ETag": '"1"', "x-ms-version": "2021-08-06",
                            "Last-Modified": "Tue, 29 Feb 2000 00:00:00 GMT", **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def do_PROPFIND(self):
        self._take(slow=False)
        self._reply(207, (f'<d:multistatus xmlns:d="DAV:"><d:response><d:href>{self.path}</d:href><d:propstat><d:prop>'
                          f"<d:getcontentlength>{SIZE}</d:getcontentlength></d:prop></d:propstat></d:response>"
                          "</d:multistatus>").encode())

    def do_HEAD(self):
        self.send_response(200)
        for name, value in {"Content-Length": str(SIZE), "ETag": '"1"', "x-ms-blob-type": "BlockBlob",
                            "Last-Modified": "Tue, 29 Feb 2000 00:00:00 GMT"}.items():
            self.send_header(name, value)
        self.end_headers()

    def do_GET(self):
        self.send_response(206 if self.headers.get("Range") or self.headers.get("x-ms-range") else 200)
        for name, value in {"Content-Length": str(SIZE), "Content-Range": f"bytes 0-{SIZE - 1}/{SIZE}", "ETag": '"1"',
                            "Last-Modified": "Tue, 29 Feb 2000 00:00:00 GMT", "x-ms-blob-type": "BlockBlob"}.items():
            self.send_header(name, value)
        self.end_headers()
        for _piece in range(PIECES):
            self.wfile.write(bytes(SIZE // PIECES))
            self.wfile.flush()
            time.sleep(self.PAUSE)
        self.wfile.write(bytes(SIZE % PIECES))

    def do_PUT(self):
        self._take(slow=True)
        self._reply(201, x_ms_request_server_encrypted="true")

    def _take(self, slow: bool) -> None:
        if self.headers.get("Expect"):
            self.send_response_only(100)
            self.end_headers()
        left = int(self.headers.get("Content-Length") or 0)
        while left > 0:
            left -= len(self.rfile.read(min(left, SIZE // PIECES)))
            if slow:
                time.sleep(self.PAUSE)


@pytest.fixture
def slow_server():
    class Server(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32 * 1024)     # que no se lo trague de una vez
            super().server_bind()
    found = Server(("127.0.0.1", 0), SlowServer)
    threading.Thread(target=found.serve_forever, daemon=True).start()
    yield found.server_address[1]
    found.shutdown()
    found.server_close()
    backends.clear_cache()


@pytest.mark.parametrize("kind", ["webdav", "s3", "azure"])
def test_a_long_transfer_that_moves_on_is_not_cut(kind, slow_server, tmp_path):
    where = {**location(kind, slow_server), **SILENCE}
    if kind == "webdav":
        where["url"] = f"http://127.0.0.1:{slow_server}/remote.php/dav/"        # guarda directo, sin mover después
    backend = backends.backend_for(where, "", tmp_path)
    started = time.monotonic()
    fh, size, _mtime = backend.open("grande.bin")
    with fh:
        assert size == SIZE and len(fh.read()) == SIZE
    assert time.monotonic() - started > 2.5
    local = tmp_path / "grande.bin"
    local.write_bytes(bytes(SIZE))
    started = time.monotonic()
    backend.store(local, "grande.bin")
    assert time.monotonic() - started > 2.5 and not local.exists()
