"""Dos ubicaciones del mismo servidor con personas distintas no comparten nada: ni la conexión, ni la sesión, ni la
contraseña, tampoco a la vez ni al volver a conectar. Lo mismo en los seis tipos, con su biblioteca de verdad y un
servidor de mentira que apunta quién pregunta cada cosa. SMB, sin servidor: con lo que recibe su biblioteca
(``test_smb_isolation.py`` mira lo suyo con más detalle)."""
from __future__ import annotations

import re
import socketserver
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from storageweb.core import backends
from storageweb.core.backends import BackendError, UnreachableError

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
            if path.startswith("slow"):
                seen.let_go.wait(10)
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


# --------------------------------------------------------------------------- una conexión para todos, y se cae

@pytest.fixture
def sftp(tmp_path):
    seen = Seen()
    server = serve(_sftp(seen), seen)
    backends.clear_cache()
    location = {**location_of("sftp", server.server_address[1], "ana"), "at_once": 8, "cut_after": 3}
    yield backends.backend_for(location, "", tmp_path), seen
    seen.let_go.set()
    backends.clear_cache()
    server.shutdown()
    server.server_close()


def test_a_healthy_server_is_not_left_alone_for_one_lost_connection(sftp):
    backend, seen = sftp

    def lose(number: int) -> None:
        with pytest.raises(UnreachableError):
            backend.stat(f"slow-{number}")
    with ThreadPoolExecutor(4) as pool:
        waiting = [pool.submit(lose, number) for number in range(4)]
        until = time.monotonic() + 10
        while len(seen.asked) < 4 and time.monotonic() < until:
            time.sleep(0.01)
        assert len(seen.asked) == 4 and seen.opened == 1
        seen.drop()
        for each in waiting:
            each.result(10)
    assert backend.gate.cut_at is None
    assert backend.stat("a.txt").size == 1 and seen.opened == 2


def test_after_losing_the_connection_the_next_question_opens_another(sftp, monkeypatch):
    """paramiko avisa a quien espera antes de dar la conexión por perdida; aquí, bastante antes."""
    import paramiko
    backend, seen = sftp
    unlink = paramiko.Channel._unlink

    def slowly(channel):
        unlink(channel)
        time.sleep(0.3)
    monkeypatch.setattr(paramiko.Channel, "_unlink", slowly)
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(lambda: (pytest.raises(UnreachableError, backend.stat, "slow"), backend.stat("a.txt")))
        until = time.monotonic() + 10
        while not seen.asked and time.monotonic() < until:
            time.sleep(0.01)
        seen.drop()
        assert waiting.result(10)[1].size == 1 and seen.opened == 2
