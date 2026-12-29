"""Cada ubicación SMB, con su conexión y sus datos (``core/backends/smb.SMBClient``): con la biblioteca de verdad y una
red de mentira, que apunta con qué se conecta y con qué sesión va cada operación."""
from __future__ import annotations

import threading
import time

import pytest

from storageweb.core import backends

pool = pytest.importorskip("smbclient._pool")

ONE = {"uid": "one", "label": "Uno", "type": "smb", "host": "nas", "share": "files", "port": 445, "path": "",
       "username": "D\\one", "password": "secret-1", "encrypt": True}
TWO = {**ONE, "uid": "two", "username": "D\\two", "password": "secret-2"}


class Network:
    """Lo que ha pasado por la red: las conexiones abiertas y, de cada operación, con qué usuario y a qué puerto."""

    def __init__(self):
        self.connections, self.logins, self.operations = [], [], []


@pytest.fixture
def network(monkeypatch):
    seen = Network()

    class Transport:
        connected = True

    class Connection:
        def __init__(self, _guid, server, port, require_signing=True):
            self.server, self.port, self.session_table, self.transport = server, port, {}, Transport()

        def connect(self, timeout=None):
            time.sleep(.01)                  # un hueco: así, dos a la vez se cruzan si nadie lo evita
            seen.connections.append(self)

        def disconnect(self, close=True):
            self.transport = type("Closed", (), {"connected": False})

    class Session:
        def __init__(self, connection, username=None, password=None, require_encryption=True, auth_protocol=None):
            self.connection, self.username, self.password = connection, username, password
            self.encrypt_data, self.tree_connect_table = True, {}

        def connect(self):
            seen.logins.append((self.username, self.password, self.connection.port))
            self.connection.session_table[len(self.connection.session_table)] = self

    class Tree:
        def __init__(self, session, _name):
            seen.operations.append((session.username, session.connection.port))
            raise OSError(2, "No existe")      # hasta aquí llega lo que se mira

    monkeypatch.setattr(pool, "Connection", Connection)
    monkeypatch.setattr(pool, "Session", Session)
    monkeypatch.setattr(pool, "TreeConnect", Tree)
    monkeypatch.setattr(pool, "_SMB_CONNECTIONS", {})
    backends.clear_cache()
    yield seen
    assert pool._SMB_CONNECTIONS == {}         # nada va por la lista común de la biblioteca
    backends.clear_cache()


def ask(location: dict, tmp_path) -> None:
    assert backends.backend_for(location, "", tmp_path).stat("a.txt") is None


def test_two_locations_of_one_server_share_nothing(network, tmp_path):
    for location in (ONE, TWO, ONE, TWO):
        ask(location, tmp_path)
    assert network.operations == [("D\\one", 445), ("D\\two", 445)] * 2
    assert len(network.connections) == 2
    assert network.logins == [("D\\one", "secret-1", 445), ("D\\two", "secret-2", 445)]


def test_a_lost_connection_is_opened_again_with_the_same_data(network, tmp_path):
    ask(ONE, tmp_path)
    ask(TWO, tmp_path)
    for connection in network.connections:
        connection.disconnect()
    ask(TWO, tmp_path)
    ask(ONE, tmp_path)
    assert network.operations[2:] == [("D\\two", 445), ("D\\one", 445)]
    assert network.logins[2:] == [("D\\two", "secret-2", 445), ("D\\one", "secret-1", 445)]


def test_the_port_of_the_location_is_used_in_every_operation(network, tmp_path):
    ask({**ONE, "port": 1445}, tmp_path)
    assert network.operations == [("D\\one", 1445)] and [c.port for c in network.connections] == [1445]


def test_a_server_that_requires_encryption_is_not_told_otherwise(network, tmp_path):
    ask({**ONE, "encrypt": False}, tmp_path)
    ask({**ONE, "encrypt": False}, tmp_path)          # la sesión ya va cifrada: seguir con ella no falla
    assert network.operations == [("D\\one", 445)] * 2


def test_operations_at_once_open_a_single_connection(network, tmp_path):
    backend = backends.backend_for(ONE, "", tmp_path)
    backend.stat("a.txt")
    network.connections[0].disconnect()
    threads = [threading.Thread(target=backend.stat, args=("a.txt",)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(network.operations) == 9 and len(network.connections) == 2


def test_a_draft_is_closed_without_touching_the_saved_one(network, tmp_path):
    ask(ONE, tmp_path)
    draft = backends.new_client(dict(ONE))
    draft.connect()
    backends.close_client(draft)
    assert [c.transport.connected for c in network.connections] == [True, False]


def test_a_failure_to_reconnect_is_a_storage_error(network, tmp_path, monkeypatch):
    backend = backends.backend_for(ONE, "", tmp_path)
    backend.stat("a.txt")
    network.connections[0].disconnect()

    def refuse(self, timeout=None):
        raise ValueError("Failed to connect to 'nas:445'")
    monkeypatch.setattr(pool.Connection, "connect", refuse)
    with pytest.raises(backends.BackendError, match="Failed to connect"):
        backend.stat("a.txt")


def test_a_location_that_does_not_answer_does_not_hold_the_others(monkeypatch, tmp_path):
    waiting, release = threading.Event(), threading.Event()

    def hang(_location):
        waiting.set()
        release.wait(10)
        return object()
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", hang)
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "ftp", lambda _location: object())
    backends.clear_cache()
    stuck = threading.Thread(target=backends._client, args=(ONE,))
    stuck.start()
    try:
        assert waiting.wait(5)
        started = time.monotonic()
        backends._client({"uid": "ftp", "type": "ftp", "host": "h"})
        assert time.monotonic() - started < 1
    finally:
        release.set()
        stuck.join()
        backends.clear_cache()
