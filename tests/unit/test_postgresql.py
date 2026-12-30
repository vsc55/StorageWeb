"""PostgreSQL (ADR 0026): su dirección y sus consultas. Lo que necesita un servidor está en ``test_servers.py``."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from storageweb import databases
from storageweb.db.sql import among, by_index, day_of, folded_like, for_engine, in_network_sql, not_by_index
from storageweb.settings import ConfigError, load_config
from storageweb.settings.runtime import prepare_database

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


def test_without_its_library_it_says_what_to_install(write_config, monkeypatch):
    monkeypatch.setitem(sys.modules, "psycopg", None)
    monkeypatch.delitem(sys.modules, "storageweb.db.postgresql", raising=False)
    cfg = load_config(str(write_config({"database": URL})))
    with pytest.raises(ConfigError, match=r"storageweb\[postgresql\]"):
        prepare_database(cfg)
