"""La batería con otro motor de base de datos: con ``STORAGEWEB_TEST_DATABASE`` (la dirección de un servidor de pruebas,
con la contraseña), cada aplicación de las pruebas estrena allí un esquema propio, y se borran todos al acabar.

    STORAGEWEB_TEST_DATABASE=postgresql://usuario:clave@127.0.0.1/pruebas python -m pytest -q
"""
from __future__ import annotations

import os
import uuid
from urllib.parse import unquote, urlsplit

import pytest

URL = os.environ.get("STORAGEWEB_TEST_DATABASE", "")
only_sqlite = pytest.mark.skipif(bool(URL), reason="solo de SQLite")
_made: list[str] = []


def _run(*statements: str) -> None:
    import psycopg

    with psycopg.connect(URL, autocommit=True) as conn:
        for each in statements:
            conn.execute(each)


def new_database() -> dict[str, str]:
    """Los ajustes ``database`` y ``database_password`` de una base de datos vacía."""
    name = f"test_{uuid.uuid4().hex[:12]}"
    _run(f"CREATE SCHEMA {name}")
    _made.append(name)
    at = urlsplit(URL)
    query = "&".join(filter(None, [at.query, f"options=-csearch_path%3D{name},public"]))
    return {"database": f"{at.scheme}://{at.username}@{at.hostname}:{at.port or 5432}{at.path}?{query}",
            "database_password": unquote(at.password or "")}


def found_in(url: str, queries: tuple[tuple[str, str], ...]) -> list[str]:
    """Lo de ``empty_texts.found_in``, en el servidor."""
    from storageweb.db import connect

    conn = connect(url)
    try:
        return [f"{table}.{column}" for table, sql in queries
                for column in (conn.execute(sql).fetchone()[0] or "").split()]
    finally:
        conn.close()


def set_schema_version(conn, number: int) -> None:
    """La versión del esquema que dice tener la base de datos, en cualquiera."""
    from storageweb.databases import SQLITE

    conn.execute(f"PRAGMA user_version = {number}" if conn.engine == SQLITE else
                 f"UPDATE schema_version SET version = {number}")
    conn.commit()


def clean() -> None:
    """Borra las que se han hecho, de una en una: juntas, no caben en los bloqueos del servidor."""
    while _made:
        _run(f"DROP SCHEMA {_made.pop()} CASCADE")
