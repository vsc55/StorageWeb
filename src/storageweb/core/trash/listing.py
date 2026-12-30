"""Quién ve qué en la papelera, cómo se enseña cada fila y lo de dentro de una carpeta borrada."""
from __future__ import annotations

from ...db.types import Connection
from ...db.repositories import trash as repo
from .. import people
from ...i18n import _
from ...text import fold
from .. import backends, storage
from ..permissions import effective_for_root, is_admin, permissions_for
from ..vias import VIA_LABELS
from ..safe_paths import TRASH_DIR, PathError, is_internal_name
from . import limits
from .common import LISTING_BATCH, HOME, TrashError, _base, _inner, kind_of, section


# --------------------------------------------------------------------------- quién ve qué

def can_see(cfg: dict, user) -> bool:
    """Si la persona tiene papelera que ver (``Ver la papelera`` en algún rol, o es administradora)."""
    return user is not None and (is_admin(user) or "view_trash" in permissions_for(user, cfg))

SORTS = repo.SORTS                 # por qué se puede ordenar la lista (la vista lo valida con esto)
place_folders = repo.folders       # lo de cada carpeta de StorageWeb para un alcance, sin leer filas (Inicio)


def _user_roots(cfg: dict, user) -> dict[str, dict]:
    """Las carpetas de StorageWeb de la persona en las que puede ver la papelera (no las de solo lectura), por su clave
    (``home`` o el uid de la compartida: lo que guarda cada fila en ``root_key``)."""
    perms = permissions_for(user, cfg)
    return {r["key"]: r for r in storage.available_roots(user, cfg) if "view_trash" in effective_for_root(perms, r)}


def scope(cfg: dict, user, root_key: str = "") -> repo.Scope | None:
    """Lo que la persona ve en la papelera, para pedirlo a la base de datos (``root_key``: solo esa carpeta,
    ``home:<id del dueño>`` o el uid de la compartida); ``None`` si no ve nada."""
    if not can_see(cfg, user):
        return None
    key, owner_id = None, None
    if root_key:
        key = HOME if root_key.startswith("home:") else root_key
        if key == HOME:
            try:
                owner_id = int(root_key[5:])
            except ValueError:
                return None
    if is_admin(user):
        return repo.Scope(everyone=True, root_key=key, owner_id=owner_id)
    roots = _user_roots(cfg, user)
    shares = tuple(n for n in roots if n != HOME)
    if (HOME not in roots and not shares) or (key == HOME and (HOME not in roots or owner_id != user["id"])):
        return None
    if key is not None and key != HOME and key not in shares:
        return None
    return repo.Scope(user_id=user["id"], include_home=HOME in roots, shares=shares, root_key=key, owner_id=owner_id)


def visible(conn: Connection, cfg: dict, user, root_key: str = "", *, query: str = "", sort: str = "name",
            descending: bool = False, limit: int = LISTING_BATCH, offset: int = 0, dates: tuple = (None, None)) -> list[dict]:
    """Un trozo de lo que la persona ve en la papelera, listo para la página (:func:`describe`): carpetas primero y
    por ``sort`` (``repo.SORTS``); ``query`` busca en el nombre sin mirar acentos ni mayúsculas y ``dates``
    (``(desde, hasta)`` en UTC: ``clock.date_filter``) deja solo lo borrado en ese rango."""
    found = scope(cfg, user, root_key)
    if found is None:
        return []
    rows = repo.page(conn, found, query=fold(query) if query else "", sort=sort, descending=descending,
                     limit=limit, offset=offset, since=dates[0], until=dates[1])
    return [describe(cfg, row, user) for row in rows]


def folders(conn: Connection, cfg: dict, user) -> list[dict]:
    """Las carpetas de StorageWeb con algo que la persona ve en la papelera: ``root_key`` (para filtrar por ella), ``label``,
    ``count``, ``size``, ``partial_items`` y ``percent`` (cuánto de su límite ocupa la papelera de esa carpeta; ``None``
    sin límite, y en las compartidas para quien no es administrador: sería lo que borran los demás). Sin tocar el
    almacenamiento (:func:`_cheap_limit`)."""
    found = scope(cfg, user)
    if found is None:
        return []
    by_folder: dict[tuple, list] = {}
    for place in repo.usages(conn):
        by_folder.setdefault((place["root_key"], place["owner_id"] if place["root_key"] == HOME else None), []).append(place)
    out = []
    for row in repo.folders(conn, found):
        owner_id = row["owner_id"] if row["root_key"] == HOME else None
        percent = None
        # Lo de todos: en una compartida, solo para un administrador (si no, dejaría ver cuánto borran los demás)
        places = by_folder.get((row["root_key"], owner_id), []) if row["root_key"] == HOME or is_admin(user) else []
        for place in places:
            limit = limits._cheap_limit(conn, cfg, place)
            if limit:
                percent = max(percent or 0, min(round(int(place["size"] or 0) * 100 / limit), 100))
        key = f"home:{owner_id}" if row["root_key"] == HOME else row["root_key"]
        out.append({"root_key": key, "label": folder_label(cfg, row, user), "count": int(row["items"] or 0),
                    "size": int(row["size"] or 0), "partial_items": int(row["partial_items"] or 0), "percent": percent})
    return sorted(out, key=lambda f: f["label"].lower())


def each_visible(conn: Connection, cfg: dict, user_of, root_key: str = ""):
    """Todo lo que ve la persona en la papelera (``root_key``: de esa carpeta), por tandas y sin leerlo todo de golpe
    (vaciar). ``user_of()`` da su cuenta leída otra vez (o ``None``: ya no puede, se para) antes de cada tanda: lo que
    ve se calcula con ella, así un rol o un grupo quitado a mitad se nota en la tanda siguiente."""
    last = 0
    while True:
        user = user_of()
        found = scope(cfg, user, root_key) if user is not None else None
        rows = repo.after_id(conn, found, last, LISTING_BATCH) if found is not None else []
        if not rows:
            return
        yield from rows
        last = rows[-1]["id"]


def describe(cfg: dict, row, user=None) -> dict:
    """Una fila de la papelera para enseñarla: además, ``root_label`` (de qué carpeta), ``address`` (su dirección
    de ahora: ``root_key`` es su clave), ``parent_rel`` (la carpeta dentro de ella), ``expires_at`` (cuándo la limpieza la eliminará,
    si hay límite de días), ``days_left`` y ``via_label`` (por dónde se borró)."""
    days = int(section(cfg).get("keep_days") or 0)
    expires = _plus_days(row["deleted_at"], days) if days else None
    return {**dict(row), "root_label": folder_label(cfg, row, user), "address": storage.address_of(cfg, row["root_key"]),
            "parent_rel": backends.parent_rel(row["rel"]),
            "expires_at": expires, "days_left": _days_until(expires) if expires else None,
            "ext": kind_of(row["name"], bool(row["is_dir"])), "via_label": str(VIA_LABELS.get(row["via"], ""))}


def sort_entries(entries: list[dict], sort: str = "name", descending: bool = False) -> list[dict]:
    """Lo de dentro de una carpeta borrada (:func:`browse`) ordenado como la página: carpetas primero y por nombre,
    tipo o tamaño (lo demás es lo de su carpeta: por nombre)."""
    def key(e):
        if sort == "type":
            return (e["ext"], e["name"].lower())
        if sort == "size":
            return (e["size"], e["name"].lower())
        return (e["name"].lower(),)
    files = sorted((e for e in entries if not e["is_dir"]), key=key, reverse=descending)
    dirs = sorted((e for e in entries if e["is_dir"]), key=key, reverse=descending)
    return dirs + files


def _days_until(iso: str) -> int:
    """Días enteros que faltan hasta ``iso`` (0 = hoy o ya pasó)."""
    from ...clock import days_until  # noqa: PLC0415
    return max(days_until(iso) or 0, 0)


def folder_label(cfg: dict, row, user=None) -> str:
    """De qué carpeta es: «Mi carpeta», «Carpeta personal de ana» (para un administrador) o la compartida."""
    if row["root_key"] == HOME:
        if user is not None and row["owner_id"] == user["id"]:
            return _("My folder")
        return _("Personal folder of %(name)s", name=row["owner"] or "?")
    share = next((s for s in cfg["storage"]["shares"] if s["uid"] == row["root_key"]), None)
    return share["label"] if share else _("A shared folder that no longer exists")


def _plus_days(iso: str, days: int) -> str:
    from datetime import timedelta  # noqa: PLC0415
    from ...clock import iso as to_iso, parse_iso  # noqa: PLC0415
    when = parse_iso(iso)
    return iso if when is None else to_iso(when + timedelta(days=days))


def find(conn: Connection, cfg: dict, user, uid: str):
    """La fila ``uid`` de la papelera si la persona la ve; ``None`` si no (o ya no está en la papelera)."""
    row = repo.get_by_uid(conn, str(uid or ""))
    return row if sees(cfg, user, row) else None


def sees(cfg: dict, user, row, roots: dict | None = None) -> bool:
    """Si la persona ve ``row`` en la papelera (:func:`find` sin leerla otra vez: «Recientes» ya la tiene).
    ``roots``: :func:`_user_roots` ya calculado, para muchas filas."""
    if row is None or row["state"] != repo.TRASH or not can_see(cfg, user):
        return False
    if is_admin(user):
        return True
    roots = roots if roots is not None else _user_roots(cfg, user)
    if row["root_key"] == HOME:
        return HOME in roots and row["owner_id"] == user["id"]
    return row["root_key"] in roots and row["deleted_by_id"] == user["id"]


def place_root(conn: Connection, cfg: dict, row) -> dict:
    """La carpeta de StorageWeb donde está ``row`` de verdad (su ubicación y su ruta al borrarlo), con la cuota y el
    «solo lectura» de ahora si sigue siendo la misma carpeta. ``in_place``: si lo sigue siendo (la carpeta personal de
    su dueño o la compartida con ese nombre siguen ahí); si no, en esa ruta puede haber ahora otra cosa (la carpeta de
    otra persona) y solo se restaura en otra carpeta."""
    extra = {"read_only": False, "quota_mb": 0, "in_place": False}
    address = row["root_key"]                     # su dirección: la de ahora si la carpeta compartida sigue ahí
    if row["root_key"] == HOME:
        owner = people.get_by_id(conn, row["owner_id"]) if row["owner_id"] else None
        extra["owner"] = owner if owner is not None else {"id": row["owner_id"], "username": row["owner"]}
        if owner is not None and storage.home_path_for(owner, cfg) == row["base"] and \
                (cfg["storage"].get("home_location") or "") == row["location_uid"]:
            extra.update(quota_mb=storage.home_quota_mb(owner, cfg), in_place=True)
    else:
        share = next((s for s in cfg["storage"]["shares"] if s["uid"] == row["root_key"]), None)
        if share is not None and share["path"] == row["base"] and (share.get("location_uid") or "") == row["location_uid"]:
            extra.update(read_only=share["read_only"], quota_mb=share.get("quota_mb", 0), trash_enabled=share.get("trash_enabled", True),
                         in_place=True)
        if share is not None:
            address = share["address"]             # la clave (``root_key``) no cambia al renombrarla; la dirección, sí
    return storage.make_root(cfg, address, folder_label(cfg, row), row["location_uid"], row["base"], key=row["root_key"],
                             **extra)


def clean_sub(cfg: dict, row, sub: str) -> str:
    """Una ruta de dentro de lo borrado (``""`` = ello entero), limpia; :class:`TrashError` si no vale (fuera de
    él, en un archivo, de StorageWeb u oculta para todos)."""
    try:
        sub = backends.clean_rel(sub)
    except PathError as exc:
        raise TrashError(_("Invalid path: %(path)s", path=sub)) from exc
    if sub and (not row["is_dir"] or storage.is_internal(sub)
                or storage.is_hidden(cfg, backends.join_rel(row["rel"], sub))):
        raise TrashError(_("Invalid path: %(path)s", path=sub))
    return sub


def can_download(cfg: dict, user, row) -> bool:
    """Si la persona puede descargar ``row`` sin restaurarlo: quien lo ve en la papelera y puede descargar en su
    carpeta de StorageWeb (un administrador, siempre)."""
    if is_admin(user):
        return True
    roots = _user_roots(cfg, user)
    root = roots.get(row["root_key"])
    return root is not None and "download" in effective_for_root(permissions_for(user, cfg), root)


def download_target(conn: Connection, cfg: dict, row, sub: str = "") -> tuple[dict, str]:
    """``(carpeta, ruta)`` para descargar ``row`` (o ``sub``, algo de dentro) sin restaurarlo: una carpeta de
    StorageWeb de solo lectura que empieza en su ``.sw-trash/<stored_rel>`` (así lo de dentro no es «interno» y el ZIP no
    lo salta) y la ruta dentro de ella. :class:`TrashError` si la ruta no vale."""
    sub = clean_sub(cfg, row, sub)
    place = place_root(conn, cfg, row)
    base = str(_base(place)).rstrip("/\\")
    root = storage.make_root(cfg, place["address"], row["name"], place.get("location_uid") or "",
                             f"{base}/{TRASH_DIR}/{row['stored_rel'] or row['uid']}", key=place["key"], read_only=True,
                             quota_mb=0)
    return root, backends.join_rel(row["name"], sub) if sub else row["name"]


def browse(conn: Connection, cfg: dict, row, sub: str = "") -> list[dict]:
    """Lo que hay dentro de una carpeta borrada (``sub``: una carpeta de dentro), sin lo oculto para todos ni lo de
    StorageWeb: ``{name, is_dir, size, mtime, sub}`` (``sub``: su ruta dentro de lo borrado), carpetas primero."""
    sub = clean_sub(cfg, row, sub)
    if not row["is_dir"]:
        return []
    backend = place_root(conn, cfg, row)["backend"]
    try:
        listing = backend.listdir(_inner(row, sub))
    except (backends.BackendError, OSError) as exc:
        raise TrashError(backends.error_text(exc)) from exc
    entries = []
    for entry in listing:
        if not backends.is_safe_name(entry.name) or is_internal_name(entry.name):
            continue
        inside = backends.join_rel(sub, entry.name)
        if storage.is_hidden(cfg, backends.join_rel(row["rel"], inside), entry.is_dir):
            continue
        entries.append({"name": entry.name, "is_dir": entry.is_dir, "size": 0 if entry.is_dir else entry.size,
                        "mtime": entry.mtime, "sub": inside, "ext": kind_of(entry.name, entry.is_dir)})
    return sorted(entries, key=lambda e: (not e["is_dir"], e["name"].lower()))


def roots_cache(conn: Connection, cfg: dict):
    """``root_of(row)``: :func:`place_root` de cada sitio una sola vez (vaciar y la limpieza, con muchos elementos)."""
    cache: dict[tuple[str, str], dict] = {}

    def root_of(row) -> dict:
        key = (row["location_uid"] or "", row["base"])
        if key not in cache:
            cache[key] = place_root(conn, cfg, row)
        return cache[key]
    return root_of
