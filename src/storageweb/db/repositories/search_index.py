"""Repositorio del índice de Buscar (tablas ``search_folders``, ``search_files`` y ``search_text``, migración 027). Las
reglas (qué se indexa, cuándo, cómo se busca), en ``core/finder/index.py``: su única puerta."""
from __future__ import annotations

from sqlite3 import Connection

from ..connection import subtree

# --- carpetas por listar ---------------------------------------------------------------------------------------------


def want_folder(conn: Connection, place: str, rel: str) -> None:
    """Que la carpeta esté en la lista (si es nueva, por listar)."""
    conn.execute("INSERT OR IGNORE INTO search_folders (place, rel, listed_at) VALUES (?, ?, NULL)", (place, rel))


def dirty(conn: Connection, place: str, rel: str) -> None:
    """Volver a listar la carpeta cuanto antes (algo cambió en ella): ``listed_at = '0'`` va justo detrás de las
    nunca listadas (NULL) y no cuenta como «sin indexar» (:func:`never_listed`)."""
    conn.execute("INSERT INTO search_folders (place, rel, listed_at) VALUES (?, ?, '0') "
                 "ON CONFLICT (place, rel) DO UPDATE SET listed_at = '0'", (place, rel))


def dirty_folders(conn: Connection, place: str, limit: int) -> list:
    return conn.execute("SELECT place, rel, listed_at FROM search_folders WHERE place = ? AND listed_at = '0' LIMIT ?",
                        (place, limit)).fetchall()


def next_folders(conn: Connection, places: list[str], limit: int) -> list:
    """Las carpetas que tocan: primero las nunca listadas (o marcadas), luego las que hace más que se listaron."""
    if not places:
        return []
    marks = ", ".join("?" for _ in places)
    return conn.execute(f"SELECT place, rel, listed_at FROM search_folders WHERE place IN ({marks}) "
                        "ORDER BY listed_at IS NOT NULL, listed_at, place, rel LIMIT ?", (*places, limit)).fetchall()


def mark_listed(conn: Connection, place: str, rel: str, at: str) -> None:
    conn.execute("UPDATE search_folders SET listed_at = ? WHERE place = ? AND rel = ?", (at, place, rel))


def never_listed(conn: Connection, place: str) -> int | None:
    """Cuántas carpetas de ``place`` no se han listado nunca (``None``: el sitio no está en el índice)."""
    row = conn.execute("SELECT COUNT(*), SUM(listed_at IS NULL) FROM search_folders WHERE place = ?", (place,)).fetchone()
    return None if not row[0] else int(row[1] or 0)


# --- lo que hay en cada carpeta --------------------------------------------------------------------------------------


def children(conn: Connection, place: str, parent: str) -> dict:
    """Lo apuntado dentro de ``parent`` (sin bajar): ruta → fila."""
    return {row["rel"]: row for row in conn.execute(
        "SELECT id, rel, is_dir, size, mtime, text_state FROM search_files WHERE place = ? AND parent = ?",
        (place, parent))}


def upsert_file(conn: Connection, place: str, rel: str, parent: str, name: str, fold: str, ext: str, is_dir: bool,
                size: int, mtime: float | None, text_state: str) -> None:
    conn.execute("INSERT INTO search_files (place, rel, parent, name, fold, ext, is_dir, size, mtime, text_state) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (place, rel) DO UPDATE SET name = excluded.name, "
                 "fold = excluded.fold, ext = excluded.ext, is_dir = excluded.is_dir, size = excluded.size, "
                 "mtime = excluded.mtime, text_state = excluded.text_state",
                 (place, rel, parent, name, fold, ext, int(is_dir), int(size or 0), mtime, text_state))


def drop_text(conn: Connection, file_id: int) -> None:
    conn.execute("DELETE FROM search_text WHERE rowid = ?", (file_id,))


def delete_under(conn: Connection, place: str, rel: str) -> None:
    """Quita ``rel`` y lo que tiene dentro (archivos, su texto y sus carpetas por listar)."""
    cond, args = subtree("rel", rel)
    conn.execute(f"DELETE FROM search_text WHERE rowid IN (SELECT id FROM search_files WHERE place = ? AND {cond})",
                 (place, *args))
    conn.execute(f"DELETE FROM search_files WHERE place = ? AND {cond}", (place, *args))
    conn.execute(f"DELETE FROM search_folders WHERE place = ? AND {cond}", (place, *args))


def pending_text(conn: Connection, places: list[str], limit: int) -> list:
    """Archivos cuyo texto aún no se ha leído, de esos sitios."""
    if not places:
        return []
    marks = ", ".join("?" for _ in places)
    return conn.execute(f"SELECT id, place, rel, name, size FROM search_files WHERE text_state = '' AND is_dir = 0 "
                        f"AND place IN ({marks}) LIMIT ?", (*places, limit)).fetchall()


def set_text(conn: Connection, file_id: int, body: str, raw: str) -> None:
    conn.execute("DELETE FROM search_text WHERE rowid = ?", (file_id,))
    if body:
        conn.execute("INSERT INTO search_text (rowid, body, raw) VALUES (?, ?, ?)", (file_id, body, raw))
    conn.execute("UPDATE search_files SET text_state = ? WHERE id = ?", ("done" if body else "none", file_id))


def set_text_state(conn: Connection, file_id: int, state: str) -> None:
    conn.execute("UPDATE search_files SET text_state = ? WHERE id = ?", (state, file_id))


def skip_text(conn: Connection, places: list[str]) -> None:
    """En esos sitios el texto no se guarda (no se permite o el índice no lo lleva): lo pendiente pasa a «skip»."""
    for place in places:
        conn.execute("UPDATE search_files SET text_state = 'skip' WHERE place = ? AND text_state = ''", (place,))


def unskip_text(conn: Connection, places: list[str]) -> None:
    """Ahora sí se guarda: lo saltado vuelve a estar pendiente."""
    for place in places:
        conn.execute("UPDATE search_files SET text_state = '' WHERE place = ? AND text_state = 'skip'", (place,))


# --- buscar --------------------------------------------------------------------------------------------------------------


def find(conn: Connection, place: str, start: str, where: list[str], args: list, with_text: bool, limit: int,
         offset: int = 0) -> list:
    """Un trozo de lo de ``place`` bajo ``start`` ("" = todo) que cumple ``where`` (condiciones SQL sobre ``f``, el
    archivo, y ``t``, su texto), lo más reciente primero. Con ``with_text``, también ``body`` y ``raw``."""
    conds, params = ["f.place = ?"], [place]
    if start:
        cond, sub = subtree("f.rel", start)
        conds.append(f"{cond} AND f.rel != ?")
        params += [*sub, start]
    conds += where
    params += args
    cols = "f.*, t.body AS body, t.raw AS raw" if with_text else "f.*"
    join = "LEFT JOIN search_text t ON t.rowid = f.id" if with_text else ""
    return conn.execute(f"SELECT {cols} FROM search_files f {join} WHERE {' AND '.join(conds)} "
                        "ORDER BY f.mtime DESC, f.id LIMIT ? OFFSET ?", (*params, limit, offset)).fetchall()


# --- todo el índice ------------------------------------------------------------------------------------------------------


def places(conn: Connection) -> list[str]:
    return [row[0] for row in conn.execute("SELECT DISTINCT place FROM search_folders")]


def forget_place(conn: Connection, place: str) -> None:
    conn.execute("DELETE FROM search_text WHERE rowid IN (SELECT id FROM search_files WHERE place = ?)", (place,))
    conn.execute("DELETE FROM search_files WHERE place = ?", (place,))
    conn.execute("DELETE FROM search_folders WHERE place = ?", (place,))


def count_rows(conn: Connection) -> int:
    """Lo que hay que borrar para vaciarlo: archivos y carpetas apuntados (el texto va con su archivo)."""
    return conn.execute("SELECT (SELECT COUNT(*) FROM search_files) + (SELECT COUNT(*) FROM search_folders)").fetchone()[0]


def delete_some(conn: Connection, limit: int) -> int:
    """Una tanda del vaciado: hasta ``limit`` archivos (con su texto) o, cuando ya no quedan, carpetas. Devuelve
    cuántos borró (0: ya está vacío)."""
    ids = [row[0] for row in conn.execute("SELECT id FROM search_files LIMIT ?", (limit,))]
    if ids:
        marks = ", ".join("?" for _ in ids)
        conn.execute(f"DELETE FROM search_text WHERE rowid IN ({marks})", ids)
        conn.execute(f"DELETE FROM search_files WHERE id IN ({marks})", ids)
        return len(ids)
    rows = [row[0] for row in conn.execute("SELECT rowid FROM search_folders LIMIT ?", (limit,))]
    if rows:
        conn.execute(f"DELETE FROM search_folders WHERE rowid IN ({', '.join('?' for _ in rows)})", rows)
    return len(rows)


def clear(conn: Connection) -> None:
    conn.execute("DELETE FROM search_text")
    conn.execute("DELETE FROM search_files")
    conn.execute("DELETE FROM search_folders")


def stats(conn: Connection) -> dict:
    """Cuánto hay: carpetas (y por listar), archivos, carpetas apuntadas, con texto y con el texto por leer."""
    row = conn.execute(
        "SELECT (SELECT COUNT(*) FROM search_folders), (SELECT COUNT(*) FROM search_folders WHERE listed_at IS NULL), "
        "(SELECT COUNT(*) FROM search_files WHERE is_dir = 0), (SELECT COUNT(*) FROM search_files WHERE is_dir = 1), "
        "(SELECT COUNT(*) FROM search_files WHERE text_state = 'done'), "
        "(SELECT COUNT(*) FROM search_files WHERE text_state = '' AND is_dir = 0), "
        "(SELECT MAX(listed_at) FROM search_folders)").fetchone()
    return {"folders": row[0], "folders_pending": row[1], "files": row[2], "dirs": row[3], "text": row[4],
            "text_pending": row[5], "last": row[6]}


def place_stats(conn: Connection) -> dict:
    """Por sitio: carpetas, las nunca listadas, archivos y, de ellos, con el texto leído y por leer."""
    out = {}
    for row in conn.execute("SELECT place, COUNT(*), SUM(listed_at IS NULL) FROM search_folders GROUP BY place"):
        out[row[0]] = {"folders": row[1], "pending": row[2] or 0, "files": 0, "text": 0, "text_pending": 0}
    for row in conn.execute("SELECT place, COUNT(*), SUM(text_state = 'done'), SUM(text_state = '') FROM search_files "
                            "WHERE is_dir = 0 GROUP BY place"):
        got = out.setdefault(row[0], {"folders": 0, "pending": 0})
        got.update(files=row[1], text=row[2] or 0, text_pending=row[3] or 0)
    return out
