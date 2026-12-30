"""PostgreSQL (ADR 0026): su dirección, sus consultas y la conexión, que se usa como la de SQLite. Lo que necesita un
servidor se prueba con ``STORAGEWEB_TEST_DATABASE`` (``tests/other_engine.py``)."""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest

from storageweb import databases, metrics
from storageweb.core.backups import archive
from storageweb.db import connect, copies, migrate
from storageweb.db.connection import BusyDatabaseError, has_table, init_db, schema_version, table_names, write_lock
from storageweb.db.repositories import favorites, users
from storageweb.db.sql import among, by_index, day_of, folded_like, for_engine, in_network_sql, not_by_index
from storageweb.db.types import DatabaseError, IntegrityError
from storageweb.settings import ConfigError, load_config
from storageweb.settings.runtime import prepare_database
from tests import other_engine

URL = "postgresql://ana@bd.example.com/storageweb"


# --------------------------------------------------------------------------- la dirección

def test_another_computer_is_always_reached_with_its_certificate_checked():
    found = databases.Server(URL, "secret").options
    assert found == {"host": "bd.example.com", "user": "ana", "dbname": "storageweb", "password": "secret",
                     "sslmode": "verify-full", "sslrootcert": "system"}
    assert databases.Server(URL + "?sslrootcert=/ca.pem").options["sslrootcert"] == "/ca.pem"
    plain = databases.Server(URL + "?sslmode=disable").options
    assert plain["sslmode"] == "disable" and "sslrootcert" not in plain
    for here in ("postgresql://ana@localhost/x", "postgresql://ana@127.0.0.1:5433/x", "postgresql:///x?host=/run/pg"):
        assert "sslmode" not in databases.Server(here).options, here


def test_the_authorities_of_the_system_are_given_in_a_file(tmp_path):
    """La biblioteca trae su propio OpenSSL, que no sabe dónde están las del sistema."""
    found = Path(databases.Server(URL, folder=str(tmp_path)).options["sslrootcert"])
    assert "BEGIN CERTIFICATE" in found.read_text(encoding="utf-8")
    written = found.stat().st_mtime_ns
    assert Path(databases.Server(URL, folder=str(tmp_path)).options["sslrootcert"]).stat().st_mtime_ns == written
    assert (found.parent == tmp_path) == (os.name == "nt")
    ours = databases.Server(URL + "?sslrootcert=/ca.pem", folder=str(tmp_path)).options
    assert ours["sslrootcert"] == "/ca.pem"


def test_the_password_is_not_in_the_settings(write_config):
    path = write_config({"database": URL, "database_password": "secret-1"})
    cfg = load_config(str(path))
    assert cfg["database"] == URL and "secret-1" not in repr(cfg)
    assert databases.server_of(URL).password == "secret-1" and "secret-1" not in repr(databases.server_of(URL))
    assert databases.file_beside(URL).startswith(cfg["data_dir"])
    for wrong in ("postgresql://ana:clave@bd.example.com/x", URL + "?password=clave", "oracle://bd/x"):
        with pytest.raises(ConfigError) as error:
            load_config(str(write_config({"database": wrong})))
        assert error.value.field == "database" and "clave" not in str(error.value)


# --------------------------------------------------------------------------- las consultas

def test_each_piece_has_its_form():
    sql = f"SELECT {day_of('at')} FROM audit_log {by_index('idx_a')} WHERE {not_by_index('ip')} = ? AND +id > 0"
    assert for_engine("postgresql", sql) == (
        "SELECT to_char(CAST(at AS timestamptz) AT TIME ZONE 'UTC' + CAST(? AS interval), 'YYYY-MM-DD') "
        "FROM audit_log  WHERE ip = ? AND +id > 0")
    for piece in (among("user_id", [1])[0], folded_like("COALESCE(label, '')"), in_network_sql("ip", "10.0.0.0/8")[0],
                  in_network_sql("ip", "10.1.0.0/20")[0], in_network_sql("ip", "2001:db8::/32")[0]):
        mine = for_engine("postgresql", piece)
        assert mine.count("?") == piece.count("?") and mine != piece
        assert not any(word in mine for word in ("json_each", "BLOB", "sw_in_net", "GLOB")), mine


# --------------------------------------------------------------------------- con un servidor

@pytest.fixture
def server(tmp_path):
    if not other_engine.URL:
        pytest.skip("sin un servidor (STORAGEWEB_TEST_DATABASE)")
    made = other_engine.new_database()
    databases.configure(made["database"], made["database_password"], str(tmp_path))
    conn = connect(made["database"])
    migrate(conn)
    yield conn
    conn.close()


def _user(conn, name: str) -> int:
    return users.create(conn, username=name, source="local")


def test_a_row_is_like_the_ones_of_sqlite(server):
    row = server.execute("SELECT 1 AS one, 'x' AS two, 2 > 1 AS yes, SUM(n) AS total "
                         "FROM (VALUES (1), (2)) v(n)").fetchone()
    assert (row["one"], row[1], row[-1], list(row), len(row)) == (1, "x", 3, [1, "x", 1, 3], 4)
    assert dict(row) == {"one": 1, "two": "x", "yes": 1, "total": 3} and type(row["yes"]) is type(row["total"]) is int
    with pytest.raises(IndexError):
        row["none"]
    assert server.execute("SELECT 'a?b%' AS t WHERE 'x' = :name", {"name": "x"}).fetchone()["t"] == "a?b%"


def test_only_writing_opens_a_transaction(server):
    server.execute("SELECT * FROM users").fetchall()
    assert not server.in_transaction
    server.execute("INSERT INTO state (key, value, updated_at) VALUES ('a', '1', '2026')")
    assert server.in_transaction
    server.rollback()
    assert server.execute("SELECT COUNT(*) FROM state WHERE key = 'a'").fetchone()[0] == 0


def test_after_an_error_nothing_is_said_to_be_saved(server):
    """Si la orden que falla era la primera, la conexión sigue sirviendo. Si había algo antes, no se guarda y se ve."""
    ana = _user(server, "ana")
    server.commit()
    with pytest.raises(IntegrityError):
        server.execute("INSERT INTO users (username, source, uid) VALUES ('ANA', 'local', 'x')")
    assert not server.in_transaction
    server.execute("INSERT INTO favorites (user_id, root_key, rel) VALUES (?, 'home', 'a')", (ana,))
    with pytest.raises(IntegrityError):
        server.execute("INSERT INTO favorites (user_id, root_key, rel) VALUES (999, 'home', 'a')")
    with pytest.raises(DatabaseError):
        server.commit()
    assert favorites.list_for_user(server, ana) == []


def test_a_lock_stops_only_who_asks_for_the_same(server):
    other = connect(server.db_path)
    order, inside = [], threading.Event()
    metrics.clear_cache()

    def second() -> None:
        inside.wait(10)
        with write_lock(other, "accounts"):
            order.append("second")
    waiting = threading.Thread(target=second)
    waiting.start()
    third = connect(server.db_path)
    with write_lock(server, "accounts"):
        inside.set()
        waiting.join(0.3)
        with write_lock(third, "tokens"):
            order.append("tokens")
        order.append("first")
    waiting.join(10)
    made = other_engine.new_database()
    databases.configure(made["database"], made["database_password"], databases.server_of(server.db_path).folder)
    neighbour = connect(made["database"])            # otro StorageWeb, en otro esquema de la misma base
    neighbour._send("SET lock_timeout = 100")
    with write_lock(server, "accounts"), write_lock(neighbour, "accounts"):
        pass
    neighbour.close()
    assert order == ["tokens", "first", "second"]
    assert metrics.total("storageweb_db_wait_seconds_count") == 5
    assert 0.2 < metrics.total("storageweb_db_wait_seconds_sum") < 5
    third._send("SET lock_timeout = 100")
    with write_lock(server, "accounts"), pytest.raises(BusyDatabaseError):
        with write_lock(third, "accounts"):
            pass
    assert not third.in_transaction
    other.close()
    third.close()


def test_two_processes_that_start_at_once_migrate_once(tmp_path):
    if not other_engine.URL:
        pytest.skip("sin un servidor (STORAGEWEB_TEST_DATABASE)")
    made = other_engine.new_database()
    databases.configure(made["database"], made["database_password"], str(tmp_path))
    done: list[list[int]] = []
    starting = [threading.Thread(target=lambda: done.append(init_db(made["database"]))) for _ in range(4)]
    for each in starting:
        each.start()
    for each in starting:
        each.join(60)
    assert sorted(map(len, done))[:3] == [0, 0, 0] and len(done) == 4 and max(map(len, done)) > 0


def _everything(conn) -> dict[str, list]:
    return {name: sorted(map(tuple, conn.execute(f"SELECT * FROM {name}")), key=repr) for name in table_names(conn)}


def test_a_copy_goes_to_a_file_and_comes_back(server, tmp_path):
    """La copia de un servidor es un archivo de SQLite: se puede restaurar en los dos. Con lo que vuelve se sigue
    trabajando: los ``id`` nuevos no repiten los que había."""
    ana = _user(server, "Ana")
    favorites.add(server, ana, "home", "Año/informe.pdf", False)
    server.execute("INSERT INTO trash_items (uid, root_key, location_uid, base, rel, name, size, deleted_at) "
                   "VALUES ('t', 'home', 'l', 'ana', 'a', 'a', 7, '2026')")
    server.commit()
    path = tmp_path / "copy.db"
    assert copies.copy(server.db_path, path) == schema_version(server) and copies.is_healthy(path)
    lite = connect(str(path))
    assert table_names(lite) == table_names(server) and has_table(server, "users") and not has_table(server, "x")
    everything = _everything(lite)
    lite.close()
    assert everything["trash_usage"] and len(everything["favorites"]) == 1
    _user(server, "luis")
    server.execute("DELETE FROM favorites")
    server.commit()
    copies.overwrite(path, server.db_path)
    assert _everything(server) == everything
    assert _user(server, "eva") > ana


def test_a_backup_made_with_one_engine_is_restored_in_the_other(write_config, tmp_path):
    """De SQLite al servidor y vuelta, con las órdenes de siempre. Lo que ya se ha usado no se cambia sin ``force``."""
    if not other_engine.URL:
        pytest.skip("sin un servidor (STORAGEWEB_TEST_DATABASE)")
    lite = load_config(str(write_config({"database": "here.db"})))
    init_db(lite["database"])
    conn = connect(lite["database"])
    ana = _user(conn, "Ana")
    favorites.add(conn, ana, "home", "Año/informe.pdf", False)
    conn.commit()
    conn.close()
    remote = load_config(str(write_config()))
    assert databases.engine_of(remote["database"]) == databases.POSTGRESQL
    archive.restore(remote, archive.create(lite, tmp_path / "from-lite"))
    conn = connect(remote["database"])
    assert [row["username"] for row in users.list_all(conn)] == ["Ana"] and len(favorites.list_for_user(conn, ana)) == 1
    _user(conn, "luis")
    conn.commit()
    conn.close()
    back = archive.create(remote, tmp_path / "from-server")
    with pytest.raises(archive.BackupError):
        archive.restore(remote, back)
    with pytest.raises(archive.BackupError):
        archive.restore(lite, back)
    archive.restore(lite, back, force=True)
    conn = connect(lite["database"])
    assert sorted(row["username"] for row in users.list_all(conn)) == ["Ana", "luis"]
    conn.close()


def test_without_its_library_it_says_what_to_install(write_config, monkeypatch):
    monkeypatch.setitem(sys.modules, "psycopg", None)
    for name in ("storageweb.db.postgresql", "storageweb.db.transfer"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.delattr("storageweb.db.postgresql", raising=False)
    cfg = load_config(str(write_config({"database": URL})))
    with pytest.raises(ConfigError, match=r"storageweb\[postgresql\]"):
        prepare_database(cfg)


def test_a_closed_connection_is_not_reused(server):
    from storageweb.db.pool import Pool
    pool = Pool(server.db_path, 2)
    conn = pool.take()
    pool.give_back(conn)
    assert pool.take() is conn
    pool.give_back(conn)
    server.execute("SELECT pg_terminate_backend(?)", (conn._raw.info.backend_pid,))
    for _ in range(50):
        if not conn.is_alive():
            break
        threading.Event().wait(0.05)
    again = pool.take()
    assert again is not conn and again.execute("SELECT 1").fetchone()[0] == 1
    again.close()
