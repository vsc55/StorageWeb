"""Quién y cuándo en todas las tablas (001_initial.sql, cabecera): toda escritura del código rellena sus columnas.

Lee el SQL de ``db/`` y de la capa de ajustes (los únicos sitios con SQL): un ``INSERT``/``REPLACE`` en una tabla
de personas (las que tienen ``created_by_id``) lleva ``created_by_id``; un ``UPDATE`` (o el ``DO UPDATE`` de un
``ON CONFLICT``) lleva ``updated_by_id`` o el ``{stamp}`` de ``connection.updated_sql()``; en las del sistema, al
menos ``updated_at`` (o ``{stamp}`` de ``touched_sql()``). Así una tabla o una escritura nueva no se queda sin ellas."""
from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path

from storageweb.db.connection import MIGRATIONS_DIR

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "storageweb"
SOURCES = [*sorted((PACKAGE / "db").rglob("*.py")), *sorted((PACKAGE / "settings").rglob("*.py"))]
WRITE = re.compile(r"\b(INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?)\s+(\w+)", re.I)


def _schema() -> dict[str, set[str]]:
    conn = sqlite3.connect(":memory:")
    for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):          # 001 y las que vienen detrás
        conn.executescript(path.read_text(encoding="utf-8"))
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE "
                                         "'CREATE VIRTUAL%' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'search_text_%'")]
    return {t: {r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')} for t in tables}


def _sql_texts(path: Path):
    """Cada texto SQL del fichero (las partes fijas de un f-string, con ``{expresión}`` en su sitio)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    inside = {id(v) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for v in node.values}
    for node in ast.walk(tree):
        if id(node) in inside:                      # una parte de un f-string: va con él
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        elif isinstance(node, ast.JoinedStr):
            text = "".join(v.value if isinstance(v, ast.Constant) else "{" + ast.unparse(v.value) + "}"
                           for v in node.values)
        else:
            continue
        if WRITE.search(text) and re.search(r"\b(VALUES|SET|SELECT)\b", text, re.I):
            yield node.lineno, text


def test_every_write_says_who_and_when():
    schema = _schema()
    people = {t for t, cols in schema.items() if "created_by_id" in cols}
    assert people and set(schema) - people                           # las dos clases existen
    missing = []
    for path in SOURCES:
        for line, text in _sql_texts(path):
            for m in WRITE.finditer(text):
                verb, table = m.group(1).upper(), m.group(2)
                if table not in schema or "TRIGGER" in text.upper():
                    continue
                rest = text[m.start():]
                where = f"{path.relative_to(PACKAGE).as_posix()}:{line} {verb.split()[0]} {table}"
                if verb.startswith(("INSERT", "REPLACE")):
                    if table in people and "created_by_id" not in rest:
                        missing.append(where + " (sin created_by_id)")
                    upsert = re.search(r"DO\s+UPDATE\s+SET(.*)", rest, re.I | re.S)
                    if upsert and not re.search(r"updated_(by_id|at)|\{stamp\}", upsert.group(1)):
                        missing.append(where + " (ON CONFLICT sin updated_*)")
                else:
                    need = r"updated_by_id|\{stamp\}" if table in people else r"updated_at|\{stamp\}"
                    if not re.search(need, rest.split("WHERE")[0], re.I):
                        missing.append(where + " (sin updated_*)")
    assert not missing, "\n".join(missing)


def test_every_by_id_is_a_foreign_key_to_users():
    """Todo ``*_by_id`` es clave ajena a ``users(id)`` con ``ON DELETE SET NULL`` (borrar una cuenta deja el nombre)."""
    conn = sqlite3.connect(":memory:")
    for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):          # 001 y las que vienen detrás
        conn.executescript(path.read_text(encoding="utf-8"))
    loose = []
    for table, cols in _schema().items():
        fks = {r[3]: (r[2], r[6]) for r in conn.execute(f'PRAGMA foreign_key_list("{table}")')}
        for col in cols:
            if col.endswith("_by_id") or col == "by_id":
                if fks.get(col) != ("users", "SET NULL"):
                    loose.append(f"{table}.{col}")
        assert "created_at" in cols and "updated_at" in cols, table
    assert not loose, loose


def test_who_and_when_are_written_and_survive_the_account(db_conn):
    """Crear y cambiar a nombre de alguien deja su id y su nombre; sin nadie, «system» y el id vacío; al borrar la
    cuenta, el id se vacía (ON DELETE SET NULL) y el nombre de entonces se queda."""
    from storageweb.db.connection import acting_as
    from storageweb.db.repositories import groups, users
    from tests.helpers import db_user
    ana = db_user(db_conn, "ana")
    gid = groups.create(db_conn, label="Equipo")                         # sin nadie: el sistema
    row = db_conn.execute("SELECT * FROM groups WHERE id = ?", (gid,)).fetchone()
    assert (row["created_by"], row["created_by_id"], row["updated_at"]) == ("system", None, None)
    assert row["created_at"]
    with acting_as(ana["id"], "ana"):
        groups.update(db_conn, gid, label="Equipo nuevo")
        groups.add_member(db_conn, ana["id"], gid, "manual")
    row = db_conn.execute("SELECT * FROM groups WHERE id = ?", (gid,)).fetchone()
    assert (row["updated_by"], row["updated_by_id"]) == ("ana", ana["id"]) and row["updated_at"]
    member = db_conn.execute("SELECT * FROM user_groups WHERE group_id = ?", (gid,)).fetchone()
    assert (member["created_by"], member["created_by_id"]) == ("ana", ana["id"])
    beto = db_user(db_conn, "beto")
    with acting_as(beto["id"], "beto"):
        groups.update(db_conn, gid, description="del equipo")
    users.delete(db_conn, beto["id"])
    row = db_conn.execute("SELECT * FROM groups WHERE id = ?", (gid,)).fetchone()
    assert (row["updated_by"], row["updated_by_id"]) == ("beto", None)        # la cuenta ya no está: su nombre sí
