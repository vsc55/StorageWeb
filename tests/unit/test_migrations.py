"""Migraciones versionadas de la base de datos."""
import sqlite3

import pytest

from storageweb import uids
from storageweb.db import available_migrations, connect, init_db, migrate, schema_version
from storageweb.db import connection


def test_fresh_database_gets_latest_version(tmp_path):
    db = str(tmp_path / "a.db")
    applied = init_db(db)
    latest = available_migrations()[-1][0]
    assert applied == list(range(1, latest + 1))
    conn = connect(db)
    assert schema_version(conn) == latest
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"users", "audit_log", "settings", "uploads"} <= tables


def test_idempotent(tmp_path):
    db = str(tmp_path / "a.db")
    init_db(db)
    assert init_db(db) == []


def test_initial_schema_has_the_builtin_group_and_public_ids(tmp_path):
    """La base nueva trae el grupo de serie con su uid fijo (migración 025), y el uid de las cuentas es obligatorio."""
    db = str(tmp_path / "a.db")
    init_db(db)
    conn = connect(db)
    row = conn.execute("SELECT builtin, uid FROM groups").fetchone()
    assert (row["builtin"], row["uid"]) == (1, uids.GROUP_ADMINS)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users (username, source, created_at) VALUES ('ana', 'local', 'x')")


def test_migrations_are_consecutive():
    versions = [v for v, _ in available_migrations()]
    assert versions == list(range(1, len(versions) + 1))


def test_failed_migration_rolls_back(tmp_path, monkeypatch):
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    (mig_dir / "001_ok.sql").write_text("CREATE TABLE a (x INTEGER);", encoding="utf-8")
    (mig_dir / "002_rota.sql").write_text("CREATE TABLE b (x INTEGER); SELECT * FROM no_existe;",
                                          encoding="utf-8")
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", mig_dir)
    conn = connect(str(tmp_path / "x.db"))
    with pytest.raises(sqlite3.Error):
        migrate(conn)
    assert schema_version(conn) == 1
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "a" in tables and "b" not in tables


def test_non_consecutive_migrations_rejected(tmp_path, monkeypatch):
    (tmp_path / "001_a.sql").write_text("", encoding="utf-8")
    (tmp_path / "003_c.sql").write_text("", encoding="utf-8")
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", tmp_path)
    with pytest.raises(RuntimeError):
        available_migrations()


def test_025_names_groups_by_uid(tmp_path, monkeypatch):
    """La 025 pasa a uid lo que nombraba a los grupos por su identificador (accesos de las carpetas y la lista efectiva
    de cada persona), da al de serie su uid fijo, quita la columna ``name`` y pone el uid de ``system``/``cli`` en la
    auditoría."""
    upto = tmp_path / "hasta-024"
    upto.mkdir()
    for f in sorted(connection.MIGRATIONS_DIR.glob("*.sql")):
        if int(f.name[:3]) <= 24:
            (upto / f.name).write_bytes(f.read_bytes())
    real = connection.MIGRATIONS_DIR
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", upto)
    conn = connect(str(tmp_path / "a.db"))
    migrate(conn)
    assert schema_version(conn) == 24
    g = "INSERT INTO groups (uid, name, label, source, external_id, created_at, enabled) VALUES (?, ?, ?, ?, ?, 'x', ?)"
    conn.execute(g, ("11111111-1111-4111-8111-111111111111", "rrhh", "RR. HH.", "local", None, 1))
    conn.execute(g, ("22222222-2222-4222-8222-222222222222", "it", "IT", "entraid", "oid-it", 1))
    conn.execute(g, ("33333333-3333-4333-8333-333333333333", "viejo", "Viejo", "entraid", "oid-viejo", 0))
    u = "INSERT INTO users (uid, username, source, external_groups, groups, created_at) VALUES (?, ?, ?, ?, ?, 'x')"
    conn.execute(u, ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "ana", "entraid", "oid-it,oid-viejo,OID-Suelto",
                     "oid-it,it,rrhh,oid-suelto"))
    conn.execute(u, ("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "beto", "local", "", "viejo"))
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM groups")}
    users = {r["username"]: r["id"] for r in conn.execute("SELECT id, username FROM users")}
    m = "INSERT INTO user_groups (user_id, group_id, origin, added_at) VALUES (?, ?, ?, 'x')"
    conn.execute(m, (users["ana"], ids["rrhh"], "manual"))
    conn.execute(m, (users["ana"], ids["it"], "sync"))
    conn.execute(m, (users["beto"], ids["viejo"], "manual"))
    conn.execute("INSERT INTO shares (profile, name, label, path, updated_at) VALUES ('default', 'planos', 'P', '/p', 'x')")
    a = "INSERT INTO share_access (profile, share, kind, ref, level) VALUES ('default', 'planos', ?, ?, ?)"
    conn.execute(a, ("group", "rrhh", "write"))
    conn.execute(a, ("group", "oid-externo", "read"))
    conn.execute(a, ("group", "admins", "write"))
    conn.execute(a, ("user", "rrhh", "read"))                 # una persona que se llama como un grupo: no se toca
    au = "INSERT INTO audit_log (ts, username, action, level) VALUES ('x', ?, 'login', 'info')"
    for who in ("system", "cli", "ana"):
        conn.execute(au, (who,))
    conn.commit()

    monkeypatch.setattr(connection, "MIGRATIONS_DIR", real)
    assert 25 in migrate(conn)
    assert "name" not in {r[1] for r in conn.execute("PRAGMA table_info(groups)")}
    assert conn.execute("SELECT uid FROM groups WHERE builtin = 1").fetchone()[0] == uids.GROUP_ADMINS
    access = {(r["kind"], r["ref"]) for r in conn.execute("SELECT kind, ref FROM share_access")}
    assert access == {("group", "11111111-1111-4111-8111-111111111111"), ("group", "oid-externo"),
                      ("group", uids.GROUP_ADMINS), ("user", "rrhh")}
    eff = {r["username"]: r["groups"] for r in conn.execute("SELECT username, groups FROM users")}
    # Ana: lo de su proveedor (en minúsculas) + los uid de sus grupos, sin el desactivado (por su uid ni su Object ID)
    assert set(eff["ana"].split(",")) == {"oid-it", "oid-suelto", "11111111-1111-4111-8111-111111111111",
                                         "22222222-2222-4222-8222-222222222222"}
    assert eff["beto"] == ""                                  # su único grupo está desactivado
    actors = {r["username"]: r["user_uid"] for r in conn.execute("SELECT username, user_uid FROM audit_log")}
    assert actors == {"system": uids.ACTOR_SYSTEM, "cli": uids.ACTOR_CLI, "ana": None}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("SELECT count(*) FROM user_groups").fetchone()[0] == 3   # las pertenencias van por el id
