"""La conexión con MySQL y MariaDB (ADR 0026), que se usa como la de SQLite (``server.py``). Es el único archivo que
nombra ``pymysql``, que solo se instala si se usa (``storageweb[mysql]``).

- **Los dos con el mismo código.** Cuál es se le pregunta al servidor: cambian el orden de los textos y poco más.
- **Errores:** uno a mitad de la transacción no la estropea, como en SQLite. Menos cuando dos se esperan la una a
  la otra: el servidor deshace la de una, y confirmar falla.
- **Bloqueos:** una fila de ``named_locks``. Se suelta sola con el ``commit``, también si la conexión se corta.
- **Migraciones:** aquí cada ``CREATE`` o ``ALTER`` se guarda al momento y no se puede deshacer. Se apunta por cuál
  va, y si se corta se sigue desde ahí."""
from __future__ import annotations

import functools
import re
import selectors
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from itertools import islice

import pymysql
from pymysql.constants import CLIENT, FIELD_TYPE, SERVER_STATUS
from pymysql.converters import conversions
from pymysql.cursors import Cursor, SSCursor

from ..databases import MARIADB, MYSQL, server_of
from ..tls import client_context
from .connection import MIGRATING_SECONDS, WAIT_SECONDS, BusyDatabaseError, UnknownSchemaError
from .schema import translated
from .server import CONNECT_SECONDS, OWN_TABLES, ROWS_AT_ONCE, OldServerError, ServerConnection
from .sql import for_engine
from .types import ServerRow

OLDEST = {MYSQL: (8, 4), MARIADB: (10, 11)}              # la versión más antigua del servidor que sirve
NAMES = {MYSQL: "MySQL", MARIADB: "MariaDB"}
_TEXT_ORDER = {MYSQL: "utf8mb4_0900_bin", MARIADB: "utf8mb4_nopad_bin"}       # el de las columnas (schema.py)
_MODE = "ANSI,NO_BACKSLASH_ESCAPES,STRICT_ALL_TABLES"
_DUPLICATE = 1062
# Sin turno, dos que se esperan la una a la otra, sin conexiones libres
_LOST = (1205, 1213)
_BUSY = (*_LOST, 1040, 1203)
_INTEGRITY = (_DUPLICATE, 1048, 1216, 1217, 1364, 1451, 1452, 3819, 4025)
_WITH_VALUES = (1064, 1292, 1366)                        # su texto lleva entre comillas un valor de la consulta
_SAME_WORDS = {1317: "interrupted", 1969: "interrupted", 3024: "interrupted",          # las de SQLite
               1792: "attempt to write a readonly database",
               1419: "this server does not let the account create triggers: its administrator has to set "
                     "log_bin_trust_function_creators = 1"}
# Lo que dice una orden de una migración que ya se había hecho: la tabla, la columna, el índice o el disparador ya
# están, o ya no
_ALREADY = (1050, 1051, 1054, 1060, 1061, 1091, 1146, 1359, 1826)


# --------------------------------------------------------------------------- filas y valores

def _number(text: str) -> int | float:
    """Una suma llega como ``DECIMAL``: un entero si lo es, como en SQLite."""
    return int(text) if text.lstrip("-").isdigit() else float(text)


class _Cursor(Cursor):
    def _do_get_result(self):
        super()._do_get_result()
        if self.description and self._rows:
            places: dict[str, int] = {}
            for n, column in enumerate(self.description):
                places.setdefault(column[0], n)
            self._rows = [ServerRow(places, row) for row in self._rows]

    def fetchmany(self, size=None):
        return list(super().fetchmany(size))

    def fetchall(self):
        return list(super().fetchall())


class _Raw(pymysql.connections.Connection):
    """``pymysql`` escribe los valores dentro de la consulta: aquí, solo los tipos que admite ``sqlite3``."""

    def escape(self, obj, mapping=None) -> str:
        if obj is None:
            return "NULL"
        if isinstance(obj, str):
            return "'" + obj.replace("'", "''") + "'"        # con NO_BACKSLASH_ESCAPES, que se comprueba al conectar
        if isinstance(obj, int):
            return str(int(obj))
        if isinstance(obj, float):
            return super().escape(float(obj))
        if isinstance(obj, (bytes, bytearray, memoryview)):
            return f"X'{bytes(obj).hex()}'"
        raise pymysql.err.ProgrammingError(0, f"type '{type(obj).__name__}' is not supported")


# --------------------------------------------------------------------------- las consultas

_TEXTS = re.compile(r"('(?:[^']|'')*')")
_NOTHING = re.compile(r"\s*\bON CONFLICT\s*(?:\([^)]*\)\s*)?DO NOTHING\s*$")
_UPDATE = re.compile(r"\bON CONFLICT\s*\([^)]*\)\s*DO UPDATE\s+SET\b")
# Un parámetro (``:nombre`` o ``?``), un nombre que aquí es una palabra de SQL, o ``length``, que aquí cuenta bytes
_PARTS = re.compile(r"(?<![:\w]):([a-z_]\w*)|(\?)|(?<![\w\":])(key|groups|reads)(?![\w\"])|\blength\(")


def _part(found: re.Match) -> str:
    name, mark, word = found.groups()
    return f"%({name})s" if name else "%s" if mark else f'"{word}"' if word else "char_length("


@functools.lru_cache(maxsize=2048)
def _own(engine: str, sql: str) -> str:
    """``sql`` como lo quiere ``engine``: cada pieza en su forma (``db/sql.py``), lo de ``ON CONFLICT`` y los parámetros
    como los escribe ``pymysql``."""
    sql = for_engine(engine, sql)
    if _NOTHING.search(sql):
        sql = re.sub(r"\bINSERT\b", "INSERT IGNORE", _NOTHING.sub("", sql), count=1)
    if _UPDATE.search(sql):
        sql = re.sub(r"\bexcluded\.(\w+)", r"VALUES(\1)", _UPDATE.sub("ON DUPLICATE KEY UPDATE", sql))
    return "".join(part if n % 2 else _PARTS.sub(_part, part)
                   for n, part in enumerate(_TEXTS.split(sql.replace("%", "%%"))))


def _same_error(code: int, text: str) -> sqlite3.Error:
    """El error ``code`` del servidor, con su nombre de ``db/types.py`` y sin los valores de la fila."""
    text = text.partition("\n")[0]
    if code in _WITH_VALUES:
        text = text.partition("'")[0].rstrip()
    elif code == _DUPLICATE:
        text = "Duplicate entry for key " + text.rpartition(" for key ")[2]
    if code in _BUSY:
        return BusyDatabaseError(text)
    if code in _SAME_WORDS:
        return sqlite3.OperationalError(_SAME_WORDS[code])
    if code in _INTEGRITY:
        return sqlite3.IntegrityError(text)
    return sqlite3.OperationalError(text)


@contextmanager
def _same_errors():
    try:
        yield
    except pymysql.err.MySQLError as exc:
        code, text = exc.args if len(exc.args) == 2 else (0, str(exc))
        if not code and isinstance(exc, pymysql.err.ProgrammingError):
            raise sqlite3.ProgrammingError(text) from exc
        raise _same_error(code, str(text) or "the connection with the server is closed") from exc


def _arguments(url: str) -> dict:
    """Cómo se llega al servidor de ``url``, para ``pymysql``. Las opciones se llaman como las de PostgreSQL."""
    said = server_of(url).options
    host, mode, authorities = said.get("host", ""), said.pop("sslmode", ""), said.pop("sslrootcert", "system")
    unknown = set(said) - {"host", "port", "user", "dbname", "password"}
    if unknown or mode not in ("", "disable", "require", "verify-ca", "verify-full"):
        raise sqlite3.ProgrammingError(f"unknown option in the address: {', '.join(sorted(unknown)) or 'sslmode'}")
    found = {"host": host, "port": int(said.get("port", 3306)), "user": said.get("user", ""),
             "database": said.get("dbname", ""), "password": said.get("password", "").encode()}
    if host.startswith("/"):
        found["unix_socket"] = host
    if mode == "disable":
        found["ssl_disabled"] = True
    elif mode:
        try:
            found["ssl"] = client_context(mode != "require", None if authorities == "system" else authorities,
                                          any_name=mode == "verify-ca")
        except OSError as exc:
            raise sqlite3.OperationalError(f'cannot use the certificate file "{authorities}": '
                                           f"{exc.strerror or exc}") from exc
    return found


class MySQLConnection(ServerConnection):
    """Una conexión con un servidor MySQL o MariaDB: ``engine`` dice cuál es."""

    def __init__(self, url: str):
        super().__init__(url)
        self.in_transaction = False
        self._lost = False               # el servidor ha deshecho algo de esta transacción
        with _same_errors():
            self._raw = _Raw(**_arguments(url), charset="utf8mb4", autocommit=None, connect_timeout=CONNECT_SECONDS,
                             cursorclass=_Cursor, client_flag=CLIENT.FOUND_ROWS, program_name="storageweb",
                             conv={**conversions, FIELD_TYPE.DECIMAL: _number, FIELD_TYPE.NEWDECIMAL: _number})
        try:
            self._set_up()
        except BaseException:
            self._close()
            raise

    def _set_up(self) -> None:
        said = self._raw.get_server_info()
        self.engine = MARIADB if "mariadb" in said.lower() else MYSQL
        self.version = said.removeprefix("5.5.5-").partition("-")[0]
        if tuple(int(n) for n in re.findall(r"\d+", self.version)[:2]) < OLDEST[self.engine]:
            raise OldServerError(f"{NAMES[self.engine]} {self.version} is too old: at least "
                                 f"{'.'.join(map(str, OLDEST[self.engine]))}")
        # Lo que ocupan las tablas, al momento: MySQL lo recuerda un día
        extra = ", information_schema_stats_expiry = 0" if self.engine == MYSQL else ""
        self._send(f"SET sql_mode = '{_MODE}', collation_connection = '{_TEXT_ORDER[self.engine]}', autocommit = 1, "
                   f"innodb_lock_wait_timeout = {max(1, round(WAIT_SECONDS))}, "
                   f"lock_wait_timeout = {max(1, round(WAIT_SECONDS))}{extra}")
        self._send("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        if not self._raw.server_status & SERVER_STATUS.SERVER_STATUS_NO_BACKSLASH_ESCAPES:
            raise sqlite3.NotSupportedError("the server does not accept NO_BACKSLASH_ESCAPES")

    # ---- consultas

    def _errors(self):
        return self._noting_lost()

    @contextmanager
    def _noting_lost(self) -> Iterator[None]:
        try:
            with _same_errors():
                yield
        except sqlite3.Error as exc:
            self._lost |= self.in_transaction and exc.__cause__.args[0] in _LOST
            raise

    def _send(self, sql: str) -> None:
        with self._errors():
            self._raw.cursor().execute(sql)

    def execute(self, sql: str, parameters: Iterable | dict = ()):
        values = parameters if isinstance(parameters, dict) else tuple(parameters)
        cursor, mine = self._raw.cursor(), _own(self.engine, sql)
        self._run(sql, values, lambda: self._ask(cursor, mine, values))
        return cursor

    def executemany(self, sql: str, seq_of_parameters: Iterable):
        cursor, rows = self._raw.cursor(), [tuple(each) for each in seq_of_parameters]
        mine = _own(self.engine, sql)
        self._run(sql, "(varias)", lambda: self._ask(cursor, mine, rows, cursor.executemany), len(rows))
        return cursor

    def _ask(self, cursor: _Cursor, sql: str, values, call: Callable | None = None) -> None:
        (call or cursor.execute)(sql, values)
        # ``IGNORE`` calla cualquier fallo, y aquí solo vale el de una fila que ya estaba
        if cursor.warning_count and sql.lstrip().startswith("INSERT IGNORE"):
            for _level, code, text in self._raw.show_warnings():
                if code != _DUPLICATE:
                    raise pymysql.err.DatabaseError(code, text)

    # ---- transacciones

    def _begin(self, lock: str) -> None:
        opened = not self.in_transaction
        if opened:
            self._send("START TRANSACTION")
            self.in_transaction, self._lost = True, False
        if not lock:
            return
        try:
            with self._errors():
                self._raw.cursor().execute("INSERT INTO named_locks (name) VALUES (%s) "
                                           "ON DUPLICATE KEY UPDATE name = name", (lock,))
        except sqlite3.Error:
            if opened:
                self._end(False)
            raise

    def _is_broken(self) -> bool:
        return self.in_transaction and self._lost

    def _end(self, saving: bool) -> None:
        if not self.in_transaction:
            return
        self.in_transaction = self._lost = False
        if self._raw.open or saving:         # cortada la conexión, el servidor ya la ha deshecho
            self._send("COMMIT" if saving else "ROLLBACK")

    # ---- todas las filas (transfer.py)

    @contextmanager
    def frozen(self) -> Iterator[None]:
        self._send("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        self._send("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        try:
            yield
        finally:
            self._send("ROLLBACK")

    def read_rows(self, table: str, columns: list[str]) -> Iterator[tuple]:
        with _same_errors(), self._raw.cursor(SSCursor) as cursor:
            cursor.execute(_own(self.engine, f"SELECT {', '.join(columns)} FROM {table}"), ())
            while rows := cursor.fetchmany(ROWS_AT_ONCE):
                yield from rows

    def replace_rows(self, tables: Iterable[tuple[str, list[str], Iterable[tuple]]]) -> None:
        """Con ``DELETE`` y no con ``TRUNCATE``, que aquí no se puede deshacer. Las filas llegan de una base de datos
        que ya cumplía sus claves ajenas: mientras, no se miran."""
        mine = table_names(self)
        self.begin_to_write("replace")
        try:
            self._send("SET foreign_key_checks = 0")
            for table in mine:
                self.execute(f"DELETE FROM {table}")
            for table, columns, rows in tables:
                self.execute(f"DELETE FROM {table}")            # lo que han contado los disparadores
                into = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})"
                left = iter(rows)
                while batch := list(islice(left, ROWS_AT_ONCE)):
                    self.executemany(into, batch)
            self.commit()
        except BaseException:
            self.rollback()
            raise
        finally:
            with suppress(sqlite3.Error):    # si se ha cortado, ya no hace falta
                self._send("SET foreign_key_checks = 1")
        self._send(_own(self.engine, f"ANALYZE TABLE {', '.join(mine)}"))

    # ---- cerrar

    def _close(self) -> None:
        if self._raw.open:
            self._raw.close()

    def is_alive(self) -> bool:
        if not self._raw.open:
            return False
        with selectors.DefaultSelector() as waiting:
            waiting.register(self._raw._sock, selectors.EVENT_READ)
            return not waiting.select(0)


def open_connection(url: str) -> MySQLConnection:
    return MySQLConnection(url)


# --------------------------------------------------------------------------- solo para leer (readonly.py)

def open_readonly(url: str, seconds: float) -> MySQLConnection:
    """Una conexión que no puede escribir, y que para lo que tarde más de ``seconds``."""
    conn = open_connection(url)
    conn._send("SET SESSION TRANSACTION READ ONLY")
    conn._send(f"SET max_statement_time = {seconds}" if conn.engine == MARIADB else
               f"SET max_execution_time = {seconds * 1000:.0f}")
    return conn


def plan(conn: MySQLConnection, sql: str) -> list[dict]:
    """El plan de una consulta tal como se apuntó. Aquí no se puede pedir sin sus valores: se le ponen otros."""
    asked = re.sub(r"\b(LIMIT|OFFSET) %(?:\(\w+\))?s", r"\1 1", _own(conn.engine, sql))
    asked = re.sub(r"%(?:\(\w+\))?s", "'1'", asked).replace("%%", "%")
    cursor = conn._raw.cursor()
    with _same_errors():
        cursor.execute(f"EXPLAIN FORMAT=TRADITIONAL {asked}")
    out = []
    for row in cursor.fetchall():
        kind, table, index, extra = (str(row[name] or "") for name in ("type", "table", "key", "Extra"))
        detail = (kind or "-") + (f" on {table}" if table else "") + (f" using {index}" if index else "")
        out.append({"id": len(out) + 1, "parent": 0, "detail": detail + (f" ({extra})" if extra else ""),
                    "full_scan": kind == "ALL" and not table.startswith("<"),
                    "temp": "temporary" in extra or "filesort" in extra})
    return out


# --------------------------------------------------------------------------- migraciones

def _all_tables(conn: MySQLConnection) -> dict[str, int]:
    """Las tablas de esta base de datos y lo que ocupa cada una, con sus índices."""
    return {row[0]: int(row[1] or 0) for row in conn.execute(
        "SELECT table_name, data_length + index_length FROM information_schema.tables "
        "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE'")}


def table_names(conn: MySQLConnection) -> list[str]:
    return sorted(set(_all_tables(conn)) - set(OWN_TABLES))


def table_bytes(conn: MySQLConnection) -> dict[str, int]:
    return _all_tables(conn)


def can_create(conn: MySQLConnection) -> bool:
    """Si la cuenta puede crear tablas y disparadores: se crea una y se borra. Si lo que no puede es lo segundo, lo dice
    el error, porque es cosa del servidor."""
    try:
        conn._send("CREATE TABLE storageweb_check (id BIGINT)")
    except sqlite3.OperationalError:
        return False
    try:
        conn._send("CREATE TRIGGER storageweb_check BEFORE DELETE ON storageweb_check FOR EACH ROW "
                   "SET @storageweb_check = 1")
    finally:
        conn._send("DROP TABLE storageweb_check")
    return True


def engine_name(conn: MySQLConnection) -> str:
    return f"{NAMES[conn.engine]} {conn.version}"


def schema_version(conn: MySQLConnection) -> int:
    if "schema_version" not in _all_tables(conn):
        return 0
    return conn.execute("SELECT version FROM schema_version").fetchone()[0]


def migrate(conn: MySQLConnection) -> list[int]:
    """Aplica las migraciones que faltan y devuelve sus números. Si otro proceso está en ello, se le espera. Una que se
    quedó a medias sigue por donde iba."""
    steps = translated(conn.engine)
    latest, applied = max(steps), []
    conn._send(f"SET lock_wait_timeout = {MIGRATING_SECONDS}")
    # El de la sesión y no una fila: cada ``CREATE`` lo soltaría. Es de todo el servidor: lleva la base
    lock = "CONCAT('storageweb ', LEFT(SHA2(DATABASE(), 256), 50))"
    if conn.execute(f"SELECT GET_LOCK({lock}, {MIGRATING_SECONDS})").fetchone()[0] != 1:
        raise BusyDatabaseError("another process is upgrading the database")
    try:
        current = schema_version(conn)
        if current > latest:
            raise UnknownSchemaError(False, current, latest)
        _prepare(conn)
        for number in range(current + 1, latest + 1):
            _migration(conn, steps.get(number, []))
            conn.execute("UPDATE schema_version SET version = ?, step = 0, is_done = 1", (number,))
            conn.commit()
            applied.append(number)
    finally:
        if conn._raw.open:
            conn.rollback()
            conn._send(f"DO RELEASE_LOCK({lock})")
            conn._send(f"SET lock_wait_timeout = {max(1, round(WAIT_SECONDS))}")
    return applied


def _prepare(conn: MySQLConnection) -> None:
    """Dónde se apunta por qué migración y por cuál de sus órdenes va, y los bloqueos con nombre."""
    end = f"CHARACTER SET utf8mb4 COLLATE {_TEXT_ORDER[conn.engine]}"
    conn._send("CREATE TABLE IF NOT EXISTS schema_version (id BIGINT PRIMARY KEY, version BIGINT NOT NULL, "
               f"step BIGINT NOT NULL, is_done BIGINT NOT NULL) {end}")
    conn._send(f"CREATE TABLE IF NOT EXISTS named_locks (name VARCHAR(64) PRIMARY KEY) {end}")
    conn.execute("INSERT INTO schema_version (id, version, step, is_done) VALUES (1, 0, 0, 1) ON CONFLICT DO NOTHING")
    conn.commit()


def _migration(conn: MySQLConnection, statements: list[str]) -> None:
    """Las órdenes de una migración, desde la que toque. Antes de cada una se apunta que se empieza: si se corta
    ahí, no se sabe si llegó a hacerse, y al repetirla vale que diga que ya lo estaba."""
    begun, is_done = conn.execute("SELECT step, is_done FROM schema_version").fetchone()

    def mark(step: int, done: bool) -> None:
        conn.execute("UPDATE schema_version SET step = ?, is_done = ?", (step, done))
    for step, statement in enumerate(statements, 1):
        if step < begun or step == begun and is_done:
            continue
        if statement.startswith(("INSERT", "UPDATE", "DELETE")):
            conn.begin_to_write()            # esta sí va con su apunte: las dos cosas o ninguna
            conn._send(statement)
            mark(step, True)
            conn.commit()
            continue
        mark(step, False)
        conn.commit()
        try:
            conn._send(statement)
        except sqlite3.Error as exc:
            if step == begun and exc.__cause__.args[0] in _ALREADY:
                continue
            if conn._raw.open:               # no se ha hecho: la próxima vez, sin dudas
                mark(step - 1, True)
                conn.commit()
            raise
