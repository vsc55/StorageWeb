"""El esquema en los otros motores (``db/schema.py``): que cada migración se entiende y, si hay un servidor con el que
probar, que lo que sale es lo mismo que en SQLite.

El servidor se dice en ``STORAGEWEB_TEST_POSTGRESQL``, ``STORAGEWEB_TEST_MYSQL`` y ``STORAGEWEB_TEST_MARIADB``, con una
dirección (``postgresql://quien:clave@equipo:5432/base``). La base tiene que estar vacía, y se deja vacía."""
from __future__ import annotations

import os
import re
import urllib.parse

import pytest

from storageweb.db import connect, init_db, schema

ALL = pytest.mark.parametrize("engine", schema.ENGINES)
LONG_PATH = "carpeta/" * 150         # 1.200 letras: más de lo que entra en un índice de MySQL


# --------------------------------------------------------------------------- sin servidor

@ALL
def test_every_migration_is_understood(engine):
    """Una que no se sepa traducir falla aquí, al escribirla: hace falta otra manera, o un archivo para cada motor."""
    found = schema.translated(engine)
    text = "\n".join(each for statements in found.values() for each in statements)
    assert not re.search(r"strftime|AUTOINCREMENT|NOCASE|rowid|finder_|fts5", text)


@ALL
def test_the_triggers_are_in_every_engine(engine):
    """Un disparador nuevo se escribe tres veces: en su migración y en la carpeta de PostgreSQL y la de MySQL."""
    pattern = r"CREATE TRIGGER (\w+)"
    common = {name for path in schema.MIGRATIONS_DIR.glob("*.sql")
              for name in re.findall(pattern, path.read_text(encoding="utf-8")) if not name.startswith("finder_")}
    found = {name for statements in schema.translated(engine).values() for each in statements
             for name in re.findall(pattern, each)}
    assert found == common and common


def test_every_index_fits_in_mysql():
    """Un índice ocupa como mucho 3.072 bytes, y cada letra cuenta como cuatro."""
    sizes: dict[tuple[str, str], int] = {}
    indexes = []
    for statements in schema.translated("mysql").values():
        for each in statements:
            found = re.match(r'(?:CREATE TABLE|ALTER TABLE|CREATE(?: UNIQUE)? INDEX \w+ ON) "?(\w+)', each)
            if not found:
                continue
            table = found[1]
            columns = r'^    "?(\w+)"? (VARCHAR|BINARY|BIGINT|DOUBLE)(?:\((\d+)\))?'
            for name, kind, size in re.findall(columns, each, re.MULTILINE):
                sizes[table, name] = {"VARCHAR": 4, "BINARY": 1}[kind] * int(size) if size else 8
            sizes |= {(table, name): 32 for name in re.findall(r"ADD COLUMN (\w+_print)", each)}
            if renamed := re.search(r"RENAME TO (\w+)", each):
                sizes |= {(renamed[1], name): size for (old, name), size in sizes.items() if old == table}
            keys = re.findall(r'(?:UNIQUE|PRIMARY KEY|INDEX)(?: \w+)?(?: ON "?\w+"?)? ?\(((?:[^()]|\(\d+\))*)\)', each)
            indexes += [(table, columns) for columns in keys]
    assert len(indexes) > 60
    for table, columns in indexes:
        parts = [part.split()[0].strip('"') for part in columns.split(", ")]
        total = sum(4 * int(m[1]) if (m := re.search(r"\((\d+)\)", part)) else sizes[table, part] for part in parts)
        assert total <= 3072, f"{table} ({columns}): {total}"


def _write(folder, *migrations: str):
    for number, sql in enumerate(migrations, 1):
        (folder / f"{number:03d}_step.sql").write_text(sql, encoding="utf-8")
    return folder


def test_what_is_not_understood_is_refused(tmp_path):
    for sql in ("CREATE VIEW v AS SELECT 1;", "CREATE TABLE t (a DATETIME);", "PRAGMA x = 1;"):
        with pytest.raises(schema.UnknownStatementError):
            schema.translated("postgresql", _write(tmp_path, sql))
    partial = "CREATE TABLE t (a TEXT, b TEXT); CREATE UNIQUE INDEX i ON t(a) WHERE b = 'x';"
    assert schema.translated("postgresql", _write(tmp_path, partial))[1][1].endswith("WHERE b = 'x'")
    with pytest.raises(schema.UnknownStatementError):              # allí sería único en todas las filas
        schema.translated("mysql", _write(tmp_path, partial))


def test_a_later_index_does_not_change_a_table_that_exists(tmp_path):
    """La tabla sale igual con la segunda migración que sin ella: quien ya la tiene no tiene otra distinta."""
    table = "CREATE TABLE t (id INTEGER PRIMARY KEY, note TEXT NOT NULL DEFAULT ', --'); -- nota"
    alone = schema.translated("mysql", _write(tmp_path, table))[1]
    both = schema.translated("mysql", _write(tmp_path, table, "CREATE INDEX idx_t_note ON t(note, id DESC);"))
    assert both[1] == alone and "note LONGTEXT NOT NULL DEFAULT (', --')" in alone[0]
    assert both[2] == ["CREATE INDEX idx_t_note ON t(note(190), id DESC)"]


# --------------------------------------------------------------------------- con un servidor

class _PostgreSQL:
    schema = "current_schema()"
    keys = """SELECT c.conrelid::regclass::text, a.attname, c.confrelid::regclass::text, c.confdeltype::text
              FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
              WHERE c.contype = 'f' AND c.connamespace = current_schema()::regnamespace"""
    indexes = "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"

    def __init__(self, url: str):
        self.conn = pytest.importorskip("psycopg").connect(url, autocommit=True)
        self.run("CREATE SCHEMA storageweb_test")
        self.run("SET search_path TO storageweb_test, public")

    def run(self, sql: str, *values):
        cursor = self.conn.cursor()
        cursor.execute(sql, values or None)
        return list(cursor.fetchall()) if cursor.description else []

    def clean(self) -> None:
        self.run("DROP SCHEMA storageweb_test CASCADE")


class _MySQL(_PostgreSQL):
    schema = "DATABASE()"
    keys = """SELECT k.table_name, k.column_name, k.referenced_table_name,
                     CASE r.delete_rule WHEN 'CASCADE' THEN 'c' WHEN 'SET NULL' THEN 'n' ELSE 'a' END
              FROM information_schema.key_column_usage k JOIN information_schema.referential_constraints r
                ON r.constraint_name = k.constraint_name AND r.constraint_schema = k.table_schema
               AND r.table_name = k.table_name
              WHERE k.table_schema = DATABASE()"""
    indexes = "SELECT DISTINCT index_name FROM information_schema.statistics WHERE table_schema = DATABASE()"

    def __init__(self, url: str):
        at = urllib.parse.urlsplit(url)
        self.conn = pytest.importorskip("pymysql").connect(
            host=at.hostname, port=at.port or 3306, user=at.username, password=urllib.parse.unquote(at.password or ""),
            database=at.path[1:], charset="utf8mb4", autocommit=True,
            sql_mode="ANSI,NO_BACKSLASH_ESCAPES,STRICT_ALL_TABLES")
        assert self._tables() == [], "la base de pruebas tiene que estar vacía"

    def _tables(self) -> list[str]:
        found = self.run("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()")
        return [name for name, in found]

    def clean(self) -> None:
        self.run("SET foreign_key_checks = 0")
        for name in self._tables():
            self.run(f'DROP TABLE "{name}"')
        self.conn.close()


URLS = {engine: url for engine in schema.ENGINES if (url := os.environ.get(f"STORAGEWEB_TEST_{engine.upper()}"))}


@pytest.fixture(scope="module", params=URLS or [""])
def server(request):
    """Un servidor con todas las migraciones aplicadas."""
    if not request.param:
        pytest.skip("sin un servidor de otro motor (STORAGEWEB_TEST_POSTGRESQL…)")
    found = (_PostgreSQL if request.param == "postgresql" else _MySQL)(URLS[request.param])
    try:
        if request.param == "postgresql":
            found.run("CREATE EXTENSION IF NOT EXISTS citext SCHEMA public")
        for statements in schema.translated(request.param).values():
            for each in statements:
                found.run(each)
        yield found
    finally:
        found.clean()


@pytest.fixture(scope="module")
def sqlite(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("sqlite") / "a.db")
    init_db(path)
    conn = connect(path)
    yield conn
    conn.close()


def _tables(sqlite) -> list[str]:
    return [name for name, in sqlite.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def test_the_tables_are_the_same(server, sqlite):
    """Las mismas columnas, en el mismo orden, y las mismas que no pueden faltar."""
    found: dict[str, list] = {}
    for table, column, optional in server.run(
            "SELECT table_name, column_name, is_nullable FROM information_schema.columns "
            f"WHERE table_schema = {server.schema} ORDER BY table_name, ordinal_position"):
        if not column.endswith("_print"):
            found.setdefault(table, []).append((column, optional == "NO"))
    assert found == {table: [(row["name"], bool(row["notnull"] or row["pk"])) for row in
                             sqlite.execute(f"PRAGMA table_info({table})")] for table in _tables(sqlite)}


def test_the_foreign_keys_and_the_indexes_are_the_same(server, sqlite):
    ways = {"CASCADE": "c", "SET NULL": "n", "NO ACTION": "a"}
    expected = {(table, row["from"], row["table"], ways[row["on_delete"]]) for table in _tables(sqlite)
                for row in sqlite.execute(f"PRAGMA foreign_key_list({table})")}
    assert {tuple(part.strip('"') for part in row) for row in server.run(server.keys)} == expected
    names = {name for name, in sqlite.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'idx_%'")}
    assert names <= {name for name, in server.run(server.indexes)}


def test_what_comes_with_the_database_is_there(server):
    assert server.run('SELECT source, builtin FROM "groups"') == [("local", 1)]
    at, = server.run("SELECT updated_at FROM roles")[0]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00", at)


def _refused(server, sql: str, *values) -> bool:
    try:
        server.run(sql, *values)
    except Exception as exc:  # noqa: BLE001 (cada controlador tiene los suyos)
        assert type(exc).__name__ in ("UniqueViolation", "IntegrityError"), exc
        return True
    return False


def test_what_cannot_be_repeated_is_the_same(server):
    """Una ruta, letra a letra y entera, por larga que sea; el nombre de una cuenta, sin distinguir mayúsculas."""
    user = "INSERT INTO users (username, source, uid) VALUES (%s, 'local', %s)"
    assert not _refused(server, user, "ana", "u1") and _refused(server, user, "ANA", "u2")
    who, = server.run("SELECT id FROM users WHERE username = %s", "Ana")[0]
    favorite = "INSERT INTO favorites (user_id, root_key, rel) VALUES (%s, 'home', %s)"
    for rel in (LONG_PATH + "a", LONG_PATH + "b", "Docs", "docs", "docs ", "dócs"):
        assert not _refused(server, favorite, who, rel) and _refused(server, favorite, who, rel), rel
    assert server.run("SELECT COUNT(*) FROM favorites WHERE rel = %s", LONG_PATH + "b") == [(1,)]
    external = "INSERT INTO users (username, source, uid, external_id) VALUES (%s, 'ldap', %s, %s)"
    assert not _refused(server, external, "eva", "u3", "dn=eva") and _refused(server, external, "luis", "u4", "dn=eva")
    server.run("DELETE FROM users WHERE username = 'ana'")
    assert server.run("SELECT COUNT(*) FROM favorites") == [(0,)], "se van con su cuenta"


def test_the_texts_are_sorted_like_in_sqlite(server, sqlite):
    """Por sus bytes: el trozo de una carpeta (``subtree``) y las listas dependen de ello."""
    names = ["b", "B", "a/z", "a-z", "a0", "ñ", "n", "É", "e", "a z", "😀"]
    for name in names:
        server.run("INSERT INTO state (\"key\", value, updated_at) VALUES (%s, 'x', '2026')", name)
    sqlite.execute("CREATE TEMP TABLE sorted (name TEXT)")
    sqlite.executemany("INSERT INTO sorted VALUES (?)", [(name,) for name in names])
    expected = [tuple(row) for row in sqlite.execute("SELECT name FROM sorted ORDER BY name")]
    assert server.run('SELECT "key" FROM state ORDER BY "key"') == expected


def test_the_trash_is_counted_by_its_triggers(server):
    def usage() -> list:
        return server.run("SELECT location_uid, items, size, partial_items FROM trash_usage ORDER BY location_uid")

    def add(uid: str, size: int, complete: int = 1, location: str = "l1") -> None:
        server.run("INSERT INTO trash_items (uid, root_key, location_uid, base, rel, name, size, size_complete, "
                   "deleted_at) VALUES (%s, 'home', %s, 'ana', 'a', 'a', %s, %s, '2026')", uid, location, size, complete)
    add("a", 10)
    add("b", 5, complete=0)
    add("c", 7, location="l2")
    assert usage() == [("l1", 2, 15, 1), ("l2", 1, 7, 0)]
    server.run("UPDATE trash_items SET size = 20, size_complete = 1 WHERE uid = 'b'")
    assert usage() == [("l1", 2, 30, 0), ("l2", 1, 7, 0)]
    server.run("UPDATE trash_items SET state = 'purged' WHERE uid = 'a'")
    server.run("DELETE FROM trash_items WHERE uid = 'c'")
    assert usage() == [("l1", 1, 20, 0)]
