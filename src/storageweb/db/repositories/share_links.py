"""Repositorio de los enlaces para compartir (tabla ``share_links``). Las reglas, en
``core/links/``."""
from __future__ import annotations

import uuid

from ..connection import created, now_iso, update_row, updated_sql
from ..sql import day_of, insert, owner_filter, subtree
from ... import changes
from ..types import Connection
from . import users

_SELECT = """SELECT l.*, u.username AS owner, u.enabled AS owner_enabled
             FROM share_links l JOIN users u ON u.id = l.owner_id"""


def create(conn: Connection, *, owner_id: int, token_hash: str, token_enc: str, root_key: str, rel: str, is_dir: bool,
           mode: str, password_hash: str | None, expires_at: str | None, max_downloads: int | None,
           note: str | None) -> int:
    link_id = insert(
        conn,
        """INSERT INTO share_links (uid, owner_id, token_hash, token_enc, root_key, rel, is_dir, mode, password_hash,
                                    expires_at, max_downloads, note, created_at, created_by, created_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (str(uuid.uuid4()), owner_id, token_hash, token_enc, root_key, rel, int(bool(is_dir)), mode, password_hash,
         expires_at, max_downloads, note, now_iso(), *created().values()))
    conn.commit()
    _around(root_key, rel, owner_id)
    return link_id


def _around(root_key: str, rel: str, owner_id: int) -> None:
    """La columna «Compartido» de la carpeta de ``rel``, al día: para todos en una compartida, solo para su dueño en la
    carpeta personal."""
    changes.item_around(root_key, rel, owner_id if root_key == changes.HOME else None)


def _around_of(conn: Connection, link_id: int) -> None:
    row = conn.execute("SELECT root_key, rel, owner_id FROM share_links WHERE id = ?", (link_id,)).fetchone()
    if row is not None:
        _around(row["root_key"], row["rel"], row["owner_id"])


def get_by_id(conn: Connection, link_id: int):
    return conn.execute(f"{_SELECT} WHERE l.id = ?", (link_id,)).fetchone()


def get_by_uid(conn: Connection, uid: str):
    return conn.execute(f"{_SELECT} WHERE l.uid = ?", (uid,)).fetchone()


def get_by_hash(conn: Connection, token_hash: str):
    return conn.execute(f"{_SELECT} WHERE l.token_hash = ?", (token_hash,)).fetchone()


def list_for_user(conn: Connection, owner_id: int) -> list:
    return conn.execute(f"{_SELECT} WHERE l.owner_id = ? ORDER BY l.created_at DESC, l.id DESC", (owner_id,)).fetchall()


def list_all(conn: Connection) -> list:
    return conn.execute(f"{_SELECT} ORDER BY l.created_at DESC, l.id DESC").fetchall()


def delete(conn: Connection, link_id: int) -> None:
    conn.execute("DELETE FROM share_links WHERE id = ?", (link_id,))
    conn.commit()


def add_download(conn: Connection, link_id: int) -> bool:
    """Suma una descarga si quedan (``max_downloads``): False si ya no quedaban. Atómico: dos a la vez no pasan
    del máximo."""
    stamp, values = updated_sql()
    cur = conn.execute(f"""UPDATE share_links SET downloads = downloads + 1, last_used_at = ?, {stamp}
                           WHERE id = ? AND (max_downloads IS NULL OR downloads < max_downloads)""",
                       (now_iso(), *values, link_id))
    conn.commit()
    return cur.rowcount == 1


def add_upload(conn: Connection, link_id: int) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE share_links SET uploads = uploads + 1, last_used_at = ?, {stamp} WHERE id = ?",
                 (now_iso(), *values, link_id))
    conn.commit()


def touch(conn: Connection, link_id: int) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE share_links SET last_used_at = ?, {stamp} WHERE id = ?", (now_iso(), *values, link_id))
    conn.commit()


def moved(conn: Connection, root_key: str, rel: str, new_root_key: str, new_rel: str, owner_id: int | None = None) -> None:
    """``rel`` (y lo que haya dentro) pasa a ser ``new_rel`` (en ``new_root_key``). Con ``owner_id``, solo los suyos."""
    owner, args = owner_filter(owner_id, "owner_id")
    inside, paths = subtree("rel", rel)
    stamp, values = updated_sql()
    conn.execute(f"UPDATE share_links SET root_key = ?, rel = ? || SUBSTR(rel, ?), {stamp} WHERE root_key = ? AND {inside}{owner}",
                 (new_root_key, new_rel, len(rel) + 1, *values, root_key, *paths, *args))
    conn.commit()


def matching(conn: Connection, root_key: str, rel: str, owner_id: int | None = None) -> list:
    """Los enlaces activos (sin revocar) de ``rel`` y de lo que tiene dentro."""
    owner, args = owner_filter(owner_id, "l.owner_id")
    inside, paths = subtree("l.rel", rel)
    return conn.execute(f"{_SELECT} WHERE l.revoked_at IS NULL AND l.root_key = ? AND {inside}{owner}",
                        (root_key, *paths, *args)).fetchall()


def count_active_on(conn: Connection, root_key: str, rels, now_iso: str, owner_id: int | None = None) -> list:
    """Cuántos enlaces activos (sin revocar ni caducar) tiene cada una de ``rels`` de ``root_key`` (con ``owner_id``, solo
    los de esa cuenta: la carpeta personal). Filas ``(rel, n)``."""
    rels, rows = list(rels), []
    owner, args = owner_filter(owner_id, "owner_id")
    for start in range(0, len(rels), 500):
        part = rels[start:start + 500]
        marks = ", ".join("?" for _ in part)
        rows += conn.execute(f"SELECT rel, COUNT(*) AS count FROM share_links WHERE root_key = ? AND rel IN ({marks}) "
                             f"AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > ?){owner} GROUP BY rel",
                             (root_key, *part, now_iso, *args)).fetchall()
    return rows


def on_path(conn: Connection, root_key: str, rel: str, now_iso: str, owner_id: int | None = None, *,
            include_ended: bool = False) -> list:
    """Los enlaces activos (sin revocar ni caducar; con ``include_ended``, también esos) de exactamente ``rel`` en ``root_key``,
    los más nuevos primero (con ``owner_id``, solo los de esa cuenta: la carpeta personal)."""
    owner, args = owner_filter(owner_id, "l.owner_id")
    active, when = ("", ()) if include_ended else (" AND l.revoked_at IS NULL AND (l.expires_at IS NULL OR l.expires_at > ?)",
                                                   (now_iso,))
    return conn.execute(f"{_SELECT} WHERE l.root_key = ? AND l.rel = ?{active}{owner} "
                        "ORDER BY l.created_at DESC, l.id DESC", (root_key, rel, *when, *args)).fetchall()


def latest_events(conn: Connection, uids: list[str], limit: int) -> list:
    """Los ``limit`` sucesos más nuevos de cada enlace de ``uids`` (una consulta), los más nuevos primero."""
    if not uids:
        return []
    marks = ",".join("?" * len(uids))
    return conn.execute(
        f"""SELECT * FROM (SELECT e.*, ROW_NUMBER() OVER (PARTITION BY link_uid ORDER BY at DESC, id DESC) AS n
                           FROM share_link_events e WHERE link_uid IN ({marks})) numbered
            WHERE n <= ? ORDER BY at DESC, id DESC""", (*uids, limit)).fetchall()


def events_since(conn: Connection, uids: list[str], since: str, events) -> list:
    """Cuándo pasó cada uno de ``events`` con ``uids`` desde ``since`` (filas ``(at, event)``: las barras por día)."""
    uids, events = list(uids), list(events)
    if not uids or not events:
        return []
    marks, kinds = ",".join("?" * len(uids)), ",".join("?" * len(events))
    return conn.execute(f"SELECT at, event FROM share_link_events WHERE link_uid IN ({marks}) "
                        f"AND event IN ({kinds}) AND at >= ?", (*uids, *events, since)).fetchall()


def all_events_since(conn: Connection, since: str | None, limit: int) -> list:
    """Lo que ha pasado con todos los enlaces desde ``since`` (``None`` = desde siempre), lo más nuevo primero,
    hasta ``limit`` (por el índice ``at``): la pestaña *Ahora* de *Acceso → Enlaces para compartir*."""
    return conn.execute("SELECT link_uid, owner, owner_id, target_key, event, rel, ip, detail, at FROM share_link_events "
                        "WHERE at >= ? ORDER BY at DESC, id DESC LIMIT ?", (since or "", limit)).fetchall()


def events_per_day(conn: Connection, tz_offset: str, since: str) -> list:
    """Lo que ha pasado con todos los enlaces desde ``since``, por día (``date``, en la zona de ``tz_offset``) y suceso
    (``event``), con cuántos (``count``): *Resumen → Tendencias*."""
    return conn.execute(f"SELECT {day_of('at')} AS date, event, COUNT(*) AS count FROM share_link_events WHERE at >= ? "
                        "GROUP BY date, event", (tz_offset, since)).fetchall()


def update(conn: Connection, link_id: int, **fields) -> None:
    """Cambia cuánto dura, el límite de descargas, la contraseña (su hash) o el mensaje de un enlace."""
    update_row(conn, "share_links", link_id, fields, {"expires_at", "max_downloads", "password_hash", "note"})
    _around_of(conn, link_id)


def tokens(conn: Connection) -> list:
    """``(id, token_enc)`` de todos los enlaces, para volver a cifrarlos con otra clave."""
    return conn.execute("SELECT id, token_enc FROM share_links").fetchall()


def set_token(conn: Connection, link_id: int, sealed_token: str) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE share_links SET token_enc = ?, {stamp} WHERE id = ?", (sealed_token, *values, link_id))


def revoke(conn: Connection, link_id: int, by: str | None, reason: str) -> None:
    """Lo deja de compartir sin borrarlo: deja de funcionar y conserva su historial. ``by``: quién (su nombre; su
    cuenta se guarda en ``revoked_by_id``)."""
    now, who = now_iso(), users.id_of(conn, by)
    conn.execute("UPDATE share_links SET revoked_at = ?, revoked_by = ?, revoked_by_id = ?, revoke_reason = ?, "
                 "updated_at = ?, updated_by = ?, updated_by_id = ? WHERE id = ? AND revoked_at IS NULL",
                 (now, by, who, reason, now, by, who, link_id))
    conn.commit()
    _around_of(conn, link_id)


def delete_before(conn: Connection, before: str) -> int:
    """Borra los revocados o caducados antes de ``before`` (ISO). Su historial (share_link_events) se queda."""
    cur = conn.execute("""DELETE FROM share_links WHERE (revoked_at IS NOT NULL AND revoked_at < ?)
                          OR (expires_at IS NOT NULL AND expires_at < ?)""", (before, before))
    conn.commit()
    return cur.rowcount


# --------------------------------------------------------------------------- historial (share_link_events)

def log_event(conn: Connection, link, event: str, *, rel: str | None = None, ip: str | None = None,
              user_agent: str | None = None, detail: str | None = None) -> None:
    conn.execute("""INSERT INTO share_link_events (link_uid, owner, owner_id, target_key, event, rel, ip, user_agent,
                                                   detail, at, created_by, created_by_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                 (link["uid"], link["owner"], link["owner_id"], f"{link['root_key']}:/{link['rel']}", event, rel, ip,
                  (user_agent or "")[:400] or None, detail, now_iso(), *created().values()))
    conn.commit()


def last_visit(conn: Connection) -> str | None:
    """Cuándo entró alguien por última vez por un enlace para compartir (abrirlo, descargar, subir): de la más nueva hacia
    atrás, sin recorrer la tabla."""
    row = conn.execute("SELECT at FROM share_link_events WHERE event IN ('opened', 'download', 'zip', 'upload', "
                       "'unlocked') ORDER BY id DESC LIMIT 1").fetchone()
    return row[0] if row else None


def events(conn: Connection, link_uid: str, limit: int = 2000) -> list:
    return conn.execute("SELECT * FROM share_link_events WHERE link_uid = ? ORDER BY at DESC, id DESC LIMIT ?",
                        (link_uid, limit)).fetchall()


def summary(conn: Connection, uids: list[str]) -> dict[str, dict]:
    """``{uid: {"visits", "downloads", "uploads", "refused", "last_at"}}`` de varios enlaces (``last_at``: el último
    acceso de alguien de fuera, ISO)."""
    out: dict[str, dict] = {}
    if not uids:
        return out
    marks = ",".join("?" * len(uids))
    for uid, event, n, last in conn.execute(
            f"""SELECT link_uid, event, COUNT(*), MAX(at) FROM share_link_events WHERE link_uid IN ({marks})
                GROUP BY link_uid, event""", uids):
        row = out.setdefault(uid, {"visits": 0, "downloads": 0, "uploads": 0, "refused": 0, "last_at": ""})
        key = {"download": "downloads", "zip": "downloads", "upload": "uploads", "opened": "visits"}.get(event, event)
        if key in ("visits", "downloads", "uploads", "refused"):
            row[key] += n
        if event not in ("created", "revoked") and last > row["last_at"]:
            row["last_at"] = last
    return out


def deleted_history(conn: Connection, owner_id: int | None = None) -> list:
    """Los enlaces que ya no existen (la limpieza borró su fila) pero conservan historial: uno por enlace, con su
    dueño, lo que compartía, el primer y el último suceso y cuántos hay. Con ``owner_id``, solo los de esa cuenta
    (por su id: otra con el mismo nombre, creada después, no los ve)."""
    where = " AND owner_id = ?" if owner_id is not None else ""
    args = (owner_id,) if owner_id is not None else ()
    return conn.execute(f"""SELECT link_uid, MAX(owner) AS owner, MAX(target_key) AS target_key, MIN(at) AS first_at,
                                   MAX(at) AS last_at, COUNT(*) AS events
                            FROM share_link_events
                            WHERE link_uid NOT IN (SELECT uid FROM share_links){where}
                            GROUP BY link_uid ORDER BY MAX(at) DESC""", args).fetchall()


def delete_events_before(conn: Connection, before: str) -> int:
    cur = conn.execute("DELETE FROM share_link_events WHERE at < ?", (before,))
    conn.commit()
    return cur.rowcount


def owner_counts(conn: Connection, owner_id: int, since: str) -> dict[str, int]:
    """``{suceso: cuántos}`` de los enlaces de la cuenta ``owner_id`` desde ``since`` (descargas, ZIP y
    subidas)."""
    return {row[0]: row[1] for row in conn.execute(
        """SELECT event, COUNT(*) FROM share_link_events WHERE owner_id = ? AND at >= ?
           AND event IN ('download', 'zip', 'upload') GROUP BY event""", (owner_id, since))}


def downloads_by_link(conn: Connection, owner_id: int, since: str, limit: int) -> list:
    """Las descargas de cada enlace de la cuenta ``owner_id`` desde ``since``: ``link_uid``, ``target_key``, ``count`` y
    ``last_at`` (la última), lo más nuevo primero."""
    return conn.execute(
        """SELECT link_uid, MAX(target_key) AS target_key, COUNT(*) AS count, MAX(at) AS last_at FROM share_link_events
           WHERE owner_id = ? AND at >= ? AND event IN ('download', 'zip') GROUP BY link_uid
           ORDER BY last_at DESC LIMIT ?""", (owner_id, since, limit)).fetchall()


def expiring(conn: Connection, after: str, until: str) -> list:
    """Los enlaces vigentes (sin retirar) que caducan entre dos fechas (el aviso a su dueño)."""
    return conn.execute("""SELECT * FROM share_links WHERE revoked_at IS NULL AND expires_at IS NOT NULL
                           AND expires_at > ? AND expires_at <= ?""", (after, until)).fetchall()
