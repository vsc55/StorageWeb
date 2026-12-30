"""La conexión con PostgreSQL (ADR 0026), que se usa como la de SQLite (``server.py``). Es el único archivo que nombra
``psycopg``, que solo se instala si se usa (``storageweb[postgresql]``).

- **Errores:** uno a mitad de la transacción la deja inservible: quien lo captura tiene que deshacerla
  (``rollback``) para seguir.
- **Bloqueos:** ``pg_advisory_xact_lock``, que se suelta con el ``commit``."""
from __future__ import annotations

import functools
import itertools
import re
import sqlite3
import zlib
from collections.abc import Iterable, Iterator
from contextlib import contextmanager

import psycopg
from psycopg import pq
from psycopg.adapt import Dumper, Loader
from psycopg.rows import tuple_row

from ..databases import POSTGRESQL, server_of
from .connection import MIGRATING_SECONDS, WAIT_SECONDS, BusyDatabaseError, UnknownSchemaError
from .schema import translated
from .server import CONNECT_SECONDS, OWN_TABLES, ROWS_AT_ONCE, OldServerError, ServerConnection
from .sql import for_engine
from .types import ServerRow

OLDEST = 16                          # la versión más antigua del servidor que sirve
_BUSY = ("55P03", "40P01", "40001", "53300")     # sin turno, dos que se esperan la una a la otra, sin conexiones libres
_SAME_WORDS = {"57014": "interrupted", "25006": "attempt to write a readonly database"}      # las de SQLite


# --------------------------------------------------------------------------- filas y valores

def _rows(cursor):
    places: dict[str, int] = {}
    for n, column in enumerate(cursor.description or ()):
        places.setdefault(column.name, n)
    return functools.partial(ServerRow, places)


class _BoolDumper(Dumper):
    """``True`` y ``False`` se guardan como 1 y 0."""

    oid = psycopg.postgres.types["int8"].oid

    def dump(self, obj):
        return b"1" if obj else b"0"


class _BoolLoader(Loader):
    def load(self, data):
        return int(bytes(data) == b"t")


class _NumberLoader(Loader):
    """Una suma llega como ``numeric``: un entero si lo es, como en SQLite."""

    def load(self, data):
        text = bytes(data).decode()
        return int(text) if text.lstrip("-").isdigit() else float(text)


# --------------------------------------------------------------------------- las consultas

_TEXTS = re.compile(r"('(?:[^']|'')*')")


@functools.lru_cache(maxsize=2048)
def _own(sql: str) -> str:
    """``sql`` como lo quiere PostgreSQL: cada pieza en su forma (``db/sql.py``), y los parámetros como los escribe
    ``psycopg``: ``?`` → ``%s`` y ``:nombre`` → ``%(nombre)s``."""
    parts = _TEXTS.split(for_engine(POSTGRESQL, sql).replace("%", "%%"))
    return "".join(part if n % 2 else re.sub(r"(?<![:\w]):([a-z_]\w*)", r"%(\1)s", part.replace("?", "%s"))
                   for n, part in enumerate(parts))


@contextmanager
def _same_errors():
    """Los errores de ``psycopg``, con los nombres de ``db/types.py``."""
    try:
        yield
    except psycopg.Error as exc:
        text = str(exc).partition("\n")[0]       # lo demás puede llevar los valores de la fila
        if exc.sqlstate in _BUSY:
            raise BusyDatabaseError(text) from exc
        if exc.sqlstate in _SAME_WORDS:
            raise sqlite3.OperationalError(_SAME_WORDS[exc.sqlstate]) from exc
        kind = next((mine for theirs, mine in ((psycopg.IntegrityError, sqlite3.IntegrityError),
                                               (psycopg.ProgrammingError, sqlite3.ProgrammingError),
                                               (psycopg.DataError, sqlite3.DataError))
                     if isinstance(exc, theirs)), sqlite3.OperationalError)
        raise kind(text) from exc


def _lock_key(name: str) -> str:
    """El número de un bloqueo con nombre. Son de toda la base de datos: con el esquema, dos StorageWeb que la comparten
    no se esperan."""
    return f"hashtext(current_schema()), {zlib.crc32(name.encode()) & 0x7fffffff}"


class _Cursor(psycopg.Cursor):
    def fetchone(self):
        return super().fetchone() if self.description else None

    def fetchmany(self, size=0):
        return super().fetchmany(size) if self.description else []

    def fetchall(self):
        return super().fetchall() if self.description else []


class PostgresConnection(ServerConnection):
    engine = POSTGRESQL

    def __init__(self, url: str):
        super().__init__(url)
        with _same_errors():
            self._raw = psycopg.connect(**{"connect_timeout": str(CONNECT_SECONDS), "application_name": "storageweb",
                                           "client_encoding": "UTF8", **server_of(url).options},
                                        autocommit=True, prepare_threshold=None, cursor_factory=_Cursor,
                                        row_factory=_rows)
        if self._raw.info.server_version < OLDEST * 10000:
            version = self._raw.info.server_version // 10000
            self._raw.close()
            raise OldServerError(f"PostgreSQL {version} is too old: at least {OLDEST}")
        self._raw.adapters.register_dumper(bool, _BoolDumper)
        self._raw.adapters.register_loader("bool", _BoolLoader)
        self._raw.adapters.register_loader("numeric", _NumberLoader)
        self._send(f"SET lock_timeout = {WAIT_SECONDS * 1000:.0f}")

    # ---- consultas

    def _send(self, sql: str) -> None:
        with _same_errors():
            self._raw.execute(sql)

    def _errors(self):
        return _same_errors()

    def execute(self, sql: str, parameters: Iterable | dict = ()):
        values = parameters if isinstance(parameters, dict) else tuple(parameters)
        return self._run(sql, values, lambda: self._raw.execute(_own(sql), values))

    def executemany(self, sql: str, seq_of_parameters: Iterable):
        cursor, rows = self._raw.cursor(), [tuple(each) for each in seq_of_parameters]
        self._run(sql, "(varias)", lambda: cursor.executemany(_own(sql), rows), len(rows))
        return cursor

    # ---- transacciones

    @property
    def in_transaction(self) -> bool:
        return self._raw.info.transaction_status in (pq.TransactionStatus.INTRANS, pq.TransactionStatus.INERROR)

    def _begin(self, lock: str) -> None:
        begin = "" if self.in_transaction else "BEGIN; "
        if not lock:
            self._send(begin or "SELECT 1")
            return
        try:
            self._send(f"{begin}SELECT pg_advisory_xact_lock({_lock_key(lock)})")
        except sqlite3.Error:
            if begin:
                self._raw.rollback()
            raise

    def _is_broken(self) -> bool:
        """Tras un error, PostgreSQL no guarda nada y no lo dice."""
        return self._raw.info.transaction_status == pq.TransactionStatus.INERROR

    def _end(self, saving: bool) -> None:
        with _same_errors():
            (self._raw.commit if saving else self._raw.rollback)()

    # ---- todas las filas (transfer.py)

    @contextmanager
    def frozen(self) -> Iterator[None]:
        self._send("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            yield
        finally:
            self._raw.rollback()

    def read_rows(self, table: str, columns: list[str]) -> Iterator[tuple]:
        with _same_errors(), self._raw.cursor(name="all_rows", row_factory=tuple_row) as cursor:
            cursor.itersize = ROWS_AT_ONCE
            cursor.execute(f"SELECT {', '.join(columns)} FROM {table}")
            yield from cursor

    def replace_rows(self, tables: Iterable[tuple[str, list[str], Iterable[tuple]]]) -> None:
        mine = ", ".join(table_names(self))
        self.begin_to_write("replace")
        try:
            with _same_errors():
                self._raw.execute(f"TRUNCATE {mine} RESTART IDENTITY")
                for table, columns, rows in tables:
                    self._raw.execute(f"DELETE FROM {table}")            # lo que han contado los disparadores
                    with self._raw.cursor() as cursor, \
                            cursor.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
                        for row in rows:
                            copy.write_row(row)
                for table, in self._raw.execute("SELECT table_name FROM information_schema.columns WHERE "
                                                "table_schema = current_schema() AND is_identity = 'YES'").fetchall():
                    self._raw.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), MAX(id)) FROM {table}")
            self.commit()
        except BaseException:
            self.rollback()
            raise
        self._send(f"ANALYZE {mine}")

    # ---- cerrar

    def _close(self) -> None:
        self._raw.close()

    def is_alive(self) -> bool:
        try:
            self._raw.pgconn.consume_input()
        except psycopg.Error:
            return False
        return self._raw.info.status == pq.ConnStatus.OK


def open_connection(url: str) -> PostgresConnection:
    return PostgresConnection(url)


# --------------------------------------------------------------------------- solo para leer (readonly.py)

def open_readonly(url: str, seconds: float) -> PostgresConnection:
    """Una conexión que no puede escribir, y que para lo que tarde más de ``seconds``."""
    conn = open_connection(url)
    conn._send(f"SET default_transaction_read_only = on; SET statement_timeout = {seconds * 1000:.0f}")
    conn._raw.prepare_threshold = 0          # preparadas, el servidor solo admite una orden cada vez
    return conn


def plan(conn: PostgresConnection, sql: str) -> list[dict]:
    """El plan de una consulta tal como se apuntó, sin sus valores."""
    numbers = itertools.count(1)
    named: dict[str, int] = {}

    def number(match: re.Match) -> str:
        name = match.group(1)
        return f"${named.setdefault(name, len(named) + 1) if name else next(numbers)}"
    asked = re.sub(r"%(?:\((\w+)\))?s", number, _own(sql)).replace("%%", "%")
    with _same_errors():
        found = conn._raw.execute(f"EXPLAIN (GENERIC_PLAN, FORMAT JSON) {asked}", prepare=False).fetchone()[0]
    out: list[dict] = []

    def add(step: dict, parent: int) -> None:
        place = " on " + step["Relation Name"] if "Relation Name" in step else ""
        index = " using " + step["Index Name"] if "Index Name" in step else ""
        out.append({"id": len(out) + 1, "parent": parent, "detail": step["Node Type"] + place + index,
                    "full_scan": step["Node Type"] == "Seq Scan", "temp": step["Node Type"] == "Sort"})
        mine = len(out)
        for each in step.get("Plans", ()):
            add(each, mine)
    add(found[0]["Plan"], 0)
    return out


# --------------------------------------------------------------------------- migraciones

def table_names(conn: PostgresConnection) -> list[str]:
    return [name for name, in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema() "
                                           "ORDER BY tablename COLLATE \"C\"") if name not in OWN_TABLES]


def table_bytes(conn: PostgresConnection) -> dict[str, int]:
    """Lo que ocupa cada tabla, con sus índices y sus textos largos."""
    return {row[0]: row[1] for row in conn.execute(
        "SELECT relname, pg_total_relation_size(oid) FROM pg_class "
        "WHERE relkind = 'r' AND relnamespace = current_schema()::regnamespace")}


def can_create(conn: PostgresConnection) -> bool:
    """Si la cuenta puede crear tablas donde le toca."""
    return bool(conn.execute("SELECT COALESCE(has_schema_privilege(current_schema(), 'CREATE'), false)").fetchone()[0])


def engine_name(conn: PostgresConnection) -> str:
    return "PostgreSQL " + conn.execute("SHOW server_version").fetchone()[0].split()[0]


def schema_version(conn: PostgresConnection) -> int:
    if conn.execute("SELECT to_regclass('schema_version')").fetchone()[0] is None:
        return 0
    return conn.execute("SELECT version FROM schema_version").fetchone()[0]


def migrate(conn: PostgresConnection) -> list[int]:
    """Aplica las migraciones que faltan, cada una entera o nada, y devuelve sus números. Si otro proceso está en ello,
    se le espera."""
    steps = translated(POSTGRESQL)
    latest, applied = max(steps), []
    conn._send(f"SET lock_timeout = {MIGRATING_SECONDS * 1000}")
    try:
        conn._send(f"SELECT pg_advisory_lock({_lock_key('migrations')})")
        try:
            current = schema_version(conn)
            if current > latest:
                raise UnknownSchemaError(False, current, latest)
            if not current:
                _prepare(conn)
            for number in range(current + 1, latest + 1):
                conn.begin_to_write()
                for statement in steps.get(number, []):
                    conn._send(statement)
                conn.execute("UPDATE schema_version SET version = ?", (number,))
                conn.commit()
                applied.append(number)
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn._send(f"SELECT pg_advisory_unlock({_lock_key('migrations')})")
    finally:
        conn._send(f"SET lock_timeout = {WAIT_SECONDS * 1000:.0f}")
    return applied


def _prepare(conn: PostgresConnection) -> None:
    """Lo que hace falta antes de la primera migración: los textos que no distinguen mayúsculas y dónde se apunta por
    cuál va."""
    conn._send("CREATE EXTENSION IF NOT EXISTS citext SCHEMA public")
    conn._send("CREATE TABLE IF NOT EXISTS schema_version (version BIGINT NOT NULL)")
    conn._send("INSERT INTO schema_version SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM schema_version)")
