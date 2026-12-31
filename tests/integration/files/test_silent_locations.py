"""Una ubicación que no responde (``core/backends``): cada tipo, con su biblioteca de verdad, contra un servidor que
acepta la conexión y no dice nada, que la cierra o que no está. Siempre es el mismo error, y enseguida."""
from __future__ import annotations

import errno
import http.server
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from storageweb.core import backends, slots
from storageweb.core.backends import UnreachableError
from storageweb.core.backends.base import TooSlowError
from storageweb.core.backends.smb import SMBBackend, SMBClient
from storageweb.core.storage import roots
from tests.helpers import L, S, add_user, api_token, basic_auth, signed_in

FAST = {"connect_seconds": 1, "query_seconds": 1, "read_seconds": 1, "write_seconds": 1}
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


@pytest.mark.parametrize("code", [errno.EBADF, errno.ENOTSOCK], ids=["linux", "windows"])
@pytest.mark.parametrize("when", ["register_session", "stat"])
def test_smb_hangs_up_just_before_writing(when, code, tmp_path):
    """La biblioteca cierra el socket en otro hilo, y al escribir en él el error cambia con el sistema."""
    def hangs_up(*_args, **_options):
        raise OSError(code, "closed")
    library = SimpleNamespace(**{"register_session": lambda *_args, **_options: None, "stat": hangs_up, when: hangs_up})
    where = location("smb", 445)
    nas = SMBBackend.create(SMBClient(library, where), where, "", tmp_path)
    with pytest.raises(UnreachableError):
        nas.stat("a.txt")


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
SILENCE = {"connect_seconds": 2, "read_seconds": 2, "write_seconds": 2, "total_seconds": 1}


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


# --------------------------------------------------------------------------- cada cosa, lo suyo

@pytest.fixture
def waited():
    """Como si este hilo atendiera una petición: hay alguien esperando."""
    slots.configure({"threads": 8, "slow_threads": 0, "listing_threads": 0})
    place = slots.begin(lambda: "ana")
    yield
    slots.end(place)


@pytest.mark.parametrize("kind", KINDS)
def test_who_opens_a_folder_waits_little_and_once(kind, server, tmp_path, waited):
    """Lo que se espera al leer y al guardar no cuenta, y a quien no contesta no se le repite la pregunta."""
    where = {**location(kind, server("mute")), "read_seconds": 9, "write_seconds": 9, "attempts": 3}
    backends.new_client(where)
    for run in (lambda b: b.stat("a.txt"), lambda b: b.listdir(""), lambda b: b.delete("a.txt")):
        started = time.monotonic()
        with pytest.raises(UnreachableError) as found:
            run(backends.backend_for(where, "", tmp_path))
        assert not isinstance(found.value, TooSlowError)
        assert time.monotonic() - started < 3.5


class Endless(http.server.BaseHTTPRequestHandler):
    """Un WebDAV, un S3 y un Azure con una carpeta que no se acaba nunca: contestan siempre, poco a poco."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def _page(self, body: str):
        time.sleep(0.2)
        self.send_response(200)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if "/cuenta/" in self.path:
            self._page('<?xml version="1.0"?><EnumerationResults><Blobs/><NextMarker>otra</NextMarker>'
                       "</EnumerationResults>")
        else:
            self._page("<ListBucketResult><IsTruncated>true</IsTruncated><NextContinuationToken>otra"
                       "</NextContinuationToken></ListBucketResult>")

    def do_PROPFIND(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(207)
        self.send_header("Content-Length", str(10**9))
        self.end_headers()
        try:
            while True:
                self.wfile.write(b" " * 100)
                time.sleep(0.1)
        except OSError:
            self.close_connection = True


@pytest.fixture
def http_server():
    """``http_server(clase)``: su puerto."""
    made = []

    def start(handler) -> int:
        found = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        found.daemon_threads = True
        threading.Thread(target=found.serve_forever, daemon=True).start()
        made.append(found)
        return found.server_address[1]
    yield start
    for each in made:
        each.shutdown()
        each.server_close()
    backends.clear_cache()


@pytest.mark.parametrize("kind", ["webdav", "s3", "azure"])
def test_a_query_that_never_ends_is_left(kind, http_server, tmp_path, waited):
    """Va contestando, así que no es silencio: la corta el máximo de la consulta, y no cuenta como no responder."""
    where = {**location(kind, http_server(Endless)), "query_seconds": 5, "total_seconds": 1, "cut_after": 1}
    backend = backends.backend_for(where, "", tmp_path)
    for _again in range(2):
        started = time.monotonic()
        with pytest.raises(TooSlowError) as found:
            backend.listdir("")
        assert 0.9 < time.monotonic() - started < 3
        assert found.value.status == 503 and "NAS" in found.value.message and found.value.detail
    assert backend.gate.cut_at is None


class Forgetful(http.server.BaseHTTPRequestHandler):
    """Un S3 y un Azure que a las primeras peticiones (``server.bad``) contestan mal o, si es guardar, nada."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_HEAD(self):
        self.server.asked += 1
        self.send_response(503 if self.server.asked <= self.server.bad else 200)
        self.send_header("Content-Length", "0")
        self.send_header("Last-Modified", "Tue, 29 Feb 2000 00:00:00 GMT")
        self.end_headers()

    def do_PUT(self):
        self.server.asked += 1
        if self.headers.get("Expect"):
            self.send_response_only(100)
            self.end_headers()
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.server.asked <= self.server.bad:
            self.close_connection = True
            time.sleep(3)
            return
        self.send_response(201)
        for name, value in {"Content-Length": "0", "ETag": '"1"', "Last-Modified": "Tue, 29 Feb 2000 00:00:00 GMT",
                            "x-ms-request-server-encrypted": "true"}.items():
            self.send_header(name, value)
        self.end_headers()


@pytest.fixture
def forgetful():
    found = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Forgetful)
    found.daemon_threads = True
    found.asked = found.bad = 0
    threading.Thread(target=found.serve_forever, daemon=True).start()
    yield found
    found.shutdown()
    found.server_close()
    backends.clear_cache()


@pytest.mark.parametrize("kind", ["s3", "azure"])
def test_how_many_times_a_request_that_fails_is_tried(kind, forgetful, tmp_path):
    where = location(kind, forgetful.server_address[1])
    forgetful.bad = 2
    assert backends.backend_for({**where, "attempts": 3}, "", tmp_path).stat("a.txt") is not None
    assert forgetful.asked == 3
    forgetful.asked = 0
    with pytest.raises(backends.BackendError):
        backends.backend_for({**where, "attempts": 1}, "", tmp_path).stat("a.txt")
    assert forgetful.asked == 1


@pytest.mark.parametrize("kind", ["s3", "azure"])
def test_what_is_lost_when_saving_is_sent_again(kind, forgetful, tmp_path):
    """Una parte que no llega no estropea una subida larga."""
    local = tmp_path / "nuevo.txt"
    local.write_text("hola")
    forgetful.bad = 1
    backends.backend_for(location(kind, forgetful.server_address[1]), "", tmp_path).store(local, "a.txt")
    assert forgetful.asked == 2 and not local.exists()
