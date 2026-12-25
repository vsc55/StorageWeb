"""Sin valor es NULL: un texto opcional no se guarda vacío en ninguna tabla (016_structure.sql). Lo que deja escrito
cada test que abre una base de datos se mira al terminar (``conftest``: ``make_app`` y ``db_conn``). Una ruta (``rel``) vacía
no falta: es la propia carpeta."""
from __future__ import annotations

import sqlite3
from functools import lru_cache
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[1] / "src" / "storageweb" / "db" / "migrations"


@lru_cache(maxsize=4)
def _queries(version: int) -> tuple[tuple[str, str], ...]:
    """Una consulta por tabla con textos opcionales: cuáles de sus columnas tienen algún ''."""
    from storageweb.db import connection  # noqa: PLC0415

    conn = connection.connect(":memory:")
    try:
        connection.migrate(conn)
        out = []
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                                             "AND name NOT LIKE 'finder_text%'")]
        for table in tables:
            columns = [c["name"] for c in conn.execute(f"PRAGMA table_info({table})")
                       if c["type"] == "TEXT" and not c["notnull"] and not c["pk"] and c["name"] != "rel"]
            if columns:
                found = " || ".join(f"CASE WHEN MAX({c} = '') THEN '{c} ' ELSE '' END" for c in columns)
                out.append((table, f"SELECT {found} FROM {table}"))
        return tuple(out)
    finally:
        conn.close()


def found_in(path: str | Path) -> list[str]:
    """``tabla.columna`` de cada texto opcional guardado vacío en esa base de datos (nada si no es la de ahora)."""
    if not Path(path).is_file():
        return []
    conn = sqlite3.connect(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != max(int(p.name[:3]) for p in MIGRATIONS.glob("[0-9]*.sql")):
            return []
        return [f"{table}.{column}" for table, sql in _queries(version)
                for column in (conn.execute(sql).fetchone()[0] or "").split()]
    except sqlite3.DatabaseError:                 # un test que la rompe a propósito
        return []
    finally:
        conn.close()


def check(path: str | Path) -> None:
    found = found_in(path)
    assert not found, f"Un texto sin valor se guarda como NULL, no vacío: {', '.join(found)}"
