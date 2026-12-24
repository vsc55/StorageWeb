"""Repositorio de las carpetas compartidas, las ubicaciones y las cuotas de grupo guardadas desde la web.

Trabaja con los mismos diccionarios que la configuración (``storage.shares[]``, ``storage.locations[]``,
``storage.group_quotas``): la conversión a filas está aquí. Las escrituras no hacen ``commit``: las agrupa
quien llama en una transacción (``settings.runtime``).
"""
from __future__ import annotations

import json
from sqlite3 import Connection

from ..connection import now_iso, updated_sql
from . import users

SHARE_COLUMNS = ("label", "location_uid", "path", "read_only", "quota_mb", "trash_enabled")
LOCATION_COLUMNS = ("uid", "label", "type")


# --------------------------------------------------------------------------- carpetas compartidas
# Una carpeta es su uid (ADR 0024); su ``address`` es solo su dirección (/f/<address>/), y cambiarlo es una actualización
# más. En sus accesos, una persona y un grupo van por su uid ('*' = todos)

def _access_rows(share: dict) -> list[tuple[str, str, str]]:
    """Las cuatro listas de la configuración → filas (kind, ref, access_level)."""
    ro_users = set(share.get("read_only_users") or [])
    ro_groups = set(share.get("read_only_groups") or [])
    rows = []
    users = share["users"] if "users" in share else ["*"]  # como en config.json: sin «users», todos
    for ref in users or []:
        kind = "all" if ref == "*" else "user"
        rows.append((kind, ref, "read" if ref in ro_users else "write"))
    for ref in share.get("groups") or []:
        rows.append(("group", ref, "read" if ref in ro_groups else "write"))
    return rows


def list_shares(conn: Connection, profile: str) -> list[dict]:
    shares = []
    for row in conn.execute("SELECT * FROM shares WHERE profile = ? ORDER BY position, address", (profile,)):
        share = {"uid": row["uid"], "address": row["address"], "label": row["label"], "location_uid": row["location_uid"],
                 "path": row["path"], "read_only": bool(row["read_only"]), "quota_mb": row["quota_mb"],
                 "trash_enabled": bool(row["trash_enabled"]), "users": [], "read_only_users": [], "groups": [], "read_only_groups": []}
        for acc in conn.execute("SELECT kind, ref, access_level FROM share_access WHERE profile = ? AND share_uid = ? "
                                "ORDER BY kind = 'all' DESC, kind, ref", (profile, row["uid"])):
            users, read_only = ("groups", "read_only_groups") if acc["kind"] == "group" else ("users", "read_only_users")
            share[users].append(acc["ref"])
            if acc["access_level"] == "read":
                share[read_only].append(acc["ref"])
        shares.append(share)
    return shares


def save_share(conn: Connection, profile: str, share: dict, position: int, username: str | None) -> None:
    """Crea o sustituye la carpeta ``share["uid"]`` (también si cambia su dirección) con sus accesos."""
    exists = conn.execute("SELECT 1 FROM shares WHERE profile = ? AND uid = ?", (profile, share["uid"])).fetchone()
    # Los mismos valores por defecto que en config.json (la dirección como etiqueta, sin cuota…)
    values = (share["address"], str(share.get("label") or share["address"]), share.get("location_uid") or "",
              str(share.get("path") or ""), int(bool(share.get("read_only"))), int(share.get("quota_mb") or 0),
              int(bool(share.get("trash_enabled", True))), position, now_iso(), username, users.id_of(conn, username))
    if exists:
        conn.execute("UPDATE shares SET address = ?, label = ?, location_uid = ?, path = ?, read_only = ?, quota_mb = ?, "
                     "trash_enabled = ?, position = ?, updated_at = ?, updated_by = ?, updated_by_id = ? "
                     "WHERE profile = ? AND uid = ?", (*values, profile, share["uid"]))
    else:
        conn.execute("INSERT INTO shares (address, label, location_uid, path, read_only, quota_mb, trash_enabled, position, "
                     "updated_at, updated_by, updated_by_id, profile, uid, created_by, created_by_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (*values, profile, share["uid"], *values[-2:]))
    conn.execute("DELETE FROM share_access WHERE profile = ? AND share_uid = ?", (profile, share["uid"]))
    conn.executemany("INSERT OR IGNORE INTO share_access (profile, share_uid, kind, ref, access_level, created_by, created_by_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(profile, share["uid"], *row, *values[-2:]) for row in _access_rows(share)])


def move_share(conn: Connection, profile: str, uid: str, position: int) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE shares SET position = ?, {stamp} WHERE profile = ? AND uid = ?",
                 (position, *values, profile, uid))


def delete_share(conn: Connection, profile: str, uid: str) -> None:
    conn.execute("DELETE FROM shares WHERE profile = ? AND uid = ?", (profile, uid))


# --------------------------------------------------------------------------- ubicaciones

def list_locations(conn: Connection, profile: str) -> list[dict]:
    """Las ubicaciones con sus opciones (los secretos, tal cual: cifrados)."""
    result = []
    for row in conn.execute("SELECT * FROM locations WHERE profile = ? ORDER BY position, uid", (profile,)):
        loc = {"uid": row["uid"], "label": row["label"], "type": row["type"]}
        for opt in conn.execute("SELECT name, value FROM location_options WHERE profile = ? AND location_uid = ? "
                                "ORDER BY name", (profile, row["uid"])):
            loc[opt["name"]] = json.loads(opt["value"])
        result.append(loc)
    return result


def save_location(conn: Connection, profile: str, loc: dict, position: int, username: str | None) -> None:
    """Crea o cambia la ubicación ``loc["uid"]`` (su uid no cambia nunca) con sus opciones."""
    uid = loc["uid"]
    exists = conn.execute("SELECT 1 FROM locations WHERE profile = ? AND uid = ?", (profile, uid)).fetchone()
    who = (username, users.id_of(conn, username))
    if exists:
        conn.execute("UPDATE locations SET label = ?, type = ?, position = ?, updated_at = ?, updated_by = ?, "
                     "updated_by_id = ? WHERE profile = ? AND uid = ?",
                     (loc.get("label") or uid, loc["type"], position, now_iso(), *who, profile, uid))
    else:
        conn.execute("INSERT INTO locations (profile, uid, label, type, position, updated_at, updated_by, "
                     "updated_by_id, created_by, created_by_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (profile, uid, loc.get("label") or uid, loc["type"], position, now_iso(), *who, *who))
    conn.execute("DELETE FROM location_options WHERE profile = ? AND location_uid = ?", (profile, uid))
    conn.executemany("INSERT INTO location_options (profile, location_uid, name, value, is_secret, created_by, created_by_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(profile, uid, key, json.dumps(value, ensure_ascii=False),
                       int(isinstance(value, str) and value.startswith("enc:v1:")), *who)
                      for key, value in loc.items() if key not in LOCATION_COLUMNS and key != "origin"])


def move_location(conn: Connection, profile: str, uid: str, position: int) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE locations SET position = ?, {stamp} WHERE profile = ? AND uid = ?",
                 (position, *values, profile, uid))


def delete_location(conn: Connection, profile: str, uid: str) -> None:
    conn.execute("DELETE FROM locations WHERE profile = ? AND uid = ?", (profile, uid))


# --------------------------------------------------------------------------- cuotas de grupo

def group_quotas(conn: Connection) -> dict[str, int]:
    return {row["uid"]: row["home_quota_mb"] for row in
            conn.execute("SELECT uid, home_quota_mb FROM groups WHERE home_quota_mb IS NOT NULL ORDER BY uid")}


def set_group_quota(conn: Connection, group_uid: str, quota_mb: int | None) -> bool:
    """``False`` si el grupo no existe."""
    stamp, values = updated_sql()
    cur = conn.execute(f"UPDATE groups SET home_quota_mb = ?, {stamp} WHERE uid = ?", (quota_mb, *values, group_uid))
    return cur.rowcount > 0


def bump_all(conn: Connection, username: str | None) -> None:
    """Las cuotas de grupo son de todos los perfiles: todos tienen que recalcular sus ajustes."""
    conn.execute("UPDATE settings_profiles SET revision = revision + 1, updated_at = ?, updated_by = ?, "
                 "updated_by_id = ?", (now_iso(), username, users.id_of(conn, username)))


# --------------------------------------------------------------------------- quién y cuándo

_STAMPED = {"shares": "uid", "locations": "uid"}       # la tabla y su clave dentro del perfil


def stamps(conn: Connection, profile: str, entity: str, uid: str):
    """Quién y cuándo de una carpeta compartida o una ubicación guardada desde la web (``None`` si no está: viene de
    config.json o del entorno)."""
    column = _STAMPED[entity]               # nombres fijos de aquí, nunca de quien llama
    return conn.execute(f"SELECT created_at, created_by, created_by_id, updated_at, updated_by, updated_by_id "  # noqa: S608
                        f"FROM {entity} WHERE profile = ? AND {column} = ?", (profile, uid)).fetchone()

