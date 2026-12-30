"""Las conexiones con un servidor (``db/server.py``, ADR 0026), que se usan como la de SQLite. Con PostgreSQL, MySQL o
MariaDB, según ``STORAGEWEB_TEST_DATABASE`` (``tests/other_engine.py``)."""
from __future__ import annotations

import threading

import pytest

from storageweb import databases, metrics
from storageweb.core.backups import archive
from storageweb.db import connect, copies, migrate
from storageweb.db.connection import BusyDatabaseError, has_table, init_db, schema_version, table_names, write_lock
from storageweb.db.readonly import open_readonly, plan
from storageweb.db.repositories import favorites, login_failures, users
from storageweb.db.sql import contains, folded_like, in_network_sql
from storageweb.db.types import DatabaseError, IntegrityError
from storageweb.settings import load_config
from storageweb.text import fold
from tests import other_engine


@pytest.fixture
def server(tmp_path):
    if not other_engine.URL:
        pytest.skip("sin un servidor (STORAGEWEB_TEST_DATABASE)")
    made = other_engine.new_database(with_tables=True)
    databases.configure(made["database"], made["database_password"], str(tmp_path))
    conn = connect(made["database"])
    migrate(conn)
    yield conn
    conn.close()
    other_engine.give_back()


def _user(conn, name: str) -> int:
    return users.create(conn, username=name, source="local")


def test_a_row_is_like_the_ones_of_sqlite(server):
    row = server.execute("SELECT 1 AS one, 'x' AS two, 2 > 1 AS yes, SUM(n) AS total "
                         "FROM (SELECT 1 AS n UNION ALL SELECT 2) v").fetchone()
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
    if server.engine != databases.POSTGRESQL:            # como en SQLite: lo de antes sigue en pie
        server.commit()
        assert len(favorites.list_for_user(server, ana)) == 1
        return
    with pytest.raises(DatabaseError):
        server.commit()
    assert favorites.list_for_user(server, ana) == []


def _hurry(conn) -> None:
    """Espera lo menos posible a un bloqueo."""
    conn._send("SET lock_timeout = 100" if conn.engine == databases.POSTGRESQL else "SET innodb_lock_wait_timeout = 1")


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
    made = other_engine.new_database(with_tables=True)
    databases.configure(made["database"], made["database_password"], databases.server_of(server.db_path).folder)
    neighbour = connect(made["database"])            # otro StorageWeb, en otro esquema de la misma base
    migrate(neighbour)
    _hurry(neighbour)
    with write_lock(server, "accounts"), write_lock(neighbour, "accounts"):
        pass
    neighbour.close()
    assert order == ["tokens", "first", "second"]
    assert metrics.total("storageweb_db_wait_seconds_count") == 5
    assert 0.2 < metrics.total("storageweb_db_wait_seconds_sum") < 5
    _hurry(third)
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
    remote = load_config(str(write_config(other_engine.new_database())))       # sin estrenar
    assert databases.engine_of(remote["database"]) != databases.SQLITE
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


def test_a_closed_connection_is_not_reused(server):
    from storageweb.db.pool import Pool
    pool = Pool(server.db_path, 2)
    conn = pool.take()
    pool.give_back(conn)
    assert pool.take() is conn
    pool.give_back(conn)
    if server.engine == databases.POSTGRESQL:
        server.execute("SELECT pg_terminate_backend(?)", (conn._raw.info.backend_pid,))
    else:
        server._send(f"KILL {conn._raw.thread_id()}")
    for _ in range(50):
        if not conn.is_alive():
            break
        threading.Event().wait(0.05)
    again = pool.take()
    assert again is not conn and again.execute("SELECT 1").fetchone()[0] == 1
    again.close()


def test_a_repeated_row_is_skipped_and_counted_as_none(server):
    """``ON CONFLICT DO NOTHING`` calla que la fila ya está, y nada más."""
    ana = _user(server, "ana")
    into = "INSERT INTO favorites (user_id, root_key, rel) VALUES (?, 'home', ?) ON CONFLICT DO NOTHING"
    assert [server.execute(into, (ana, "a")).rowcount for _ in range(2)] == [1, 0]
    assert server.execute("UPDATE favorites SET rel = 'a' WHERE user_id = ?", (ana,)).rowcount == 1
    server.commit()
    with pytest.raises(IntegrityError):
        server.execute(into, (999, "a"))
    server.rollback()
    server.executemany(into, [(ana, "a"), (ana, "b"), (ana, "c")])
    server.commit()
    assert {row["rel"] for row in favorites.list_for_user(server, ana)} == {"a", "b", "c"}


def test_the_values_arrive_as_they_were(server):
    """Comillas, barras invertidas, comodines y binario: ni cambian ni se leen como SQL."""
    for value in ("it's", "a\\", "\\'; DROP TABLE users; --", "100% _?", ":name %s", "\\0\\n", "😀 ñ", "", " x "):
        server.execute("INSERT INTO state (key, value, updated_at) VALUES ('v', ?, '2026') ON CONFLICT (key) DO UPDATE "
                       "SET value = excluded.value", (value,))
        assert server.execute("SELECT value FROM state WHERE value = ?", (value,)).fetchone()["value"] == value
    row = server.execute("SELECT ? AS n, ? AS part, ? AS yes, ? AS none", (7, 0.1, True, None)).fetchone()
    assert tuple(row) == (7, 0.1, 1, None)
    server.rollback()


def test_the_texts_are_compared_like_in_sqlite(server, tmp_path):
    """Buscar sin tildes ni mayúsculas, y si una dirección está en una red."""
    server.execute("DELETE FROM audit_log")
    texts = ["Acción de García", "LOGIN de ana", "Straße 5", "informe.TXT", "niño", "plain ascii"]
    ips = ["127.0.0.1", "10.1.16.4", "10.1.31.255", "10.1.32.0", "2001:db8::1", "2001:db9::1", "::1", "no es una ip"]
    lite = connect(str(tmp_path / "t.db"))
    migrate(lite)
    for conn in (server, lite):
        conn.executemany("INSERT INTO audit_log (at, action, level, detail) VALUES ('2026', 'x', 'info', ?)",
                         [(text,) for text in texts])
        conn.executemany("INSERT INTO audit_log (at, action, level, ip) VALUES ('2026', 'x', 'info', ?)",
                         [(ip,) for ip in ips])

    def found(column: str, where: str, args) -> list:
        both = [[row[0] for row in conn.execute(f"SELECT {column} FROM audit_log WHERE {where} ORDER BY id", args)]
                for conn in (server, lite)]
        assert both[0] == both[1], args
        return both[0]
    for text in ("accion", "GARCÍA", "strasse", "Straße", "txt", "ñ", "zzz", "%", "de"):
        found("detail", folded_like("detail"), (contains(fold(text)),) * 2)
    assert found("ip", *in_network_sql("ip", "10.1.16.0/20")) == ["10.1.16.4", "10.1.31.255"]
    for network in ("10.0.0.0/8", "0.0.0.0/0", "0.0.0.0/1", "2001:db8::/32", "::/0", "127.0.0.1/32"):
        found("ip", *in_network_sql("ip", network))
    login_failures.add(server, ["10.0.0.1:ñandú", "10.0.0.1:nandu"], 5)
    assert login_failures.forget_same(server, "ñandú", 0) == 1, "cuenta letras, no bytes"
    lite.close()


def test_a_connection_only_to_read_does_not_write(server):
    conn = open_readonly(server.db_path, 1, "SELECT 1 FROM users")
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    with pytest.raises(DatabaseError, match="readonly"):
        conn.execute("INSERT INTO state (key, value, updated_at) VALUES ('a', '1', '2026')")
    slow = "SELECT pg_sleep(5)" if conn.engine == databases.POSTGRESQL else \
        "SELECT COUNT(*) FROM " + ", ".join(f"information_schema.columns c{n}" for n in range(4))
    with pytest.raises(DatabaseError, match="interrupted"):
        conn.execute(slow).fetchall()
    steps = plan(conn, "SELECT * FROM users WHERE id = ? AND username LIKE '%a' ORDER BY username LIMIT ?")
    assert steps and all(isinstance(step["detail"], str) and step["detail"] for step in steps)
    assert plan(conn, "SELECT * FROM audit_log WHERE detail = ?")[-1]["full_scan"]
    conn.close()
