"""El diccionario de la base de datos (``db/dictionary.py``) dice lo mismo que el esquema: ni falta ni sobra nada."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from storageweb.db.dictionary import AREAS, COMMON, TABLES
from storageweb.settings.defaults import DEFAULTS

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gen_docs import config_leaves, empty_database, schema_tables


@pytest.fixture(scope="module")
def schema() -> dict[str, set[str]]:
    conn = empty_database()
    try:
        return {t: {row[1] for row in conn.execute(f'PRAGMA table_info("{t}")')} for t in schema_tables(conn)}
    finally:
        conn.close()


def test_every_table_is_explained(schema):
    assert set(TABLES) == set(schema)
    assert all(table.doc and table.kept for table in TABLES.values())
    assert {table.area for table in TABLES.values()} == set(AREAS)


def test_every_column_is_explained(schema):
    missing = {f"{t}.{c}" for t, columns in schema.items() for c in columns - set(TABLES[t].columns) - set(COMMON)}
    extra = {f"{t}.{c}" for t, table in TABLES.items() for c in set(table.columns) - schema[t]}
    assert not missing, f"Sin explicar en db/dictionary.py: {sorted(missing)}"
    assert not extra, f"Ya no existen: {sorted(extra)}"
    assert all(text.strip() for table in TABLES.values() for text in table.columns.values())


def test_the_texts_fit_in_a_table_cell():
    """Una barra partiría la celda, y dentro de un código no se puede escapar."""
    texts = [*COMMON.values(), *(text for table in TABLES.values() for text in table.columns.values())]
    assert not [text for text in texts if "|" in text or "\n" in text]


def test_the_settings_it_names_exist():
    """«Cuánto dura» remite a ajustes de verdad."""
    known = {path for path, _value in config_leaves(DEFAULTS)}
    named = {name for table in TABLES.values() for name in re.findall(r"`([a-z_]+\.[a-z_]+)`", table.kept)}
    assert named and not named - known
