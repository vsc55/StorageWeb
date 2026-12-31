"""La batería con otro motor de base de datos: con ``STORAGEWEB_TEST_DATABASE`` (la dirección de un servidor de pruebas,
con la contraseña), cada aplicación de las pruebas estrena allí un esquema propio, y se borran todos al acabar. En MySQL
y MariaDB es una base de datos (``mysql_pool.py``): la cuenta tiene que poder crear las que se llaman ``test_…``.

    STORAGEWEB_TEST_DATABASE=postgresql://usuario:clave@127.0.0.1/pruebas python -m pytest -q
    STORAGEWEB_TEST_DATABASE=mysql://usuario:clave@127.0.0.1/pruebas python -m pytest -q
"""
from __future__ import annotations

import os
import uuid
from urllib.parse import unquote, urlsplit

import pytest

from storageweb.databases import MYSQL, SQLITE, engine_of
from tests import mysql_pool

URL = os.environ.get("STORAGEWEB_TEST_DATABASE", "")
ENGINE = engine_of(URL)
only_sqlite = pytest.mark.skipif(bool(URL), reason="solo de SQLite")
_made: list[str] = []
# La última de la auditoría, para cambiarla: MySQL no deja consultar sin más la tabla que se cambia
LAST_ENTRY = "(SELECT id FROM (SELECT MAX(id) AS id FROM audit_log) newest)"


def run(*statements: str) -> None:
    """Las órdenes, en el servidor y fuera de las bases de las pruebas."""
    if ENGINE == MYSQL:
        mysql_pool.run(URL, *statements)
        return
    import psycopg

    with psycopg.connect(URL, autocommit=True) as conn:
        for each in statements:
            conn.execute(each)


def new_database(*, with_tables: bool = False) -> dict[str, str]:
    """Los ajustes ``database`` y ``database_password`` de una base de datos vacía. ``with_tables``: puede tener ya el
    esquema, y vale hasta :func:`give_back`."""
    if with_tables and ENGINE == MYSQL:
        return {"database": mysql_pool.address(URL, mysql_pool.take(URL)),
                "database_password": unquote(urlsplit(URL).password or "")}
    name = f"test_{uuid.uuid4().hex[:12]}"
    run(f"CREATE SCHEMA {name}")
    _made.append(name)
    at = urlsplit(URL)
    password = {"database_password": unquote(at.password or "")}
    if ENGINE == MYSQL:
        return {"database": mysql_pool.address(URL, name), **password}
    query = "&".join(filter(None, [at.query, f"options=-csearch_path%3D{name},public"]))
    return {"database": f"{at.scheme}://{at.username}@{at.hostname}:{at.port or 5432}{at.path}?{query}", **password}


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
    conn.execute(f"PRAGMA user_version = {number}" if conn.engine == SQLITE else
                 f"UPDATE schema_version SET version = {number}")
    conn.commit()


def give_back() -> None:
    """La prueba ha acabado con las que cogió."""
    if ENGINE == MYSQL:
        mysql_pool.give_back(URL)


def clean() -> None:
    """Borra las que se han hecho, de una en una: juntas, no caben en los bloqueos del servidor."""
    while _made:
        run(f"DROP SCHEMA {_made.pop()}{'' if ENGINE == MYSQL else ' CASCADE'}")
