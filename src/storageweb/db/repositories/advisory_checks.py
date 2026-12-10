"""Repositorio del historial de las comprobaciones de vulnerabilidades (tabla ``advisory_checks``, migración 031): una
fila por comprobación con sus cifras y lo de cada biblioteca (``data``, JSON). Las reglas, en
``core/advisories/history.py`` (su única puerta)."""
from __future__ import annotations

import json
from sqlite3 import Connection


def add(conn: Connection, at: str, packages: int, vulnerable: int, advisories: int, ready: int, waiting: int,
        data: dict) -> None:
    conn.execute("""INSERT INTO advisory_checks (at, packages, vulnerable, advisories, ready, waiting, data)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                 (at, int(packages), int(vulnerable), int(advisories), int(ready), int(waiting),
                  json.dumps(data, separators=(",", ":"))))
    conn.commit()


def since(conn: Connection, at: str) -> list[dict]:
    """Las comprobaciones desde ``at`` (ISO), de la más vieja a la más nueva, con ``data`` ya leído."""
    out = []
    for row in conn.execute("SELECT * FROM advisory_checks WHERE at >= ? ORDER BY at, id", (at,)).fetchall():
        item = dict(row)
        try:
            item["data"] = json.loads(item["data"] or "{}")
        except ValueError:
            item["data"] = {}
        out.append(item)
    return out


def purge_before(conn: Connection, at: str) -> int:
    """Borra las comprobaciones de antes de ``at``; cuántas."""
    gone = conn.execute("DELETE FROM advisory_checks WHERE at < ?", (at,)).rowcount
    conn.commit()
    return gone


def purge_all(conn: Connection) -> int:
    gone = conn.execute("DELETE FROM advisory_checks").rowcount
    conn.commit()
    return gone
