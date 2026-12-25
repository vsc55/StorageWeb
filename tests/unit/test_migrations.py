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
    assert {"users", "audit_log", "state", "uploads"} <= tables


def test_idempotent(tmp_path):
    db = str(tmp_path / "a.db")
    init_db(db)
    assert init_db(db) == []


def test_initial_schema_has_the_builtin_group_and_public_ids(tmp_path):
    """La base nueva trae el grupo de serie con su uid fijo y el rol de serie «quarantine», y el uid de las cuentas es
    obligatorio."""
    db = str(tmp_path / "a.db")
    init_db(db)
    conn = connect(db)
    row = conn.execute("SELECT builtin, uid, label FROM groups").fetchone()
    assert (row["builtin"], row["uid"], row["label"]) == (1, uids.GROUP_ADMINS, "")
    assert [r["key"] for r in conn.execute("SELECT key FROM roles")] == ["quarantine"]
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


# Las columnas en las que un texto vacío dice algo (016): lo demás, sin valor, es NULL
EMPTY_IS_A_VALUE = {
    "users.external_groups", "users.effective_groups", "roles.permissions", "ip_rules.services",       # listas sin elementos
    "shares.location_uid", "trash_items.location_uid",                                                 # el disco del servidor
    "trash_items.ext", "finder_files.ext",                                                             # sin extensión
    "trash_items.stored_rel", "trash_items.name_fold", "recent_items.rel_fold",                        # siempre se escriben
    "metrics_reads.reason",                                                                            # parte de la clave
    "finder_files.text_state", "finder_files.etag", "finder_files.storage_id", "finder_files.head_hash",
    "finder_files.hash", "finder_files.hash_kind"}                                                     # aún sin calcular


def test_structure_names_and_defaults(tmp_path):
    """Los índices, idx_<tabla>_<columnas>; un texto opcional admite NULL en vez de nacer vacío; sin decir el rol, ninguno."""
    db = str(tmp_path / "a.db")
    init_db(db)
    conn = connect(db)
    indexes = conn.execute("SELECT name, tbl_name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL").fetchall()
    assert [r["name"] for r in indexes if not r["name"].startswith(f"idx_{r['tbl_name']}_")] == []
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'finder_text%'")]
    columns = {f"{t}.{c['name']}": c["dflt_value"] for t in tables for c in conn.execute(f"PRAGMA table_info({t})")}
    assert {name for name, default in columns.items() if default == "''"} == EMPTY_IS_A_VALUE
    assert columns["users.role"] == "'none'"


def test_structure_keeps_the_data(tmp_path, monkeypatch):
    """La 016 rehace varias tablas: ni se pierde nada ni se rompen las relaciones, y el número de una cuenta borrada no
    se vuelve a dar."""
    before = tmp_path / "migrations"
    before.mkdir()
    for version, path in available_migrations():
        if version < 16:
            (before / path.name).write_bytes(path.read_bytes())
    conn = connect(str(tmp_path / "x.db"))
    with monkeypatch.context() as patch:
        patch.setattr(connection, "MIGRATIONS_DIR", before)
        migrate(conn)
    conn.executescript("""
        INSERT INTO users (id, uid, username, source, role, groups, email, home_path) VALUES
            (3, 'u-ana', 'ana', 'local', 'user', 'g-1,g-2', '', ''), (9, 'u-ido', 'ido', 'local', 'user', '', 'i@x.es', NULL);
        DELETE FROM users WHERE id = 9;
        INSERT INTO groups (id, uid, label, role) VALUES (5, 'g-1', 'Ventas', '');
        INSERT INTO user_groups (user_id, group_id) VALUES (3, 5);
        INSERT INTO sessions (id, user_id, last_seen_at, ip, user_agent) VALUES ('s', 3, 'x', '10.0.0.1', '');
        INSERT INTO ip_rules (kind, network, created_by_id) VALUES ('ban', '10.0.0.0/8', 3);
        INSERT INTO integrity_events (kind, place, root_key, root_label, rel, seen_at) VALUES ('mass', 'p', 'home', 'ana', '', 'x');
        INSERT INTO mfa_passkeys (user_id, credential_id, public_key, alg, label) VALUES (3, 'c', 'k', -7, 'Llave');
        INSERT INTO mfa_recovery (user_id, code_hash) VALUES (3, 'h');
        INSERT INTO metrics_reads (hour, ip, access_method, last_at) VALUES ('h', '10.0.0.1', 'token', 'x');
        INSERT INTO settings (key, value, revision, updated_at) VALUES ('state:x', '{}', 4, 'x');
        INSERT INTO recent (user_id, root_key, rel, action, last_used_at) VALUES (3, 'home', 'a', 'download', 'x');
        INSERT INTO audit_log (at, username, action, target, detail) VALUES ('x', 'ana', 'login', '', '');
        INSERT INTO trash (uid, root_key, owner_id, base, rel, name, deleted_at, size) VALUES ('t', 'home', 3, '/x', 'a', 'a', 'x', 7);
        INSERT INTO trash_favorites (trash_id, user_id, root_key, sub) VALUES (1, 3, 'home', '');
    """)
    conn.commit()
    assert migrate(conn) == [v for v, _path in available_migrations() if v >= 16]

    def one(sql):
        return tuple(conn.execute(sql).fetchone())

    assert one("SELECT id, uid, role, effective_groups, email, home_path FROM users") == (3, "u-ana", "user", "g-1,g-2", None, None)
    assert one("SELECT id, description, role FROM groups WHERE uid = 'g-1'") == (5, None, None)
    assert one("SELECT user_id, group_id, origin FROM user_groups") == (3, 5, "manual")
    assert one("SELECT ip, user_agent FROM sessions") == ("10.0.0.1", None)
    assert one("SELECT network, note, services, created_by_id FROM ip_rules") == ("10.0.0.0/8", None, "", 3)
    assert one("SELECT kind, rel, detail, before_hash FROM integrity_events") == ("mass", "", None, None)
    assert one("SELECT label, aaguid FROM mfa_passkeys") == ("Llave", None)
    assert one("SELECT user_id, code_hash FROM mfa_recovery_codes") == (3, "h")
    assert one("SELECT reason, user_agent FROM metrics_reads") == ("", None)
    assert one("SELECT value, revision FROM state WHERE key = 'state:x'") == ("{}", 4)
    assert one("SELECT rel, action FROM recent_items") == ("a", "download")
    assert one("SELECT target, detail FROM audit_log") == (None, None)
    # Los totales de la papelera los siguen llevando los disparadores, y borrar la cuenta se lleva lo suyo
    assert one("SELECT items, size FROM trash_usage") == (1, 7)
    conn.execute("DELETE FROM trash_items")
    assert one("SELECT COUNT(*) FROM trash_usage") == (0,) and one("SELECT COUNT(*) FROM trash_favorites") == (0,)
    new_id = conn.execute("INSERT INTO users (uid, username, source) VALUES ('u-eva', 'eva', 'local')").lastrowid
    assert new_id == 10 and one("SELECT role FROM users WHERE id = 10") == ("none",)
    conn.execute("DELETE FROM users WHERE id = 3")
    for table in ("sessions", "user_groups", "mfa_passkeys", "mfa_recovery_codes", "recent_items"):
        assert one(f"SELECT COUNT(*) FROM {table}") == (0,), table
    assert one("SELECT created_by_id FROM ip_rules") == (None,)
    conn.close()
