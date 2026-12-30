"""Repositorio de los intentos fallidos que frenan direcciones y cuentas (``login_failures``): su única puerta es
core/throttle. Cada fila, un fallo de un contador (``key``: ``<entrada>:ip:<dirección>`` o ``<entrada>:user:<cuenta>``)
con su hora (``at``, segundos desde 1970)."""
from __future__ import annotations

from ..types import Connection

# Una clave que es ``wanted`` o acaba en «:<wanted>» (la misma dirección o cuenta en otra entrada), sin LIKE: una
# dirección o un nombre con «%» o «_» no se escapa
_SAME = "(key = :w OR (length(key) > length(:w) AND substr(key, -length(:w) - 1) = ':' || :w))"


def add(conn: Connection, keys: list[str], at: float) -> None:
    conn.executemany("INSERT INTO login_failures (key, at) VALUES (?, ?)", [(k, at) for k in keys])
    conn.commit()


def times(conn: Connection, key: str, since: float) -> list[float]:
    """Las horas de los fallos de ``key`` desde ``since``, de la más vieja a la más nueva."""
    return [r[0] for r in conn.execute("SELECT at FROM login_failures WHERE key = ? AND at > ? ORDER BY at",
                                       (key, since))]


def recent(conn: Connection, since: float) -> dict[str, list[float]]:
    """Los fallos desde ``since`` de todos los contadores: ``{key: [horas, de la más vieja a la más nueva]}``."""
    out: dict[str, list[float]] = {}
    for key, at in conn.execute("SELECT key, at FROM login_failures WHERE at > ? ORDER BY at", (since,)):
        out.setdefault(key, []).append(at)
    return out


def forget(conn: Connection, key: str) -> None:
    """Sin ninguno no se escribe nada: la unidad de red pasa por aquí en cada petición."""
    if conn.execute("SELECT 1 FROM login_failures WHERE key = ? LIMIT 1", (key,)).fetchone() is None:
        return
    conn.execute("DELETE FROM login_failures WHERE key = ?", (key,))
    conn.commit()


def forget_same(conn: Connection, wanted: str, since: float) -> int:
    """Borra los fallos de ``wanted`` (``ip:<dirección>`` o ``user:<cuenta>``) en todas las entradas: cuántos
    contadores con fallos desde ``since`` había (0 = no estaba frenada)."""
    found = conn.execute(f"SELECT COUNT(DISTINCT key) FROM login_failures WHERE {_SAME} AND at > :since",
                         {"w": wanted, "since": since}).fetchone()[0]
    conn.execute(f"DELETE FROM login_failures WHERE {_SAME}", {"w": wanted})
    conn.commit()
    return found


def delete_before(conn: Connection, before: float) -> None:
    """Borra los fallos anteriores a ``before`` (ya no cuentan)."""
    conn.execute("DELETE FROM login_failures WHERE at <= ?", (before,))
    conn.commit()


def delete_all(conn: Connection) -> None:
    conn.execute("DELETE FROM login_failures")
    conn.commit()
