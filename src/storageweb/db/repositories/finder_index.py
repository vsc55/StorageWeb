"""Repositorio del índice de Buscar (tablas ``finder_folders``, ``finder_files`` y ``finder_text``; las
huellas, lo que se fue y ``finder_moves``). Las reglas (qué se indexa, cuándo, cómo se busca, qué es un
duplicado), en ``core/finder/index.py`` y ``core/finder/duplicates.py``: su única puerta (``core/finder``)."""
from __future__ import annotations

from array import array

from ..connection import StorageConnection as Connection
from ..connection import inside, subtree

# --- carpetas por listar ---------------------------------------------------------------------------------------------


def want_folder(conn: Connection, place: str, rel: str) -> None:
    """Que la carpeta esté en la lista (si es nueva, por listar)."""
    conn = conn.finder(writing=True)
    conn.execute("INSERT OR IGNORE INTO finder_folders (place, rel, listed_at) VALUES (?, ?, NULL)", (place, rel))


def dirty(conn: Connection, place: str, rel: str) -> None:
    """Volver a listar la carpeta cuanto antes (algo cambió en ella): ``dirty``, que va justo detrás de las nunca
    listadas. Solo una que ya se listó o ya estaba marcada: la que aún no se lista igual en su turno, y marcarla haría
    creer a Integridad que lo que ya tenía es nuevo (core/finder/index._list_folder: marcada = conocida)."""
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_folders SET dirty = 1, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') "
                 "WHERE place = ? AND rel = ? AND listed_at IS NOT NULL", (place, rel))


def fresh(conn: Connection, place: str, rel: str) -> None:
    """Una carpeta que acaba de aparecer dentro de otra ya conocida: se lista cuanto antes y lo que tiene es nuevo
    para Integridad (como :func:`dirty`, pero también si aún no se había listado)."""
    conn = conn.finder(writing=True)
    conn.execute("INSERT INTO finder_folders (place, rel, dirty) VALUES (?, ?, 1) "
                 "ON CONFLICT (place, rel) DO UPDATE SET dirty = 1, updated_at = excluded.created_at", (place, rel))


def dirty_folders(conn: Connection, place: str, limit: int) -> list:
    conn = conn.finder()
    return conn.execute("SELECT place, rel FROM finder_folders WHERE place = ? AND dirty = 1 LIMIT ?",
                        (place, limit)).fetchall()


NEVER = "(listed_at IS NULL AND dirty = 0)"      # nunca listada (una marcada, aunque no se listara, es conocida)


def next_folders(conn: Connection, places: list[str], limit: int) -> list:
    """Las carpetas que tocan: primero las nunca listadas, luego las marcadas y después las que hace más que se
    listaron."""
    conn = conn.finder()
    if not places:
        return []
    marks = ", ".join("?" for _ in places)
    return conn.execute(f"SELECT place, rel FROM finder_folders WHERE place IN ({marks}) "
                        f"ORDER BY {NEVER} DESC, dirty DESC, listed_at, place, rel LIMIT ?", (*places, limit)).fetchall()


def mark_listed(conn: Connection, place: str, rel: str, at: str) -> None:
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_folders SET listed_at = ?, dirty = 0, "
                 "updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE place = ? AND rel = ?", (at, place, rel))


def never_listed(conn: Connection, place: str) -> int | None:
    """Cuántas carpetas de ``place`` no se han listado nunca (``None``: el sitio no está en el índice)."""
    conn = conn.finder()
    row = conn.execute(f"SELECT COUNT(*), SUM({NEVER}) FROM finder_folders WHERE place = ?", (place,)).fetchone()
    return None if not row[0] else int(row[1] or 0)


# --- lo que hay en cada carpeta --------------------------------------------------------------------------------------


FILE_COLS = ("id, place, rel, parent, name, is_dir, size, mtime, text_state, etag, storage_id, head_hash, hash, hash_kind, gone_at, "
             "verified_at")


def children(conn: Connection, place: str, parent: str) -> dict:
    """Lo apuntado dentro de ``parent`` (sin bajar; lo que se fue, no): ruta → fila."""
    conn = conn.finder()
    return {row["rel"]: row for row in conn.execute(
        f"SELECT {FILE_COLS} FROM finder_files WHERE place = ? AND parent = ? AND gone_at IS NULL", (place, parent))}


def upsert_file(conn: Connection, place: str, rel: str, parent: str, name: str, name_fold: str, ext: str, is_dir: bool,
                size: int, mtime: float | None, text_state: str, etag: str = "", storage_id: str = "", hash: str = "",
                hash_kind: str = "") -> None:
    """Nuevo o cambiado: con lo que dio el almacenamiento; su huella, la del servicio o ninguna (por calcular)."""
    conn = conn.finder(writing=True)
    conn.execute("INSERT INTO finder_files (place, rel, parent, name, name_fold, ext, is_dir, size, mtime, text_state, etag, "
                 "storage_id, hash, hash_kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT (place, rel) DO UPDATE SET updated_at = excluded.created_at, name = excluded.name, name_fold = excluded.name_fold, ext = excluded.ext, "
                 "is_dir = excluded.is_dir, size = excluded.size, mtime = excluded.mtime, text_state = excluded.text_state, "
                 "etag = excluded.etag, storage_id = excluded.storage_id, head_hash = '', hash = excluded.hash, "
                 "hash_kind = excluded.hash_kind, gone_at = NULL",
                 (place, rel, parent, name, name_fold, ext, int(is_dir), int(size or 0), mtime, text_state, etag or "",
                  storage_id or "", hash or "", hash_kind or ""))


def set_facts(conn: Connection, file_id: int, etag: str, storage_id: str, mtime: float | None) -> None:
    """Lo que no cambia el contenido (la marca, el id, la fecha de un archivo con la misma marca): sin releerlo."""
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_files SET etag = ?, storage_id = ?, mtime = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE id = ?", (etag, storage_id, mtime, file_id))


def set_service_hash(conn: Connection, file_id: int, hash: str, kind: str) -> None:
    """La huella que dio el servicio, si aún no tiene una nuestra (sha256)."""
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_files SET hash = ?, hash_kind = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE id = ? AND hash_kind != 'sha256'",
                 (hash, kind, file_id))


# --- lo que se fue y lo que se movió ------------------------------------------------------------------------------------


def mark_gone(conn: Connection, place: str, rel: str, at: str) -> None:
    """``rel`` (y lo de dentro) ya no está: se guarda un rato (``gone_at``) por si aparece en otro sitio; sus
    carpetas dejan de estar por listar."""
    conn = conn.finder(writing=True)
    cond, args = subtree("rel", rel)
    conn.execute(f"UPDATE finder_files SET gone_at = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE place = ? AND {cond} AND gone_at IS NULL", (at, place, *args))
    conn.execute(f"DELETE FROM finder_folders WHERE place = ? AND {cond}", (place, *args))


# Un id de archivo solo vale con el mismo tamaño y fecha (mover o renombrar no los cambia): en un disco local el id es
# el inodo, y Linux reutiliza enseguida el de un archivo borrado; sin esto, borrar uno y crear otro parecía moverlo
_SAME_FILE = "(is_dir = 1 OR (size = ? AND mtime IS ?))"
# El índice de los ids solo tiene los que no están vacíos: si no se dice también aquí, SQLite no lo usa y mira el
# sitio entero
_BY_ID = "storage_id = ? AND storage_id != ''"


def gone_by_id(conn: Connection, place: str, storage_id: str, is_dir: bool, size: int = 0, mtime: float | None = None):
    """Lo que se fue de ``place`` con ese id (el más reciente); un archivo, además, con ese tamaño y fecha."""
    conn = conn.finder()
    return conn.execute(f"SELECT {FILE_COLS} FROM finder_files WHERE place = ? AND {_BY_ID} AND is_dir = ? "
                        f"AND {_SAME_FILE} AND gone_at IS NOT NULL ORDER BY gone_at DESC LIMIT 1",
                        (place, storage_id, int(is_dir), size, mtime)).fetchone()


def gone_like(conn: Connection, place: str, size: int, mtime: float | None, etag: str, name: str, parent: str):
    """Un archivo que se fue de ``place`` y se parece lo bastante a este (sin id): el mismo tamaño y fecha, la misma
    marca si las dos la tienen, y el mismo nombre (movido) o la misma carpeta (renombrado)."""
    conn = conn.finder()
    return conn.execute(f"SELECT {FILE_COLS} FROM finder_files WHERE place = ? AND is_dir = 0 AND gone_at IS NOT NULL "
                        "AND size = ? AND mtime IS ? AND (etag = '' OR ? = '' OR etag = ?) AND (name = ? OR parent = ?) "
                        "ORDER BY gone_at DESC LIMIT 1", (place, size, mtime, etag, etag, name, parent)).fetchone()


def new_twin(conn: Connection, place: str, row) -> object:
    """Lo contrario: para ``row``, que se acaba de ir, un archivo de ``place`` que apareció en otro sitio y aún no
    tiene nada leído (lo listó antes la tarea): el mismo id (un archivo, con su tamaño y fecha) o, sin id, lo mismo que
    :func:`gone_like`."""
    conn = conn.finder()
    if row["storage_id"]:
        return conn.execute(f"SELECT {FILE_COLS} FROM finder_files WHERE place = ? AND {_BY_ID} AND is_dir = ? "
                            f"AND {_SAME_FILE} AND gone_at IS NULL AND rel != ? LIMIT 1",
                            (place, row["storage_id"], row["is_dir"], row["size"], row["mtime"], row["rel"])).fetchone()
    if row["is_dir"]:
        return None
    return conn.execute(f"SELECT {FILE_COLS} FROM finder_files WHERE place = ? AND is_dir = 0 AND gone_at IS NULL "
                        "AND rel != ? AND storage_id = '' AND size = ? AND mtime IS ? AND (etag = '' OR ? = '' OR etag = ?) "
                        "AND (name = ? OR parent = ?) AND head_hash = '' AND hash_kind != 'sha256' "
                        "AND text_state IN ('', 'skip', 'none') LIMIT 1",
                        (place, row["rel"], row["size"], row["mtime"], row["etag"], row["etag"], row["name"],
                         row["parent"])).fetchone()


def delete_file(conn: Connection, file_id: int) -> None:
    conn = conn.finder(writing=True)
    conn.execute("DELETE FROM finder_text WHERE rowid = ?", (file_id,))
    conn.execute("DELETE FROM finder_files WHERE id = ?", (file_id,))


def move_row(conn: Connection, place: str, rel: str, new_rel: str, parent: str, name: str, name_fold: str, ext: str) -> None:
    """``rel`` (que se fue, o está) pasa a ser ``new_rel``, con lo de dentro si es una carpeta: lo leído se queda. Sus
    carpetas, por listar otra vez (lo de dentro no se relee si no cambió)."""
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_files SET rel = ?, parent = ?, name = ?, name_fold = ?, ext = ?, gone_at = NULL, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') "
                 "WHERE place = ? AND rel = ?", (new_rel, parent, name, name_fold, ext, place, rel))
    rest = len(rel) + 2                         # substr (desde 1): lo que va detrás de «rel/»
    within, bounds = inside("rel", rel)
    conn.execute("UPDATE finder_files SET rel = ? || substr(rel, ?), "
                 "parent = CASE WHEN parent = ? THEN ? ELSE ? || substr(parent, ?) END, gone_at = NULL, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') "
                 f"WHERE place = ? AND {within}",
                 (new_rel + "/", rest, rel, new_rel, new_rel + "/", rest, place, *bounds))
    cond, args = subtree("rel", new_rel)
    for row in conn.execute(f"SELECT rel FROM finder_files WHERE place = ? AND is_dir = 1 AND {cond}",
                            (place, *args)).fetchall():
        dirty(conn, place, row["rel"])


def record_move(conn: Connection, place: str, rel: str, new_rel: str, at: str) -> None:
    conn = conn.finder(writing=True)
    conn.execute("INSERT INTO finder_moves (place, rel, new_rel, at) VALUES (?, ?, ?, ?)",
                 (place, rel, new_rel, at))


def origins_of(conn: Connection, place: str, rel: str) -> list:
    """De dónde venía ``rel``: lo movido o renombrado que el índice reconoció, lo más reciente primero."""
    conn = conn.finder()
    return conn.execute("SELECT rel, new_rel, at FROM finder_moves WHERE place = ? AND new_rel = ? ORDER BY at DESC",
                        (place, rel)).fetchall()


def moves_since(conn: Connection, since: str) -> int:
    conn = conn.finder()
    return conn.execute("SELECT COUNT(*) FROM finder_moves WHERE at >= ?", (since,)).fetchone()[0]


def delete_gone_before(conn: Connection, before: str, keep_moves: str) -> int:
    """Lo que se fue antes de ``before`` y no volvió a aparecer, fuera (con su texto); y las mudanzas apuntadas antes
    de ``keep_moves`` (vacío = ninguna)."""
    conn = conn.finder(writing=True)
    ids = [row[0] for row in conn.execute("SELECT id FROM finder_files WHERE gone_at IS NOT NULL AND gone_at < ?",
                                          (before,))]
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        marks = ", ".join("?" for _ in part)
        conn.execute(f"DELETE FROM finder_text WHERE rowid IN ({marks})", part)
        conn.execute(f"DELETE FROM finder_files WHERE id IN ({marks})", part)
    if keep_moves:                                  # vacío: las mudanzas se recuerdan siempre
        conn.execute("DELETE FROM finder_moves WHERE at < ?", (keep_moves,))
    return len(ids)


# --- huellas -------------------------------------------------------------------------------------------------------------


def _in(places: list[str]) -> str:
    return ", ".join("?" for _ in places)


def head_pending(conn: Connection, places: list[str], min_size: int, limit: int) -> list:
    """Archivos de esos sitios sin ninguna huella (ni la del servicio, que ya sirve para compararlos con los de su tipo)
    ni la de sus primeros 64 KB, que comparten tamaño con otro (si no, no pueden estar repetidos): lo primero que se
    calcula."""
    conn = conn.finder()
    if not places:
        return []
    marks = _in(places)
    return conn.execute(
        f"SELECT id, place, rel, name, size FROM finder_files WHERE place IN ({marks}) AND is_dir = 0 AND gone_at IS NULL "
        f"AND head_hash = '' AND hash = '' AND size >= ? AND size IN (SELECT size FROM finder_files "
        f"WHERE place IN ({marks}) AND is_dir = 0 AND gone_at IS NULL AND size >= ? GROUP BY size HAVING COUNT(*) > 1) "
        f"LIMIT ?", (*places, min_size, *places, min_size, limit)).fetchall()


def full_pending(conn: Connection, places: list[str], limit: int) -> list:
    """Los que, además, tienen el mismo principio que otro: estos se leen enteros."""
    conn = conn.finder()
    if not places:
        return []
    marks = _in(places)
    return conn.execute(
        f"SELECT id, place, rel, name, size FROM finder_files f WHERE place IN ({marks}) AND is_dir = 0 "
        f"AND gone_at IS NULL AND head_hash NOT IN ('', '!') AND hash = '' AND EXISTS (SELECT 1 FROM finder_files o "
        f"WHERE o.place IN ({marks}) AND o.size = f.size AND o.head_hash = f.head_hash AND o.id != f.id AND o.gone_at IS NULL) "
        f"LIMIT ?", (*places, *places, limit)).fetchall()


def rest_pending(conn: Connection, places: list[str], min_size: int, limit: int) -> list:
    """Lo demás de esos sitios que aún no tiene huella (no comparte tamaño con nadie, o su principio no coincide con
    el de otro): la huella de todos, para comprobar una descarga (lo que no se pudo leer, «!», no)."""
    conn = conn.finder()
    if not places:
        return []
    return conn.execute(
        f"SELECT id, place, rel, name, size FROM finder_files WHERE place IN ({_in(places)}) AND is_dir = 0 "
        f"AND gone_at IS NULL AND hash = '' AND head_hash != '!' AND size >= ? LIMIT ?", (*places, min_size, limit)).fetchall()


def set_head_hash(conn: Connection, file_id: int, head_hash: str) -> None:
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_files SET head_hash = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE id = ?", (head_hash, file_id))


def set_hash(conn: Connection, file_id: int, head_hash: str, hash: str, at: str | None = None) -> None:
    """La huella calculada: es también su primera comprobación (``verified_at``)."""
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_files SET head_hash = ?, hash = ?, hash_kind = 'sha256', verified_at = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE id = ?",
                 (head_hash, hash, at, file_id))


def folder_state(conn: Connection, place: str, rel: str) -> tuple[bool, str | None]:
    """``(known, listed_at)``: si la carpeta ya se conocía (se listó alguna vez o apareció dentro de una conocida,
    :func:`fresh`) y cuándo se listó por última vez (``None``: nunca, o está marcada para volver a listarla)."""
    conn = conn.finder()
    row = conn.execute("SELECT listed_at, dirty FROM finder_folders WHERE place = ? AND rel = ?", (place, rel)).fetchone()
    if row is None:
        return False, None
    return bool(row["dirty"]) or row["listed_at"] is not None, None if row["dirty"] else row["listed_at"]


def due_for_verify(conn: Connection, places: list[str], before: str, limit: int) -> list:
    """Los archivos con huella nuestra de esos sitios que hace más que ``before`` (o nunca) no se comprueban, los de
    hace más primero: «Verificar la integridad»."""
    conn = conn.finder()
    if not places:
        return []
    return conn.execute(
        f"SELECT {FILE_COLS} FROM finder_files WHERE place IN ({_in(places)}) AND is_dir = 0 AND gone_at IS NULL "
        f"AND hash_kind = 'sha256' AND (verified_at IS NULL OR verified_at < ?) "
        f"ORDER BY verified_at IS NOT NULL, verified_at LIMIT ?", (*places, before, limit)).fetchall()


def set_verified(conn: Connection, file_id: int, at: str) -> None:
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_files SET verified_at = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE id = ?", (at, file_id))


def verify_stats(conn: Connection, places: list[str], since: str) -> dict:
    """De esos sitios: archivos con huella nuestra (``total``) y comprobados desde ``since`` (``done``), y todos los
    archivos (``files``)."""
    conn = conn.finder()
    if not places:
        return {"total": 0, "done": 0, "files": 0, "oldest_at": None}
    marks = _in(places)
    row = conn.execute(
        f"SELECT SUM(hash_kind = 'sha256'), SUM(hash_kind = 'sha256' AND verified_at >= ?), COUNT(*), "
        f"MIN(CASE WHEN hash_kind = 'sha256' THEN verified_at END) FROM finder_files "
        f"WHERE place IN ({marks}) AND is_dir = 0 AND gone_at IS NULL", (since, *places)).fetchone()
    return {"total": row[0] or 0, "done": row[1] or 0, "files": row[2] or 0, "oldest_at": row[3]}


def hash_stats(conn: Connection, places: list[str], min_size: int) -> dict:
    """De lo que podría estar repetido en esos sitios (comparte tamaño con otro): cuántos y cuántos con huella
    (nuestra o, si no es posible, la del servicio)."""
    conn = conn.finder()
    if not places:
        return {"candidates": 0, "hashed": 0}
    marks = _in(places)
    row = conn.execute(
        f"SELECT COUNT(*), SUM(hash != '' OR head_hash != '') FROM finder_files WHERE place IN ({marks}) AND is_dir = 0 "
        f"AND gone_at IS NULL AND size >= ? AND size IN (SELECT size FROM finder_files WHERE place IN ({marks}) "
        f"AND is_dir = 0 AND gone_at IS NULL AND size >= ? GROUP BY size HAVING COUNT(*) > 1)",
        (*places, min_size, *places, min_size)).fetchone()
    return {"candidates": row[0] or 0, "hashed": row[1] or 0}


def place_hash_stats(conn: Connection, places: list[str], min_size: int) -> dict:
    """Como :func:`hash_stats`, por sitio (lo que comparte tamaño con otro de cualquiera de ``places``)."""
    conn = conn.finder()
    if not places:
        return {}
    marks = _in(places)
    return {row[0]: {"candidates": row[1], "hashed": row[2] or 0} for row in conn.execute(
        f"SELECT place, COUNT(*), SUM(hash != '' OR head_hash != '') FROM finder_files WHERE place IN ({marks}) AND is_dir = 0 "
        f"AND gone_at IS NULL AND size >= ? AND size IN (SELECT size FROM finder_files WHERE place IN ({marks}) "
        f"AND is_dir = 0 AND gone_at IS NULL AND size >= ? GROUP BY size HAVING COUNT(*) > 1) GROUP BY place",
        (*places, min_size, *places, min_size))}


def cost(conn: Connection, places: list[str], every: list[str], min_size: int) -> dict:
    """Lo que costarían las huellas en ``places`` (una ubicación): sus archivos, los que comparten tamaño con otro de
    ``every`` (todo el índice), los que ya traen la del servicio y los que habría que descargar (y cuánto)."""
    conn = conn.finder()
    if not places:
        return {"files": 0, "candidates": 0, "service": 0, "download": 0, "size": 0}
    marks, all_marks = _in(places), _in(every or places)
    row = conn.execute(
        f"SELECT (SELECT COUNT(*) FROM finder_files WHERE place IN ({marks}) AND is_dir = 0 AND gone_at IS NULL), "
        f"COUNT(*), SUM(hash != '' AND hash_kind != 'sha256'), SUM(hash = ''), "
        f"SUM(CASE WHEN hash = '' THEN size ELSE 0 END) FROM finder_files "
        f"WHERE place IN ({marks}) AND is_dir = 0 AND gone_at IS NULL AND size >= ? AND size IN (SELECT size "
        f"FROM finder_files WHERE place IN ({all_marks}) AND is_dir = 0 AND gone_at IS NULL AND size >= ? "
        f"GROUP BY size HAVING COUNT(*) > 1)", (*places, *places, min_size, *(every or places), min_size)).fetchone()
    return {"files": row[0] or 0, "candidates": row[1] or 0, "service": row[2] or 0, "download": row[3] or 0,
            "size": row[4] or 0}


# --- duplicados ----------------------------------------------------------------------------------------------------------


def duplicate_keys(conn: Connection, places: list[str], min_size: int, limit: int) -> list:
    """Huellas que están más de una vez en esos sitios (``hash_kind``, ``hash``, ``size``, ``count``), lo que más ocupa
    de más primero. Pueden ser la misma copia vista desde dos carpetas: lo decide ``core/finder/duplicates``."""
    conn = conn.finder()
    if not places:
        return []
    return conn.execute(
        f"SELECT hash_kind, hash, MAX(size) AS size, COUNT(*) AS count FROM finder_files WHERE place IN ({_in(places)}) "
        "AND is_dir = 0 AND gone_at IS NULL AND hash != '' AND size >= ? GROUP BY hash_kind, hash HAVING COUNT(*) > 1 "
        "ORDER BY (COUNT(*) - 1) * MAX(size) DESC LIMIT ?", (*places, min_size, limit)).fetchall()


def copies(conn: Connection, places: list[str], keys: list[tuple[str, str]]) -> list:
    """Cada archivo de esos sitios con una de esas huellas."""
    conn = conn.finder()
    if not places or not keys:
        return []
    out = []
    # Primero las huellas pedidas y, por cada una, su índice (CROSS JOIN fija ese orden). Con «(hash_kind, hash) IN …»
    # SQLite recorre el sitio entero: con 100.000 archivos, 158 ms frente a 0,2. De mil en mil, 2000 marcadores por
    # consulta (SQLite admite 32 766)
    for start in range(0, len(keys), 1000):
        part = keys[start:start + 1000]
        pairs = ", ".join("(?, ?)" for _ in part)
        out += conn.execute(f"WITH wanted(kind, value) AS (VALUES {pairs}) SELECT {FILE_COLS} FROM wanted "
                            "CROSS JOIN finder_files ON hash_kind = kind AND hash = value AND hash != '' "
                            f"WHERE place IN ({_in(places)}) AND is_dir = 0 AND gone_at IS NULL",
                            (*[v for k in part for v in k], *places)).fetchall()
    return out


def files_under(conn: Connection, place: str, rel: str) -> list:
    """Los archivos (no las carpetas) que hay en ``rel`` y dentro (``""``: todo el sitio), como los tiene el índice."""
    conn = conn.finder()
    cond, args = subtree("rel", rel) if rel else ("1", ())
    return conn.execute(f"SELECT {FILE_COLS} FROM finder_files WHERE place = ? AND is_dir = 0 AND gone_at IS NULL "
                        f"AND {cond}", (place, *args)).fetchall()


def file_at(conn: Connection, place: str, rel: str):
    conn = conn.finder()
    return conn.execute(f"SELECT {FILE_COLS} FROM finder_files WHERE place = ? AND rel = ? AND gone_at IS NULL",
                        (place, rel)).fetchone()


def hashes_at(conn: Connection, place: str, rels: list[str]) -> dict:
    """Ruta → (hash_kind, hash) de las de ``rels`` que tienen huella (la columna «Copias» del explorador)."""
    conn = conn.finder()
    out = {}
    for start in range(0, len(rels), 500):
        part = rels[start:start + 500]
        for row in conn.execute(f"SELECT rel, hash_kind, hash FROM finder_files WHERE place = ? AND rel IN ({_in(part)}) "
                                "AND gone_at IS NULL AND hash != ''", (place, *part)):
            out[row["rel"]] = (row["hash_kind"], row["hash"])
    return out


def drop_text(conn: Connection, file_id: int) -> None:
    conn = conn.finder(writing=True)
    conn.execute("DELETE FROM finder_text WHERE rowid = ?", (file_id,))


def delete_under(conn: Connection, place: str, rel: str) -> None:
    """Quita ``rel`` y lo que tiene dentro (archivos, su texto y sus carpetas por listar)."""
    conn = conn.finder(writing=True)
    cond, args = subtree("rel", rel)
    conn.execute(f"DELETE FROM finder_text WHERE rowid IN (SELECT id FROM finder_files WHERE place = ? AND {cond})",
                 (place, *args))
    conn.execute(f"DELETE FROM finder_files WHERE place = ? AND {cond}", (place, *args))
    conn.execute(f"DELETE FROM finder_folders WHERE place = ? AND {cond}", (place, *args))


def pending_text(conn: Connection, places: list[str], limit: int) -> list:
    """Archivos cuyo texto aún no se ha leído, de esos sitios."""
    conn = conn.finder()
    if not places:
        return []
    marks = ", ".join("?" for _ in places)
    return conn.execute(f"SELECT id, place, rel, name, size FROM finder_files WHERE text_state = '' AND is_dir = 0 "
                        f"AND gone_at IS NULL AND place IN ({marks}) LIMIT ?", (*places, limit)).fetchall()


def set_text(conn: Connection, file_id: int, body: str, raw: str) -> None:
    conn = conn.finder(writing=True)
    conn.execute("DELETE FROM finder_text WHERE rowid = ?", (file_id,))
    if body:
        conn.execute("INSERT INTO finder_text (rowid, body, raw) VALUES (?, ?, ?)", (file_id, body, raw))
    conn.execute("UPDATE finder_files SET text_state = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE id = ?", ("done" if body else "none", file_id))


def set_text_state(conn: Connection, file_id: int, state: str) -> None:
    conn = conn.finder(writing=True)
    conn.execute("UPDATE finder_files SET text_state = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE id = ?", (state, file_id))


def skip_text(conn: Connection, places: list[str]) -> None:
    """En esos sitios el texto no se guarda (no se permite o el índice no lo lleva): lo pendiente pasa a «skip»."""
    conn = conn.finder(writing=True)
    for place in places:
        conn.execute("UPDATE finder_files SET text_state = 'skip', updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE place = ? AND text_state = ''", (place,))


def unskip_text(conn: Connection, places: list[str]) -> None:
    """Ahora sí se guarda: lo saltado vuelve a estar pendiente."""
    conn = conn.finder(writing=True)
    for place in places:
        conn.execute("UPDATE finder_files SET text_state = '', updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now') WHERE place = ? AND text_state = 'skip'", (place,))


# --- buscar --------------------------------------------------------------------------------------------------------------


def find(conn: Connection, place: str, start: str, conditions: list[str], args: list) -> array:
    """Los ``id`` de lo de ``place`` bajo ``start`` ("" = todo) que cumple ``conditions`` (condiciones SQL sobre ``f``,
    el archivo), lo más reciente primero. Se ordena una vez; las filas, por trozos y a medida que hagan falta
    (:func:`files_by_id`): con ``OFFSET`` se volvería a ordenar todo en cada trozo."""
    conn = conn.finder()
    conds, params = ["f.place = ?", "f.gone_at IS NULL"], [place]
    if start:
        cond, sub = subtree("f.rel", start)
        conds.append(f"{cond} AND f.rel != ?")
        params += [*sub, start]
    conds += conditions
    params += args
    return array("q", (row[0] for row in conn.execute(
        f"SELECT f.id FROM finder_files f WHERE {' AND '.join(conds)} ORDER BY f.mtime DESC, f.id", params)))


def files_by_id(conn: Connection, ids: array, with_text: bool) -> list:
    """Las filas de esos ``id`` (de :func:`find`), en su orden; las que ya no están, no. Con ``with_text``, también su
    texto: ``body`` y ``raw``."""
    conn = conn.finder()
    cols = "f.*, t.body AS body, t.raw AS raw" if with_text else "f.*"
    join = "LEFT JOIN finder_text t ON t.rowid = f.id" if with_text else ""
    found = {row["id"]: row for row in conn.execute(
        f"SELECT {cols} FROM finder_files f {join} WHERE f.id IN ({', '.join('?' for _ in ids)}) AND f.gone_at IS NULL",
        ids.tolist())}
    return [found[n] for n in ids if n in found]


# --- todo el índice ------------------------------------------------------------------------------------------------------


def places(conn: Connection) -> list[str]:
    conn = conn.finder()
    return [row[0] for row in conn.execute("SELECT DISTINCT place FROM finder_folders")]


def forget_place(conn: Connection, place: str) -> None:
    conn = conn.finder(writing=True)
    conn.execute("DELETE FROM finder_text WHERE rowid IN (SELECT id FROM finder_files WHERE place = ?)", (place,))
    conn.execute("DELETE FROM finder_files WHERE place = ?", (place,))
    conn.execute("DELETE FROM finder_folders WHERE place = ?", (place,))
    conn.execute("DELETE FROM finder_moves WHERE place = ?", (place,))


def count_rows(conn: Connection) -> int:
    """Lo que hay que borrar para vaciarlo: archivos y carpetas apuntados (el texto va con su archivo)."""
    conn = conn.finder()
    return conn.execute("SELECT (SELECT COUNT(*) FROM finder_files) + (SELECT COUNT(*) FROM finder_folders)").fetchone()[0]


def delete_some(conn: Connection, limit: int) -> int:
    """Una tanda del vaciado: hasta ``limit`` archivos (con su texto) o, cuando ya no quedan, carpetas. Devuelve
    cuántos borró (0: ya está vacío)."""
    conn = conn.finder(writing=True)
    ids = [row[0] for row in conn.execute("SELECT id FROM finder_files LIMIT ?", (limit,))]
    if ids:
        marks = ", ".join("?" for _ in ids)
        conn.execute(f"DELETE FROM finder_text WHERE rowid IN ({marks})", ids)
        conn.execute(f"DELETE FROM finder_files WHERE id IN ({marks})", ids)
        return len(ids)
    rows = [row[0] for row in conn.execute("SELECT rowid FROM finder_folders LIMIT ?", (limit,))]
    if rows:
        conn.execute(f"DELETE FROM finder_folders WHERE rowid IN ({', '.join('?' for _ in rows)})", rows)
    else:
        conn.execute("DELETE FROM finder_moves")
    return len(rows)


def clear(conn: Connection) -> None:
    conn = conn.finder(writing=True)
    conn.execute("DELETE FROM finder_text")
    conn.execute("DELETE FROM finder_files")
    conn.execute("DELETE FROM finder_folders")
    conn.execute("DELETE FROM finder_moves")


def stats(conn: Connection) -> dict:
    """Cuánto hay: carpetas, archivos, carpetas apuntadas, con texto y con el texto por leer."""
    conn = conn.finder()
    row = conn.execute(
        "SELECT (SELECT COUNT(*) FROM finder_folders), "
        "(SELECT COUNT(*) FROM finder_files WHERE is_dir = 0 AND gone_at IS NULL), "
        "(SELECT COUNT(*) FROM finder_files WHERE is_dir = 1 AND gone_at IS NULL), "
        "(SELECT COUNT(*) FROM finder_files WHERE text_state = 'done' AND gone_at IS NULL), "
        "(SELECT COUNT(*) FROM finder_files WHERE text_state = '' AND is_dir = 0 AND gone_at IS NULL), "
        "(SELECT MAX(listed_at) FROM finder_folders)").fetchone()
    return {"folders": row[0], "files": row[1], "dirs": row[2], "texts": row[3], "texts_pending": row[4], "listed_at": row[5]}


def largest(conn: Connection, place: str, limit: int) -> list:
    """Los archivos que más ocupan de un sitio (el Inicio: *Ordenar tu espacio*): filas ``(rel, name, ext, size)``."""
    conn = conn.finder()
    return conn.execute("SELECT rel, name, ext, size FROM finder_files WHERE place = ? AND is_dir = 0 AND gone_at IS NULL "
                        "ORDER BY size DESC LIMIT ?", (place, int(limit))).fetchall()


def unchanged_since(conn: Connection, place: str, before: float) -> tuple[int, int]:
    """``(archivos, bytes)`` de un sitio que no cambian desde ``before`` (marca de tiempo)."""
    conn = conn.finder()
    row = conn.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM finder_files WHERE place = ? AND is_dir = 0 "
                       "AND gone_at IS NULL AND mtime < ?", (place, before)).fetchone()
    return int(row[0]), int(row[1])


def folder_progress(conn: Connection) -> tuple[int, int]:
    """``(carpetas, nunca listadas)``: lo que el Resumen enseña del índice (solo la tabla de carpetas, que es pequeña;
    los archivos y los textos, en Sistema → Buscador)."""
    conn = conn.finder()
    row = conn.execute(f"SELECT COUNT(*), COALESCE(SUM({NEVER}), 0) FROM finder_folders").fetchone()
    return int(row[0]), int(row[1])


def places_overview(conn: Connection, places: list[str]) -> dict:
    """De unos sitios juntos (los de una ubicación): carpetas, las nunca listadas, la última vez que se listó una,
    archivos y lo que ocupan."""
    conn = conn.finder()
    if not places:
        return {"folders": 0, "folders_pending": 0, "listed_at": None, "files": 0, "size": 0}
    marks = ",".join("?" * len(places))
    folders, pending, listed = conn.execute(
        f"SELECT COUNT(*), SUM({NEVER}), MAX(listed_at) FROM finder_folders WHERE place IN ({marks})",
        places).fetchone()
    files, size = conn.execute(f"SELECT COUNT(*), SUM(size) FROM finder_files WHERE place IN ({marks}) AND is_dir = 0 "
                               "AND gone_at IS NULL", places).fetchone()
    return {"folders": folders or 0, "folders_pending": pending or 0, "listed_at": listed, "files": files or 0,
            "size": size or 0}


def place_stats(conn: Connection) -> dict:
    """Por sitio: carpetas, las nunca listadas, archivos y, de ellos, con el texto leído y por leer."""
    conn = conn.finder()
    out = {}
    for row in conn.execute(f"SELECT place, COUNT(*), SUM({NEVER}) FROM finder_folders GROUP BY place"):
        out[row[0]] = {"folders": row[1], "folders_pending": row[2] or 0, "files": 0, "texts": 0, "texts_pending": 0}
    for row in conn.execute("SELECT place, COUNT(*), SUM(text_state = 'done'), SUM(text_state = '') FROM finder_files "
                            "WHERE is_dir = 0 AND gone_at IS NULL GROUP BY place"):
        got = out.setdefault(row[0], {"folders": 0, "folders_pending": 0})
        got.update(files=row[1], texts=row[2] or 0, texts_pending=row[3] or 0)
    return out
