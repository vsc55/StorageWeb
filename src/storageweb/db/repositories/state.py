"""Repositorio del estado interno (tabla ``state``: clave → documento JSON, con su número de revisión)."""
from __future__ import annotations

import json
from sqlite3 import Connection

from ..connection import now_iso
from . import users


def get(conn: Connection, key: str) -> dict | None:
    row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def get_many(conn: Connection, keys) -> dict[str, dict]:
    """Los valores de varias claves en una sola consulta: ``{clave: valor}`` (las que no hay, fuera)."""
    keys = list(dict.fromkeys(keys))
    if not keys:
        return {}
    marks = ", ".join("?" for _k in keys)
    rows = conn.execute(f"SELECT key, value FROM state WHERE key IN ({marks})", keys).fetchall()
    return {row["key"]: json.loads(row["value"]) for row in rows}


def revision(conn: Connection, key: str) -> int:
    row = conn.execute("SELECT revision FROM state WHERE key = ?", (key,)).fetchone()
    return row["revision"] if row else 0


def info(conn: Connection, key: str):
    return conn.execute("SELECT revision, updated_at, updated_by, updated_by_id FROM state WHERE key = ?",
                        (key,)).fetchone()


def put(conn: Connection, key: str, value: dict, username: str | None = None) -> int:
    """Guarda ``value`` (como JSON) en ``key``, entero: lo que hubiera se pierde. Confirma la transacción y devuelve
    su revisión, que sube con cada escritura."""
    conn.execute(
        """INSERT INTO state (key, value, revision, updated_at, updated_by, updated_by_id, created_by, created_by_id)
           VALUES (?, ?, 1, ?, ?, ?, ?, ?)
           ON CONFLICT(key) DO UPDATE SET value = excluded.value, revision = state.revision + 1,
                                          updated_at = excluded.updated_at, updated_by = excluded.updated_by,
                                          updated_by_id = excluded.updated_by_id""",
        (key, json.dumps(value, ensure_ascii=False), now_iso(), username, users.id_of(conn, username),
         username, users.id_of(conn, username)),
    )
    conn.commit()
    return revision(conn, key)


def delete(conn: Connection, key: str) -> bool:
    """Borra una clave. True si estaba."""
    gone = conn.execute("DELETE FROM state WHERE key = ?", (key,)).rowcount
    conn.commit()
    return bool(gone)
