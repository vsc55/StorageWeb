"""Sin valor es NULL: un texto opcional no se guarda vacío en ninguna tabla (001_initial.sql). Lo que deja escrito
cada test que abre una base de datos se mira al terminar (``conftest``: ``make_app`` y ``db_conn``). Una ruta (``rel``) vacía
no falta: es la propia carpeta."""
from __future__ import annotations

import sqlite3
from functools import lru_cache
from pathlib import Path

from tests import other_engine

MIGRATIONS = Path(__file__).resolve().parents[1] / "src" / "storageweb" / "db" / "migrations"
FINDER = MIGRATIONS / "finder"                    # las del índice de Buscar, que va en su archivo


@lru_cache(maxsize=4)
def _queries(folder: Path) -> tuple[tuple[str, str], ...]:
    """Una consulta por tabla con textos opcionales: cuáles de sus columnas tienen algún ''."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        for path in sorted(folder.glob("[0-9]*.sql")):
            conn.executescript(path.read_text(encoding="utf-8"))
        out = []
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                                             "AND name NOT LIKE 'finder_text%'")]
        for table in tables:
            columns = [c["name"] for c in conn.execute(f"PRAGMA table_info({table})")
                       if c["type"] == "TEXT" and not c["notnull"] and not c["pk"] and c["name"] != "rel"]
            if columns:
                found = " || ".join(f"CASE WHEN COUNT(NULLIF({c} = '', FALSE)) > 0 THEN '{c} ' ELSE '' END"
                                    for c in columns)
                out.append((table, f"SELECT {found} FROM {table}"))
        return tuple(out)
    finally:
        conn.close()


def found_in(path: str | Path, folder: Path = MIGRATIONS) -> list[str]:
    """``tabla.columna`` de cada texto opcional guardado vacío en esa base de datos (nada si no es la de ahora)."""
    if other_engine.URL and "://" in str(path):
        return other_engine.found_in(str(path), _queries(folder))
    if not Path(path).is_file():
        return []
    conn = sqlite3.connect(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != max(int(p.name[:3]) for p in folder.glob("[0-9]*.sql")):
            return []
        return [f"{table}.{column}" for table, sql in _queries(folder)
                for column in (conn.execute(sql).fetchone()[0] or "").split()]
    except sqlite3.DatabaseError:                 # un test que la rompe a propósito
        return []
    finally:
        conn.close()


def check(path: str | Path) -> None:
    from storageweb.db.connection import finder_path

    found = found_in(path) + found_in(finder_path(str(path)), FINDER)
    assert not found, f"Un texto sin valor se guarda como NULL, no vacío: {', '.join(found)}"
