"""Repositorio de grupos y pertenencias (tablas ``groups`` y ``user_groups``). Un grupo se nombra por su ``uid``
(no hay columna de nombre); el de serie tiene uno fijo (``uids.GROUP_ADMINS``)."""
from __future__ import annotations

from typing import Iterable

from ..connection import created, now_iso, update_row, updated_sql
from ..sql import among, contains, folded_like, insert
from ...text import fold
from ..types import Connection
from ... import uids

_UPDATABLE = {"label", "description", "source", "external_id", "role", "enabled"}

_WITH_COUNTS = """
    SELECT g.*,
           CASE WHEN g.builtin = 1 THEN (SELECT COUNT(*) FROM users WHERE role = 'admin')
                ELSE (SELECT COUNT(*) FROM user_groups ug WHERE ug.group_id = g.id) END AS member_count,
           (SELECT COUNT(*) FROM user_groups ug WHERE ug.group_id = g.id AND ug.origin = 'manual') AS manual_member_count
    FROM groups g
"""


def get_by_id(conn: Connection, group_id: int):
    return conn.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()


def get_by_uid(conn: Connection, uid: str):
    """Por el identificador público (el de las direcciones de la administración)."""
    return conn.execute("SELECT * FROM groups WHERE uid = ?", (uid,)).fetchone()


def get_builtin(conn: Connection):
    """El grupo de serie (Administradores)."""
    return conn.execute("SELECT * FROM groups WHERE builtin = 1 AND uid = ?", (uids.GROUP_ADMINS,)).fetchone()


def get_by_label(conn: Connection, label: str):
    """Por su nombre visible, sin distinguir mayúsculas (lo que se escribe en la CLI o en el alta de una persona)."""
    return conn.execute("SELECT * FROM groups WHERE lower(label) = lower(?) AND builtin = 0 ORDER BY id",
                        (label,)).fetchone()


def get_by_external(conn: Connection, source: str, external_id: str):
    return conn.execute("SELECT * FROM groups WHERE source = ? AND external_id = ?",
                        (source, external_id)).fetchone()


def list_all(conn: Connection, query: str = "", source: str | None = None, enabled: bool | None = None) -> list:
    """Los grupos con sus miembros; ``enabled``: solo los activos o los desactivados."""
    where, params = [], []
    if enabled is not None:
        where.append("g.enabled = ?")
        params.append(int(enabled))
    if query:
        where.append(f"({' OR '.join(folded_like(column) for column in ('g.uid', 'g.label', 'g.description'))})")
        params += [contains(fold(query))] * 6
    if source:
        where.append("g.source = ?")
        params.append(source)
    sql = _WITH_COUNTS + (" WHERE " + " AND ".join(where) if where else "")
    sql += " ORDER BY g.builtin DESC, lower(g.label)"  # el grupo de serie, primero
    return conn.execute(sql, params).fetchall()


def create(conn: Connection, *, label: str, description: str = "", source: str = "local",
           external_id: str | None = None) -> int:
    group_id = insert(
        conn,
        "INSERT INTO groups (label, description, source, external_id, created_at, uid, created_by, created_by_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (label, description or None, source, external_id or None, now_iso(), uids.new(), *created().values()))
    conn.commit()
    return group_id


def update(conn: Connection, group_id: int, **fields) -> None:
    for key in ("description", "external_id", "role"):        # sin valor, NULL
        if key in fields:
            fields[key] = fields[key] or None
    update_row(conn, "groups", group_id, fields, _UPDATABLE)


def set_enabled(conn: Connection, group_id: int, enabled: bool) -> None:
    """Lo activa o lo desactiva, sin confirmar: va con los grupos efectivos de la gente
    (``membership.refresh_users``)."""
    stamp, values = updated_sql()
    conn.execute(f"UPDATE groups SET enabled = ?, {stamp} WHERE id = ?", (int(enabled), *values, group_id))


def delete(conn: Connection, group_id: int) -> None:
    """Lo borra con sus pertenencias y su acceso a las carpetas compartidas guardadas desde la web (las de config.json
    no se tocan: nombran un uid que ya no tendrá nadie)."""
    row = get_by_id(conn, group_id)
    if row is not None:
        conn.execute("DELETE FROM share_access WHERE kind = 'group' AND ref = ?", (row["uid"],))
    conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
    conn.commit()


# --------------------------------------------------------------------------- pertenencias

def admins(conn: Connection) -> list:
    """Miembros del grupo de serie «admins»: los usuarios con rol admin."""
    return conn.execute("SELECT u.*, 'role' AS origin, NULL AS added_at FROM users u WHERE u.role = 'admin' "
                        "ORDER BY u.username").fetchall()


def members(conn: Connection, group_id: int) -> list:
    return conn.execute(
        """SELECT u.*, ug.origin, ug.created_at AS added_at FROM user_groups ug JOIN users u ON u.id = ug.user_id
           WHERE ug.group_id = ? ORDER BY ug.origin, u.username""", (group_id,)).fetchall()


def drop_sync_members(conn: Connection, group_id: int) -> None:
    """Quita las pertenencias sincronizadas de un grupo (cambió de dónde vienen sus miembros)."""
    conn.execute("DELETE FROM user_groups WHERE group_id = ? AND origin = 'sync'", (group_id,))
    conn.commit()


def member_ids(conn: Connection, group_id: int) -> list[int]:
    return [r[0] for r in conn.execute("SELECT user_id FROM user_groups WHERE group_id = ?", (group_id,))]


def memberships(conn: Connection, user_id: int) -> list:
    """Grupos de un usuario con el origen de cada pertenencia."""
    return conn.execute(
        """SELECT g.*, ug.origin FROM user_groups ug JOIN groups g ON g.id = ug.group_id
           WHERE ug.user_id = ? ORDER BY g.builtin DESC, lower(g.label)""", (user_id,)).fetchall()


def memberships_of(conn: Connection, user_ids) -> list:
    """Los grupos de varios usuarios de una vez (una lista: nunca una consulta por persona), cada fila con su
    ``user_id`` y el origen de la pertenencia; los ids van en un solo parámetro (sin límite)."""
    those, args = among("ug.user_id", user_ids)
    return conn.execute(
        f"""SELECT ug.user_id, g.*, ug.origin FROM user_groups ug JOIN groups g ON g.id = ug.group_id
           WHERE {those}
           ORDER BY ug.user_id, g.builtin DESC, lower(g.label)""",
        args).fetchall()


def get_membership(conn: Connection, user_id: int, group_id: int):
    return conn.execute("SELECT * FROM user_groups WHERE user_id = ? AND group_id = ?",
                        (user_id, group_id)).fetchone()


def add_member(conn: Connection, user_id: int, group_id: int, origin: str) -> None:
    """Añade la pertenencia. Una manual nunca se degrada a 'sync'."""
    who = tuple(created().values())
    if origin == "manual":
        stamp, values = updated_sql()
        conn.execute(
            f"""INSERT INTO user_groups (user_id, group_id, origin, created_at, created_by, created_by_id)
                VALUES (?, ?, 'manual', ?, ?, ?)
                ON CONFLICT(user_id, group_id) DO UPDATE SET origin = 'manual', {stamp}""",
            (user_id, group_id, now_iso(), *who, *values))
    else:
        conn.execute("INSERT INTO user_groups (user_id, group_id, origin, created_at, created_by, created_by_id) "
                     "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING", (user_id, group_id, origin, now_iso(), *who))
    conn.commit()


def remove_member(conn: Connection, user_id: int, group_id: int) -> None:
    conn.execute("DELETE FROM user_groups WHERE user_id = ? AND group_id = ?", (user_id, group_id))
    conn.commit()


def replace_sync(conn: Connection, user_id: int, source: str, group_ids: Iterable[int]) -> None:
    """Deja como pertenencias 'sync' de ``source`` exactamente ``group_ids`` (las manuales no se tocan), sin confirmar:
    van con los grupos efectivos (``membership.sync_users``)."""
    ids = set(group_ids)
    conn.execute(
        """DELETE FROM user_groups WHERE user_id = ? AND origin = 'sync'
           AND group_id IN (SELECT id FROM groups WHERE source = ?)""", (user_id, source))
    now, who = now_iso(), tuple(created().values())
    conn.executemany(
        "INSERT INTO user_groups (user_id, group_id, origin, created_at, created_by, created_by_id) "
        "VALUES (?, ?, 'sync', ?, ?, ?) ON CONFLICT DO NOTHING",
        [(user_id, group_id, now, *who) for group_id in sorted(ids)])


def disabled_refs(conn: Connection) -> set[str]:
    """Uid e identificadores externos de los grupos desactivados: lo que no puede quedar en la lista efectiva
    aunque lo mande el proveedor."""
    refs = set()
    for uid, external_id in conn.execute("SELECT uid, external_id FROM groups WHERE enabled = 0"):
        refs.add(str(uid).lower())
        if external_id:
            refs.add(str(external_id).lower())
    return refs
