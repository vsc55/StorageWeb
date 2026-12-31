"""Bases de datos para las pruebas con MySQL o MariaDB (``other_engine.py``). Crear una tarda segundos (cada tabla se
guarda en el disco por separado), así que se reutilizan: se hacen las que hagan falta a la vez y se vacían antes de cada
uso. Se quedan en el servidor para la próxima vez; las de unas migraciones que han cambiado se borran.

Quien usa una tiene cogido el bloqueo con su nombre, que se suelta solo si el proceso se cierra."""
from __future__ import annotations

import functools
import hashlib
import itertools
from urllib.parse import unquote, urlsplit

from storageweb import databases
from storageweb.db import schema
from storageweb.db.connection import available_migrations


@functools.cache
def _keeper(url: str):
    """La conexión de este proceso, que tiene los bloqueos."""
    import pymysql
    from pymysql.constants import CLIENT

    at = urlsplit(url)
    return pymysql.connect(host=at.hostname, port=at.port or 3306, user=at.username, autocommit=True,
                           password=unquote(at.password or ""), client_flag=CLIENT.MULTI_STATEMENTS)


def run(url: str, *statements: str) -> list[tuple]:
    """Las órdenes, y las filas de la última."""
    found: list[tuple] = []
    for each in statements:
        cursor = _keeper(url).cursor()
        cursor.execute(each)
        found = list(cursor.fetchall()) if cursor.description else []
        while cursor.nextset():
            pass
    return found


@functools.cache
def _mark() -> str:
    """De qué migraciones son: cambia con ellas y con la manera de traducirlas."""
    texts = [repr(schema.translated(engine)) for engine in schema.ENGINES]
    return hashlib.sha256("".join(texts).encode()).hexdigest()[:8]


def address(url: str, name: str) -> str:
    at = urlsplit(url)
    return f"{at.scheme}://{at.username}@{at.hostname}:{at.port or 3306}/{name}"


def _create(url: str, name: str) -> None:
    run(url, f"DROP DATABASE IF EXISTS {name}", f"CREATE DATABASE {name}")
    databases.configure(address(url, name), unquote(urlsplit(url).password or ""), "")
    from storageweb.db import mysql

    conn = mysql.open_connection(address(url, name))
    try:
        mysql.migrate(conn)
    finally:
        conn.close()


def _is_ready(url: str, name: str) -> bool:
    there = run(url, "SELECT 1 FROM information_schema.tables WHERE table_name = 'schema_version' "
                     f"AND table_schema = '{name}'")
    return bool(there) and run(url, f"SELECT version FROM {name}.schema_version") == [(available_migrations()[-1][0],)]


def _reset(url: str, name: str, first: str) -> None:
    """La deja como recién creada: sin las conexiones de quien la usó, con las filas de ``first`` y numerando desde
    1."""
    for number, in run(url, f"SELECT id FROM information_schema.processlist WHERE db = '{name}'"):
        try:
            run(url, f"KILL {number}")
        except Exception as exc:  # noqa: BLE001 (se ha ido mientras tanto)
            assert exc.args[0] == 1094, exc
    tables = [name for name, in run(url, "SELECT table_name FROM information_schema.tables "
                                         f"WHERE table_schema = '{first}' ORDER BY table_name")
              if name not in ("schema_version", "named_locks")]
    kept = [table for table in tables if run(url, f"SELECT 1 FROM {first}.`{table}` LIMIT 1")] \
        if first not in _filled else _filled[first]
    _filled[first] = kept
    orders = [f"DELETE FROM {name}.`{table}`" for table in tables]
    orders += [f"INSERT INTO {name}.`{table}` SELECT * FROM {first}.`{table}`" for table in kept]
    orders += [f"UPDATE {name}.schema_version SET version = {available_migrations()[-1][0]}"]
    run(url, "SET foreign_key_checks = 0; " + "; ".join(orders) + "; SET foreign_key_checks = 1")
    counted = run(url, "SELECT table_name FROM information_schema.tables "
                       f"WHERE table_schema = '{name}' AND auto_increment > 1")
    for table, in counted:
        if table not in kept:
            run(url, f"ALTER TABLE {name}.`{table}` AUTO_INCREMENT = 1")


_filled: dict[str, list[str]] = {}       # las tablas de la primera base que traen filas de las migraciones
_mine: set[str] = set()


def take(url: str) -> str:
    """El nombre de una base vacía, con el esquema puesto, para este proceso hasta :func:`give_back`."""
    first = f"test_{_mark()}_0"          # nadie la usa: es de donde se copian las filas que traen las migraciones
    run(url, "SET SESSION information_schema_stats_expiry = 0"
        if "maria" not in _keeper(url).get_server_info().lower() else "SELECT 1")
    if not _is_ready(url, first):
        run(url, f"SELECT GET_LOCK('{first}', 600)")
        if not _is_ready(url, first):
            for name, in run(url, "SELECT schema_name FROM information_schema.schemata "
                                  r"WHERE schema_name LIKE 'test\_%\_%'"):
                if _mark() not in name and run(url, f"SELECT IS_FREE_LOCK('{name}')") == [(1,)]:
                    run(url, f"DROP DATABASE {name}")
            _create(url, first)
        run(url, f"SELECT RELEASE_LOCK('{first}')")
    for number in itertools.count(1):
        name = f"test_{_mark()}_{number}"
        if name in _mine or run(url, f"SELECT GET_LOCK('{name}', 0)") != [(1,)]:
            continue
        _mine.add(name)
        if _is_ready(url, name):
            _reset(url, name, first)
        else:
            _create(url, name)
        return name
    raise AssertionError


def give_back(url: str) -> None:
    """Las de este proceso, que ya no usa: las puede coger otra prueba."""
    while _mine:
        run(url, f"SELECT RELEASE_LOCK('{_mine.pop()}')")
