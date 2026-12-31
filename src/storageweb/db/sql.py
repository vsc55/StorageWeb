"""Las piezas del SQL de los repositorios (ADR 0026). Las consultas se escriben de manera que valgan en SQLite,
PostgreSQL, MySQL y MariaDB. Lo que un motor escribe a su manera sale solo de aquí: así, otro se añade en este archivo.

Una pieza da siempre la forma de SQLite, y apunta con ella la de los demás motores (:func:`_piece`): la conexión de cada
uno la cambia al ejecutar la consulta (:func:`for_engine`). Lleva los mismos parámetros y en el mismo orden en todos."""
from __future__ import annotations

import functools
import ipaddress
import json
import re
from collections.abc import Iterable

from ..databases import MARIADB, MYSQL, POSTGRESQL
from .types import Connection

ALL, NONE = "1 = 1", "1 = 0"         # las condiciones que cumplen todas las filas y ninguna


_others: dict[str, dict[str, str]] = {}      # de cada pieza usada, en la forma de SQLite: {motor: la suya}


def _piece(sqlite: str, *, postgresql: str, mysql: str, mariadb: str | None = None) -> str:
    """``sqlite``, y apuntado cómo se escribe en los demás. MariaDB, como MySQL si no se dice."""
    _others[sqlite] = {POSTGRESQL: postgresql, MYSQL: mysql, MARIADB: mysql if mariadb is None else mariadb}
    return sqlite


def for_engine(engine: str, sql: str) -> str:
    """``sql`` con cada pieza en la forma de ``engine``. Primero las más largas: una puede llevar otra dentro."""
    for sqlite in sorted((each for each in list(_others) if each in sql), key=len, reverse=True):
        end = r"\b" if sqlite[-1].isalnum() else ""
        sql = re.sub(re.escape(sqlite) + end, lambda _, own=_others[sqlite][engine]: own, sql)
    return sql


def insert(conn: Connection, sql: str, values: Iterable) -> int:
    """Añade una fila (``INSERT``) y devuelve su ``id``."""
    if conn.engine == POSTGRESQL:
        return conn.execute(f"{sql} RETURNING id", tuple(values)).fetchone()[0]
    return int(conn.execute(sql, tuple(values)).lastrowid)


# --------------------------------------------------------------------------- fechas y números

def day_of(column: str) -> str:
    """El día (``AAAA-MM-DD``) de una fecha guardada en UTC, en la zona que dice su parámetro (``+60 minutes``)."""
    return _piece(f"date({column}, ?)", postgresql=f"to_char({_moved(column)}, 'YYYY-MM-DD')",
                  mysql=f"DATE_FORMAT({_moved_mysql(column)}, '%Y-%m-%d')")


def hour_of(column: str) -> str:
    """La hora (``AAAA-MM-DDTHH``), con el mismo parámetro que :func:`day_of`."""
    return _piece(f"strftime('%Y-%m-%dT%H', {column}, ?)",
                  postgresql=f"to_char({_moved(column)}, 'YYYY-MM-DD\"T\"HH24')",
                  mysql=f"DATE_FORMAT({_moved_mysql(column)}, '%Y-%m-%dT%H')")


def _moved(column: str) -> str:
    return f"CAST({column} AS timestamptz) AT TIME ZONE 'UTC' + CAST(? AS interval)"


def _moved_mysql(column: str) -> str:
    return f"DATE_ADD(CAST(SUBSTR({column}, 1, 19) AS DATETIME), INTERVAL CAST(? AS SIGNED) MINUTE)"


def number_at_start(text: str) -> str:
    """El número por el que empieza ``text``, que tiene que empezar por una cifra: de ``123 via=webdav``, 123."""
    return _piece(f"CAST({text} AS INTEGER)", postgresql=f"CAST(substring({text} from '^[0-9]+') AS BIGINT)",
                  mysql=f"CAST({text} AS UNSIGNED)")


# --------------------------------------------------------------------------- qué índice usa

def by_index(name: str | None) -> str:
    """Detrás de la tabla: que use ese índice (``None``: ninguno). SQLite no siempre elige el bueno."""
    return _piece(f"INDEXED BY {name}" if name else "NOT INDEXED", postgresql="", mysql="")


def not_by_index(column: str) -> str:
    """``column``, sin que su índice cuente al elegir por cuál se busca."""
    return _piece(f"+{column}", postgresql=column, mysql=column)


# --------------------------------------------------------------------------- comparar

def same(column: str, value) -> tuple[str, tuple]:
    """``(condición, argumentos)`` de «``column`` es ``value``», también si es ``None``."""
    return (f"{column} IS NULL", ()) if value is None else (f"{column} = ?", (value,))


def among(column: str, ids: Iterable[int]) -> tuple[str, tuple]:
    """``(condición, argumentos)`` de «``column`` es uno de ``ids``», sin tope: van en un solo parámetro."""
    those = _piece("(SELECT value FROM json_each(?))",
                   postgresql="(SELECT CAST(value AS BIGINT) FROM json_array_elements_text(CAST(? AS json)))",
                   mysql="(SELECT value FROM JSON_TABLE(?, '$[*]' COLUMNS (value BIGINT PATH '$')) AS those)")
    return f"{column} IN {those}", (json.dumps([int(i) for i in ids]),)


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
    def compared(order: str) -> str:
        """Sin tildes ni mayúsculas compara el propio motor. La «ß» son dos letras, y ``LIKE`` va de una en una."""
        return f"(REPLACE({expr}, 'ß', 'ss') COLLATE {order} LIKE ? ESCAPE '\\' OR ? IS NULL)"
    return _piece(f"(({expr}) LIKE ? ESCAPE '\\' OR (length({expr}) <> length(CAST({expr} AS BLOB)) "
                  f"AND sw_fold({expr}) LIKE ? ESCAPE '\\'))",
                  postgresql=f"(lower({expr}) LIKE ? ESCAPE '\\' OR (length({expr}) <> octet_length({expr}) "
                             f"AND sw_fold({expr}) LIKE ? ESCAPE '\\'))",
                  mysql=compared("utf8mb4_0900_ai_ci"), mariadb=compared("utf8mb4_uca1400_ai_ci"))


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
        return NONE, []
    ends = [str(net[0]), str(net[-1])]
    if net.version == 4:
        whole = net.prefixlen // 8
        octets = str(net.network_address).split(".")[:whole]
        if net.prefixlen % 8 == 0:
            if whole == 4:
                return f"{column} = ?", [str(net.network_address)]
            # Solo cifras y puntos (una IPv4): un texto que no es una IP no casa, como con sw_in_net
            shape = _piece(f"{column} NOT GLOB '*[^0-9.]*'", postgresql=f"{column} !~ '[^0-9.]'",
                           mysql=f"{column} NOT REGEXP '[^0-9.]'")
            ip_shape = f"{column} LIKE '%.%.%.%' AND {shape}"
            return (f"{column} LIKE ? ESCAPE '\\' AND {ip_shape}", [escape_like(".".join(octets) + ".") + "%"]) \
                if whole else (ip_shape, [])
        start = escape_like(".".join(octets) + ".") if whole else ""
        return f"{column} LIKE ? ESCAPE '\\' AND instr({column}, ':') = 0 AND {_in_net(column)}", [start + "%", *ends]
    return f"instr({column}, ':') > 0 AND {_in_net(column)}", ends


def _in_net(column: str) -> str:
    """Entre la primera dirección de la red y la última."""
    return _piece(f"sw_in_net({column}, ?, ?)",
                  postgresql=f"CASE WHEN pg_input_is_valid({column}, 'inet') "
                             f"THEN CAST({column} AS inet) BETWEEN CAST(? AS inet) AND CAST(? AS inet) ELSE FALSE END",
                  mysql=f"COALESCE(INET6_ATON({column}) BETWEEN INET6_ATON(?) AND INET6_ATON(?), FALSE)")


def in_range(ip: str | None, first: str, last: str) -> int:
    """``sw_in_net(ip, primera, última)`` en SQL: 1 si la dirección está entre las dos; 0 si no, si no vale o si es
    de otra familia."""
    try:
        at = ipaddress.ip_address(ip or "")
        return int(at.version == _address(first).version and _address(first) <= at <= _address(last))
    except ValueError:
        return 0


@functools.lru_cache(maxsize=64)
def _address(text: str):
    return ipaddress.ip_address(text)
