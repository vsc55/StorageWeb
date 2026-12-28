"""Repositorio de los ajustes web por campo (tablas ``settings_values`` y ``settings_profiles``).

Solo lee y escribe filas; qué es un campo, la validación y el cifrado son de ``settings.store`` y
``settings.runtime``. Las escrituras no hacen ``commit``: las agrupa quien llama en una transacción.
"""
from __future__ import annotations

import json
from sqlite3 import Connection

from ..connection import now_iso
from . import users


def rows(conn: Connection, profile: str) -> list:
    return conn.execute("SELECT field, value, is_secret, updated_at, updated_by, updated_by_id FROM settings_values "
                        "WHERE profile = ? ORDER BY field", (profile,)).fetchall()


def values(conn: Connection, profile: str) -> dict:
    """``{ruta: valor}`` (JSON ya leído; los secretos, tal cual: cifrados)."""
    return {row["field"]: json.loads(row["value"]) for row in rows(conn, profile)}


def upsert(conn: Connection, profile: str, field: str, value, *, is_secret: bool, username: str | None) -> None:
    who = users.id_of(conn, username)
    conn.execute("""INSERT INTO settings_values (profile, field, value, is_secret, updated_at, updated_by, updated_by_id,
                                                 created_by, created_by_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(profile, field) DO UPDATE SET value = excluded.value, is_secret = excluded.is_secret,
                        updated_at = excluded.updated_at, updated_by = excluded.updated_by,
                        updated_by_id = excluded.updated_by_id""",
                 (profile, field, json.dumps(value, ensure_ascii=False), int(is_secret), now_iso(), username, who,
                  username, who))


def stamp(conn: Connection, profile: str, field: str):
    """Quién y cuándo de un campo guardado (``updated_at``, ``updated_by``, ``updated_by_id``) o ``None``."""
    return conn.execute("SELECT updated_at, updated_by, updated_by_id FROM settings_values WHERE profile = ? AND field = ?",
                        (profile, field)).fetchone()


def delete(conn: Connection, profile: str, field: str) -> None:
    conn.execute("DELETE FROM settings_values WHERE profile = ? AND field = ?", (profile, field))


def bump(conn: Connection, profile: str, username: str | None) -> None:
    """Sube la revisión del perfil: es lo que hace que los ajustes en memoria se vuelvan a leer. No confirma la
    transacción: va con lo que se haya guardado."""
    who = users.id_of(conn, username)
    conn.execute("""INSERT INTO settings_profiles (name, revision, updated_at, updated_by, updated_by_id, created_by,
                                                   created_by_id)
                    VALUES (?, 1, ?, ?, ?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET revision = settings_profiles.revision + 1,
                        updated_at = excluded.updated_at, updated_by = excluded.updated_by,
                        updated_by_id = excluded.updated_by_id""",
                 (profile, now_iso(), username, who, username, who))


def revisions(conn: Connection, profile: str, state_keys) -> tuple[int, ...]:
    """La revisión de los ajustes del perfil y la de cada clave del estado interno de ``state_keys`` (los roles, los
    modos de las ubicaciones), en una sola consulta: se mira en cada petición para saber si lo que hay en memoria sigue
    valiendo. 0 si no hay fila."""
    keys = list(state_keys)
    parts = ["(SELECT revision FROM settings_profiles WHERE name = ?)"]
    parts += ["(SELECT revision FROM state WHERE key = ?)"] * len(keys)
    row = conn.execute(f"SELECT {', '.join(parts)}", (profile, *keys)).fetchone()
    return tuple(value or 0 for value in row)


def revision(conn: Connection, profile: str) -> int:
    row = conn.execute("SELECT revision FROM settings_profiles WHERE name = ?", (profile,)).fetchone()
    return row["revision"] if row else 0


def info(conn: Connection, profile: str):
    """Último cambio del perfil: ``revision``, ``updated_at``, ``updated_by`` (y su cuenta, ``updated_by_id``) o
    ``None``."""
    return conn.execute("SELECT revision, updated_at, updated_by, updated_by_id FROM settings_profiles WHERE name = ?",
                        (profile,)).fetchone()


def profiles(conn: Connection) -> list:
    """Perfiles con ajustes guardados: nombre, número de campos y último cambio."""
    return conn.execute("""SELECT p.name, p.updated_at, p.updated_by, p.updated_by_id,
                                  (SELECT COUNT(*) FROM settings_values v WHERE v.profile = p.name) AS fields
                           FROM settings_profiles p ORDER BY p.name""").fetchall()
