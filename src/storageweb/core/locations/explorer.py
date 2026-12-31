"""Explorar una ubicación (Sistema → Almacenamiento → Explorar): lo que hay en ella y para qué es cada carpeta.

Solo para ver: los archivos se abren desde su carpeta compartida, con sus permisos. Cada carpeta de la ubicación es
de algo de StorageWeb (una carpeta compartida, la carpeta personal de alguien, las copias fuera del servidor), la
contiene, está dentro de una, o no la usa nadie (**huérfana**: lo único que se puede borrar, para siempre y
escribiendo su nombre). Las carpetas personales enseñan solo el nombre y lo que ocupan: nunca se entra en ellas.

Sí se conecta al abrir la página (es lo que se pide), pero nunca recorre carpetas sin que se pida: los tamaños son los
que ya midieron las cuotas o el botón «Medir» (:func:`measure`, acotado), que se guardan en ``state:maintenance``.
"""
from __future__ import annotations

import posixpath
from dataclasses import dataclass

from ...db.types import Connection
from ...clock import now_iso
from ...i18n import _, ngettext
from ...settings.errors import UserError
from .. import backends
from ..safe_paths import TRASH_DIR, PathError

SIZES_KEY = "location_explore_sizes"   # en state:maintenance: {ubicación: {ruta: {used, size_complete, at}}}
MAX_SIZES = 500                        # cuántas medidas se guardan por ubicación, de serie (maintenance.location_max_sizes)
MEASURE_SECONDS = 20.0                 # «Medir» una carpeta: como mucho (si no le da, «al menos …»)
MEASURE_ALL_SECONDS = 60.0             # «Medir todo»: entre todas las de la carpeta abierta


class ExplorerError(UserError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Claim:
    """Una carpeta de la ubicación que es de algo de StorageWeb."""
    rel: str
    kind: str              # share | home | offsite
    label: str
    ref: str = ""          # la carpeta compartida (share: su uid) o la cuenta (home: su nombre)


@dataclass(frozen=True)
class Map:
    """Lo que hay de StorageWeb en una ubicación: sus carpetas y dónde van las personales (``home_base``: la carpeta
    que las contiene, "" = la raíz; ``None``: no van aquí)."""
    claims: tuple[Claim, ...]
    home_base: str | None
    people: int


def _clean(rel: str) -> str:
    return backends.clean_rel(rel or "")


def _inside(rel: str, base: str) -> bool:
    return rel == base or base == "" or rel.startswith(base + "/")


def map_of(conn: Connection, cfg: dict, loc: dict) -> Map:
    """Las carpetas de StorageWeb que hay en la ubicación ``loc`` (rutas relativas a ella)."""
    from .. import people as people_core  # noqa: PLC0415 (people importa storage, que importa de aquí)
    from .. import storage  # noqa: PLC0415 (importa de aquí)
    location_uid = loc["uid"]
    claims = [Claim(_clean(s["path"]), "share", s.get("label") or s["address"], s["uid"])
              for s in cfg["storage"]["shares"] if s.get("location_uid") == location_uid]
    maint = cfg.get("maintenance") or {}
    if maint.get("offsite_location") == location_uid:
        claims.append(Claim(_clean(maint.get("offsite_path") or ""), "offsite", str(_("Copy of the backups outside the server"))))
    home_base, people = None, 0
    if cfg["storage"].get("home_location") == location_uid:
        template = storage.home_template_of(cfg)
        parts = [p for p in template.split("/") if p]
        cut = next((i for i, p in enumerate(parts) if "{" in p), len(parts))
        home_base = _clean("/".join(parts[:cut]))
        for user in people_core.list_all(conn):       # todas las cuentas: también las deshabilitadas (siguen siendo suyas)
            try:
                claims.append(Claim(_clean(storage.home_path_for(user, cfg)), "home", user["username"], user["username"]))
            except PathError:
                continue                             # una ruta propia que no es de esta ubicación
            people += 1
    return Map(tuple(claims), home_base, people)


def purpose(m: Map, rel: str) -> dict:
    """Para qué es la carpeta ``rel``: ``{kind, label, claim, enterable, deletable}``. ``kind``:

    - ``share`` / ``offsite`` / ``home``: es esa carpeta de StorageWeb (en la personal no se entra);
    - ``homes``: la que contiene las carpetas personales; ``home_orphan``: una de ellas que no es de ninguna cuenta;
    - ``contains``: contiene carpetas de StorageWeb; ``inside``: está dentro de una compartida o de las copias
      (``trash``: su papelera);
    - ``orphan``: ninguna carpeta de StorageWeb la usa (se puede borrar)."""
    rel = _clean(rel)
    for claim in m.claims:
        if claim.rel == rel:
            label = {"share": _("Shared folder «%(name)s»", name=claim.label),
                     "home": _("Personal folder of %(name)s", name=claim.label),
                     "offsite": claim.label}[claim.kind]
            return {"kind": claim.kind, "label": label, "enterable": claim.kind != "home",
                    "deletable": False}
    for claim in m.claims:
        if claim.kind != "home" and (not claim.rel or rel.startswith(claim.rel + "/")):
            trash = rel.split("/")[len(claim.rel.split("/")) if claim.rel else 0] == TRASH_DIR
            return {"kind": "trash" if trash else "inside", "enterable": True, "deletable": False,
                    "label": str(_("Trash of StorageWeb")) if trash else ""}
        if claim.kind == "home" and rel.startswith(claim.rel + "/"):
            return {"kind": "home", "enterable": False, "deletable": False,
                    "label": _("Personal folder of %(name)s", name=claim.label)}
    if m.home_base is not None:
        if rel == m.home_base:
            return {"kind": "homes", "enterable": True, "deletable": False,
                    "label": ngettext("Personal folders (%(num)s person)", "Personal folders (%(num)s people)", m.people)}
        if _inside(rel, m.home_base) and posixpath.dirname(rel) == m.home_base:
            return {"kind": "home_orphan", "enterable": False, "deletable": True,
                    "label": str(_("Personal folder of an account that no longer exists"))}
        if _inside(rel, m.home_base):
            return {"kind": "home_orphan", "enterable": False, "deletable": False, "label": ""}
    under = [c for c in m.claims if c.rel and c.rel.startswith(rel + "/")] if rel else list(m.claims)
    if under or (m.home_base and m.home_base.startswith(rel + "/")):
        return {"kind": "contains", "enterable": True, "deletable": False,
                "label": str(_("Contains folders of StorageWeb"))}
    return {"kind": "orphan", "enterable": True, "deletable": True,
            "label": str(_("No folder of StorageWeb uses it"))}


def can_enter(m: Map, rel: str) -> bool:
    """Si se puede abrir ``rel``: la raíz siempre; nunca una carpeta personal ni lo de dentro."""
    rel = _clean(rel)
    if not rel:
        return True
    parts = rel.split("/")
    return all(purpose(m, "/".join(parts[:i + 1]))["enterable"] for i in range(len(parts)))


# --------------------------------------------------------------------------- tamaños

def sizes(maint_state: dict, uid: str) -> dict[str, dict]:
    return (maint_state.get(SIZES_KEY) or {}).get(uid) or {}


def _note_sizes(conn: Connection, uid: str, found: dict[str, dict], keep: int = MAX_SIZES) -> None:
    from .. import maintenance  # noqa: PLC0415

    def with_found(every: dict | None) -> dict:
        mine = {**(every or {}).get(uid, {}), **found}
        return {**(every or {}), uid: dict(sorted(mine.items(), key=lambda item: item[1].get("at") or "")[-keep:])}
    maintenance.change_state(conn, SIZES_KEY, with_found)


def _forget_sizes(conn: Connection, uid: str, rel: str) -> None:
    from .. import maintenance  # noqa: PLC0415

    def without(every: dict | None) -> dict:
        mine = (every or {}).get(uid) or {}
        return {**(every or {}), uid: {k: v for k, v in mine.items() if not (k == rel or k.startswith(rel + "/"))}}
    maintenance.change_state(conn, SIZES_KEY, without)


def known_size(cfg: dict, maint_state: dict, loc: dict, m: Map, rel: str) -> dict | None:
    """Lo que ocupa ``rel`` si ya se midió (sin recorrer nada): lo de las cuotas para las carpetas de StorageWeb,
    si no lo del botón «Medir». ``{used, size_complete}`` o ``None``."""
    from .. import quota, storage  # noqa: PLC0415
    got = sizes(maint_state, loc["uid"]).get(rel)
    claim = next((c for c in m.claims if c.rel == rel), None)
    if claim is not None and claim.kind in ("share", "home"):
        key = claim.ref if claim.kind == "share" else storage.HOME
        root = storage.make_root(cfg, key, claim.label, loc["uid"], rel, key=key)
        hit = quota.peek(root)
        if hit is not None:
            return {"used": hit[0], "size_complete": hit[1]}
    return {"used": got["used"], "size_complete": got["size_complete"]} if got else None


def measure(conn: Connection, cfg: dict, loc: dict, rels: list[str], seconds: float = MEASURE_SECONDS) -> dict[str, dict]:
    """Mide las carpetas ``rels`` (se conecta y las recorre, entre todas como mucho ``seconds``) y lo guarda."""
    import time  # noqa: PLC0415
    from .. import quota  # noqa: PLC0415
    backend = backends.backend_for(backends.connectable(cfg, loc), "", backends.staging_dir(cfg))
    deadline = time.monotonic() + seconds
    found = {}
    for rel in rels:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        used, size_complete = quota.measure(backend, _clean(rel), seconds=left)
        found[_clean(rel)] = {"used": used, "size_complete": size_complete, "at": now_iso()}
    if found:
        _note_sizes(conn, loc["uid"], found, int((cfg.get("maintenance") or {}).get("location_max_sizes", MAX_SIZES)))
    return found


# --------------------------------------------------------------------------- listar

def listing(conn: Connection, cfg: dict, maint_state: dict, loc: dict, rel: str = "") -> dict:
    """Lo que hay en ``rel`` (se conecta): ``{rel, rows, map}``; cada fila con ``name``, ``rel``, ``is_dir``, ``size``
    (de los archivos, o lo medido de las carpetas: ``{used, size_complete}``), ``mtime`` y ``purpose`` (las carpetas).
    :class:`ExplorerError` si no se puede abrir (carpeta personal, en mantenimiento, no existe, sin conexión)."""
    from . import modes  # noqa: PLC0415
    rel = _clean(rel)
    if (modes.of(cfg, loc["uid"]) or {}).get("mode") == modes.MAINTENANCE:
        raise ExplorerError(modes.text(modes.of(cfg, loc["uid"]), loc.get("label") or loc["uid"]),
                            503)
    m = map_of(conn, cfg, loc)
    if not can_enter(m, rel):
        raise ExplorerError(_("Personal folders show only their name and what they take: their content is not shown."),
                            403)
    backend = backends.backend_for(backends.connectable(cfg, loc), "", backends.staging_dir(cfg))
    if backend.type == "unavailable":
        raise ExplorerError(str(backend.message), 502)
    try:
        if rel and not backend.is_dir(rel):
            raise ExplorerError(_("Folder not found"), 404)
        rows = _rows(cfg, maint_state, loc, m, backend, rel)
        homes = []
        # En la raíz, las carpetas personales una a una (si su carpeta está en la raíz): en el grupo «personales»
        if not rel and m.home_base and "/" not in m.home_base and any(r["rel"] == m.home_base for r in rows):
            homes = _rows(cfg, maint_state, loc, m, backend, m.home_base, folders_only=True)
    except backends.BackendError as exc:
        raise ExplorerError(exc.message, 502) from exc
    return {"rel": rel, "rows": rows, "homes": homes, "map": m}


def _rows(cfg: dict, maint_state: dict, loc: dict, m: Map, backend, rel: str, folders_only: bool = False) -> list[dict]:
    rows = []
    for e in sorted(backend.listdir(rel), key=lambda e: (not e.is_dir, e.name.casefold())):
        if folders_only and not e.is_dir:
            continue
        child = backends.join_rel(rel, e.name)
        row = {"name": e.name, "rel": child, "is_dir": e.is_dir, "mtime": e.mtime}
        if e.is_dir:
            row["purpose"] = purpose(m, child)
            row["size"] = known_size(cfg, maint_state, loc, m, child)
        else:
            row["purpose"] = None
            row["size"] = {"used": e.size, "size_complete": True}
        rows.append(row)
    return rows


GROUPS = ("share", "homes", "offsite", "contains", "orphan", "files")


def grouped(rows: list[dict], homes: list[dict] | None = None) -> dict[str, list[dict]]:
    """La raíz, por para qué es: compartidas, personales (la carpeta que las contiene, en una fila), copias, las que
    contienen carpetas de StorageWeb, sin usar y archivos. Con ``homes`` (las carpetas personales una a una), las que
    no son de ninguna cuenta van con las que no usa nadie: se pueden borrar."""
    out = {key: [] for key in GROUPS}
    for row in rows + [h for h in homes or [] if h["purpose"]["deletable"]]:
        kind = row["purpose"]["kind"] if row["purpose"] else "files"
        key = {"home": "homes", "home_orphan": "orphan", "inside": "contains", "trash": "contains"}.get(kind, kind)
        out[key].append(row)
    return out


def figures(rows: list[dict], homes: list[dict] | None = None, people: int = 0) -> dict:
    """Las cifras de arriba del explorador (en la raíz): lo de StorageWeb (compartidas y personales, con lo que se
    sabe de su tamaño; ``people``: cuántas personales), las copias fuera del servidor y lo que no usa nadie (cuántas
    y cuánto: se puede borrar)."""
    def total(items: list[dict]) -> dict:
        sizes = [r["size"] for r in items]
        return {"used": sum(s["used"] for s in sizes if s), "size_complete": all(s and s["size_complete"] for s in sizes),
                "known": any(sizes)}
    folders = [r for r in rows if r["is_dir"]]
    shares = [r for r in folders if r["purpose"]["kind"] == "share"]
    home_rows = [r for r in folders if r["purpose"]["kind"] in ("homes", "home")]
    offsite = [r for r in folders if r["purpose"]["kind"] == "offsite"]
    orphans = [r for r in folders + [h for h in homes or [] if h["purpose"]["deletable"]] if r["purpose"]["deletable"]]
    return {"ours": {**total(shares + home_rows), "share_count": len(shares), "user_count": people},
            "offsite": {**total(offsite), "count": len(offsite), "rel": offsite[0]["rel"] if offsite else ""},
            "orphans": {**total(orphans), "count": len(orphans)}}


# --------------------------------------------------------------------------- borrar una huérfana

def check_orphan(conn: Connection, cfg: dict, loc: dict, rel: str, confirm: str) -> str:
    """Comprueba que ``rel`` se puede borrar: existe, es una carpeta, no la usa nadie y ``confirm`` es su nombre.
    Devuelve la ruta limpia; :class:`ExplorerError` si no."""
    from . import modes  # noqa: PLC0415
    rel = _clean(rel)
    if not rel:
        raise ExplorerError(_("The root of the location cannot be deleted."))
    mode = modes.of(cfg, loc["uid"])
    if mode:
        raise ExplorerError(modes.text(mode, loc.get("label") or loc["uid"]), 409)
    found = purpose(map_of(conn, cfg, loc), rel)
    if not found["deletable"]:
        raise ExplorerError(_("Only folders that no folder of StorageWeb uses can be deleted."), 409)
    if (confirm or "").strip() != posixpath.basename(rel):
        raise ExplorerError(_("Write the name of the folder to confirm."))
    return rel


def delete_orphan(conn: Connection, cfg: dict, loc: dict, rel: str, confirm: str) -> dict | None:
    """Borra para siempre la carpeta huérfana ``rel`` (sin papelera: no es de ninguna carpeta de StorageWeb). Vuelve
    a comprobarlo justo antes (algo pudo empezar a usarla). Devuelve lo que se sabía que ocupaba."""
    rel = check_orphan(conn, cfg, loc, rel, confirm)
    from .. import maintenance  # noqa: PLC0415
    size = sizes(maintenance.state(conn), loc["uid"]).get(rel)
    backend = backends.backend_for(backends.connectable(cfg, loc), "", backends.staging_dir(cfg))
    try:
        if not backend.is_dir(rel):
            raise ExplorerError(_("Folder not found"), 404)
        backend.delete(rel)
    except backends.BackendError as exc:
        raise ExplorerError(exc.message, 502) from exc
    _forget_sizes(conn, loc["uid"], rel)
    return size
