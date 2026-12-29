"""Dos ubicaciones del mismo servidor con personas distintas no comparten nada: ni la conexión, ni la sesión, ni la
contraseña, tampoco a la vez ni al volver a conectar. Lo mismo en los seis tipos, con su biblioteca de verdad y un
servidor de mentira que apunta quién pregunta cada cosa. SMB, sin servidor: con lo que recibe su biblioteca
(``test_smb_isolation.py`` mira lo suyo con más detalle)."""
from __future__ import annotations

import base64
import http.server
import re
import socket
import socketserver
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import backends
from storageweb.core.backends import BackendError

PEOPLE = {"ana": "clave-de-ana", "luis": "clave-de-luis"}


class Seen:
    """Quién ha preguntado y cuántas conexiones ha abierto cada uno. :meth:`drop`: el servidor las cierra todas."""

    def __init__(self):
        self.asked: list[tuple[str, str]] = []          # (quién, qué)
        self.logins: list[tuple[str, str]] = []
        self.open: list[socket.socket] = []

    def drop(self) -> None:
        for sock in self.open:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.open.clear()


def _start(handler: type, seen: Seen) -> socketserver.ThreadingTCPServer:
    class Server(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def process_request(self, request, client_address):
            seen.open.append(request)
            super().process_request(request, client_address)

        def handle_error(self, _request, _client_address):
            pass                                        # se cortan a propósito
    server = Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --------------------------------------------------------------------------- WebDAV, S3 y Azure

def _http(seen: Seen) -> type:
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args):
            pass

        def _who(self) -> str:
            said = self.headers.get("Authorization") or ""
            if said.startswith("Basic "):
                name, _sep, password = base64.b64decode(said[6:]).decode().partition(":")
                seen.logins.append((name, password))
                return name
            found = re.search(r"Credential=(\w+)/|SharedKey (\w+):", said)
            return (found[1] or found[2]) if found else ""

        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.asked.append((self._who(), self.path))
            body = b""
            status = 200
            if self.command == "PROPFIND":
                status, body = 207, (f'<d:multistatus xmlns:d="DAV:"><d:response><d:href>{self.path}</d:href>'
                                     "<d:propstat><d:prop><d:getcontentlength>1</d:getcontentlength></d:prop>"
                                     "</d:propstat></d:response></d:multistatus>").encode()
            self.send_response(status)
            for name, value in {"ETag": '"1"', "Last-Modified": "Tue, 29 Feb 2000 00:00:00 GMT",
                                "x-ms-blob-type": "BlockBlob", "Content-Length": str(len(body) or 1)}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
        do_PROPFIND = do_HEAD = _answer
    return Handler


# --------------------------------------------------------------------------- FTP

def _ftp(seen: Seen) -> type:
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            name, data = "", None

            def say(text: str) -> None:
                self.wfile.write((text + "\r\n").encode())
            say("220 listo")
            for line in self.rfile:
                command, _sep, value = line.decode().strip().partition(" ")
                if command == "USER":
                    name = value
                    say("331 contraseña")
                elif command == "PASS":
                    seen.logins.append((name, value))
                    say("230 dentro")
                elif command == "PASV":
                    data = socket.create_server(("127.0.0.1", 0))
                    port = data.getsockname()[1]
                    say(f"227 aquí (127,0,0,1,{port >> 8},{port & 255})")
                elif command == "MLSD":
                    seen.asked.append((name, value))
                    say("150 va")
                    conn, _addr = data.accept()
                    conn.sendall(b"type=file;size=1;modify=20000229000000; a.txt\r\n")
                    conn.close()
                    data.close()
                    say("226 ya")
                elif command == "QUIT":
                    say("221 adiós")
                    return
                else:
                    say("200 bien")
    return Handler


# --------------------------------------------------------------------------- SFTP

def _sftp(seen: Seen) -> type:
    paramiko = pytest.importorskip("paramiko")
    key = paramiko.RSAKey.generate(2048)

    class Doors(paramiko.ServerInterface):
        name = ""

        def check_auth_password(self, username, password):
            seen.logins.append((username, password))
            self.name = username
            return paramiko.AUTH_SUCCESSFUL

        def get_allowed_auths(self, _username):
            return "password"

        def check_channel_request(self, _kind, _channel):
            return paramiko.OPEN_SUCCEEDED

    class Files(paramiko.SFTPServerInterface):
        def __init__(self, server, *args, **kwargs):
            super().__init__(server, *args, **kwargs)
            self.server = server

        def stat(self, path):
            seen.asked.append((self.server.name, path))
            found = paramiko.SFTPAttributes()
            found.st_mode, found.st_size, found.st_mtime = 0o100644, 1, 951_782_400
            return found
        lstat = stat

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            transport = paramiko.Transport(self.request)
            transport.add_server_key(key)
            transport.set_subsystem_handler("sftp", paramiko.SFTPServer, Files)
            transport.start_server(server=Doors())
            transport.join()
    return Handler


# --------------------------------------------------------------------------- SMB

def _smb(seen: Seen, monkeypatch) -> None:
    import smbclient
    from types import SimpleNamespace

    def register_session(_host, username=None, password=None, connection_cache=None, **_kwargs):
        if username not in connection_cache:
            seen.logins.append((username, password))
            connection_cache[username] = SimpleNamespace(transport=SimpleNamespace(close=lambda: None))
            assert len(connection_cache) == 1             # en la lista de una ubicación solo está ella

    def stat(path, username=None, password=None, connection_cache=None, **_kwargs):
        assert password == PEOPLE[username] and list(connection_cache) == [username]
        seen.asked.append((username, path))
        return SimpleNamespace(st_mode=0o100644, st_size=1, st_mtime=951_782_400)
    monkeypatch.setattr(smbclient, "register_session", register_session)
    monkeypatch.setattr(smbclient, "stat", stat)


# --------------------------------------------------------------------------- lo mismo para todos

def _location(kind: str, port: int, who: str) -> dict:
    password = PEOPLE[who]
    own = {"ftp": {"host": "127.0.0.1", "port": port, "tls": False, "username": who, "password": password},
           "sftp": {"host": "127.0.0.1", "port": port, "username": who, "password": password},
           "webdav": {"url": f"http://127.0.0.1:{port}/dav/", "username": who, "password": password},
           "smb": {"host": "127.0.0.1", "port": port, "share": "datos", "username": who, "password": password},
           "s3": {"bucket": "datos", "endpoint_url": f"http://127.0.0.1:{port}", "region": "x", "access_key": who,
                  "secret_key": password, "path_style": True},
           "azure": {"account": who, "container": "datos", "endpoint_url": f"http://127.0.0.1:{port}/cuenta",
                     "account_key": base64.b64encode(password.encode()).decode()}}[kind]
    return {"uid": f"{kind}-{who}", "label": f"De {who}", "type": kind, "connect_seconds": 5, "timeout_seconds": 5, **own}


@pytest.fixture(params=["ftp", "sftp", "webdav", "smb", "s3", "azure"])
def same_server(request, monkeypatch, tmp_path):
    """``ask(who, number)``: pregunta por un archivo de ``<who>-<number>`` en la ubicación de ``who``; las dos, del mismo
    servidor."""
    kind, seen, server = request.param, Seen(), None
    if kind == "smb":
        _smb(seen, monkeypatch)
    else:
        server = _start({"ftp": _ftp, "sftp": _sftp}.get(kind, _http)(seen), seen)
    port = server.server_address[1] if server else 445
    backends.clear_cache()

    def ask(who: str, number: int) -> None:
        for attempt in (1, 0):
            try:
                backend = backends.backend_for(_location(kind, port, who), "", tmp_path)
                assert backend.stat(f"{who}-{number}/a.txt").size == 1
                return
            except BackendError:                         # la primera tras un corte puede fallar: la siguiente, no
                if not attempt:
                    raise
    yield ask, seen
    backends.clear_cache()
    if server:
        server.shutdown()
        server.server_close()


def _mine(asked: list[tuple[str, str]]) -> set[tuple[str, str]]:
    """De quién es cada cosa preguntada (``ana-3/a.txt``) y quién la pidió."""
    return {(re.search(r"(ana|luis)-\d", path)[1], who) for who, path in asked}


def test_each_one_with_its_own(same_server):
    ask, seen = same_server
    for number, who in enumerate(("ana", "luis", "ana", "luis")):
        ask(who, number)
    assert _mine(seen.asked) == {("ana", "ana"), ("luis", "luis")}
    assert set(seen.logins) <= set(PEOPLE.items())


def test_also_at_once_and_after_losing_the_connection(same_server):
    ask, seen = same_server
    with ThreadPoolExecutor(8) as pool:
        for _round in range(3):
            list(pool.map(lambda number: ask("ana" if number % 2 else "luis", number), range(12)))
            seen.drop()
    assert _mine(seen.asked) == {("ana", "ana"), ("luis", "luis")}
    assert set(seen.logins) <= set(PEOPLE.items())
