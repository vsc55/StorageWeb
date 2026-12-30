"""Migraciones versionadas de la base de datos."""
import ast
import re
import shutil
import sqlite3
import subprocess
import sys

import pytest

from storageweb import uids
from storageweb.db import available_migrations, connect, init_db, migrate, schema_version
from storageweb.db import connection
from storageweb.db.schema import split_statements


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


def test_a_database_of_another_version_is_refused_untouched(tmp_path):
    """La de la 0.9.0 (esquema 30, sin ``state``) y la de una versión más nueva: no se aplica nada y se dice cuál es."""
    old, new = connect(str(tmp_path / "old.db")), connect(str(tmp_path / "new.db"))
    latest = available_migrations()[-1][0]
    for version in (30, 1):                          # con la 1 también: lo que la delata es que le falta «state»
        old.executescript(f"CREATE TABLE IF NOT EXISTS settings (x INTEGER); PRAGMA user_version = {version};")
        with pytest.raises(connection.UnknownSchemaError) as refused:
            migrate(old)
        assert refused.value.older and schema_version(old) == version
    assert [r["name"] for r in old.execute("SELECT name FROM sqlite_master")] == ["settings"]
    migrate(new)
    new.execute(f"PRAGMA user_version = {latest + 1}")
    with pytest.raises(connection.UnknownSchemaError) as refused:
        migrate(new)
    assert not refused.value.older and (refused.value.version, refused.value.latest) == (latest + 1, latest)
    old.close()
    new.close()


OPEN = """import sys
from storageweb.db import init_db
print("ready", flush=True)
sys.stdin.readline()
print(init_db(sys.argv[1]))"""


@pytest.mark.parametrize("before", [0, 5])
def test_several_processes_start_at_once(tmp_path, before):
    """Con la base nueva y con una de antes: cada migración la aplica uno solo, los demás esperan y ninguno falla. Lo que
    el índice tenía en la base de datos (hasta la 008) llega entero a su archivo."""
    db, latest = str(tmp_path / "a.db"), available_migrations()[-1][0]
    if before:
        (tmp_path / "before").mkdir()
        for _version, path in available_migrations()[:before]:
            shutil.copy(path, tmp_path / "before")
        conn = connect(db)
        migrate(conn, tmp_path / "before")
        conn.executemany("INSERT INTO finder_folders (place, rel) VALUES ('home', ?)", [(str(n),) for n in range(500)])
        conn.commit()
        conn.close()
    started = [subprocess.Popen([sys.executable, "-c", OPEN, db], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True) for _number in range(4)]
    for process in started:
        assert process.stdout.readline() == "ready\n"
    for process in started:                                  # los cuatro a la vez
        process.stdin.write("\n")
        process.stdin.flush()
    said = [process.communicate(timeout=60) for process in started]
    assert [process.returncode for process in started] == [0] * 4, said
    assert sorted(sum((ast.literal_eval(out) for out, _err in said), [])) == list(range(before + 1, latest + 1))
    conn = connect(db)
    assert conn.finder().execute("SELECT COUNT(*) FROM finder_folders").fetchone()[0] == (500 if before else 0)
    conn.close()


def _fill(conn) -> list[str]:
    """Una fila en cada tabla, con todas sus columnas y apuntando a la de las otras. Devuelve qué tablas son."""
    tables = [row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
              if not row["name"].startswith(("sqlite_", "finder_"))]
    conn.execute("PRAGMA foreign_keys = OFF")
    for table in tables:
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
        row = {}
        for column in conn.execute(f"PRAGMA table_info({table})"):
            only = re.search(rf"\b{column['name']} IN \(('?)(\w+)", sql)       # lo que deja un CHECK
            row[column["name"]] = only[2] if only else 7 if column["type"] == "INTEGER" else "x"
        if table != "trash_usage":                   # la llenan los disparadores
            marks = ", ".join("?" * len(row))
            conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})", list(row.values()))
    conn.commit()
    conn.execute("PRAGMA foreign_keys = ON")
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    return tables


def test_a_database_of_0_12_0_is_updated_whole(tmp_path):
    """La 0.12.0 iba por la 005. De cada tabla se conserva todo; solo puede haber columnas nuevas."""
    (tmp_path / "before").mkdir()
    for _version, path in available_migrations()[:5]:
        shutil.copy(path, tmp_path / "before")
    conn = connect(str(tmp_path / "a.db"))
    migrate(conn, tmp_path / "before")
    tables = _fill(conn)
    before = {table: [dict(row) for row in conn.execute(f"SELECT * FROM {table}")] for table in tables}
    assert len(tables) > 30 and all(before.values())
    migrate(conn)
    for table, rows in before.items():
        assert [{name: row[name] for name in rows[0]} for row in conn.execute(f"SELECT * FROM {table}")] == rows, table
    conn.close()


def test_a_migration_is_split_in_its_statements():
    """Un «;» en un texto, en un comentario o dentro de un disparador no acaba la orden."""
    sql = ("-- uno; dos\nCREATE TABLE a (x TEXT DEFAULT ';'); CREATE TRIGGER t AFTER INSERT ON a BEGIN DELETE FROM a; END;\n"
           "INSERT INTO a VALUES ('b'); -- fin")
    found = [each.strip() for each in split_statements(sql)]
    assert len(found) == 4 and found[1].endswith("DELETE FROM a; END;") and found[2] == "INSERT INTO a VALUES ('b');"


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


# Las columnas en las que un texto vacío dice algo: lo demás, sin valor, es NULL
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
    columns = {}
    for each in (conn, conn.finder()):
        indexes = each.execute("SELECT name, tbl_name FROM sqlite_master "
                               "WHERE type = 'index' AND sql IS NOT NULL").fetchall()
        assert indexes and [r["name"] for r in indexes if not r["name"].startswith(f"idx_{r['tbl_name']}_")] == []
        tables = [r[0] for r in each.execute("SELECT name FROM sqlite_master "
                                             "WHERE type = 'table' AND name NOT LIKE 'finder_text%'")]
        columns |= {f"{t}.{c['name']}": c["dflt_value"]
                    for t in tables for c in each.execute(f"PRAGMA table_info({t})")}
    assert {name for name, default in columns.items() if default == "''"} == EMPTY_IS_A_VALUE
    assert columns["users.role"] == "'none'"


def test_a_migration_can_rebuild_a_table(tmp_path, monkeypatch):
    """Con «-- foreign_keys: off» una migración rehace una tabla a la que apuntan otras: no se lleva sus filas, y las claves
    ajenas vuelven a mandar al acabar. Si deja alguna rota, no se aplica."""
    mig_dir = tmp_path / "migrations"
    shutil.copytree(connection.MIGRATIONS_DIR, mig_dir)
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", mig_dir)
    conn = connect(str(tmp_path / "x.db"))
    migrate(conn)
    latest = schema_version(conn)
    conn.executescript("INSERT INTO users (id, uid, username, source) VALUES (3, 'u-ana', 'ana', 'local');"
                       "INSERT INTO favorites (user_id, root_key, rel) VALUES (3, 'home', 'a');")
    schema = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'users'").fetchone()[0]
    rebuild = (f"{connection.FK_OFF_MARKER}\n{schema.replace('CREATE TABLE users', 'CREATE TABLE users_new')};\n"
               "INSERT INTO users_new SELECT * FROM users; DROP TABLE users; ALTER TABLE users_new RENAME TO users;")
    (mig_dir / f"{latest + 1:03d}_rehace.sql").write_text(rebuild, encoding="utf-8")
    assert migrate(conn) == [latest + 1]
    assert conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0] == 1
    (mig_dir / f"{latest + 2:03d}_rompe.sql").write_text(f"{connection.FK_OFF_MARKER}\nDELETE FROM users;", encoding="utf-8")
    with pytest.raises(sqlite3.IntegrityError):
        migrate(conn)
    assert schema_version(conn) == latest + 1
    conn.execute("DELETE FROM users WHERE id = 3")                 # las claves ajenas vuelven a mandar: se lleva lo suyo
    assert conn.execute("SELECT COUNT(*) FROM favorites").fetchone()[0] == 0
    conn.close()


def test_schema_keeps_what_depends_on_it_in_step(tmp_path):
    """Los disparadores llevan los totales de la papelera; borrar una cuenta se lleva lo suyo y deja el nombre en lo que
    hizo; y su número no se vuelve a dar."""
    db = str(tmp_path / "a.db")
    init_db(db)
    conn = connect(db)
    conn.executescript("""
        INSERT INTO users (id, uid, username, source) VALUES (3, 'u-ana', 'ana', 'local');
        INSERT INTO ip_rules (kind, network, created_by, created_by_id) VALUES ('ban', '10.0.0.0/8', 'ana', 3);
        INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (3, 'h');
        INSERT INTO recent_items (user_id, root_key, rel, action, last_used_at) VALUES (3, 'home', 'a', 'download', 'x');
        INSERT INTO trash_items (id, uid, root_key, owner_id, base, rel, name, deleted_at, size)
            VALUES (1, 't', 'home', 3, '/x', 'a', 'a', 'x', 7);
        INSERT INTO trash_favorites (trash_id, user_id, root_key, sub) VALUES (1, 3, 'home', '');
    """)

    def one(sql):
        return tuple(conn.execute(sql).fetchone())

    assert one("SELECT items, size FROM trash_usage") == (1, 7)
    conn.execute("UPDATE trash_items SET size = 9")
    assert one("SELECT items, size FROM trash_usage") == (1, 9)
    conn.execute("DELETE FROM trash_items")
    assert one("SELECT COUNT(*) FROM trash_usage") == (0,) and one("SELECT COUNT(*) FROM trash_favorites") == (0,)
    conn.execute("DELETE FROM users WHERE id = 3")
    for table in ("mfa_recovery_codes", "recent_items"):
        assert one(f"SELECT COUNT(*) FROM {table}") == (0,), table
    assert one("SELECT created_by, created_by_id FROM ip_rules") == ("ana", None)
    assert conn.execute("INSERT INTO users (uid, username, source) VALUES ('u-eva', 'eva', 'local')").lastrowid == 4
    conn.close()


def test_recent_items_keep_their_order(tmp_path, monkeypatch):
    """La 011 da un id a ``recent_items``: los del mismo segundo siguen en el orden en que se tocaron."""
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    *before, last = [path for number, path in connection.available_migrations() if number <= 11]
    for path in before:
        shutil.copy(path, mig_dir)
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", mig_dir)
    conn = connect(str(tmp_path / "x.db"))
    migrate(conn)
    conn.execute("INSERT INTO users (id, uid, username, source) VALUES (3, 'u-ana', 'ana', 'local')")
    for rel, at in (("a", "2"), ("b", "2"), ("c", "1"), ("a", "2")):
        conn.execute("REPLACE INTO recent_items (user_id, root_key, rel, action, last_used_at, created_by) "
                     "VALUES (3, 'home', ?, 'edit', ?, 'ana')", (rel, at))
    conn.commit()
    shutil.copy(last, mig_dir)
    assert migrate(conn) == [11]
    rows = conn.execute("SELECT * FROM recent_items ORDER BY last_used_at DESC, id DESC").fetchall()
    assert [r["rel"] for r in rows] == ["a", "b", "c"] and {r["created_by"] for r in rows} == {"ana"}
    conn.close()


def test_the_tokens_of_before_the_history_stay_the_same(tmp_path, monkeypatch):
    """La 002 rehace ``api_tokens``: los que había siguen igual, sin terminar y con el nombre y el uid de su cuenta."""
    mig_dir = tmp_path / "migrations"
    mig_dir.mkdir()
    shutil.copy(connection.MIGRATIONS_DIR / "001_initial.sql", mig_dir)
    real = connection.MIGRATIONS_DIR / "002_token_history.sql"
    monkeypatch.setattr(connection, "MIGRATIONS_DIR", mig_dir)
    conn = connect(str(tmp_path / "x.db"))
    migrate(conn)
    conn.executescript("INSERT INTO users (id, uid, username, source) VALUES (3, 'u-ana', 'ana', 'local');"
                       "INSERT INTO api_tokens (id, user_id, label, token_hash, prefix, scope, last_ip, created_by, created_by_id) "
                       "VALUES (7, 3, 'copias', 'h', 'sw_abc', 'write', '192.0.2.1', 'ana', 3);")
    before = dict(conn.execute("SELECT * FROM api_tokens").fetchone())
    shutil.copy(real, mig_dir)
    assert migrate(conn) == [2]
    after = dict(conn.execute("SELECT * FROM api_tokens").fetchone())
    assert {key: after[key] for key in before} == before
    assert (after["username"], after["user_uid"], after["revoked_at"], after["expired_at"]) == ("ana", "u-ana", None, None)
    conn.execute("DELETE FROM users WHERE id = 3")
    assert conn.execute("SELECT user_id, username FROM api_tokens").fetchone()[:] == (None, "ana")
    conn.close()
