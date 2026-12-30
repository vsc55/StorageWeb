"""Conexión a SQLite y migraciones versionadas.

Las migraciones son ficheros ``migrations/NNN_descripcion.sql`` que se aplican en orden, cada una
en una transacción. La versión aplicada se guarda en ``PRAGMA user_version``. Pueden arrancar varios procesos a la
vez: las aplica uno y los demás esperan.

Reglas para añadir una migración:
  * Nuevo fichero con el siguiente número (``002_...sql``); nunca modificar una ya publicada.
  * Debe ser SQL válido para SQLite y no incluir BEGIN/COMMIT (se añaden automáticamente).
  * Si reconstruye una tabla (crear la nueva, copiar, borrar la vieja y renombrar), empieza por la
    línea ``-- foreign_keys: off``: se desactivan las claves ajenas durante la migración (si no, borrar
    la tabla vieja borraría en cascada sus filas relacionadas) y se comprueban antes de confirmarla.
"""
from __future__ import annotations

import functools
import ipaddress
import logging
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from .. import clock, metrics
from ..fsutil import durable
from ..text import fold

_log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
FINDER_MIGRATIONS_DIR = MIGRATIONS_DIR / "finder"      # las del índice de Buscar, que va en su archivo
MIGRATING_SECONDS = 300          # lo que se espera a que otro proceso acabe una migración: puede mover muchos datos
WAIT_SECONDS = 10                # lo que se espera a que otro acabe de escribir
FIRST_PAUSE_SECONDS, LAST_PAUSE_SECONDS = 0.0002, 0.001      # entre un intento de escribir y el siguiente
_MIGRATION_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
FK_OFF_MARKER = "-- foreign_keys: off"


now_iso = clock.now_iso      # los repositorios lo importan de aquí


# --------------------------------------------------------------------------- quién actúa (columnas de autoría)
# Cada tabla lleva created_at/updated_at y, las que crea o cambia una persona, created_by(_id)/updated_by(_id)
# (001_initial.sql, cabecera). Quién es lo dice, por orden: lo puesto con :func:`acting_as` (un trabajo en segundo
# plano con quien lo lanzó, la línea de órdenes «cli»), si no la fuente que registra la web (:func:`set_actor_source`:
# la persona de la petición, se lea por sesión, token o WebDAV) y, si no, «system» (el programador, el envío de
# notificaciones). Los repositorios lo leen con :func:`created`, :func:`updated_sql` y :func:`touched_sql`: las
# firmas de sus funciones no cambian.
SYSTEM = "system"
_ACTOR: ContextVar[tuple[int | None, str] | None] = ContextVar("storageweb_actor", default=None)
_SOURCE = None                # () -> (id, nombre) | None: la web (web/__init__) lo pone con la persona de la petición


def set_actor_source(fn) -> None:
    """Quién actúa cuando nadie lo ha dicho con :func:`acting_as`: ``fn()`` → ``(id, nombre)`` o ``None``."""
    global _SOURCE
    _SOURCE = fn


def actor() -> tuple[int | None, str]:
    """Quién actúa ahora: ``(id de su cuenta o None, nombre)``."""
    explicit = _ACTOR.get()
    if explicit is not None:
        return explicit
    found = _SOURCE() if _SOURCE is not None else None
    return found if found else (None, SYSTEM)


def set_actor(user_id: int | None, name: str | None):
    """Pone quién actúa en este contexto (una petición, un hilo); devuelve la marca para :func:`reset_actor`."""
    return _ACTOR.set((user_id, name or SYSTEM))


def reset_actor(token) -> None:
    _ACTOR.reset(token)


@contextmanager
def acting_as(user_id: int | None, name: str | None):
    """Lo de dentro, hecho por ``user_id``/``name`` (un trabajo en segundo plano, la línea de órdenes)."""
    token = set_actor(user_id, name)
    try:
        yield
    finally:
        reset_actor(token)


def created() -> dict:
    """Las columnas de quién crea una fila (``created_by``, ``created_by_id``), para el INSERT de una tabla de
    personas; ``created_at`` lo pone la base (de serie, ahora)."""
    user_id, name = actor()
    return {"created_by": name, "created_by_id": user_id}


def updated_sql() -> tuple[str, tuple]:
    """``("updated_at = ?, updated_by = ?, updated_by_id = ?", valores)``: lo que añade al SET el UPDATE de una tabla
    de personas."""
    user_id, name = actor()
    return "updated_at = ?, updated_by = ?, updated_by_id = ?", (clock.now_iso(), name, user_id)


def touched_sql() -> tuple[str, tuple]:
    """``("updated_at = ?", (ahora,))``: lo que añade al SET el UPDATE de una tabla del sistema (solo la fecha)."""
    return "updated_at = ?", (clock.now_iso(),)


def file_size(path: str) -> int:
    """Lo que ocupa en el disco un archivo de base de datos, con su WAL (lo escrito y aún no pasado al fichero)."""
    return sum(p.stat().st_size for p in (Path(path), Path(f"{path}-wal")) if p.exists())


def db_size(path: str) -> int:
    """Lo que ocupa la base de datos ``path``, con el índice de Buscar."""
    return file_size(path) + file_size(finder_path(path))


def escape_like(text: str) -> str:
    """``text`` para un ``LIKE`` con ``ESCAPE``: sus ``%``, ``_`` y barras invertidas no son comodines."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def contains(text: str) -> str:
    """El patrón ``LIKE`` de «contiene ``text``» (con sus comodines escapados: :func:`escape_like`)."""
    return "%" + escape_like(text) + "%"


def folded_like(expr: str) -> str:
    """La condición SQL de «``expr`` contiene el patrón, sin tildes ni mayúsculas» (``sw_fold(expr) LIKE ?``), con el
    patrón dos veces (``?`` ``?``: :func:`contains` de un texto ya plegado). ``sw_fold`` es Python y pasarle cada fila
    es lento (la auditoría entera, 2,7 s); ``LIKE`` ya no mira mayúsculas en ASCII y una fila solo ASCII queda igual al
    plegarla, así que solo pasan por ``sw_fold`` las que llevan algo fuera de ASCII: su largo en caracteres y en bytes
    (UTF-8) no coincide (más rápido que un ``GLOB``). El mismo resultado, unas diez veces antes."""
    return (f"(({expr}) LIKE ? ESCAPE '\\' OR (length({expr}) <> length(CAST({expr} AS BLOB)) "
            f"AND sw_fold({expr}) LIKE ? ESCAPE '\\'))")


def subtree(column: str, rel: str) -> tuple[str, tuple]:
    """``(condición, argumentos)`` SQL de «``rel`` y lo que tiene dentro» en la columna ``column`` (rutas
    relativas: ``informes`` casa con ``informes`` e ``informes/2026/a.pdf``, no con ``informes-viejos`` ni con
    ``Informes/a.pdf``)."""
    cond, args = inside(column, rel)
    return f"({column} = ? OR {cond})", (rel, *args)


def inside(column: str, rel: str) -> tuple[str, tuple]:
    """``(condición, argumentos)`` SQL de «lo que hay dentro de ``rel``» (sin ella). Por orden, no con ``LIKE``:
    distingue mayúsculas de minúsculas (``Informes`` e ``informes`` son dos carpetas en Linux o en S3) y usa el índice.
    Lo que empieza por ``rel/`` va entre ``rel/`` y ``rel0``: el ``0`` es el carácter que sigue a la barra."""
    return f"({column} >= ? AND {column} < ?)", (rel + "/", rel + "0")


def owner_filter(user_id: int | None, column: str = "user_id") -> tuple[str, tuple]:
    """``(condición, argumentos)`` para quedarse con las filas de ``user_id`` (``None``: todas). En la carpeta
    personal cada uno tiene la suya: lo que se mueve o se borra allí solo toca las filas de quien lo hace."""
    return ("", ()) if user_id is None else (f" AND {column} = ?", (user_id,))


def update_row(conn: sqlite3.Connection, table: str, row_id: int, fields: dict, allowed: set[str]) -> None:
    """``UPDATE <table> SET … WHERE id = ?`` con ``fields`` (ya preparados por el repositorio). Las columnas salen de
    ``allowed`` (nunca de quien llama: ``ValueError`` si pide otra); ``table`` es siempre un literal del repositorio.
    Pone también quién y cuándo (:func:`updated_sql`)."""
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Campos no actualizables: {', '.join(sorted(unknown))}")
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)  # claves validadas contra ``allowed``
    stamp, values = updated_sql()               # quién y cuándo (todas las que usan esto son de personas)
    conn.execute(f"UPDATE {table} SET {sets}, {stamp} WHERE id = ?", (*fields.values(), *values, row_id))
    conn.commit()


def begin_immediate(conn: StorageConnection | FinderConnection) -> None:
    """Empieza una transacción de escritura ya (``BEGIN IMMEDIATE``), salvo que haya una abierta: nadie más escribe
    hasta su ``commit``. :func:`write_lock` la envuelve con el ``commit``/``rollback``."""
    if not conn.in_transaction:
        conn.begin_to_write()


@contextmanager
def write_lock(conn: sqlite3.Connection):
    """Una transacción de escritura desde ya (``BEGIN IMMEDIATE``): nadie más escribe en la base de datos hasta el
    primer ``commit`` de dentro (el de los repositorios), así que lo que se comprueba antes de él sigue valiendo al
    escribir (p. ej. que queda otro administrador: dos que se quitan el rol a la vez). Si algo falla antes, se
    deshace. Dentro de una transacción ya abierta no hace nada."""
    if conn.in_transaction:
        yield
        return
    begin_immediate(conn)
    try:
        yield
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    if conn.in_transaction:
        conn.commit()


@functools.lru_cache(maxsize=64)
def _network(text: str):
    return ipaddress.ip_network(text, strict=False)


def in_network_sql(column: str, network: str) -> tuple[str, list]:
    """La condición SQL de «``column`` (una IP en texto) está en la red ``network``» y sus argumentos. ``sw_in_net`` es
    Python y pasarle cada fila es lento (la auditoría entera, 0,65 s): en IPv4 con un prefijo de octetos enteros
    (``/8``, ``/16``, ``/24``, ``/32``, lo habitual) basta con cómo empieza la dirección (``LIKE '192.168.%'``), sin
    Python; con otro prefijo, primero los octetos que tienen en común todas las de la red y solo esas pasan por
    ``sw_in_net``; en IPv6, solo las que llevan «:». Una red que no vale no casa con nada."""
    try:
        net = _network(network)
    except ValueError:
        return "0", []
    if net.version == 4:
        whole = net.prefixlen // 8
        octets = str(net.network_address).split(".")[:whole]
        if net.prefixlen % 8 == 0:
            if whole == 4:
                return f"{column} = ?", [str(net.network_address)]
            # Solo cifras y puntos (una IPv4): un texto que no es una IP no casa, como con sw_in_net
            ip_shape = f"{column} LIKE '%.%.%.%' AND {column} NOT GLOB '*[^0-9.]*'"
            return (f"{column} LIKE ? ESCAPE '\\' AND {ip_shape}", [escape_like(".".join(octets) + ".") + "%"]) \
                if whole else (ip_shape, [])
        start = escape_like(".".join(octets) + ".") if whole else ""
        return f"{column} LIKE ? ESCAPE '\\' AND sw_in_net({column}, ?)", [start + "%", network]
    return f"instr({column}, ':') > 0 AND sw_in_net({column}, ?)", [network]


def in_network(ip: str | None, network: str | None) -> int:
    """``sw_in_net(ip, red)`` en SQL: 1 si la dirección está en la red (``203.0.113.0/24``, ``2001:db8::/32``); 0 si
    no, si una de las dos no vale o son de familias distintas."""
    if not ip or not network:
        return 0
    try:
        return int(ipaddress.ip_address(ip) in _network(network))
    except ValueError:
        return 0


# --------------------------------------------------------------------------- las conexiones
# Dos archivos: la base de datos y, al lado, el índice de Buscar (ADR 0031). Así, lo que se va escribiendo en el índice
# no hace esperar a los demás, y no gasta en asegurar en el disco algo que se puede rehacer. No se unen con ``ATTACH``:
# ``BEGIN IMMEDIATE`` bloquearía los dos.

def finder_path(db_path: str) -> str:
    """El archivo del índice de Buscar de la base de datos ``db_path``: ``storageweb.db`` → ``storageweb-finder.db``."""
    if db_path == ":memory:":
        return db_path
    path = Path(db_path)
    return str(path.with_name(f"{path.stem}-finder{path.suffix}"))


class BusyDatabaseError(sqlite3.OperationalError):
    """Se ha esperado :data:`WAIT_SECONDS` para escribir y no ha llegado el turno: hay demasiado que escribir."""

    sqlite_errorcode = sqlite3.SQLITE_BUSY


_queues: dict[str, threading.Lock] = {}  # de cada archivo, los hilos de este proceso que esperan para escribir


class Writer(sqlite3.Connection):
    """Una conexión que espera su turno para escribir, y lo mide. SQLite deja escribir a uno solo cada vez, y
    ``sqlite3`` empieza la transacción con la primera escritura: aquí se empieza justo antes, aparte, y lo que tarda es
    la espera.

    No se espera como lo hace SQLite, que duerme cada vez más (y en Windows, 15 ms como poco): con muchos a la vez, a
    unos pocos no les llegaba el turno en segundos. Los hilos de este proceso van en orden y compite solo el primero."""

    file = ""                             # de qué archivo es, en las métricas
    wait_seconds: float | None = None     # lo que espera; sin él, WAIT_SECONDS

    def __init__(self, database: str, *args, **options):
        super().__init__(database, *args, **options)
        self._queue = _queues.setdefault(str(database), threading.Lock())

    def begin_to_write(self) -> None:
        """Empieza a escribir (``BEGIN IMMEDIATE``): nadie más escribe hasta el ``commit``. :class:`BusyDatabaseError`
        si no llega el turno."""
        started = time.perf_counter()
        try:
            self._wait_turn(self.wait_seconds or WAIT_SECONDS)
        finally:
            metrics.inc("storageweb_db_wait_seconds_sum", time.perf_counter() - started, file=self.file)
            metrics.inc("storageweb_db_wait_seconds_count", file=self.file)

    def _wait_turn(self, seconds: float) -> None:
        limit = time.monotonic() + seconds
        if not self._queue.acquire(timeout=seconds):
            raise BusyDatabaseError("database is locked")
        pause = FIRST_PAUSE_SECONDS
        execute = super().execute
        try:
            execute("PRAGMA busy_timeout=0")
            while True:
                try:
                    execute("BEGIN IMMEDIATE")
                    return
                except sqlite3.OperationalError as exc:
                    # Con una consulta suya a medias que ya se ha quedado atrás (SNAPSHOT), esperar no sirve
                    if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY \
                            or exc.sqlite_errorcode == sqlite3.SQLITE_BUSY_SNAPSHOT:
                        raise
                    if time.monotonic() >= limit:
                        raise BusyDatabaseError(str(exc)) from exc
                time.sleep(pause)
                pause = min(pause * 2, LAST_PAUSE_SECONDS)
        finally:
            execute(f"PRAGMA busy_timeout={WAIT_SECONDS * 1000:.0f}")
            self._queue.release()

    def begin_if_writes(self, sql: str) -> None:
        """Lo que hace ``sqlite3`` por su cuenta con las mismas cuatro órdenes, si no hay ya una transacción."""
        if not self.in_transaction and self.isolation_level is not None \
                and sql.lstrip()[:7].rstrip().upper() in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
            self.begin_to_write()

    def execute(self, sql, parameters=()):
        self.begin_if_writes(sql)
        return super().execute(sql, parameters)

    def executemany(self, sql, seq_of_parameters):
        self.begin_if_writes(sql)
        return super().executemany(sql, seq_of_parameters)


class FinderConnection(Writer):
    """La del índice de Buscar (:meth:`StorageConnection.finder`)."""

    file = "finder"

    def finder(self, *, writing: bool = False) -> FinderConnection:
        """Ella misma: una función del repositorio puede llamar a otra con lo que recibió o con esta."""
        return self


class StorageConnection(Writer):
    """La de la base de datos. La del índice de Buscar se abre la primera vez que se usa (:meth:`finder`) y va con ella:
    ``commit``, ``rollback`` y ``close`` son de las dos."""

    file = "main"
    finder_class: type[FinderConnection] = FinderConnection

    def __init__(self, database: str, *args, **options):
        super().__init__(database, *args, **options)
        self.db_path = str(database)
        self._any_thread = not options.get("check_same_thread", True)
        self._finder: FinderConnection | None = None

    def finder(self, *, writing: bool = False) -> FinderConnection:
        """La conexión con el índice. Para escribir (``writing``), antes que en la base de datos: dos que escribieran en
        los dos archivos en distinto orden se esperarían la una a la otra. ``RuntimeError`` si no se hace así."""
        if self._finder is None:
            self._finder = _open_finder(finder_path(self.db_path), self.finder_class, self._any_thread)
        if writing and self.in_transaction and not self._finder.in_transaction:
            raise RuntimeError("Se escribe primero en el índice de Buscar y después en la base de datos")
        return self._finder

    def opened(self) -> list[sqlite3.Connection]:
        """Ella y, si se ha abierto, la del índice."""
        return [self] if self._finder is None else [self, self._finder]

    def commit(self) -> None:
        """Primero la base de datos: con un corte entre las dos, el índice vuelve a ver el cambio y lo cuenta otra vez.
        Al revés, un caso de Integridad se perdería."""
        super().commit()
        if self._finder is not None:
            self._finder.commit()

    def rollback(self) -> None:
        super().rollback()
        if self._finder is not None:
            self._finder.rollback()

    def close_finder(self) -> None:
        if self._finder is not None:
            self._finder.close()
            self._finder = None

    def close(self) -> None:
        self.close_finder()
        super().close()


def is_free(conn: sqlite3.Connection) -> bool:
    """Si no tiene ninguna consulta a medias. SQLite no lo dice, pero no deja cambiar una función mientras la haya."""
    try:
        conn.create_function("sw_free", 0, _nothing)
        return True
    except sqlite3.Error:
        return False


def _nothing() -> None:
    """La función ``sw_free`` de SQL: no hace nada."""


def _use_wal(conn: sqlite3.Connection) -> None:
    """El diario WAL. Con una base de datos nueva, si otro proceso lo está poniendo también, SQLite no espera: falla."""
    limit = time.monotonic() + WAIT_SECONDS
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY or time.monotonic() > limit:
                raise
            time.sleep(0.02)


def prepare(conn: sqlite3.Connection, synchronous: str) -> None:
    conn.row_factory = sqlite3.Row
    # Comparar sin tildes ni mayúsculas en SQL (text.fold), donde no hay una columna ya plegada (la auditoría)
    conn.create_function("sw_fold", 1, lambda v: fold(v) if v is not None else None, deterministic=True)
    conn.create_function("sw_in_net", 2, in_network, deterministic=True)
    conn.create_function("sw_free", 0, _nothing)
    _use_wal(conn)
    conn.execute(f"PRAGMA synchronous={synchronous}")
    conn.execute("PRAGMA foreign_keys=ON")


_FINDER_LOCK = threading.Lock()          # crear el archivo del índice, uno a la vez


def _open_finder(path: str, factory: type[FinderConnection], any_thread: bool) -> FinderConnection:
    """Abre el índice y, si no está (se ha borrado) o le faltan migraciones, lo pone al día. Siempre con ``NORMAL``:
    tras un corte de luz puede faltar lo último, y la tarea lo vuelve a mirar."""
    conn = sqlite3.connect(path, timeout=WAIT_SECONDS, factory=factory, check_same_thread=not any_thread)
    try:
        prepare(conn, "NORMAL")
        if schema_version(conn) < _latest_finder():
            with _FINDER_LOCK:
                migrate(conn, FINDER_MIGRATIONS_DIR)
    except BaseException:
        conn.close()
        raise
    return conn


@functools.cache
def _latest_finder() -> int:
    return available_migrations(FINDER_MIGRATIONS_DIR)[-1][0]


def prepare_finder(conn: StorageConnection) -> None:
    """Al arrancar: el índice, listo para usarse. Si está dañado o es de una versión más nueva, se tira y se rehace."""
    try:
        if schema_version(conn.finder()) <= _latest_finder():
            return
        reason = "from a newer version"
    except sqlite3.OperationalError:          # ocupado, sin permiso, sin sitio…: no es culpa del archivo
        raise
    except sqlite3.DatabaseError as exc:
        reason = str(exc)
    path = finder_path(conn.db_path)
    _log.warning("The search index %s cannot be used (%s): it is created again and will be filled in the next rounds",
                 path, reason)
    conn.close_finder()
    for suffix in ("", "-wal", "-shm"):
        Path(path + suffix).unlink(missing_ok=True)
    conn.finder()


FINDER_OUT = 8                           # la migración que saca el índice de la base de datos
_MOVED_OUT = {"finder_folders": "*", "finder_files": "*", "finder_moves": "*", "finder_text": "rowid, *"}


def _copy_finder(conn: StorageConnection) -> None:
    """Antes de :data:`FINDER_OUT`: lo que el índice tenía en la base de datos pasa a su archivo, en lugar de lo que
    hubiera (al restaurar una copia de antes, lo de esa copia). Con ``before`` unida, la transacción bloquea los dos
    archivos: si otro proceso ya la ha aplicado, se ve aquí."""
    finder = conn.finder(writing=True)
    finder.execute("ATTACH DATABASE ? AS before", (conn.db_path,))
    try:
        with _patient(finder):
            begin_immediate(finder)
        if finder.execute("PRAGMA before.user_version").fetchone()[0] >= FINDER_OUT:
            finder.rollback()
            return
        for table, what in _MOVED_OUT.items():
            columns = [row[1] for row in finder.execute(f"PRAGMA before.table_info({table})")]
            names = ", ".join((["rowid"] if what.startswith("rowid") else []) + columns)
            finder.execute(f"DELETE FROM main.{table}")
            finder.execute(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM before.{table}")
        finder.commit()
    except BaseException:
        finder.rollback()
        raise
    finally:
        finder.execute("DETACH DATABASE before")


def connect(db_path: str, factory: type[StorageConnection] = StorageConnection, *,
            any_thread: bool = False) -> StorageConnection:
    """La conexión a la base de datos. ``factory``: otra clase de conexión (en desarrollo, la que cronometra cada
    consulta: ``web/devtools.TimedConnection``). ``any_thread``: puede pasar de un hilo a otro, nunca en dos a la vez
    (``db/pool.py``); sin él, SQLite se niega."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=WAIT_SECONDS, factory=factory, check_same_thread=not any_thread)
    prepare(conn, "FULL" if durable() else "NORMAL")       # ``durability`` (ADR 0027)
    return conn


def available_migrations(folder: Path | None = None) -> list[tuple[int, Path]]:
    """``[(número, archivo)]`` de las migraciones (de ``folder``; sin ella, las de la base de datos), en orden.
    ``RuntimeError`` si falta un número o hay dos con el mismo: no se aplica ninguna."""
    folder = folder or MIGRATIONS_DIR
    found = []
    for path in folder.iterdir():
        match = _MIGRATION_RE.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    found.sort()
    versions = [v for v, _ in found]
    if versions != list(range(1, len(versions) + 1)):
        raise RuntimeError(f"Migraciones no consecutivas en {folder}: {versions}")
    return found


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def journal_mode(conn: sqlite3.Connection) -> str:
    """El modo del diario (``wal`` en uso normal), en mayúsculas."""
    return str(conn.execute("PRAGMA journal_mode").fetchone()[0]).upper()


def integrity_ok(conn: sqlite3.Connection) -> bool:
    """Si la base de datos pasa ``PRAGMA integrity_check`` (las copias de seguridad, al hacerlas y al restaurarlas)."""
    return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def integrity_problems(conn: StorageConnection, limit: int = 5) -> list[str]:
    """Lo que encuentra ``PRAGMA integrity_check`` en los dos archivos (los primeros ``limit`` problemas de cada uno);
    vacío = están bien."""
    found = []
    for name, opened in (("", lambda: conn), (f"{Path(finder_path(conn.db_path)).name}: ", conn.finder)):
        try:
            rows = [str(row[0]) for row in opened().execute(f"PRAGMA integrity_check({int(limit)})")]
        except sqlite3.OperationalError:             # ocupada, sin permiso…: no se sabe
            raise
        except sqlite3.DatabaseError as exc:         # tan dañada que no se puede ni mirar entera
            rows = [str(exc)]
        found += [] if rows == ["ok"] else [name + row for row in rows]
    return found


def db_file(conn: sqlite3.Connection) -> str:
    """El fichero de la base de datos de ``conn`` (vacío en una en memoria)."""
    row = next((r for r in conn.execute("PRAGMA database_list") if r[1] == "main"), None)
    return str(row[2] or "") if row else ""


def _of(conn: StorageConnection, table: str) -> sqlite3.Connection:
    """La conexión donde está ``table``: las ``finder_*``, en el índice."""
    return conn.finder() if table.startswith("finder_") else conn


def page_stats(conn: StorageConnection) -> dict[str, int]:
    """Las páginas de los dos ficheros: su tamaño, cuántas hay y cuántas están libres (lo que recuperaría compactar)."""
    both = (conn, conn.finder())
    return {"page_size": conn.execute("PRAGMA page_size").fetchone()[0],
            "pages": sum(c.execute("PRAGMA page_count").fetchone()[0] for c in both),
            "free": sum(c.execute("PRAGMA freelist_count").fetchone()[0] for c in both)}


def table_bytes(conn: StorageConnection) -> dict[str, int] | None:
    """Lo que ocupa cada tabla con sus índices (``dbstat``), o None si este SQLite no lo trae: es una opción de
    compilación (``SQLITE_ENABLE_DBSTAT_VTAB``) que el de Python para Windows no lleva y el de muchas distribuciones
    de Linux sí. Recorre todas las páginas: quien lo llama lo recuerda un rato."""
    try:
        rows = [row for each in (conn, conn.finder()) for row in each.execute(
            "SELECT m.tbl_name, SUM(s.pgsize) FROM dbstat s JOIN sqlite_master m ON m.name = s.name "
            "GROUP BY m.tbl_name")]
    except sqlite3.OperationalError:
        return None
    return {str(name): int(size or 0) for name, size in rows}


def sqlite_version() -> str:
    """La versión de SQLite con la que trabaja Python."""
    return sqlite3.sqlite_version


def ping(conn: sqlite3.Connection) -> None:
    """Una consulta mínima: lanza ``types.DatabaseError`` si la base de datos no responde (``/healthz``)."""
    conn.execute("SELECT 1").fetchone()


def _by_file(conn: StorageConnection, tables: list[str]) -> list[tuple[sqlite3.Connection, list[int]]]:
    """Qué posiciones de ``tables`` se preguntan a cada conexión (:func:`_of`)."""
    found: dict[int, tuple[sqlite3.Connection, list[int]]] = {}
    for i, table in enumerate(tables):
        where = _of(conn, table)
        found.setdefault(id(where), (where, []))[1].append(i)
    return list(found.values())


def row_counts(conn: StorageConnection, tables) -> dict[str, int]:
    """Cuántas filas tiene cada una de ``tables`` (nombres fijos del código, nunca lo que llega de fuera), en una
    consulta por archivo."""
    tables = list(tables)
    out = {}
    for where, mine in _by_file(conn, tables):
        names = [tables[i] for i in mine]
        parts = ", ".join(f"(SELECT COUNT(*) FROM {table})" for table in names)
        out.update(zip(names, where.execute(f"SELECT {parts}").fetchone(), strict=True))
    return out


def table_ages(conn: StorageConnection, specs: dict) -> dict[str, tuple[int, str | None]]:
    """Cuántas filas y la fecha más antigua de varias tablas en una consulta por archivo: ``specs`` = clave → ``(tabla,
    columna de fecha, condición)`` (nombres y condiciones fijos del código, nunca lo que llega de fuera)."""
    keys = list(specs)
    out = {}
    for home, mine in _by_file(conn, [specs[key][0] for key in keys]):
        parts = []
        for i in mine:
            table, column, where = specs[keys[i]]
            parts += [f"(SELECT COUNT(*) FROM {table} WHERE {where})",
                      f"(SELECT MIN({column}) FROM {table} WHERE {where})"]
        row = home.execute(f"SELECT {', '.join(parts)}").fetchone()
        out.update({keys[i]: (row[n * 2], row[n * 2 + 1]) for n, i in enumerate(mine)})
    return out


def count_by_month(conn: StorageConnection, table: str, column: str, condition: str = "1") -> dict[str, int]:
    """Cuántas filas de ``table`` hay de cada mes (``"2026-11"`` → n) según la fecha ISO de ``column`` (nombres y
    condición fijos del código)."""
    rows = _of(conn, table).execute(f"SELECT substr({column}, 1, 7), COUNT(*) FROM {table} "
                                    f"WHERE ({condition}) AND {column} IS NOT NULL GROUP BY 1").fetchall()
    return {str(month): int(n) for month, n in rows if month}


def count_before(conn: StorageConnection, table: str, column: str, before: str, condition: str = "1") -> int:
    """Cuántas filas de ``table`` tienen ``column`` antes de ``before`` (y cumplen ``condition``): lo que borraría una
    limpieza (nombres y condición fijos del código)."""
    return _of(conn, table).execute(f"SELECT COUNT(*) FROM {table} WHERE ({condition}) AND {column} < ?",
                                    (before,)).fetchone()[0]


def vacuum(conn: StorageConnection) -> None:
    """Compacta la base de datos y el índice (con el diario WAL vaciado antes y después)."""
    conn.commit()
    for each in (conn, conn.finder()):
        each.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        each.execute("VACUUM")
        each.execute("PRAGMA wal_checkpoint(TRUNCATE)")


class UnknownSchemaError(Exception):
    """La base de datos no es de este esquema: ``older``, de una versión anterior a la ``001`` de ahora, que no se puede
    actualizar; si no, de una más nueva, con migraciones que aquí no están. ``version`` es la suya y ``latest``, la última
    de aquí."""

    def __init__(self, older: bool, version: int, latest: int):
        super().__init__(f"Unknown database schema {version} ({'older' if older else 'newer'}; latest known: {latest})")
        self.older = older
        self.version = version
        self.latest = latest


class LockedDatabaseError(Exception):
    """La base de datos no se puede usar: otro programa la tiene cogida, o está en un disco de red que no deja
    bloquearla como SQLite necesita (SMB)."""


def check_schema(conn: sqlite3.Connection) -> None:
    """:class:`UnknownSchemaError` si la base de datos no es de este esquema. El número no basta: la cuenta volvió a empezar
    al fundir las migraciones (la 0.9.0 iba por la 30), así que las de antes se conocen porque no tienen ``state``."""
    version, latest = schema_version(conn), available_migrations()[-1][0]
    if version == 0:                     # nueva, todavía sin tablas
        return
    older = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'state'").fetchone() is None
    if older or version > latest:
        raise UnknownSchemaError(older, version, latest)


@contextmanager
def _patient(conn: Writer):
    """Dentro se espera a otro proceso lo que dure su migración."""
    conn.wait_seconds = MIGRATING_SECONDS
    try:
        yield
    finally:
        conn.wait_seconds = None


def _statements(sql: str):
    """Las órdenes de ``sql``, de una en una. ``executescript`` las haría todas, pero antes confirma la transacción que
    haya, y aquí hace falta dentro de una."""
    pending = ""
    for piece in re.split(r"(?<=;)", sql):
        pending += piece
        if sqlite3.complete_statement(pending):      # el «;» no era de un texto, de un comentario ni de un disparador
            yield pending
            pending = ""
    yield pending


def migrate(conn: StorageConnection | FinderConnection, folder: Path | None = None) -> list[int]:
    """Aplica las migraciones pendientes (las de ``folder``: :func:`available_migrations`). Devuelve las versiones
    aplicadas; las que se le adelante otro proceso, no. Una base de datos de otro esquema no se toca
    (:func:`check_schema`)."""
    if folder is None:
        check_schema(conn)
    applied = []
    for version, path in available_migrations(folder):
        current = schema_version(conn)
        if version <= current:
            continue
        if folder is None and version == FINDER_OUT and current:
            _copy_finder(conn)
        sql = path.read_text(encoding="utf-8")
        rebuild = sql.lstrip().startswith(FK_OFF_MARKER)
        if rebuild:
            conn.execute("PRAGMA foreign_keys=OFF")  # no tiene efecto dentro de una transacción
        try:
            with _patient(conn):
                begin_immediate(conn)
            if schema_version(conn) >= version:          # la ha aplicado otro proceso mientras se esperaba
                conn.rollback()
                continue
            for statement in _statements(sql):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version}")
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise sqlite3.IntegrityError(f"Migration {version:03d} breaks foreign keys: {len(broken)} rows")
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            if rebuild:
                conn.execute("PRAGMA foreign_keys=ON")
        applied.append(version)
    return applied


def init_db(db_path: str) -> list[int]:
    try:
        conn = connect(db_path)
        try:
            applied = migrate(conn)
            prepare_finder(conn)
            return applied
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        raise LockedDatabaseError(db_path) from exc
