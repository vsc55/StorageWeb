"""Repositorio de Seguridad → Integridad (tablas ``integrity_events`` e ``integrity_activity``). Las
reglas (qué es un cambio fuera de StorageWeb, qué se bloquea, el aviso de cambio masivo), en ``core/integrity.py``: su
única puerta."""
from __future__ import annotations

from sqlite3 import Connection

from ... import changes
from ..connection import created, escape_like, now_iso, subtree, updated_sql
from . import users

BLOCKING_KINDS = ("modified", "created", "mismatch", "review")   # los casos que bloquean su archivo mientras siguen abiertos
# De lo más grave a lo menos: el orden de la lista y de los grupos de la vista «Por tipo»
SEVERITY_ORDER = ("mass", "mismatch", "modified", "created", "review", "removed")
_BY_SEVERITY = "CASE kind " + " ".join(f"WHEN '{k}' THEN {i}" for i, k in enumerate(SEVERITY_ORDER)) + " ELSE 9 END"


# --- los casos --------------------------------------------------------------------------------------------------------


def add_event(conn: Connection, kind: str, place: str, root_key: str, root_label: str, rel: str, seen_at: str,
              changed_at: str | None, before: dict | None = None, after: dict | None = None, count: int = 0,
              detail: str | None = None) -> int:
    before, after = before or {}, after or {}
    cur = conn.execute(
        "INSERT INTO integrity_events (kind, place, root_key, root_label, rel, seen_at, changed_at, before_size, before_mtime, "
        "before_hash, before_verified_at, after_size, after_mtime, after_hash, count, detail, created_by, created_by_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (kind, place, root_key, root_label, rel, seen_at, changed_at, before.get("size"), before.get("mtime"),
         before.get("hash") or None, before.get("verified_at"), after.get("size"), after.get("mtime"), after.get("hash") or None,
         count, detail or None, *created().values()))
    changes.bump(changes.INTEGRITY)            # la página de Integridad se pone al día sola (live.js)
    return cur.lastrowid


def open_for(conn: Connection, place: str, rel: str, kind: str):
    """El caso abierto de ese tipo de un archivo, si lo hay (no se repite: se pone al día)."""
    return conn.execute("SELECT * FROM integrity_events WHERE place = ? AND rel = ? AND kind = ? AND state = 'open' "
                        "ORDER BY id DESC LIMIT 1", (place, rel, kind)).fetchone()


def update_after(conn: Connection, event_id: int, seen_at: str, changed_at: str | None, after: dict) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE integrity_events SET seen_at = ?, changed_at = ?, after_size = ?, after_mtime = ?, "
                 f"after_hash = ?, {stamp} WHERE id = ?", (seen_at, changed_at, after.get("size"), after.get("mtime"),
                                                           after.get("hash") or None, *values, event_id))
    changes.bump(changes.INTEGRITY)


def last_mass(conn: Connection, place: str, since: str):
    """El último aviso de cambio masivo de ``place`` desde ``since``, abierto o ya aceptado."""
    return conn.execute("SELECT * FROM integrity_events WHERE place = ? AND kind = 'mass' AND seen_at >= ? "
                        "ORDER BY id DESC LIMIT 1", (place, since)).fetchone()


def open_of_kinds(conn: Connection, kinds: tuple[str, ...]) -> list:
    """Los casos abiertos de esos tipos: ``(place, rel)`` de cada uno (pocos: los que esperan a un administrador)."""
    marks = ", ".join("?" for _ in kinds)
    return conn.execute(f"SELECT DISTINCT place, rel FROM integrity_events WHERE state = 'open' "  # noqa: S608
                        f"AND kind IN ({marks})", kinds).fetchall()


def get(conn: Connection, event_id: int):
    return conn.execute("SELECT * FROM integrity_events WHERE id = ?", (event_id,)).fetchone()


def page(conn: Connection, *, state: str = "open", kind: str = "", root_key: str = "", limit: int = 50,
         offset: int = 0) -> list:
    """Los casos, lo más grave primero y, de cada tipo, lo más reciente (``state``: open, closed o vacío = todos)."""
    conds, args = [], []
    if state:
        conds.append("state = ?")
        args.append(state)
    if kind:
        conds.append("kind = ?")
        args.append(kind)
    if root_key:
        conds.append("root_key = ?")
        args.append(root_key)
    where = f"WHERE {' AND '.join(conds)}" if conds else ""
    return conn.execute(f"SELECT * FROM integrity_events {where} ORDER BY {_BY_SEVERITY}, seen_at DESC, id DESC "  # noqa: S608
                        "LIMIT ? OFFSET ?",
                        (*args, limit, offset)).fetchall()


def _filters(state: str, kind: str, root_key: str) -> tuple[list[str], list]:
    conds, args = ["kind != 'mass'", "rel != ''"], []
    for column, value in (("state", state), ("kind", kind), ("root_key", root_key)):
        if value:
            conds.append(f"{column} = ?")
            args.append(value)
    return conds, args


def case_paths(conn: Connection, *, state: str = "open", kind: str = "", root_key: str = "") -> list:
    """Dónde está cada caso de un archivo (la vista *Carpetas*: el árbol se hace con esto): ``(place, root_key, root_label,
    rel)``, sin el aviso de cambio masivo."""
    conds, args = _filters(state, kind, root_key)
    return conn.execute(f"SELECT place, root_key, root_label, rel FROM integrity_events WHERE {' AND '.join(conds)}",  # noqa: S608
                        args).fetchall()


def in_folder(conn: Connection, place: str, rel: str, *, state: str = "open", kind: str = "", root_key: str = "",
              limit: int = 500) -> list:
    """Los casos de los archivos que están justo en ``rel`` (no en sus subcarpetas), por nombre."""
    conds, args = _filters(state, kind, root_key)
    conds.append("place = ?")
    args.append(place)
    if rel:
        conds.append("rel LIKE ? ESCAPE '\\' AND instr(substr(rel, ?), '/') = 0")
        args += [escape_like(rel) + "/%", len(rel) + 2]
    else:
        conds.append("instr(rel, '/') = 0")
    return conn.execute(f"SELECT * FROM integrity_events WHERE {' AND '.join(conds)} ORDER BY rel LIMIT ?",  # noqa: S608
                        (*args, limit)).fetchall()


def count(conn: Connection, *, state: str = "open", kind: str = "", root_key: str = "") -> int:
    conds, args = [], []
    for column, value in (("state", state), ("kind", kind), ("root_key", root_key)):
        if value:
            conds.append(f"{column} = ?")
            args.append(value)
    where = f"WHERE {' AND '.join(conds)}" if conds else ""
    return conn.execute(f"SELECT COUNT(*) FROM integrity_events {where}", args).fetchone()[0]


def open_in_places(conn: Connection, places: list[str]) -> int:
    """Cuántos casos abiertos hay en unos sitios (los de una ubicación)."""
    if not places:
        return 0
    return conn.execute(f"SELECT COUNT(*) FROM integrity_events WHERE state = 'open' AND place IN "
                        f"({','.join('?' * len(places))})", places).fetchone()[0]


def counts_by_kind(conn: Connection, state: str = "open", root_key: str = "") -> dict[str, int]:
    """Cuántos de cada tipo (de la carpeta ``root_key``, si se da)."""
    extra, args = (" AND root_key = ?", (state, root_key)) if root_key else ("", (state,))
    return {row[0]: row[1] for row in conn.execute(
        f"SELECT kind, COUNT(*) FROM integrity_events WHERE state = ?{extra} GROUP BY kind", args)}


def open_roots(conn: Connection) -> list:
    """Las carpetas con casos abiertos y cuántos (``root_key``, ``root_label``, ``count``): el filtro y «Aceptar todos los de…»."""
    return conn.execute("SELECT root_key, MAX(root_label) AS root_label, COUNT(*) AS count FROM integrity_events WHERE state = 'open' "
                        "AND kind != 'mass' GROUP BY root_key ORDER BY root_label").fetchall()


def close(conn: Connection, event_ids: list[int], at: str, by: str | None) -> int:
    """«Es correcto»: esos casos, cerrados (los abiertos)."""
    if not event_ids:
        return 0
    marks = ", ".join("?" for _ in event_ids)
    who = users.id_of(conn, by)
    cur = conn.execute(f"UPDATE integrity_events SET state = 'closed', closed_reason = 'accepted', closed_at = ?, closed_by = ?, closed_by_id = ?, "
                       f"updated_at = ?, updated_by = ?, updated_by_id = ? WHERE state = 'open' AND id IN ({marks})",
                       (at, by, who, now_iso(), by, who, *event_ids))
    if cur.rowcount:
        changes.bump(changes.INTEGRITY)
    return cur.rowcount


def open_ids(conn: Connection, root_key: str = "", kind: str = "") -> list[int]:
    conds, args = ["state = 'open'"], []
    if root_key:
        conds.append("root_key = ?")
        args.append(root_key)
    if kind:
        conds.append("kind = ?")
        args.append(kind)
    return [row[0] for row in conn.execute(f"SELECT id FROM integrity_events WHERE {' AND '.join(conds)}", args)]


def open_ids_under(conn: Connection, place: str, rel: str) -> list[int]:
    """Los casos abiertos de los archivos de ``rel`` y de todo lo que tiene dentro (``""``: todo el sitio), sin el
    aviso de cambio masivo (ese se acepta aparte)."""
    cond, args = subtree("rel", rel) if rel else ("1", ())
    return [row[0] for row in conn.execute(
        f"SELECT id FROM integrity_events WHERE state = 'open' AND kind != 'mass' AND place = ? AND {cond}",  # noqa: S608
        (place, *args))]


def blocked_at(conn: Connection, place: str, rels: list[str]) -> set[str]:
    """De ``rels`` (en ``place``), las que tienen un caso abierto que bloquea (cambiado fuera, no coincide)."""
    out: set[str] = set()
    for start in range(0, len(rels), 500):
        part = rels[start:start + 500]
        marks = ", ".join("?" for _ in part)
        kinds = ", ".join("?" for _ in BLOCKING_KINDS)
        out.update(row[0] for row in conn.execute(
            f"SELECT rel FROM integrity_events WHERE place = ? AND state = 'open' AND kind IN ({kinds}) "
            f"AND rel IN ({marks})", (place, *BLOCKING_KINDS, *part)))
    return out


def blocked_under(conn: Connection, place: str, rel: str) -> bool:
    """Si dentro de la carpeta ``rel`` hay algo bloqueado (mover o copiar una carpeta lo arrastraría)."""
    like = rel.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
    kinds = ", ".join("?" for _ in BLOCKING_KINDS)
    return conn.execute(f"SELECT 1 FROM integrity_events WHERE place = ? AND state = 'open' AND kind IN ({kinds}) "
                        f"AND (rel = ? OR rel LIKE ? ESCAPE '\\') LIMIT 1",
                        (place, *BLOCKING_KINDS, rel, like)).fetchone() is not None


GONE = "gone"       # ``closed_reason`` de un caso cerrado porque su archivo ya no estaba (:func:`close_gone`)


def moved(conn: Connection, place: str, rel: str, new_rel: str) -> None:
    """Un archivo o una carpeta con casos cambió de ruta (lo movió StorageWeb, o el índice lo reconoció movido): sus
    casos lo siguen, también los de lo que hay dentro de la carpeta (un archivo bloqueado sigue bloqueado donde esté);
    uno que se cerró porque ya no estaba (:func:`close_gone`) se vuelve a abrir: no se había ido, se había movido."""
    cond, args = subtree("rel", rel)
    stamp, values = updated_sql()
    conn.execute(f"UPDATE integrity_events SET rel = ? || substr(rel, ?), {stamp}, "  # noqa: S608
                 f"state = CASE WHEN closed_reason = '{GONE}' THEN 'open' ELSE state END, "
                 f"closed_at = CASE WHEN closed_reason = '{GONE}' THEN NULL ELSE closed_at END, "
                 f"closed_by = CASE WHEN closed_reason = '{GONE}' THEN NULL ELSE closed_by END, "
                 f"closed_by_id = CASE WHEN closed_reason = '{GONE}' THEN NULL ELSE closed_by_id END, "
                 f"closed_reason = CASE WHEN closed_reason = '{GONE}' THEN NULL ELSE closed_reason END "
                 f"WHERE place = ? AND {cond}", (new_rel, len(rel) + 1, *values, place, *args))
    changes.bump(changes.INTEGRITY)


def open_rels(conn: Connection, place: str, rels: list[str]) -> set[str]:
    """De ``rels`` (en ``place``), las que ya tienen algún caso abierto."""
    out: set[str] = set()
    for start in range(0, len(rels), 500):
        part = rels[start:start + 500]
        marks = ", ".join("?" for _ in part)
        out.update(row[0] for row in conn.execute(
            f"SELECT rel FROM integrity_events WHERE place = ? AND state = 'open' AND rel IN ({marks})",  # noqa: S608
            (place, *part)))
    return out


def watch_figures(conn: Connection, week: str, month: str) -> dict:
    """Las cifras de la pestaña Vigilancia: archivos en cuarentena ahora (los de un caso abierto que bloquea), el caso
    abierto más antiguo, lo liberado desde ``week`` (por un administrador o solo) y los avisos masivos desde ``month``
    (cuántos y el último)."""
    kinds = ", ".join(f"'{k}'" for k in BLOCKING_KINDS)
    blocked, oldest = conn.execute(
        f"SELECT COUNT(DISTINCT place || '|' || rel), (SELECT MIN(seen_at) FROM integrity_events WHERE state = 'open') "  # noqa: S608
        f"FROM integrity_events WHERE state = 'open' AND kind IN ({kinds})").fetchone()
    by_hand, alone = conn.execute(
        "SELECT SUM(closed_by != 'system'), SUM(closed_by = 'system') FROM integrity_events "
        "WHERE state = 'closed' AND closed_at >= ? AND kind != 'mass'", (week,)).fetchone()
    masses = conn.execute("SELECT COUNT(*), MAX(seen_at) FROM integrity_events WHERE kind = 'mass' AND seen_at >= ?",
                          (month,)).fetchone()
    last = conn.execute("SELECT root_label FROM integrity_events WHERE kind = 'mass' AND seen_at >= ? ORDER BY seen_at DESC "
                        "LIMIT 1", (month,)).fetchone()
    return {"blocked_count": blocked or 0, "oldest_at": oldest, "released_by_hand": by_hand or 0, "released_alone": alone or 0,
            "masses": masses[0] or 0, "last_mass": masses[1], "last_mass_label": last[0] if last else ""}


def open_files(conn: Connection) -> list:
    """Los casos abiertos de un archivo que existe (los que bloquean: no el masivo, ni «desapareció», en el que que
    no esté es justo el aviso): ``(id, kind, place, root_key, rel)``."""
    kinds = ", ".join(f"'{k}'" for k in BLOCKING_KINDS)
    return conn.execute(f"SELECT id, kind, place, root_key, rel FROM integrity_events WHERE state = 'open' "  # noqa: S608
                        f"AND kind IN ({kinds}) AND rel != ''").fetchall()


def close_gone(conn: Connection, event_ids: list[int], at: str) -> int:
    """Esos casos, cerrados porque su archivo ya no está (``closed_reason`` :data:`GONE`, por el sistema)."""
    if not event_ids:
        return 0
    marks = ", ".join("?" for _ in event_ids)
    stamp, values = updated_sql()
    closed = conn.execute(f"UPDATE integrity_events SET state = 'closed', closed_at = ?, closed_by = 'system', "  # noqa: S608
                          f"closed_reason = '{GONE}', {stamp} WHERE state = 'open' AND id IN ({marks})",
                          (at, *values, *event_ids)).rowcount
    if closed:
        changes.bump(changes.INTEGRITY)
    return closed


def delete_closed_before(conn: Connection, before: str) -> int:
    return conn.execute("DELETE FROM integrity_events WHERE state != 'open' AND closed_at < ?", (before,)).rowcount


# --- lo contado por trozos de 10 minutos ------------------------------------------------------------------------------


def add_activity(conn: Connection, place: str, bucket: str, kind: str, count: int = 1) -> None:
    conn.execute("INSERT INTO integrity_activity (place, bucket, kind, count) VALUES (?, ?, ?, ?) "
                 "ON CONFLICT (place, bucket, kind) DO UPDATE SET count = count + excluded.count, updated_at = excluded.created_at",
                 (place, bucket, kind, count))


def activity_since(conn: Connection, since: str, kinds: tuple[str, ...]) -> list:
    """``(place, bucket, kind, count)`` desde ``since`` (un bucket), de esos tipos."""
    marks = ", ".join("?" for _ in kinds)
    return conn.execute(f"SELECT place, bucket, kind, count FROM integrity_activity WHERE bucket >= ? AND kind IN ({marks}) "
                        "ORDER BY bucket", (since, *kinds)).fetchall()


def delete_activity_before(conn: Connection, before: str) -> int:
    return conn.execute("DELETE FROM integrity_activity WHERE bucket < ?", (before,)).rowcount
