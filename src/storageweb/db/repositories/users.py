"""Repositorio de usuarios."""
from __future__ import annotations

from typing import Iterable

from ..connection import created, now_iso, update_row, updated_sql
from ...text import clean_names, csv_names
from ..types import Connection
from ... import uids

_UPDATABLE = {"display_name", "email", "effective_groups", "home_path", "enabled", "role", "password_hash",
              "external_id", "last_login_at", "locale", "theme", "external_groups", "home_quota_mb", "disabled_reason",
              "home_widgets", "notification_choices", "telegram_chat_id", "ui_prefs", "blocked_until", "blocked_note", "blocked_at",
              "blocked_by", "blocked_by_id"}
# Sin valor es NULL: un texto opcional no se guarda vacío
_OPTIONAL = ("display_name", "email", "external_id", "home_path", "locale", "theme", "home_widgets", "notification_choices",
             "telegram_chat_id", "ui_prefs", "blocked_note")
DIRECTORY = "directory"  # disabled_reason: lo desactivó el proveedor (se reactiva solo)
SERVICE = "service"      # source: una cuenta de servicio (de un programa: sin contraseña, no entra en la web, solo con tokens)
BLOCKED = "blocked"      # disabled_reason: bloqueada un tiempo (Seguridad → Bloqueos; se activa sola a su hora)


def _join_groups(groups: Iterable[str] | None) -> str:
    return ",".join(clean_names(groups))


def groups_of(user) -> set[str]:
    return csv_names(user["effective_groups"])


def get_by_id(conn: Connection, user_id: int):
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_by_uid(conn: Connection, uid: str):
    """Por el identificador público (el de las direcciones de la administración)."""
    return conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()


def get_by_username(conn: Connection, username: str):
    return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def get_by_external(conn: Connection, source: str, external_id: str):
    return conn.execute("SELECT * FROM users WHERE source = ? AND external_id = ?",
                        (source, external_id)).fetchone()


def with_ui_pref(conn: Connection, key: str):
    """Las cuentas que tienen algo propio en ``users.ui_prefs[key]`` (las de serie, no), por su nombre."""
    return conn.execute(
        "SELECT * FROM users WHERE ui_prefs IS NOT NULL"
        " AND (CASE WHEN json_valid(ui_prefs) THEN json_type(ui_prefs, '$.' || ?) END) IS NOT NULL"
        " ORDER BY lower(coalesce(display_name, username))", (key,)).fetchall()


WHO_COLUMNS = "id, uid, username, display_name, source, enabled"     # lo que hace falta para decir quién es (core/people)
NOT_ACCOUNTS = tuple(uids.ACTORS)    # quien firma sin ser una cuenta: «system» (StorageWeb solo), «cli» (la línea de órdenes)


def account_of(conn: Connection, username: str | None):
    """La cuenta (``id``, ``uid``) que se llama ``username`` ahora, para guardarla junto al nombre al escribir quién
    hizo algo; ``None`` si no hay (o es «cli» o «system», que no son cuentas aunque una se llamara así)."""
    if not username or username in NOT_ACCOUNTS:
        return None
    return conn.execute("SELECT id, uid FROM users WHERE username = ?", (username,)).fetchone()


def id_of(conn: Connection, username: str | None) -> int | None:
    """El id de la cuenta que se llama ``username`` ahora (:func:`account_of`), para las columnas ``*_by_id``."""
    account = account_of(conn, username)
    return account["id"] if account is not None else None


def who_by(conn: Connection, column: str, values) -> list:
    """Las cuentas cuyo ``column`` (``id``, ``uid`` o ``username``) está en ``values``, en una consulta (por tandas de
    500: el límite de marcadores de SQLite), solo con :data:`WHO_COLUMNS`."""
    if column not in ("id", "uid", "username"):
        raise ValueError(column)
    values, rows = list(dict.fromkeys(v for v in values if v is not None)), []
    for start in range(0, len(values), 500):
        part = values[start:start + 500]
        rows += conn.execute(f"SELECT {WHO_COLUMNS} FROM users WHERE {column} IN ({', '.join('?' * len(part))})",
                             part).fetchall()
    return rows


def names(conn: Connection) -> list:
    """El id y el nombre de todas las cuentas (para comprobar que dos no comparten carpeta personal)."""
    return conn.execute("SELECT id, username FROM users").fetchall()


def rename(conn: Connection, user_id: int, username: str) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE users SET username = ?, {stamp} WHERE id = ?", (username, *values, user_id))
    conn.commit()


def directory_candidates(conn: Connection, source: str) -> list:
    """Cuentas de un origen que hay que revisar contra su directorio: las que pueden entrar ahora mismo sin pasar
    por el proveedor (sesión abierta o token de API vigente) y las que desactivó el propio directorio."""
    return conn.execute(
        """SELECT * FROM users u WHERE u.source = ? AND u.external_id IS NOT NULL AND (
               u.disabled_reason = ? OR (u.enabled = 1 AND (
                   EXISTS (SELECT 1 FROM sessions s WHERE s.user_id = u.id) OR
                   EXISTS (SELECT 1 FROM api_tokens t WHERE t.user_id = u.id AND t.revoked_at IS NULL AND
                           (t.expires_at IS NULL OR t.expires_at > ?)))))
           ORDER BY u.username""", (source, DIRECTORY, now_iso())).fetchall()


def list_all(conn: Connection, query: str = "", *, enabled: bool | None = None, source: str | None = None,
             role: str | None = None, group_id: int | None = None) -> list:
    """Usuarios filtrados. ``enabled``: solo las activas o las desactivadas; ``group_id`` = miembros de ese grupo."""
    where, params = [], []
    if query:
        like = f"%{query}%"
        where.append("(username LIKE ? OR display_name LIKE ? OR email LIKE ?)")
        params += [like, like, like]
    if enabled is not None:
        where.append("enabled = ?")
        params.append(int(enabled))
    if source:
        where.append("source = ?")
        params.append(source)
    if role:
        where.append("role = ?")
        params.append(role)
    if group_id is not None:
        builtin = conn.execute("SELECT builtin FROM groups WHERE id = ?", (group_id,)).fetchone()
        if builtin is not None and builtin[0]:
            where.append("role = 'admin'")  # el grupo de serie «admins» lo da el rol
        else:
            where.append("id IN (SELECT user_id FROM user_groups WHERE group_id = ?)")
            params.append(group_id)
    sql = "SELECT * FROM users" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY username"
    return conn.execute(sql, params).fetchall()  # condiciones fijas, valores parametrizados


def with_own_home(conn: Connection) -> list:
    """Las cuentas con carpeta personal propia (``home_path``), por nombre."""
    return conn.execute("SELECT * FROM users WHERE home_path IS NOT NULL "
                        "ORDER BY username COLLATE NOCASE").fetchall()


def count_by_source(conn: Connection) -> dict:
    return {r[0]: r[1] for r in conn.execute("SELECT source, COUNT(*) FROM users GROUP BY source")}


def count_by_state(conn: Connection) -> list:
    """Cuántas cuentas de cada origen y estado: filas ``(source, enabled, n)`` (las métricas)."""
    return conn.execute("SELECT source, enabled, COUNT(*) AS count FROM users GROUP BY source, enabled").fetchall()


def counts(conn: Connection) -> dict:
    """Cuántas cuentas hay: ``all``, ``active`` y ``disabled``; y, de todas, ``people`` (de personas) y ``service`` (de
    servicio)."""
    row = conn.execute("SELECT COUNT(*), COALESCE(SUM(enabled), 0), COALESCE(SUM(source = ?), 0) FROM users",
                       (SERVICE,)).fetchone()
    return {"all": row[0], "active": row[1], "disabled": row[0] - row[1], "people": row[0] - row[2], "service": row[2]}


def create(conn: Connection, *, username: str, source: str, role: str = "none",
           password_hash: str | None = None, display_name: str | None = None,
           email: str | None = None, external_id: str | None = None,
           groups: Iterable[str] | None = None, home_path: str | None = None,
           enabled: bool = True) -> int:
    cur = conn.execute(
        """INSERT INTO users (username, display_name, email, source, role, password_hash,
                              external_id, effective_groups, home_path, enabled, created_at, uid, created_by, created_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (username, display_name or None, email or None, source, role, password_hash, external_id or None,
         _join_groups(groups), home_path or None, 1 if enabled else 0, now_iso(), uids.new(), *created().values()),
    )
    conn.commit()
    return cur.lastrowid


def update(conn: Connection, user_id: int, **fields) -> None:
    for key in ("effective_groups", "external_groups"):
        if key in fields and not isinstance(fields[key], str):
            fields[key] = _join_groups(fields[key])
    if "enabled" in fields:
        fields["enabled"] = 1 if fields["enabled"] else 0
    for key in _OPTIONAL:
        if key in fields:
            fields[key] = fields[key] or None
    update_row(conn, "users", user_id, fields, _UPDATABLE)


def set_effective_groups(conn: Connection, groups: dict[int, Iterable[str]]) -> None:
    """Los grupos efectivos de varias cuentas (id → sus grupos), sin confirmar: van con lo que los ha cambiado."""
    stamp, values = updated_sql()
    conn.executemany(f"UPDATE users SET effective_groups = ?, {stamp} WHERE id = ?",
                     [(_join_groups(names), *values, user_id) for user_id, names in groups.items()])


def blocked(conn: Connection) -> list:
    """Las cuentas bloqueadas (``disabled_reason = blocked``), la última primero."""
    return conn.execute("SELECT * FROM users WHERE enabled = 0 AND disabled_reason = ? ORDER BY blocked_at DESC",
                        (BLOCKED,)).fetchall()


def blocks_due(conn: Connection, now_iso: str) -> list:
    """Las bloqueadas cuya hora de vuelta ya pasó."""
    return conn.execute("SELECT * FROM users WHERE enabled = 0 AND disabled_reason = ? AND blocked_until IS NOT NULL"
                        " AND blocked_until <= ?", (BLOCKED, now_iso)).fetchall()


def touch_login(conn: Connection, user_id: int, **fields) -> None:
    update(conn, user_id, last_login_at=now_iso(), **fields)


def delete(conn: Connection, user_id: int) -> None:
    """La borra con su acceso a las carpetas compartidas guardadas desde la web, como un grupo (las de config.json no
    se tocan: nombran un uid que ya no tendrá nadie)."""
    row = get_by_id(conn, user_id)
    if row is not None:
        conn.execute("DELETE FROM share_access WHERE kind = 'user' AND ref = ?", (row["uid"],))
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()


def count_admins(conn: Connection, exclude_id: int | None = None) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND enabled = 1 AND id != ?",
        (exclude_id if exclude_id is not None else -1,)).fetchone()[0]
