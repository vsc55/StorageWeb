"""MySQL y MariaDB (ADR 0026): su dirección, sus consultas y lo que hacen a su manera. Lo que es igual que en los
demás servidores está en ``test_servers.py``."""
from __future__ import annotations

import ssl
import sys
import threading

import pymysql
import pytest

from storageweb import databases
from storageweb.db import mysql, schema
from storageweb.db.connection import BusyDatabaseError, connect, table_names
from storageweb.db.sql import among, by_index, day_of, folded_like, for_engine, hour_of, in_network_sql, not_by_index
from storageweb.db.types import DatabaseError, IntegrityError
from storageweb.settings import ConfigError, load_config
from storageweb.settings.runtime import prepare_database
from tests import other_engine

URL = "mysql://ana@bd.example.com/storageweb"
BOTH = (databases.MYSQL, databases.MARIADB)


# --------------------------------------------------------------------------- la dirección

def test_another_computer_is_always_reached_with_its_certificate_checked():
    found = mysql._arguments(URL)
    assert (found["host"], found["port"], found["database"]) == ("bd.example.com", 3306, "storageweb")
    assert found["ssl"].check_hostname and found["ssl"].verify_mode == ssl.CERT_REQUIRED
    signed = mysql._arguments(URL + "?sslmode=verify-ca")["ssl"]
    assert signed.verify_mode == ssl.CERT_REQUIRED and not signed.check_hostname
    assert mysql._arguments(URL + "?sslmode=require")["ssl"].verify_mode == ssl.CERT_NONE
    plain = mysql._arguments(URL + "?sslmode=disable")
    assert plain["ssl_disabled"] and "ssl" not in plain
    socket = "mysql://ana@/x?host=/run/mysqld/mysqld.sock"
    for here in ("mysql://ana@localhost/x", "mariadb://ana@127.0.0.1:3307/x", socket):
        assert "ssl" not in mysql._arguments(here), here
    assert mysql._arguments(socket)["unix_socket"] == "/run/mysqld/mysqld.sock"
    for wrong in ("?sslmode=perhaps", "?charset=latin1"):
        with pytest.raises(DatabaseError, match="unknown option"):
            mysql._arguments(URL + wrong)
    with pytest.raises(DatabaseError, match="no-such-ca.pem"):
        mysql._arguments(URL + "?sslrootcert=no-such-ca.pem")


def test_the_password_is_not_in_the_settings(write_config):
    cfg = load_config(str(write_config({"database": URL, "database_password": "señal-1"})))
    assert cfg["database"] == URL and "señal-1" not in repr(cfg)
    assert mysql._arguments(URL)["password"] == "señal-1".encode()


def test_without_its_library_it_says_what_to_install(write_config, monkeypatch):
    monkeypatch.setitem(sys.modules, "pymysql", None)
    monkeypatch.delitem(sys.modules, "storageweb.db.mysql", raising=False)
    cfg = load_config(str(write_config({"database": URL})))
    with pytest.raises(ConfigError, match=r"MySQL.*storageweb\[mysql\]"):
        prepare_database(cfg)


# --------------------------------------------------------------------------- las consultas

def test_each_piece_has_its_form():
    for engine in BOTH:
        networks = [in_network_sql("ip", each)[0] for each in ("10.0.0.0/8", "10.1.0.0/20", "2001:db8::/32")]
        for piece in (among("user_id", [1])[0], folded_like("COALESCE(label, '')"), *networks, day_of("at"),
                      hour_of("at"), by_index("idx_a"), not_by_index("ip")):
            mine = for_engine(engine, piece)
            assert mine.count("?") == piece.count("?") and mine != piece
            assert not any(word in mine for word in ("json_each", "BLOB", "sw_", "GLOB", "strftime")), mine
    for engine, order in zip(BOTH, ("0900_ai_ci", "uca1400_ai_ci"), strict=True):
        assert order in for_engine(engine, folded_like("x"))


def test_the_sql_is_written_like_mysql_wants():
    for sql, mine in (
            ("SELECT key, reads FROM groups WHERE key = :key AND length(key) > ?",
             'SELECT "key", "reads" FROM "groups" WHERE "key" = %(key)s AND char_length("key") > %s'),
            ("SELECT 'key ? :a' AS t, octet_length(t) WHERE x LIKE '%a'",
             "SELECT 'key ? :a' AS t, octet_length(t) WHERE x LIKE '%%a'"),
            ("INSERT INTO t (a) VALUES (?) ON CONFLICT (a) DO NOTHING", "INSERT IGNORE INTO t (a) VALUES (%s)"),
            ("INSERT INTO t (a, reads) VALUES (?, 1)\nON CONFLICT (a) DO UPDATE\nSET reads = t.reads + excluded.reads",
             'INSERT INTO t (a, "reads") VALUES (%s, 1)\nON DUPLICATE KEY UPDATE "reads" = '
             't."reads" + VALUES("reads")')):
        assert mysql._own("mysql", sql) == mine


def test_the_errors_do_not_carry_the_values():
    """Un error puede acabar en el registro."""
    repeated = mysql._same_error(1062, "Duplicate entry 'secreto' for key 'users.username'")
    assert isinstance(repeated, IntegrityError) and str(repeated) == "Duplicate entry for key 'users.username'"
    for code, text in ((1064, "You have an error near 'secreto' at line 1"), (1366, "Incorrect value: 'secreto'")):
        assert "secreto" not in str(mysql._same_error(code, text))
    assert isinstance(mysql._same_error(1213, "Deadlock found"), BusyDatabaseError)
    assert "log_bin_trust_function_creators" in str(mysql._same_error(1419, "You do not have the SUPER privilege"))


def test_a_value_of_another_kind_is_refused():
    raw = object.__new__(mysql._Raw)
    raw._sock, raw._rfile, raw.encoders, raw.encoding = None, None, pymysql.converters.conversions, "utf8"
    assert [raw.escape(each) for each in ("a'\\", 7, True, 0.5, None, b"\x00'")] == \
        ["'a''\\'", "7", "1", "0.5e0", "NULL", "X'0027'"]
    for wrong in (["a"], {"a": 1}, object()):
        with pytest.raises(pymysql.err.ProgrammingError):
            raw.escape(wrong)


# --------------------------------------------------------------------------- con un servidor

@pytest.fixture
def empty(tmp_path):
    """La dirección de una base de datos sin estrenar."""
    if other_engine.ENGINE != databases.MYSQL:
        pytest.skip("sin un servidor MySQL o MariaDB (STORAGEWEB_TEST_DATABASE)")
    made = other_engine.new_database()
    databases.configure(made["database"], made["database_password"], str(tmp_path))
    return made["database"]


class _Cut(BaseException):
    """El proceso se corta: nadie arregla nada después."""


def test_an_interrupted_migration_goes_on_from_where_it_was(empty, monkeypatch):
    """Aquí un ``CREATE`` no se deshace. Se corta antes y después de una tabla, de un disparador y de unas filas."""
    first = schema.translated(connect(empty).engine)[1]
    places = {"CREATE TABLE": 3, "INSERT": 1, "CREATE TRIGGER": 2}
    cuts = []
    for start, many in places.items():
        cuts += [each for each in first if each.startswith(start)][:many][-1:]
    send = mysql.MySQLConnection._send
    for statement in cuts:
        for after in (False, True):
            def cutting(self, sql, _statement=statement, _after=after):
                if sql != _statement:
                    return send(self, sql)
                if _after:
                    send(self, sql)
                raise _Cut
            conn = connect(empty)
            with monkeypatch.context() as patch, pytest.raises(_Cut):
                patch.setattr(mysql.MySQLConnection, "_send", cutting)
                mysql.migrate(conn)
            conn.close()
    conn = connect(empty)
    assert mysql.migrate(conn) and mysql.migrate(conn) == []
    assert conn.execute("SELECT source, builtin FROM groups").fetchall()[0]["builtin"] == 1
    assert conn.execute("SELECT COUNT(*) FROM groups").fetchone()[0] == 1, "las filas, una sola vez"
    assert len(table_names(conn)) > 30 and mysql.can_create(conn)
    conn.close()


def test_a_table_of_another_program_is_not_taken_as_ours(empty):
    """Con una base de datos que ya tiene una tabla con el mismo nombre se para, y al repetirlo también."""
    conn = connect(empty)
    conn._send("CREATE TABLE users (name TEXT)")
    for _ in range(2):
        with pytest.raises(DatabaseError, match="already exists"):
            mysql.migrate(conn)
    conn.close()


def test_two_that_wait_for_each_other(empty):
    """El servidor deshace la de una: no se dice que se haya guardado, y puede volver a empezar."""
    one, other = connect(empty), connect(empty)
    one._send("CREATE TABLE t (id BIGINT PRIMARY KEY, n BIGINT)")
    one.executemany("INSERT INTO t (id, n) VALUES (?, 0)", [(1,), (2,)])
    one.commit()
    one.execute("UPDATE t SET n = 1 WHERE id = 1")
    other.execute("UPDATE t SET n = 2 WHERE id = 2")
    failed = []

    def cross(conn, row: int) -> None:
        try:
            conn.execute("UPDATE t SET n = 3 WHERE id = ?", (row,))
        except BusyDatabaseError:
            failed.append(conn)
    waiting = threading.Thread(target=cross, args=(one, 2))
    waiting.start()
    cross(other, 1)
    waiting.join(20)
    loser, = failed
    with pytest.raises(DatabaseError, match="nothing was saved"):
        loser.commit()
    (one if loser is other else other).commit()
    loser.execute("UPDATE t SET n = 9 WHERE id = 1")
    loser.commit()
    assert one.execute("SELECT n FROM t WHERE id = 1").fetchone()[0] == 9
    one.close()
    other.close()
