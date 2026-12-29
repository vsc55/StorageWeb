"""Dos ubicaciones del mismo servidor con personas distintas no comparten nada: ni la conexión, ni la sesión, ni la
contraseña, tampoco a la vez ni al volver a conectar. Lo mismo en los seis tipos, con su biblioteca de verdad y un
servidor de mentira que apunta quién pregunta cada cosa. SMB, sin servidor: con lo que recibe su biblioteca
(``test_smb_isolation.py`` mira lo suyo con más detalle)."""
from __future__ import annotations

import re
import socketserver
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import backends
from storageweb.core.backends import BackendError

from tests.remote_servers import PEOPLE, Seen, ftp_handler, http_handler, location_of, serve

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

@pytest.fixture(params=["ftp", "sftp", "webdav", "smb", "s3", "azure"])
def same_server(request, monkeypatch, tmp_path):
    """``ask(who, number)``: pregunta por un archivo de ``<who>-<number>`` en la ubicación de ``who``; las dos, del
    mismo servidor."""
    kind, seen, server = request.param, Seen(), None
    if kind == "smb":
        _smb(seen, monkeypatch)
    else:
        server = serve({"ftp": ftp_handler, "sftp": _sftp}.get(kind, http_handler)(seen), seen)
    port = server.server_address[1] if server else 445
    backends.clear_cache()

    def ask(who: str, number: int) -> None:
        for attempt in (1, 0):
            try:
                backend = backends.backend_for(location_of(kind, port, who), "", tmp_path)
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
