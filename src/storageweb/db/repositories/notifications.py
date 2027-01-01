"""Repositorio de las notificaciones (tabla ``notifications``): la cola de lo que hay que enviar y su
historial. Las reglas (qué se avisa, a quién, cómo se escribe y se envía), en ``core/notifications/``."""
from __future__ import annotations

import json

from ..sql import insert
from ..types import Connection
from ..connection import now_iso, touched_sql

STATES = ("pending", "sent", "failed", "skipped")


# Quien quiere saber de cada notificación apuntada (en desarrollo, el panel: web/devtools/). No debe fallar
WATCHERS: list = []


def watch(fn):
    if fn not in WATCHERS:
        WATCHERS.append(fn)
    return fn


def add(conn: Connection, event: str, channel: str, audience: str, payload: dict, *, user_id: int | None = None,
        dedupe_key: str | None = None, commit: bool = True) -> int:
    row_id = insert(
        conn,
        """INSERT INTO notifications (created_at, event, channel, audience, user_id, dedupe_key, payload)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (now_iso(), event, channel, audience, user_id, dedupe_key, json.dumps(payload, ensure_ascii=False)))
    if commit:
        conn.commit()
    for fn in WATCHERS:
        try:
            fn(event, channel, audience, user_id)
        except Exception:      # noqa: BLE001 (quien mira no rompe el envío)
            pass
    return row_id


def sent_since(conn: Connection, event: str, dedupe_key: str, since: str, user_id: int | None = None) -> bool:
    """Si ya hay un aviso de ``event`` sobre lo mismo (``dedupe_key``) (de esa persona) desde ``since``, enviado o por enviar."""
    sql = ("SELECT 1 FROM notifications WHERE event = ? AND dedupe_key = ? AND created_at >= ? "
           "AND state IN ('pending', 'sent')")
    params: list = [event, dedupe_key, since]
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(user_id)
    return conn.execute(sql + " LIMIT 1", params).fetchone() is not None


def ready(conn: Connection, now_iso: str, limit: int = 500) -> list[dict]:
    """Las pendientes que ya se pueden intentar (sin reintento a la espera), las más viejas primero."""
    rows = conn.execute("""SELECT * FROM notifications WHERE state = 'pending' AND (next_try_at IS NULL OR next_try_at <= ?)
                           ORDER BY id LIMIT ?""", (now_iso, limit)).fetchall()
    return [_row(r) for r in rows]


def next_due(conn: Connection) -> str | None:
    """Cuándo toca el reintento más cercano (para dormir hasta entonces)."""
    row = conn.execute("SELECT MIN(next_try_at) FROM notifications WHERE state = 'pending' AND next_try_at IS NOT NULL")
    return row.fetchone()[0]


def mark(conn: Connection, ids: list[int], state: str, *, error: str | None = None, recipient: str | None = None,
         next_try_at: str | None = None, tried: bool = True) -> None:
    """Deja ``ids`` en ``state`` (``pending`` con ``next_try_at`` = un reintento) con el último fallo y a quién fue."""
    if not ids:
        return
    marks = ", ".join("?" * len(ids))
    stamp, values = touched_sql()
    conn.execute(f"""UPDATE notifications SET state = ?, error = ?, recipient = COALESCE(?, recipient), next_try_at = ?,
                         tries = tries + ?, sent_at = CASE WHEN ? = 'sent' THEN ? ELSE sent_at END, {stamp}
                     WHERE id IN ({marks})""",
                 (state, error or None, recipient or None, next_try_at, 1 if tried else 0, state, now_iso(), *values, *ids))
    conn.commit()


def since(conn: Connection, since: str | None, limit: int) -> list[dict]:
    """Lo justo para contar (sin el contenido) de las últimas desde ``since`` (ISO en UTC; ``None`` = todas), la más
    nueva primero: *Sistema → Notificaciones → Ahora*."""
    where, params = (" WHERE created_at >= ?", [since]) if since else ("", [])
    rows = conn.execute(f"""SELECT created_at, event, channel, audience, state, error FROM notifications{where}
                            ORDER BY id DESC LIMIT ?""", [*params, int(limit)]).fetchall()
    return [dict(r) for r in rows]


def history(conn: Connection, limit: int = 100, offset: int = 0, state: str | None = None,
            events: tuple[str, ...] | None = None, since: str | None = None) -> list[dict]:
    """Las últimas (desde ``since``), la más nueva primero, con la cuenta de los avisos personales; ``events``: solo de
    esos avisos (la pestaña Avisos de Seguridad → Bloqueos)."""
    terms, params = [], []
    if state in STATES:
        terms.append("n.state = ?")
        params.append(state)
    if events:
        terms.append(f"n.event IN ({', '.join('?' * len(events))})")
        params.extend(events)
    if since:
        terms.append("n.created_at >= ?")
        params.append(since)
    where = f" WHERE {' AND '.join(terms)}" if terms else ""
    rows = conn.execute(f"""SELECT n.*, u.username, u.uid AS user_uid FROM notifications n
                            LEFT JOIN users u ON u.id = n.user_id{where}
                            ORDER BY n.id DESC LIMIT ? OFFSET ?""",
                        [*params, int(limit), max(int(offset), 0)]).fetchall()
    return [_row(r) for r in rows]


def counts(conn: Connection, since: str, audience: str | None = None) -> dict[str, int]:
    """Cuántas hay en cada estado desde ``since`` (los números de la pestaña Historial); con ``audience``, solo las
    de ese público (``user``: las personales)."""
    sql = "SELECT state, COUNT(*) FROM notifications WHERE created_at >= ?"
    args: tuple = (since,)
    if audience:
        sql, args = sql + " AND audience = ?", (since, audience)
    rows = conn.execute(sql + " GROUP BY state", args)
    found = {state: 0 for state in STATES}
    found.update({state: num for state, num in rows.fetchall()})
    return found


def queue_counts(conn: Connection) -> list[tuple[str, str, int]]:
    """``(canal, estado, cuántas)`` de las que esperan (``pending``) y las que fallaron del todo (``failed``) de lo que
    se guarda: las métricas para Prometheus."""
    return [tuple(row) for row in conn.execute("""SELECT channel, state, COUNT(*) FROM notifications
                                                 WHERE state IN ('pending', 'failed') GROUP BY channel, state""")]


def last_by_channel(conn: Connection) -> dict[str, dict]:
    """El último intento terminado de cada canal (enviado o fallido): si un canal está fallando."""
    rows = conn.execute("""SELECT channel, state, error, sent_at, created_at, tries FROM notifications
                           WHERE id IN (SELECT MAX(id) FROM notifications
                                        WHERE tries > 0 AND (state IN ('sent', 'failed') OR error IS NOT NULL)
                                        GROUP BY channel)""").fetchall()
    return {row["channel"]: dict(row) for row in rows}


def delete_before(conn: Connection, before: str) -> int:
    """Borra el historial anterior a ``before`` (nunca lo pendiente)."""
    cur = conn.execute("DELETE FROM notifications WHERE created_at < ? AND state <> 'pending'", (before,))
    conn.commit()
    return cur.rowcount


def _row(row) -> dict:
    item = dict(row)
    try:
        item["payload"] = json.loads(item.get("payload") or "{}")
    except ValueError:
        item["payload"] = {}
    return item
