"""Repositorio de la papelera (tablas ``trash_items``, ``trash_favorites`` y ``trash_usage``). Las
reglas, en ``core/trash/``.

Pensado para muchos elementos: nada lee la tabla entera. La página pide trozos ya ordenados y filtrados
(:func:`page`, :func:`totals`), los totales de cada sitio los mantienen los disparadores de la migración en
``trash_usage`` (:func:`usage`, :func:`usages`) y la limpieza y la comprobación van por tandas (:func:`oldest`,
:func:`older_than`, :func:`uid_range`)."""
from __future__ import annotations

from dataclasses import dataclass

from ... import changes
from ..connection import now_iso, updated_sql
from ..sql import NONE, by_index, contains, insert, owner_filter, same, subtree
from ..types import Connection
from . import users

TRASH, PURGED = "trash", "purged"
# Cómo se ordena la página (columna → columnas de la tabla): siempre las carpetas primero y, a igualdad, por id
SORTS = {"name": ("name_fold",), "type": ("ext", "name_fold"), "path": ("root_key", "owner", "rel"), "size": ("size",),
         "deleted_by": ("deleted_by",), "deleted_at": ("deleted_at",)}
# El índice de cada orden: de todo (un administrador) y de una carpeta. SQLite, solo, elige
# el de «state» (casi todas las filas) y lee cada una por separado: con un millón, 14 s en vez de milisegundos.
# Por dónde estaba o quién lo borró no hay: se lee todo (o lo de esa carpeta) y se ordena
_ALL_INDEX = {"name": "idx_trash_items_name", "size": "idx_trash_items_size", "deleted_at": "idx_trash_items_deleted_at",
              "type": "idx_trash_items_ext"}
_ROOT_INDEX = {"name": "idx_trash_items_root_name", "size": "idx_trash_items_root_size",
               "deleted_at": "idx_trash_items_root_deleted_at", "type": "idx_trash_items_root_ext"}


@dataclass(frozen=True)
class Scope:
    """Qué filas en la papelera ve alguien: ``everyone`` (un administrador) o las de su carpeta personal (``include_home``)
    y, de las compartidas ``shares``, las que borró ``user_id``. ``root_key``/``owner_id``: solo las de esa carpeta."""
    everyone: bool = False
    user_id: int | None = None
    include_home: bool = True
    shares: tuple[str, ...] = ()
    root_key: str | None = None
    owner_id: int | None = None

    def branches(self) -> list[tuple[str, str, list]]:
        """Los caminos por los que se llega a esas filas, cada uno con su índice: ``(tipo, condición, argumentos)``;
        tipo ``all`` (todo), ``root`` (una carpeta: su dueño en las personales, ninguno en las compartidas) o ``by``
        (lo que borró alguien en unas compartidas). Ninguno: nada."""
        if self.everyone:
            if self.root_key is None:
                return [("all", "state = ?", [TRASH])]
            owner, args = same("owner_id", self.owner_id if self.root_key == "home" else None)
            return [("root", f"root_key = ? AND {owner} AND state = ?", [self.root_key, *args, TRASH])]
        out = []
        if self.include_home and self.root_key in (None, "home") and (self.root_key is None or self.owner_id == self.user_id):
            owner, args = same("owner_id", self.user_id)
            out.append(("root", f"root_key = ? AND {owner} AND state = ?", ["home", *args, TRASH]))
        shares = self.shares if self.root_key is None else tuple(n for n in self.shares if n == self.root_key)
        if shares:
            marks = ", ".join("?" for _ in shares)
            out.append(("by", f"deleted_by_id = ? AND root_key IN ({marks}) AND state = ?", [self.user_id, *shares, TRASH]))
        return out

    def where(self) -> tuple[str, list]:
        """Todo en una condición (por id, sin índice: vaciar)."""
        parts = self.branches()
        if not parts:
            return NONE, []
        return "(" + " OR ".join(f"({w})" for _k, w, _a in parts) + ")", [x for _k, _w, a in parts for x in a]


def _hint(kind: str, sort: str) -> str:
    if kind == "all":
        return by_index(_ALL_INDEX.get(sort))
    if kind == "root":
        return by_index(_ROOT_INDEX.get(sort, "idx_trash_items_root_name"))
    return by_index("idx_trash_items_deleted_by")


_like = contains          # «contiene», con los comodines escapados (db/sql)


def _select(scope: Scope, is_dir: int, sort: str, query: str, order: str = "", first: int = 0,
            since: str | None = None, until: str | None = None) -> tuple[str, list]:
    """``SELECT`` de las carpetas (``is_dir`` 1) o los archivos (0) de ``scope``, cada camino por su índice. Con
    varios caminos y ``order``, cada uno trae ya ordenados solo sus ``first`` primeros (lo demás no puede salir en
    el trozo) y se mezclan después. ``since``/``until`` (ISO, UTC): solo lo borrado en ese rango (el filtro de
    fechas)."""
    selects, args = [], []
    parts = scope.branches()
    for kind, where, values in parts:
        sql = f"SELECT * FROM trash_items {_hint(kind, sort)} WHERE {where} AND is_dir = ?"
        args += [*values, is_dir]
        if query:
            sql += " AND name_fold LIKE ? ESCAPE '\\'"
            args.append(_like(query))
        if since:
            sql += " AND deleted_at >= ?"
            args.append(since)
        if until:
            sql += " AND deleted_at < ?"
            args.append(until)
        if order and len(parts) > 1:
            sql = f"SELECT * FROM ({sql} ORDER BY {order} LIMIT ?) {kind}_part"
            args.append(first)
        selects.append(sql)
    return (selects[0] if len(selects) == 1 else "SELECT * FROM (" + " UNION ALL ".join(selects) + ") parts"), args


def create(conn: Connection, *, uid: str, root_key: str, owner_id: int | None, owner: str | None, location_uid: str,
           base: str, rel: str, name: str, is_dir: bool, size: int, deleted_by: str | None,
           deleted_by_id: int | None, via: str, state: str = TRASH, purge_reason: str | None = None,
           deleted_at: str | None = None, job_id: str | None = None, stored_rel: str = "", ext: str = "",
           name_fold: str = "", size_complete: bool = True) -> int:
    """Apunta un elemento en la papelera y devuelve su id. Con ``state=PURGED`` queda ya como eliminado para siempre,
    por quien lo borró: solo su rastro. Los archivos los mueve quien llama."""
    now = now_iso()
    item_id = insert(
        conn,
        """INSERT INTO trash_items (uid, root_key, owner_id, owner, location_uid, base, rel, name, is_dir, size, deleted_at,
                              deleted_by, deleted_by_id, via, state, purged_at, purged_by, purged_by_id,
                              purge_reason, job_id, stored_rel, ext, name_fold, size_complete, created_by, created_by_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uid, root_key, owner_id, owner, location_uid or "", base, rel, name, int(bool(is_dir)), max(int(size or 0), 0),
         deleted_at or now, deleted_by, deleted_by_id, via, state, now if state == PURGED else None,
         deleted_by if state == PURGED else None, deleted_by_id if state == PURGED else None, purge_reason, job_id,
         stored_rel, ext, name_fold or name.lower(), int(bool(size_complete)), deleted_by, deleted_by_id))
    conn.commit()
    changes.bump(changes.TRASH)                 # la papelera abierta se pone al día
    return item_id


def get_by_uid(conn: Connection, uid: str):
    return conn.execute("SELECT * FROM trash_items WHERE uid = ?", (uid,)).fetchone()


# --------------------------------------------------------------------------- la página

def page(conn: Connection, scope: Scope, *, query: str = "", sort: str = "name", descending: bool = False,
         limit: int = 200, offset: int = 0, since: str | None = None, until: str | None = None) -> list:
    """Un trozo de lo que ve ``scope``: carpetas primero, por ``sort`` (:data:`SORTS`); ``query`` (ya sin acentos
    ni mayúsculas: ``text.fold``) busca en el nombre. Las carpetas y los archivos se piden por separado (así cada
    orden tiene su índice en los dos sentidos)."""
    if not scope.branches():
        return []
    sort = sort if sort in SORTS else "name"
    way = "DESC" if descending else "ASC"
    order = ", ".join(f"{col} {way}" for col in (*SORTS[sort], "id"))
    limit, offset = max(int(limit), 1), max(int(offset), 0)

    def part(is_dir: int, limit: int, offset: int) -> list:
        sql, args = _select(scope, is_dir, sort, query, order, offset + limit, since, until)
        return conn.execute(f"{sql} ORDER BY {order} LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()

    dirs = part(1, limit, offset)
    if len(dirs) >= limit:
        return dirs
    if dirs:
        before = offset + len(dirs)          # las carpetas se acabaron en este trozo
    else:
        sql, args = _select(scope, 1, "name", query, since=since, until=until)
        before = conn.execute(f"SELECT COUNT(*) FROM ({sql}) found", args).fetchone()[0]
    return dirs + part(0, limit - len(dirs), max(offset - before, 0))


def folders(conn: Connection, scope: Scope) -> list:
    """Las carpetas de StorageWeb con algo de ``scope`` (para el filtro): ``root_key``, ``owner_id``, ``owner``,
    ``items``, ``size``, ``partial_items``. Sin leer las filas: lo de las carpetas personales, de los totales de cada sitio;
    lo borrado por alguien en las compartidas, de su índice (que lleva lo que ocupa)."""
    if scope.everyone:
        where, args = "", []
        if scope.root_key is not None:
            owner, mine = same("owner_id", scope.owner_id if scope.root_key == "home" else None)
            where, args = f" WHERE root_key = ? AND {owner}", [scope.root_key, *mine]
        return conn.execute(f"""SELECT root_key, owner_id, MAX(owner) AS owner, SUM(items) AS items, SUM(size) AS size,
                                       SUM(partial_items) AS partial_items
                                FROM trash_usage{where} GROUP BY root_key, owner_id""", args).fetchall()
    out = []
    for kind, where, args in scope.branches():
        if kind == "root":
            out += conn.execute("""SELECT root_key, owner_id, MAX(owner) AS owner, SUM(items) AS items, SUM(size) AS size,
                                          SUM(partial_items) AS partial_items
                                   FROM trash_usage WHERE root_key = 'home' AND owner_id = ?
                                   GROUP BY root_key, owner_id""", (scope.user_id,)).fetchall()
        else:
            out += conn.execute(f"""SELECT root_key, NULL AS owner_id, NULL AS owner, COUNT(*) AS items,
                                           SUM(size) AS size,
                                           SUM(CASE WHEN size_complete = 0 THEN 1 ELSE 0 END) AS partial_items
                                    FROM trash_items {_hint(kind, '')} WHERE {where} GROUP BY root_key""",
                                args).fetchall()
    return out


def after_id(conn: Connection, scope: Scope, last: int, limit: int = 200) -> list:
    """Lo de ``scope`` de id mayor que ``last``, por id (vaciar: por tandas, sin leerlo todo). Sin índice, en el
    orden de la tabla: entre todas las tandas se lee la tabla una sola vez."""
    where, args = scope.where()
    return conn.execute(f"SELECT * FROM trash_items {by_index(None)} WHERE {where} AND id > ? ORDER BY id LIMIT ?",
                        (*args, int(last), int(limit))).fetchall()


# --------------------------------------------------------------------------- cada sitio

def usage(conn: Connection, location_uid: str, base: str):
    """Los totales de la papelera de un sitio (``items``, ``size``, ``partial_items``…) o ``None`` si está vacía."""
    return conn.execute("SELECT * FROM trash_usage WHERE location_uid = ? AND base = ?", (location_uid or "", base)).fetchone()


def totals_by_root(conn: Connection) -> list[tuple[str, int, int]]:
    """``(raíz, elementos, bytes)`` de la papelera de cada raíz (``home`` = todas las carpetas personales juntas), de
    los totales de cada sitio: las métricas para Prometheus (nunca por persona)."""
    return [tuple(row) for row in conn.execute("SELECT root_key, SUM(items), SUM(size) FROM trash_usage GROUP BY root_key")]


def usages(conn: Connection) -> list:
    """Cada sitio con algo en la papelera: ``location_uid``, ``base``, ``root_key``, ``owner_id``, ``owner``, ``items``,
    ``size``, ``partial_items`` y ``oldest_at`` (lo más antiguo: por el índice, sin recorrer)."""
    return conn.execute("""SELECT p.*, (SELECT MIN(deleted_at) FROM trash_items t WHERE t.location_uid = p.location_uid
                                        AND t.base = p.base AND t.state = 'trash') AS oldest_at
                           FROM trash_usage p ORDER BY root_key, owner""").fetchall()


def oldest_batch(conn: Connection, location_uid: str, base: str, after: tuple[str, int] | None = None,
           limit: int = 100) -> list:
    """Lo más antiguo de un sitio (lo primero que se va al pasarse del tamaño), por tandas: ``after`` = la
    ``(deleted_at, id)`` de la última de la tanda anterior."""
    stamp, last = after or ("", 0)
    return conn.execute("""SELECT * FROM trash_items WHERE location_uid = ? AND base = ? AND state = ?
                           AND (deleted_at > ? OR (deleted_at = ? AND id > ?))
                           ORDER BY deleted_at, id LIMIT ?""",
                        (location_uid or "", base, TRASH, stamp, stamp, last, int(limit))).fetchall()


def older_than(conn: Connection, before: str, after: tuple[str, int] | None = None, limit: int = 200) -> list:
    """Lo borrado antes de ``before``, por tandas como :func:`oldest`."""
    stamp, last = after or ("", 0)
    return conn.execute("""SELECT * FROM trash_items WHERE state = ? AND deleted_at < ?
                           AND (deleted_at > ? OR (deleted_at = ? AND id > ?))
                           ORDER BY deleted_at, id LIMIT ?""",
                        (TRASH, before, stamp, stamp, last, int(limit))).fetchall()


def uid_range(conn: Connection, location_uid: str, base: str, prefix: str) -> list:
    """Lo apuntado en un sitio (también lo eliminado) cuyo uid empieza por ``prefix`` (un trozo de ``.sw-trash``:
    la comprobación va de trozo en trozo)."""
    upper = prefix[:-1] + chr(ord(prefix[-1]) + 1)
    return conn.execute("SELECT * FROM trash_items WHERE location_uid = ? AND base = ? AND uid >= ? AND uid < ?",
                        (location_uid or "", base, prefix, upper)).fetchall()


def has_rows(conn: Connection, location_uid: str, base: str) -> bool:
    """Si hay algo apuntado en un sitio (en la papelera o eliminado)."""
    return conn.execute("SELECT 1 FROM trash_items WHERE location_uid = ? AND base = ? LIMIT 1",
                        (location_uid or "", base)).fetchone() is not None


UNMEASURED_BATCH = 50


def unmeasured(conn: Connection, after: int = 0, limit: int = UNMEASURED_BATCH) -> list:
    """Lo que está en la papelera con el tamaño sin terminar de medir, de id mayor que ``after``."""
    return conn.execute("SELECT * FROM trash_items WHERE size_complete = 0 AND state = ? AND id > ? ORDER BY id LIMIT ?",
                        (TRASH, int(after), int(limit))).fetchall()


def set_size(conn: Connection, item_id: int, size: int, size_complete: bool) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE trash_items SET size = ?, size_complete = ?, {stamp} WHERE id = ?",
                 (max(int(size or 0), 0), int(bool(size_complete)), *values, item_id))
    conn.commit()
    changes.bump(changes.TRASH)                 # la papelera abierta se pone al día


def mark_purged(conn: Connection, item_id: int, by: str | None, reason: str) -> None:
    """Fuera de la papelera para siempre; ``by``: quién (su nombre; su cuenta se guarda en ``purged_by_id``)."""
    now, who = now_iso(), users.id_of(conn, by)
    conn.execute("UPDATE trash_items SET state = ?, purged_at = ?, purged_by = ?, purged_by_id = ?, purge_reason = ?, "
                 "updated_at = ?, updated_by = ?, updated_by_id = ? WHERE id = ?",
                 (PURGED, now, by, who, reason, now, by, who, item_id))
    conn.execute("DELETE FROM trash_favorites WHERE trash_id = ?", (item_id,))
    conn.commit()
    changes.bump(changes.TRASH)                 # la papelera abierta se pone al día


def unpurge(conn: Connection, item_id: int) -> None:
    """Se dio por desaparecido (``missing``) y vuelve a estar: otra vez en la papelera."""
    stamp, values = updated_sql()
    conn.execute(f"UPDATE trash_items SET state = ?, purged_at = NULL, purged_by = NULL, purged_by_id = NULL, "
                 f"purge_reason = NULL, {stamp} WHERE id = ?", (TRASH, *values, item_id))
    conn.commit()
    changes.bump(changes.TRASH)                 # la papelera abierta se pone al día


def delete(conn: Connection, item_id: int) -> None:
    """Restaurado: la fila se va (las estrellas apartadas, con ella)."""
    conn.execute("DELETE FROM trash_items WHERE id = ?", (item_id,))
    conn.commit()
    changes.bump(changes.TRASH)                 # la papelera abierta se pone al día


def delete_history_before(conn: Connection, before: str) -> int:
    """Las filas de lo eliminado para siempre antes de ``before`` (ya no hacen falta: la auditoría ya no tiene lo
    que «Recientes» enseñaría)."""
    cur = conn.execute("DELETE FROM trash_items WHERE state = 'purged' AND purged_at < ?", (before,))
    conn.commit()
    changes.bump(changes.TRASH)                 # la papelera abierta se pone al día
    return cur.rowcount


COVERING_BATCH = 500        # rutas por consulta (SQLite limita los parámetros)


def covering(conn: Connection, root_key: str, owner_id: int | None, rel: str):
    """Lo último borrado que era ``rel`` o lo contenía (en la papelera o eliminado), o ``None``: ``rel`` y cada
    carpeta de su ruta, exactas (por el índice: sin recorrer lo borrado de esa carpeta)."""
    return covering_many(conn, root_key, owner_id, [rel]).get(rel)


def covering_many(conn: Connection, root_key: str, owner_id: int | None, rels) -> dict:
    """:func:`covering` de muchas rutas de la misma carpeta de StorageWeb de una vez («Recientes»: hasta 60), con una
    consulta (por trozos de :data:`COVERING_BATCH` rutas) en vez de una por ruta: ``{rel: fila}``, solo las que
    tienen algo borrado. De cada ruta, solo su último borrado (``ROW_NUMBER``): las veces anteriores no se leen."""
    wanted = {}
    for rel in rels:
        parts = [p for p in rel.split("/") if p]
        wanted[rel] = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)] or [rel]
    paths = sorted({p for ps in wanted.values() for p in ps})
    latest = {}
    owner, args = same("owner_id", owner_id)
    for i in range(0, len(paths), COVERING_BATCH):
        chunk = paths[i:i + COVERING_BATCH]
        marks = ", ".join("?" for _ in chunk)
        for row in conn.execute(f"""SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY rel
                                                   ORDER BY deleted_at DESC, id DESC) AS newest
                                                   FROM trash_items WHERE root_key = ? AND {owner}
                                                     AND rel IN ({marks})) numbered
                                    WHERE newest = 1""", (root_key, *args, *chunk)):
            latest[row["rel"]] = row
    found = {}
    for rel, ps in wanted.items():
        rows = [latest[p] for p in ps if p in latest]
        if rows:
            found[rel] = max(rows, key=lambda r: (r["deleted_at"], r["id"]))
    return found


# --------------------------------------------------------------------------- estrellas apartadas

def stash_favorites(conn: Connection, trash_id: int, root_key: str, rel: str, user_id: int | None) -> int:
    """Las estrellas de ``rel`` y de lo de dentro pasan a la papelera con él (las de todos en una compartida, las
    de ``user_id`` en su carpeta personal). Devuelve cuántas."""
    owner, args = owner_filter(user_id)
    inside, paths = subtree("rel", rel)
    conn.execute(f"""INSERT INTO trash_favorites (trash_id, user_id, root_key, sub, is_dir, created_at, created_by,
                                                 created_by_id)
                     SELECT ?, user_id, root_key, CASE WHEN rel = ? THEN '' ELSE SUBSTR(rel, ?) END, is_dir, created_at,
                            created_by, created_by_id
                     FROM favorites WHERE root_key = ? AND {inside}{owner}""",
                 (trash_id, rel, len(rel) + 2, root_key, *paths, *args))
    cur = conn.execute(f"DELETE FROM favorites WHERE root_key = ? AND {inside}{owner}", (root_key, *paths, *args))
    conn.commit()
    return cur.rowcount


def _stashed(sub: str | None) -> tuple[str, tuple]:
    """``(condición, argumentos)`` de las estrellas de ``sub`` y lo de dentro (``None``: todas)."""
    if sub is None:
        return "", ()
    inside, paths = subtree("sub", sub)
    return f" AND {inside}", paths


def unstash_favorites(conn: Connection, trash_id: int, rel: str, sub: str | None = None,
                      root_key: str | None = None) -> None:
    """Se restauró en ``rel`` (``sub``: solo eso de dentro; ``root_key``: en otra carpeta de StorageWeb): sus estrellas
    vuelven (si alguien ya tenía una en ese sitio, se queda la suya)."""
    where, args = _stashed(sub)
    cut = len(sub) if sub else 0           # la parte de «sub» que ya es «rel»
    conn.execute(f"""INSERT INTO favorites (user_id, root_key, rel, is_dir, created_at, created_by, created_by_id)
                     SELECT user_id, COALESCE(?, root_key),
                            CASE WHEN sub = ? THEN ? ELSE ? || '/' || SUBSTR(sub, ?) END, is_dir, created_at,
                            created_by, created_by_id
                     FROM trash_favorites WHERE trash_id = ?{where} ON CONFLICT DO NOTHING""",
                 (root_key, sub or "", rel, rel, cut + 2 if sub else 1, trash_id, *args))
    conn.execute(f"DELETE FROM trash_favorites WHERE trash_id = ?{where}", (trash_id, *args))
    conn.commit()


def drop_favorites(conn: Connection, trash_id: int, sub: str) -> None:
    """Se eliminó para siempre ``sub`` de dentro: sus estrellas, también."""
    where, args = _stashed(sub)
    conn.execute(f"DELETE FROM trash_favorites WHERE trash_id = ?{where}", (trash_id, *args))
    conn.commit()


def shrink(conn: Connection, item_id: int, size: int) -> None:
    """Salió algo de dentro (restaurado o eliminado): ocupa ``size`` menos."""
    stamp, values = updated_sql()
    less = max(int(size or 0), 0)
    conn.execute(f"UPDATE trash_items SET size = CASE WHEN size > ? THEN size - ? ELSE 0 END, {stamp} WHERE id = ?",
                 (less, less, *values, item_id))
    conn.commit()
    changes.bump(changes.TRASH)                 # la papelera abierta se pone al día
