"""Repositorio de reglas de IP (bloqueadas y permitidas) e infracciones recientes."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import now_iso, updated_sql
from . import users


def list_rules(conn: Connection, kind: str | None = None) -> list:
    if kind:
        return conn.execute("SELECT * FROM ip_rules WHERE kind = ? ORDER BY created_at DESC", (kind,)).fetchall()
    return conn.execute("SELECT * FROM ip_rules ORDER BY created_at DESC").fetchall()


def get(conn: Connection, rule_id: int):
    return conn.execute("SELECT * FROM ip_rules WHERE id = ?", (rule_id,)).fetchone()


def add(conn: Connection, kind: str, network: str, *, reason: str = "", automatic: bool = False,
        created_by: str | None = None, expires_at: str | None = None, services: str = "") -> int:
    """Crea la regla o, si ya existe, la renueva (motivo, caducidad y servicios —``services``: vacío = todos—;
    renovada, vuelve a estar por revisar).
    ``created_by``: quién (su nombre; su cuenta se guarda en ``created_by_id``)."""
    cur = conn.execute(
        """INSERT INTO ip_rules (kind, network, reason, automatic, created_at, created_by, created_by_id, expires_at,
                                 services)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(kind, network) DO UPDATE SET reason = excluded.reason, automatic = excluded.automatic,
               created_at = excluded.created_at, created_by = excluded.created_by,
               created_by_id = excluded.created_by_id, expires_at = excluded.expires_at, services = excluded.services,
               reviewed_at = NULL, reviewed_by = NULL, reviewed_by_id = NULL, updated_at = excluded.created_at,
               updated_by = excluded.created_by, updated_by_id = excluded.created_by_id""",
        (kind, network, reason, 1 if automatic else 0, now_iso(), created_by, users.id_of(conn, created_by),
         expires_at, services))
    conn.commit()
    return cur.lastrowid


def mark_reviewed(conn: Connection, rule_id: int, by: str | None) -> bool:
    """Un bloqueo automático, visto por ``by`` (su nombre; su cuenta, en ``reviewed_by_id``): deja de estar por
    revisar. False si no existe o ya estaba visto."""
    now, who = now_iso(), users.id_of(conn, by)
    cur = conn.execute("UPDATE ip_rules SET reviewed_at = ?, reviewed_by = ?, reviewed_by_id = ?, updated_at = ?, "
                       "updated_by = ?, updated_by_id = ? WHERE id = ? AND reviewed_at IS NULL",
                       (now, by, who, now, by, who, rule_id))
    conn.commit()
    return cur.rowcount > 0


def set_expires(conn: Connection, rule_id: int, expires_at: str | None) -> None:
    """Cuándo acaba una regla (None = nunca)."""
    stamp, values = updated_sql()
    conn.execute(f"UPDATE ip_rules SET expires_at = ?, {stamp} WHERE id = ?", (expires_at, *values, rule_id))
    conn.commit()


def delete(conn: Connection, rule_id: int) -> None:
    conn.execute("DELETE FROM ip_rules WHERE id = ?", (rule_id,))
    conn.commit()


def delete_network(conn: Connection, kind: str, network: str) -> int:
    cur = conn.execute("DELETE FROM ip_rules WHERE kind = ? AND network = ?", (kind, network))
    conn.commit()
    return cur.rowcount


def delete_all(conn: Connection, kind: str) -> int:
    cur = conn.execute("DELETE FROM ip_rules WHERE kind = ?", (kind,))
    conn.commit()
    return cur.rowcount


def delete_expired(conn: Connection) -> int:
    cur = conn.execute("DELETE FROM ip_rules WHERE expires_at IS NOT NULL AND expires_at < ?", (now_iso(),))
    conn.commit()
    return cur.rowcount


# --------------------------------------------------------------------------- infracciones

def add_offense(conn: Connection, ip: str, kind: str) -> None:
    conn.execute("INSERT INTO ip_offenses (ip, ts, kind) VALUES (?, ?, ?)", (ip, now_iso(), kind))
    conn.commit()


def count_offenses(conn: Connection, ip: str, since_iso: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM ip_offenses WHERE ip = ? AND ts >= ?", (ip, since_iso)).fetchone()[0]


def clear_offenses(conn: Connection, ip: str | None = None, before_iso: str | None = None) -> None:
    if ip is not None:
        conn.execute("DELETE FROM ip_offenses WHERE ip = ?", (ip,))
    elif before_iso is not None:
        conn.execute("DELETE FROM ip_offenses WHERE ts < ?", (before_iso,))
    conn.commit()


def count_bans_in_force(conn: Connection) -> int:
    """Cuántos bloqueos siguen en vigor (sin fecha de fin o con ella por delante)."""
    return conn.execute("SELECT COUNT(*) FROM ip_rules WHERE kind = 'ban' AND (expires_at IS NULL OR expires_at > ?)",
                        (now_iso(),)).fetchone()[0]
