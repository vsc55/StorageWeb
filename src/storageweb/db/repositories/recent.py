"""Repositorio de «Recientes» (tabla ``recent_items``): una fila por persona y archivo con la última vez que lo
abrió, descargó, subió o editó desde la web. Las reglas, en ``core/recent.py``."""
from __future__ import annotations

from ... import changes
from ..types import Connection
from ..connection import created
from ..sql import contains, day_of, owner_filter, subtree


def touch(conn: Connection, user_id: int, root_key: str, rel: str, rel_fold: str, action: str, last_used_at: str) -> None:
    """Apunta (o pone al día) ``rel`` en los recientes de ``user_id``. Borrar e insertar le da un id
    nuevo: es el desempate de :func:`page` entre lo del mismo segundo (lo último que se tocó, primero)."""
    conn.execute("DELETE FROM recent_items WHERE user_id = ? AND root_key = ? AND rel = ?", (user_id, root_key, rel))
    conn.execute("INSERT INTO recent_items (user_id, root_key, rel, rel_fold, action, last_used_at, created_by, "
                 "created_by_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (user_id, root_key, rel, rel_fold, action, last_used_at, *created().values()))
    conn.commit()
    changes.bump(changes.recent_of(user_id))    # sus Recientes abiertos se ponen al día


_like = contains          # «contiene», con los comodines escapados (db/sql)


def _where(user_id: int, roots, queries, actions=(), since: str | None = None, until: str | None = None) -> tuple[str, list]:
    """Lo de ``user_id`` en las carpetas ``roots`` (las que puede abrir ahora) y, con ``queries``, lo que contiene en
    la ruta alguna de ellas (la búsqueda sin acentos ni mayúsculas y, para lo traído de la auditoría al instalar, que
    solo está en minúsculas, la búsqueda en minúsculas); con ``actions``, solo lo de esas acciones, y con ``since`` /
    ``until`` (ISO, UTC), solo lo de ese rango de fechas (los filtros de la página)."""
    roots = list(roots)
    sql = f"user_id = ? AND root_key IN ({', '.join('?' for _ in roots) or 'NULL'})"
    args: list = [user_id, *roots]
    actions = list(actions or ())
    if actions:
        sql += f" AND action IN ({', '.join('?' for _ in actions)})"
        args += actions
    if since:
        sql += " AND last_used_at >= ?"
        args.append(since)
    if until:
        sql += " AND last_used_at < ?"
        args.append(until)
    queries = [q for q in dict.fromkeys(queries or ()) if q]
    if queries:
        sql += " AND (" + " OR ".join("rel_fold LIKE ? ESCAPE '\\'" for _ in queries) + ")"
        args += [_like(q) for q in queries]
    return sql, args


def page(conn: Connection, user_id: int, roots, queries=(), limit: int = 30, offset: int = 0, actions=(),
         since: str | None = None, until: str | None = None) -> list:
    """Un trozo de los recientes de ``user_id``, lo más nuevo primero (por el índice ``idx_recent_items_user_last_used_at``)."""
    where, args = _where(user_id, roots, queries, actions, since, until)
    return conn.execute(f"SELECT * FROM recent_items WHERE {where} "
                        "ORDER BY last_used_at DESC, id DESC LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()


def count(conn: Connection, user_id: int, roots, queries=(), actions=(), since: str | None = None,
          until: str | None = None) -> int:
    where, args = _where(user_id, roots, queries, actions, since, until)
    return conn.execute(f"SELECT COUNT(*) FROM recent_items WHERE {where}", args).fetchone()[0]


def count_by_action(conn: Connection, user_id: int, roots, queries=(), since: str | None = None,
                    until: str | None = None) -> dict[str, int]:
    """Cuántos de cada acción (los números de los filtros de la página)."""
    where, args = _where(user_id, roots, queries, (), since, until)
    return {row[0]: row[1] for row in conn.execute(
        f"SELECT action, COUNT(*) FROM recent_items WHERE {where} GROUP BY action", args)}


def per_day(conn: Connection, user_id: int, roots, start: str, end: str, tz_offset: str, queries=(),
            actions=()) -> dict[str, int]:
    """Cuántos por día entre dos fechas (el día en la zona de ``tz_offset``, p. ej. ``+60 minutes``): el calendario."""
    where, args = _where(user_id, roots, queries, actions, start, end)
    return {row[0]: row[1] for row in conn.execute(
        f"SELECT {day_of('last_used_at')} AS date, COUNT(*) FROM recent_items WHERE {where} GROUP BY date",
        (tz_offset, *args))}


def between(conn: Connection, user_id: int, roots, start: str, end: str, queries=(), actions=(),
            limit: int = 500) -> list:
    """Los de un rango de fechas (un día del calendario), lo más nuevo primero."""
    where, args = _where(user_id, roots, queries, actions, start, end)
    return conn.execute(f"SELECT * FROM recent_items WHERE {where} ORDER BY last_used_at DESC, id DESC LIMIT ?",
                        (*args, limit)).fetchall()


def times_of(conn: Connection, user_id: int, root_key: str, rels) -> list:
    """Cuándo usó la persona cada una de ``rels`` de ``root_key`` (la clave primaria). Filas ``(rel, last_used_at, action)``."""
    rels, rows = list(rels), []
    for start in range(0, len(rels), 500):
        part = rels[start:start + 500]
        marks = ", ".join("?" for _ in part)
        rows += conn.execute(f"SELECT rel, last_used_at, action FROM recent_items WHERE user_id = ? AND root_key = ? AND rel IN ({marks})",
                             (user_id, root_key, *part)).fetchall()
    return rows


def remove(conn: Connection, user_id: int, root_key: str, rel: str) -> int:
    """Quita ``rel`` de los recientes de ``user_id`` (solo de la lista: el archivo no se toca)."""
    cur = conn.execute("DELETE FROM recent_items WHERE user_id = ? AND root_key = ? AND rel = ?", (user_id, root_key, rel))
    conn.commit()
    changes.bump(changes.recent_of(user_id))    # sus Recientes abiertos se ponen al día
    return cur.rowcount


def remove_many(conn: Connection, user_id: int, items) -> int:
    """:func:`remove` de varios ``(root_key, rel)`` de una vez, en una transacción (la página de «Recientes»
    quita así lo eliminado para siempre que encuentra)."""
    items = list(items)
    if not items:
        return 0
    cur = conn.executemany("DELETE FROM recent_items WHERE user_id = ? AND root_key = ? AND rel = ?",
                           [(user_id, *item) for item in items])
    conn.commit()
    changes.bump(changes.recent_of(user_id))    # sus Recientes abiertos se ponen al día
    return cur.rowcount


def delete_before(conn: Connection, before: str) -> int:
    """Borra de los recientes de todos lo apuntado antes de ``before`` (la tarea diaria, ``storage.recent_keep_days``).
    Devuelve cuántos quitó."""
    cur = conn.execute("DELETE FROM recent_items WHERE last_used_at < ?", (before,))
    conn.commit()
    if cur.rowcount:
        changes.bump(changes.RECENT)                # los Recientes abiertos de todos se ponen al día
    return cur.rowcount


def clear(conn: Connection, user_id: int) -> int:
    """Limpia los recientes de ``user_id``. Devuelve cuántos quitó."""
    cur = conn.execute("DELETE FROM recent_items WHERE user_id = ?", (user_id,))
    conn.commit()
    changes.bump(changes.recent_of(user_id))    # sus Recientes abiertos se ponen al día
    return cur.rowcount


def moved(conn: Connection, root_key: str, rel: str, new_root_key: str, new_rel: str, fold_of, user_id: int | None = None) -> None:
    """``rel`` (y lo que haya dentro) pasa a ser ``new_rel`` (en ``new_root_key``); ``fold_of(ruta)`` da la ruta para buscar.
    Si alguien ya tenía la nueva ruta, se queda la más reciente de las dos."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", rel)
    rows = conn.execute(f"SELECT * FROM recent_items WHERE root_key = ? AND {inside}{owner} ORDER BY id",
                        (root_key, *paths, *args)).fetchall()
    conn.execute(f"DELETE FROM recent_items WHERE root_key = ? AND {inside}{owner}", (root_key, *paths, *args))
    for row in rows:
        moved_rel = new_rel + row["rel"][len(rel):]
        conn.execute("DELETE FROM recent_items WHERE user_id = ? AND root_key = ? AND rel = ? AND last_used_at < ?",
                     (row["user_id"], new_root_key, moved_rel, row["last_used_at"]))
        conn.execute("""INSERT INTO recent_items (user_id, root_key, rel, rel_fold, action, last_used_at, created_by,
                                                  created_by_id)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
                     (row["user_id"], new_root_key, moved_rel, fold_of(moved_rel), row["action"], row["last_used_at"],
                      *created().values()))
    conn.commit()
    changes.bump(changes.RECENT)                # mover o borrar toca los recientes de todos


def deleted(conn: Connection, root_key: str, rel: str, user_id: int | None = None) -> None:
    """Se eliminó ``rel`` para siempre: fuera de los recientes (también lo de dentro)."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", rel)
    conn.execute(f"DELETE FROM recent_items WHERE root_key = ? AND {inside}{owner}", (root_key, *paths, *args))
    conn.commit()
    changes.bump(changes.RECENT)                # mover o borrar toca los recientes de todos
