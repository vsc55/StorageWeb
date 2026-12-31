"""Las conexiones con la base de datos se quedan abiertas entre peticiones (``db/pool.py``): ninguna petición recibe lo
que otra dejó sin acabar, ni sigue leyendo una base de datos que ya no es la de ahora."""
from __future__ import annotations

import threading

import pytest

from storageweb.db import connect, now_iso, pool
from storageweb.web import transfers
from storageweb.web.context import get_db
from tests.helpers import signed_in
from tests.other_engine import only_sqlite


@pytest.fixture
def opened(app, monkeypatch):
    """Las conexiones que se abren desde ahora."""
    found = []
    monkeypatch.setattr(pool, "connect", lambda *args, **kw: found.append(connect(*args, **kw)) or found[-1])
    app.extensions["storageweb.db_pool"].clear()
    return found


def _set(conn, value: str) -> None:
    conn.execute("INSERT INTO state (key, value, updated_at) VALUES ('probe', ?, ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (value, now_iso()))


def _get(conn) -> str | None:
    row = conn.execute("SELECT value FROM state WHERE key = 'probe'").fetchone()
    return row["value"] if row else None


def test_the_requests_share_the_connection(app, client, opened):
    for _i in range(5):
        assert client.get("/login").status_code == 200
    assert len(opened) == 1


def test_what_was_not_confirmed_is_undone(app, opened):
    with app.app_context():
        _set(get_db(), "half")
        assert get_db().in_transaction
    with app.app_context():
        assert get_db() is opened[0] and not get_db().in_transaction
        assert _get(get_db()) is None


@only_sqlite
def test_a_query_left_halfway_does_not_freeze_the_data(app, opened):
    """Con una consulta a medias, SQLite sigue enseñando los datos de cuando empezó."""
    with app.app_context():
        halfway = get_db().execute("SELECT name FROM sqlite_master")
        halfway.fetchone()
        get_db()
    other = connect(app.config["SW"]["database"])
    _set(other, "new")
    other.commit()
    other.close()
    with app.app_context():
        assert get_db() is not opened[0] and _get(get_db()) == "new"
    del halfway


@pytest.mark.parametrize("path", ["/zip/home/", "/download/home/a.bin"])
def test_a_download_does_not_keep_it(app, home, monkeypatch, path):
    """Ni mientras se envía ni después de mirar si puede seguir: la que se coge para eso vuelve enseguida."""
    client, _token = signed_in(app, "ana")
    (home / "a.bin").write_bytes(b"x" * 300_000)
    monkeypatch.setattr(transfers, "CHECK_SECONDS", 0)
    waiting = app.extensions["storageweb.db_pool"]._idle
    sent = client.get(path, buffered=False)
    assert sent.status_code == 200, path
    parts = sent.iter_encoded()
    for _part in range(2):
        assert next(parts) and len(waiting) == 1
    sent.close()


def test_two_at_once_do_not_share_it(app, opened):
    both, seen = threading.Barrier(2, timeout=30), []

    def request() -> None:
        with app.app_context():
            seen.append(get_db())
            both.wait()
    threads = [threading.Thread(target=request) for _i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(map(id, seen))) == 2


def test_only_so_many_wait(app):
    connections = pool.Pool(app.config["SW"]["database"], 2)
    taken = [connections.take() for _i in range(4)]
    for conn in taken:
        connections.give_back(conn)
    assert len(connections._idle) == 2
    connections.clear()


def test_after_emptying_it_none_comes_back(app, opened):
    """Al restaurar una copia: tampoco las que estaban en uso."""
    connections = app.extensions["storageweb.db_pool"]
    with app.app_context():
        get_db()
        connections.clear()
    with app.app_context():
        assert get_db() is opened[1]


@only_sqlite
def test_another_file_in_its_place(app, tmp_path):
    """Alguien pone otra base de datos con el servidor en marcha: la conexión de antes seguiría en el archivo viejo.
    (Aquí cambia la ruta y no el archivo: Windows no deja sustituir uno abierto)."""
    connections = pool.Pool(app.config["SW"]["database"], 2)
    connections.give_back(connections.take())
    copy = connect(str(tmp_path / "copy.db"))
    with app.app_context():
        get_db().backup(copy)
    _set(copy, "copied")
    copy.commit()
    copy.close()
    connections.path = str(tmp_path / "copy.db")
    conn = connections.take()
    assert _get(conn) == "copied"
    conn.close()
