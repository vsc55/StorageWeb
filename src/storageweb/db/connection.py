"""Conexión a SQLite y migraciones versionadas.

Las migraciones son ficheros ``migrations/NNN_descripcion.sql`` que se aplican en orden, cada una
en una transacción. La versión aplicada se guarda en ``PRAGMA user_version``.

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
import re
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from .. import clock
from ..fsutil import durable
from ..text import fold

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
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


def db_size(path: str) -> int:
    """Lo que ocupa la base de datos en el disco, con su WAL (lo escrito y aún no pasado al fichero)."""
    return sum(p.stat().st_size for p in (Path(path), Path(f"{path}-wal")) if p.exists())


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


def begin_immediate(conn: sqlite3.Connection) -> None:
    """Empieza una transacción de escritura ya (``BEGIN IMMEDIATE``), salvo que haya una abierta: nadie más escribe
    hasta su ``commit``. :func:`write_lock` la envuelve con el ``commit``/``rollback``."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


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


def connect(db_path: str, factory: type[sqlite3.Connection] = sqlite3.Connection, *,
            any_thread: bool = False) -> sqlite3.Connection:
    """La conexión a la base de datos. ``factory``: otra clase de conexión (en desarrollo, la que cronometra cada
    consulta: ``web/devtools.TimedConnection``). ``any_thread``: puede pasar de un hilo a otro, nunca en dos a la vez
    (``db/pool.py``); sin él, SQLite se niega."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10, factory=factory, check_same_thread=not any_thread)
    conn.row_factory = sqlite3.Row
    # Comparar sin tildes ni mayúsculas en SQL (text.fold), donde no hay una columna ya plegada (la auditoría)
    conn.create_function("sw_fold", 1, lambda v: fold(v) if v is not None else None, deterministic=True)
    conn.create_function("sw_in_net", 2, in_network, deterministic=True)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(f"PRAGMA synchronous={'FULL' if durable() else 'NORMAL'}")     # ``durability`` (ADR 0027)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def available_migrations() -> list[tuple[int, Path]]:
    """``[(número, archivo)]`` de las migraciones, en orden. ``RuntimeError`` si falta un número o hay dos con el
    mismo: no se aplica ninguna."""
    found = []
    for path in MIGRATIONS_DIR.iterdir():
        match = _MIGRATION_RE.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    found.sort()
    versions = [v for v, _ in found]
    if versions != list(range(1, len(versions) + 1)):
        raise RuntimeError(f"Migraciones no consecutivas en {MIGRATIONS_DIR}: {versions}")
    return found


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def journal_mode(conn: sqlite3.Connection) -> str:
    """El modo del diario (``wal`` en uso normal), en mayúsculas."""
    return str(conn.execute("PRAGMA journal_mode").fetchone()[0]).upper()


def integrity_ok(conn: sqlite3.Connection) -> bool:
    """Si la base de datos pasa ``PRAGMA integrity_check`` (las copias de seguridad, al hacerlas y al restaurarlas)."""
    return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def integrity_problems(conn: sqlite3.Connection, limit: int = 5) -> list[str]:
    """Lo que encuentra ``PRAGMA integrity_check`` (los primeros ``limit`` problemas); vacío = está bien."""
    found = [str(row[0]) for row in conn.execute(f"PRAGMA integrity_check({int(limit)})")]
    return [] if found == ["ok"] else found


def db_file(conn: sqlite3.Connection) -> str:
    """El fichero de la base de datos de ``conn`` (vacío en una en memoria)."""
    row = next((r for r in conn.execute("PRAGMA database_list") if r[1] == "main"), None)
    return str(row[2] or "") if row else ""


def page_stats(conn: sqlite3.Connection) -> dict[str, int]:
    """Las páginas del fichero: su tamaño, cuántas hay y cuántas están libres (lo que recuperaría compactar)."""
    return {"page_size": conn.execute("PRAGMA page_size").fetchone()[0],
            "pages": conn.execute("PRAGMA page_count").fetchone()[0],
            "free": conn.execute("PRAGMA freelist_count").fetchone()[0]}


def table_bytes(conn: sqlite3.Connection) -> dict[str, int] | None:
    """Lo que ocupa cada tabla con sus índices (``dbstat``), o None si este SQLite no lo trae: es una opción de
    compilación (``SQLITE_ENABLE_DBSTAT_VTAB``) que el de Python para Windows no lleva y el de muchas distribuciones
    de Linux sí. Recorre todas las páginas: quien lo llama lo recuerda un rato."""
    try:
        rows = conn.execute("SELECT m.tbl_name, SUM(s.pgsize) FROM dbstat s JOIN sqlite_master m ON m.name = s.name "
                            "GROUP BY m.tbl_name").fetchall()
    except sqlite3.OperationalError:
        return None
    return {str(name): int(size or 0) for name, size in rows}


def sqlite_version() -> str:
    """La versión de SQLite con la que trabaja Python."""
    return sqlite3.sqlite_version


def ping(conn: sqlite3.Connection) -> None:
    """Una consulta mínima: lanza :class:`sqlite3.Error` si la base de datos no responde (``/healthz``)."""
    conn.execute("SELECT 1").fetchone()


def row_counts(conn: sqlite3.Connection, tables) -> dict[str, int]:
    """Cuántas filas tiene cada una de ``tables`` (nombres fijos del código, nunca lo que llega de fuera), en una
    sola consulta."""
    tables = list(tables)
    if not tables:
        return {}
    parts = ", ".join(f"(SELECT COUNT(*) FROM {table})" for table in tables)
    return dict(zip(tables, conn.execute(f"SELECT {parts}").fetchone(), strict=True))


def table_ages(conn: sqlite3.Connection, specs: dict) -> dict[str, tuple[int, str | None]]:
    """Cuántas filas y la fecha más antigua de varias tablas en una consulta: ``specs`` = clave → ``(tabla, columna
    de fecha, condición)`` (nombres y condiciones fijos del código, nunca lo que llega de fuera)."""
    keys = list(specs)
    if not keys:
        return {}
    parts = []
    for key in keys:
        table, column, where = specs[key]
        parts += [f"(SELECT COUNT(*) FROM {table} WHERE {where})", f"(SELECT MIN({column}) FROM {table} WHERE {where})"]
    row = conn.execute(f"SELECT {', '.join(parts)}").fetchone()
    return {key: (row[i * 2], row[i * 2 + 1]) for i, key in enumerate(keys)}


def count_by_month(conn: sqlite3.Connection, table: str, column: str, condition: str = "1") -> dict[str, int]:
    """Cuántas filas de ``table`` hay de cada mes (``"2026-11"`` → n) según la fecha ISO de ``column`` (nombres y
    condición fijos del código)."""
    rows = conn.execute(f"SELECT substr({column}, 1, 7), COUNT(*) FROM {table} WHERE ({condition}) AND {column} IS NOT NULL "
                        "GROUP BY 1").fetchall()
    return {str(month): int(n) for month, n in rows if month}


def count_before(conn: sqlite3.Connection, table: str, column: str, before: str, condition: str = "1") -> int:
    """Cuántas filas de ``table`` tienen ``column`` antes de ``before`` (y cumplen ``condition``): lo que borraría una
    limpieza (nombres y condición fijos del código)."""
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE ({condition}) AND {column} < ?",
                        (before,)).fetchone()[0]


def vacuum(conn: sqlite3.Connection) -> None:
    """Compacta la base de datos (con el diario WAL vaciado antes y después)."""
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute("VACUUM")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


class UnknownSchemaError(Exception):
    """La base de datos no es de este esquema: ``older``, de una versión anterior a la ``001`` de ahora, que no se puede
    actualizar; si no, de una más nueva, con migraciones que aquí no están. ``version`` es la suya y ``latest``, la última
    de aquí."""

    def __init__(self, older: bool, version: int, latest: int):
        super().__init__(f"Unknown database schema {version} ({'older' if older else 'newer'}; latest known: {latest})")
        self.older = older
        self.version = version
        self.latest = latest


def check_schema(conn: sqlite3.Connection) -> None:
    """:class:`UnknownSchemaError` si la base de datos no es de este esquema. El número no basta: la cuenta volvió a empezar
    al fundir las migraciones (la 0.9.0 iba por la 30), así que las de antes se conocen porque no tienen ``state``."""
    version, latest = schema_version(conn), available_migrations()[-1][0]
    if version == 0:                     # nueva, todavía sin tablas
        return
    older = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'state'").fetchone() is None
    if older or version > latest:
        raise UnknownSchemaError(older, version, latest)


def migrate(conn: sqlite3.Connection) -> list[int]:
    """Aplica las migraciones pendientes. Devuelve las versiones aplicadas. Una base de datos de otro esquema no se toca
    (:func:`check_schema`)."""
    check_schema(conn)
    applied = []
    current = schema_version(conn)
    for version, path in available_migrations():
        if version <= current:
            continue
        sql = path.read_text(encoding="utf-8")
        rebuild = sql.lstrip().startswith(FK_OFF_MARKER)
        if rebuild:
            conn.execute("PRAGMA foreign_keys=OFF")  # no tiene efecto dentro de una transacción
        try:
            conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {version};")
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
    conn = connect(db_path)
    try:
        return migrate(conn)
    finally:
        conn.close()
