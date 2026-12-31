"""Duplicados: el mismo contenido en más de un sitio de las carpetas de una persona (*Buscar → Duplicados* y la consulta
``duplicados:``), las copias de un archivo y su historia (el panel de detalles del explorador).

Dos archivos son el mismo contenido si tienen la misma huella del mismo tipo (``finder_files.hash``/``hash_kind``): el SHA-256 que calcula la tarea del índice (``core/finder/index._hash_files``) o la que da el propio
servicio (MD5 de Azure, ETag de S3, la de Nextcloud), que solo se compara con otras de su tipo. Nunca por el nombre.

Cada persona ve solo lo de sus carpetas (``storage.available_roots``): un grupo es lo que ella ve, aunque haya más
copias en carpetas de otros. Una misma copia vista desde dos carpetas de StorageWeb (una compartida dentro de otra)
cuenta una vez (:func:`_physical`). Todo sale del índice: sin él (``finder.engine`` en «live»), no hay
duplicados."""
from __future__ import annotations

import functools
import ntpath
import os
import posixpath
from dataclasses import dataclass, field

from ... import patterns
from ...db.types import Connection
from ...db.repositories import finder_index as repo
from ...text import fold
from .. import audit, preview
from ..audit.details import split_target, value_of
from . import index
from .query import KIND_EXTENSIONS, Query

MAX_KEYS = 5000                     # huellas repetidas que se miran como mucho (lo que más ocupa de más primero)
SORTS = ("extra", "copies", "name", "size", "where")   # las columnas de la tabla de Duplicados (clic en su título)
SORT_DESC = ("extra", "copies", "size")                # las que de serie van de más a menos
HASH_LABELS = {"sha256": "SHA-256", "md5": "MD5", "sha1": "SHA-1", "s3-etag": "ETag (S3)"}
HISTORY_ACTIONS = ("upload", "copy", "edit", "rename", "move", "mkdir")


@dataclass
class Copy:
    """Una de las copias de un archivo repetido: en qué carpeta de StorageWeb está (``root``) y dónde dentro
    (``rel``)."""

    root: dict
    rel: str
    name: str
    size: int
    mtime: float | None

    @property
    def parent_rel(self) -> str:
        return posixpath.dirname(self.rel)

    @property
    def place_label(self) -> str:
        return self.root.get("label") or self.root["address"]

    @property
    def where(self) -> str:
        return f"{self.place_label}{' / ' + self.parent_rel.replace('/', ' / ') if self.parent_rel else ''}"

    @property
    def target(self) -> str:
        return f"{self.root['address']}:/{self.rel}"


@dataclass
class Group:
    """Un contenido repetido (``kind`` y ``hash``: qué huella y cuánto vale) y sus copias, dos o más."""

    kind: str
    hash: str
    size: int
    copies: list[Copy] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.hash}"

    @property
    def extra(self) -> int:
        """Lo que ocupa de más: todas menos una."""
        return self.size * (len(self.copies) - 1)

    @property
    def oldest(self) -> Copy:
        """La que se queda de serie: la más antigua (la de ruta más corta si empatan)."""
        return min(self.copies, key=lambda c: (c.mtime or 0, len(c.rel), c.rel))

    @property
    def name(self) -> str:
        return self.oldest.name

    @property
    def roots(self) -> list[str]:
        """Las carpetas de StorageWeb donde está, sin repetir, en orden."""
        out = []
        for copy in sorted(self.copies, key=lambda c: (c.mtime or 0, c.rel)):
            if copy.place_label not in out:
                out.append(copy.place_label)
        return out


def available(cfg: dict) -> bool:
    """Si hay duplicados que buscar: solo con el índice."""
    return index.enabled(cfg)


def places_of(cfg: dict, roots: list[dict]) -> dict[str, dict]:
    """Sitio del índice → carpeta de StorageWeb, de las de una persona que se buscan."""
    out = {}
    for root in roots:
        backend = root["backend"]
        if backend.type == "unavailable" or getattr(backend, "paused", False) or not index.searchable(cfg, root):
            continue
        out.setdefault(index.place_of(root), root)
    return out


@functools.lru_cache(maxsize=256)
def _base(place: str) -> tuple[str, str, bool]:
    """De un sitio, lo que va delante de cada ruta en :func:`_physical` (calculado una vez), su separador y si no
    distingue mayúsculas."""
    kind, _sep, where = place.partition("|")
    if kind == "local":
        path = os.path.normpath(where)
        return (os.path.normcase(path), "\\", True) if os.name == "nt" else (path, "/", False)
    if kind == "smb":                    # el recurso de red y la ruta, sin distinguir mayúsculas
        return f"smb|{ntpath.normcase(where.rstrip(chr(92)))}", "\\", True
    return f"{kind}|{where.rstrip('/')}", "/", False


def _physical(place: str, rel: str) -> str:
    """Dónde está de verdad: lo que describe el almacenamiento más la ruta (dos carpetas de StorageWeb, una dentro de
    otra, ven el mismo archivo dos veces: es una copia, no dos). Las rutas del índice ya están limpias (sin «..»)."""
    base, sep, nocase = _base(place)
    if not rel:
        return base
    tail = rel.replace("/", sep) if sep != "/" else rel
    return f"{base.rstrip(sep)}{sep}{tail.lower() if nocase else tail}"   # una raíz (D:\, /) ya acaba en él


def _visible(cfg: dict):
    hidden = patterns.of(cfg)
    show_dot = cfg["storage"]["show_dotfiles"]

    def ok(rel: str) -> bool:
        if not show_dot and any(part.startswith(".") for part in rel.split("/")):
            return False
        return not hidden(rel, False)
    return ok


def _build(conn: Connection, cfg: dict, places: dict[str, dict], keys: list[tuple[str, str]]) -> list[Group]:
    """Los grupos de las huellas ``keys`` en ``places``, sin lo oculto. Un archivo al que se llega por dos carpetas
    de StorageWeb cuenta una vez; lo que se queda con una sola copia no sale. Las copias, de la más antigua a la más
    nueva."""
    ok = _visible(cfg)
    groups: dict[tuple[str, str], Group] = {}
    seen: dict[tuple[str, str], set[str]] = {}
    for row in repo.copies(conn, list(places), keys):
        if not ok(row["rel"]):
            continue
        key = (row["hash_kind"], row["hash"])
        where = _physical(row["place"], row["rel"])
        if where in seen.setdefault(key, set()):
            continue
        seen[key].add(where)
        group = groups.setdefault(key, Group(row["hash_kind"], row["hash"], int(row["size"] or 0)))
        group.copies.append(Copy(places[row["place"]], row["rel"], row["name"], int(row["size"] or 0), row["mtime"]))
    out = []
    for group in groups.values():
        if len(group.copies) > 1:
            group.copies.sort(key=lambda c: (c.mtime or 0, len(c.rel), c.rel))
            out.append(group)
    return out


def groups(conn: Connection, cfg: dict, roots: list[dict], *, parsed: Query | None = None, name: str = "",
           address: str = "", kind: str = "", min_size: int = 0, same_folder: bool = False,
           sort: str = "extra", descending: bool | None = None) -> list[Group]:
    """Los grupos de copias que ve quien tiene ``roots``. Filtros: ``parsed`` (la consulta de Buscar: un grupo sale si
    alguna copia la cumple, sin mirar dentro), ``name`` (en el nombre de alguna copia), ``address`` (alguna copia en
    esa carpeta de StorageWeb), ``kind`` (tipo de archivo), ``min_size`` (bytes) y ``same_folder`` (solo las copias
    que están más de una vez en una misma carpeta de StorageWeb). ``sort``: :data:`SORTS`; ``descending`` (sin él,
    el de serie de esa columna: :data:`SORT_DESC`)."""
    if not available(cfg):
        return []
    places = places_of(cfg, roots)
    keys = [(r["hash_kind"], r["hash"]) for r in repo.duplicate_keys(conn, list(places), max(1, min_size), MAX_KEYS)]
    found = _build(conn, cfg, places, keys)
    needle = fold(name.strip())
    exts = set(KIND_EXTENSIONS.get(kind, ())) if kind else set()
    out = []
    for group in found:
        copies = group.copies
        if same_folder:
            per_root: dict[str, int] = {}
            for c in copies:
                per_root[c.root["key"]] = per_root.get(c.root["key"], 0) + 1
            copies = [c for c in copies if per_root[c.root["key"]] > 1]
            if len(copies) < 2:
                continue
            group = Group(group.kind, group.hash, group.size, copies)
        if address and not any(c.root["address"] == address for c in copies):
            continue
        if needle and not any(needle in fold(c.name) for c in copies):
            continue
        if exts and not any(preview.extension(c.name) in exts for c in copies):
            continue
        if parsed is not None and parsed.filters and not any(
                parsed.check({"name": c.name, "is_dir": False, "size": c.size, "mtime": c.mtime}, None) is not False
                for c in copies):
            continue
        out.append(group)
    # El nombre, para desempatar, sin acentos ni mayúsculas solo donde importa (ordenar por nombre: fold es lo que más
    # cuesta con mil grupos); las etiquetas de las carpetas se repiten: una vez cada una
    label = functools.lru_cache(maxsize=None)(fold)
    keys = {"copies": lambda g: (len(g.copies), g.extra, g.name.casefold()),
            "name": lambda g: (fold(g.name), g.extra),
            "size": lambda g: (g.size, g.name.casefold()),
            "where": lambda g: (min(label(c.place_label) for c in g.copies), g.name.casefold()),
            "extra": lambda g: (g.extra, g.name.casefold())}
    sort = sort if sort in keys else "extra"
    out.sort(key=keys[sort], reverse=(sort in SORT_DESC) if descending is None else descending)
    return out


def summary(found: list[Group]) -> dict:
    """Las cifras de arriba: cuántos archivos repetidos, en cuántos sitios, cuánto de más y dónde más."""
    per_root: dict[str, list] = {}
    for group in found:
        keep = group.oldest
        for copy in group.copies:
            if copy is keep:
                continue
            item = per_root.setdefault(copy.root["key"], [copy.place_label, 0])
            item[1] += group.size
    top = max(per_root.values(), key=lambda v: v[1]) if per_root else None
    return {"group_count": len(found), "copy_count": sum(len(g.copies) for g in found), "extra": sum(g.extra for g in found),
            "top": {"label": top[0], "extra": top[1]} if top else None}


def coverage(conn: Connection, cfg: dict, roots: list[dict]) -> dict:
    """De lo que podría estar repetido en estas carpetas (comparte tamaño con otro), cuánto tiene ya huella: el % de
    *Mirado* (sin huellas aún, los duplicados no salen todos)."""
    places = places_of(cfg, roots)
    got = repo.hash_stats(conn, list(places), index.hash_min_bytes(cfg))
    total = got["candidates"]
    return {**got, "percent": 100 if not total else int(got["hashed"] * 100 / total)}


def place_coverage(conn: Connection, cfg: dict, places: list[str]) -> dict[str, int]:
    """Sitio → % de lo que podría estar repetido que ya tiene huella (Sistema → Buscador, «Lo que da cada carpeta»).
    Un sitio sin nada que pueda estar repetido (ningún archivo comparte tamaño con otro) no sale."""
    got = repo.place_hash_stats(conn, places, index.hash_min_bytes(cfg))
    return {p: int(v["hashed"] * 100 / v["candidates"]) for p, v in got.items() if v["candidates"]}


def location_cost(conn: Connection, cfg: dict, uid: str) -> dict | None:
    """Lo que costarían las huellas en la ubicación ``uid`` (su ficha): de lo que el índice ya conoce de ella, cuántos
    archivos, cuántos comparten tamaño con otro, cuántos traen la huella del servicio y cuántos habría que descargar.
    ``None`` si el índice no la conoce todavía."""
    if not index.enabled(cfg):
        return None
    roots = index.index_roots(conn, cfg)
    places = [p for p, r in roots.items() if r.get("location_uid") == uid]
    if not places:
        return None
    got = repo.cost(conn, places, list(roots), index.hash_min_bytes(cfg))
    return got if got["files"] else None


def moved_lately(conn: Connection, days: int = 7) -> int:
    """Cuántos archivos movidos o renombrados reconoció el índice estos días (sin leerlos otra vez)."""
    from ...clock import iso_ago  # noqa: PLC0415
    return repo.moves_since(conn, iso_ago(days=days))


def find(conn: Connection, cfg: dict, roots: list[dict], key: str) -> Group | None:
    """Un grupo por su clave (``tipo:huella``), con lo que ve quien tiene ``roots``."""
    kind, _sep, value = key.partition(":")
    if not kind or not value or not available(cfg):
        return None
    found = _build(conn, cfg, places_of(cfg, roots), [(kind, value)])
    return found[0] if found else None


def freshen(conn: Connection, cfg: dict, roots: list[dict]) -> None:
    """Lo cambiado en estas carpetas, al día antes de enseñar duplicados (``index.freshen``)."""
    if available(cfg):
        index.freshen(conn, cfg, places_of(cfg, roots))


def copies_of(conn: Connection, cfg: dict, roots: list[dict], root: dict, rel: str) -> Group | None:
    """El grupo de un archivo (él y sus copias), si tiene huella y alguna copia que vea esta persona."""
    if not available(cfg):
        return None
    row = repo.file_at(conn, index.place_of(root), rel)
    if row is None or not row["hash"]:
        return None
    return find(conn, cfg, roots, f"{row['hash_kind']}:{row['hash']}")


def counts(conn: Connection, cfg: dict, roots: list[dict], root: dict, rels: list[str]) -> dict[str, int]:
    """Ruta → cuántas copias hay de ella (con ella) en lo que ve esta persona, solo las que tienen más de una: la
    columna *Copias* del explorador. Dos consultas para todo el trozo."""
    if not available(cfg) or not rels:
        return {}
    by_rel = repo.hashes_at(conn, index.place_of(root), list(rels))
    if not by_rel:
        return {}
    found = {g.key: len(g.copies) for g in _build(conn, cfg, places_of(cfg, roots), sorted(set(by_rel.values())))}
    return {rel: found[f"{k}:{h}"] for rel, (k, h) in by_rel.items() if found.get(f"{k}:{h}", 0) > 1}


def fingerprint(conn: Connection, root: dict, rel: str, entry=None) -> dict | None:
    """La huella de un archivo (``{kind, label, value}``), si tiene. Con ``entry`` (su ``Entry`` de ahora), solo si es
    la de ese archivo tal como está: mismo tamaño y fecha que cuando se calculó."""
    row = repo.file_at(conn, index.place_of(root), rel)
    if row is None or not row["hash"]:
        return None
    if entry is not None and (row["size"] != entry.size or (row["mtime"] and abs(row["mtime"] - entry.mtime) > 1)):
        return None
    return {"kind": row["hash_kind"], "label": HASH_LABELS.get(row["hash_kind"], row["hash_kind"]), "value": row["hash"]}


def _source_of(detail: str | None) -> tuple[str, str] | None:
    """``(dirección, ruta)`` de donde viene una copia: el ``from`` del detalle de un ``copy``."""
    address, rel = split_target(value_of(detail, "from"))
    return (address, rel) if address else None


def history(conn: Connection, root: dict, rel: str, limit: int = 12) -> list[dict]:
    """De dónde viene un archivo: lo movido o renombrado que reconoció el índice (también fuera de StorageWeb) y lo
    que dice la auditoría de cada ruta por la que pasó (subido, editado, renombrado, con quién). Lo más reciente
    primero: ``{kind: moved|renamed|copied|upload|edit|mkdir, at, username, user_uid, rel, new_rel}`` (``copied``:
    una copia; ``rel``, de dónde, en la carpeta ``address``)."""
    place = index.place_of(root)
    chain, events, current = [rel], [], rel
    for _step in range(10):
        moves = repo.origins_of(conn, place, current)
        if not moves:
            break
        move = moves[0]
        if move["rel"] in chain:
            break
        kind = "renamed" if posixpath.dirname(move["rel"]) == posixpath.dirname(current) else "moved"
        events.append({"kind": kind, "at": move["at"], "username": None, "user_uid": None,
                       "rel": move["rel"], "new_rel": current})
        chain.append(move["rel"])
        current = move["rel"]
    targets = {f"{root['address']}:/{r}": r for r in chain}
    renames = []
    for row in audit.on_targets(conn, targets, HISTORY_ACTIONS, limit=limit):
        if row["action"] in ("rename", "move"):
            renames.append(row)
            continue
        source = _source_of(row["detail"]) if row["action"] == "copy" else None
        events.append({"kind": "copied" if row["action"] == "copy" else row["action"], "at": row["at"],
                       "username": row["username"], "user_uid": row["user_uid"],
                       "rel": source[1] if source else None, "address": source[0] if source else None,
                       "new_rel": targets[row["target"]]})
    # Lo movido desde StorageWeb está en la auditoría con quién: la mudanza que vio el índice se queda con su persona
    for event in events:
        if event["kind"] in ("moved", "renamed"):
            done = next((r for r in renames if r["target"] == f"{root['address']}:/{event['rel']}"), None)
            if done is not None:
                event.update(at=done["at"], username=done["username"], user_uid=done["user_uid"])
    events.sort(key=lambda e: e["at"] or "", reverse=True)
    return events[:limit]
