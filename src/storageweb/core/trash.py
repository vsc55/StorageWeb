"""Papelera: borrar se puede deshacer.

Borrar (web, unidad de red, VS Code) **mueve** el archivo o la carpeta, con todo lo de dentro, a
``.sw-trash/<uid>/<nombre>`` en la misma carpeta de StorageWeb (personal o compartida) y lo apunta en la tabla
``trash`` (migración 011). En el disco, SMB, SFTP, FTP y WebDAV es un renombrado; en S3 y Azure, copiar y borrar cada
objeto (``Backend.slow_move``: se avisa). ``.sw-trash`` no existe para nadie: ``storage.is_hidden`` la trata como
oculta (ni se lista, ni se abre, ni se crea), también por la unidad de red y los enlaces.

- **Quién la ve** (permiso ``trash`` del rol; los administradores, todas): lo borrado en su carpeta personal y, en
  las compartidas, lo que borró él mismo. Lo que ve lo puede restaurar y eliminar para siempre.
- **Restaurar** vuelve a su sitio (creando las carpetas que falten); si ya hay algo con ese nombre, se elige:
  conservar los dos (``nombre (restaurado).ext``) o reemplazar (lo que hay va a la papelera).
- **Lo que acompaña**: las estrellas (de todos) se apartan y vuelven al restaurar; los enlaces para compartir quedan
  quitados (no reviven); «Recientes» lo marca «En la papelera» (:func:`recent_states`).
- **Cuota** (``trash.counts_quota``, apagado de serie): si no cuenta, borrar libera la cuota y restaurar necesita
  que quepa.
- **Limpieza** (tarea ``trash_cleanup``, cada hora): lo borrado hace más de ``trash.keep_days`` días y, mientras la
  papelera de una carpeta pase de ``trash.max_percent`` (de su cuota; sin cuota, de su almacenamiento) o de
  ``trash.max_mb``, lo más antiguo. Todo a 0: no se elimina nada solo.
- **Comprobación** (tarea ``trash_check``, una vuelta completa al día, por pasadas de :data:`TASK_SECONDS` que
  siguen donde se quedó la anterior): lo apuntado que ya no está (alguien lo borró a mano) sale de la papelera, y lo
  que hay en ``.sw-trash/`` sin apuntar (p. ej. tras restaurar una copia de la base de datos) se recupera como una
  entrada más. Si el almacenamiento no responde o la carpeta no está, no se toca nada.
- **Muchos elementos**: ``.sw-trash/<ab>/<uid>`` (por los dos primeros caracteres del uid: nunca millones de carpetas
  en un mismo sitio; en las primeras pruebas, ``.sw-trash/<uid>``, que se sigue leyendo); la página va por trozos ordenados en la
  base de datos; los totales de cada sitio están en ``trash_places`` (disparadores); la limpieza va por tandas con un
  tiempo máximo; y una carpeta enorme se mide al borrarla como mucho :data:`MEASURE_SECONDS` (``size_complete`` = 0:
  «al menos») y la tarea ``trash_measure`` termina de medirla.
- Sin papelera (``trash.enabled``, ``trash.home``, ``storage.shares[].trash``), borrar elimina al momento; queda una
  fila ``purged`` para que «Recientes» no enseñe lo que ya no existe.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import time
import uuid
from sqlite3 import Connection

from ..clock import iso_ago, now_iso
from ..db.repositories import audit
from ..db.repositories import trash as repo
from ..db.repositories import users as users_repo
from ..i18n import _, ngettext
from ..settings.errors import UserError
from ..text import fold
from . import alerts, backends, links, maintenance, quota, storage
from .permissions import effective_for_root, is_admin, permissions_for
from .security import TRASH_DIR, PathError, internal_name

_log = logging.getLogger(__name__)
HOME = storage.HOME
# Las carpetas de .sw-trash que crea StorageWeb (uuid4().hex): solo esas se recuperan; lo que alguien hubiera
# puesto ahí a mano con otro nombre no se toca (ni se lista, ni caduca)
_UID = re.compile(r"^[0-9a-f]{32}$")
_SHARD = re.compile(r"^[0-9a-f]{2}$")
PREFIXES = tuple(f"{i:02x}" for i in range(256))     # los trozos de .sw-trash (dos caracteres del uid)
PURGE_REASONS = ("user", "days", "size", "missing", "direct", "forever")
MEASURE_SECONDS = 2.0       # medir al borrar (en la petición): lo que falte, la tarea trash_measure
MEASURE_TASK_SECONDS = 600.0    # lo más que se mide cada elemento en segundo plano
TASK_SECONDS = 120.0        # lo que dura como mucho cada pasada de la limpieza, la comprobación y la medición
CHECK_HOURS = 24            # una vuelta completa de la comprobación cada tanto
CHECK_STATE = "trash_check_state"     # en maintenance_state: por dónde va la vuelta y cuándo terminó la última
MEASURE_STATE = "trash_measure_state"     # en maintenance_state: por dónde va la medición (para no atascarse)
ADOPT_AFTER = 3600          # lo que lleva menos en .sw-trash puede ser un borrado a medias (S3: copiando): no se adopta
BATCH = 200


class TrashError(UserError):
    """No se puede hacer con lo de la papelera (``message`` es para la persona)."""


class TrashConflict(TrashError):
    """Al restaurar, ya hay algo con ese nombre: hay que elegir (``name``)."""

    def __init__(self, message: str, name: str):
        super().__init__(message)
        self.name = name


# --------------------------------------------------------------------------- dónde hay papelera

def section(cfg: dict) -> dict:
    return cfg.get("trash") or {}


def enabled_for(cfg: dict, root: dict) -> bool:
    """Si lo que se borra en ``root`` va a la papelera."""
    opts = section(cfg)
    if not opts.get("enabled", True):
        return False
    return bool(opts.get("home", True)) if root["name"] == HOME else bool(root.get("trash", True))


def counts_quota(cfg: dict) -> bool:
    return bool(section(cfg).get("counts_quota"))


def slow(root: dict) -> bool:
    """Mandar a la papelera copia cada archivo (S3, Azure): una carpeta grande tarda."""
    return bool(getattr(root["backend"], "slow_move", False))


def slow_location(cfg: dict, location: str) -> bool:
    """:func:`slow` de una ubicación por su nombre (la ficha de una carpeta compartida, antes de guardarla)."""
    loc = backends.find_location(cfg, location) if location else None
    if loc is None:
        return False
    try:
        return bool(getattr(backends.type_of(loc), "slow_move", False))
    except Exception:  # noqa: BLE001 (un tipo que ya no existe: sin aviso)
        return False


def shard_of(uid: str) -> str:
    """Dónde va lo nuevo dentro de ``.sw-trash``: ``ab/<uid>`` (los dos primeros caracteres del uid)."""
    return f"{uid[:2]}/{uid}"


def _folder(item) -> str:
    return backends.join_rel(TRASH_DIR, item["folder"] or item["uid"])


def _in_trash(item) -> str:
    return backends.join_rel(_folder(item), item["name"])


def _late(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() > deadline


def _deadline(seconds: float | None) -> float | None:
    return time.monotonic() + seconds if seconds else None


def _account(root: dict, delta: int, complete: bool = True) -> None:
    """Lo que cambia la cuota: ``delta`` bytes; si no se sabe del todo (una carpeta sin terminar de medir), se vuelve a
    medir en segundo plano."""
    if complete:
        quota.record(root, delta)
    else:
        quota.invalidate(root)


# --------------------------------------------------------------------------- borrar

def can_skip(cfg: dict, user, root: dict) -> bool:
    """Si la persona puede borrar en ``root`` sin pasar por la papelera («Eliminar para siempre»): quien de todos
    modos podría eliminarlo luego de ella (administradores y el permiso «Ver la papelera» en esa carpeta). Al resto,
    la papelera le protege también de sí mismo (y de un borrado malintencionado)."""
    return user is not None and (is_admin(user) or "trash" in effective_for_root(permissions_for(user, cfg), root))


def discard(conn: Connection, cfg: dict, root: dict, rel: str, user, via: str = "web", forever: bool = False,
            batch: str | None = None) -> bool:
    """Borra ``rel`` de ``root``: a la papelera si la hay (``True``) o para siempre (``False``; también con
    ``forever``, que quien llama ya comprobó con :func:`can_skip`). Se ocupa de los favoritos, los enlaces y la cuota.
    ``batch``: la tarea de «Eliminar» con varios a la que pertenece (se apunta para poder deshacerla entera).
    :class:`OSError` o :class:`backends.BackendError` si no se puede."""
    backend = root["backend"]
    rel = backends.clean_rel(rel)
    if not rel:
        raise PathError(rel)            # la carpeta de StorageWeb entera, nunca
    entry = backend.stat(rel)
    # La carpeta personal es de su dueño (la de quien borra; la de otro si un administrador restaura encima)
    home_user = (root.get("owner") or user) if root["name"] == HOME else None
    owner_id = home_user["id"] if home_user else None
    common = {"root": root["name"], "owner_id": owner_id, "owner": home_user["username"] if home_user else None,
              "location": root.get("location") or "", "base": _base(root), "rel": rel, "name": backends.name_of(rel),
              "deleted_by": user["username"], "deleted_by_id": user["id"], "via": via, "batch": batch}
    if entry is None or forever or not enabled_for(cfg, root):
        # Sin papelera (o un enlace simbólico roto: no hay qué mover): se elimina ya. La fila «purged» es solo para
        # que «Recientes» no lo enseñe (sin medirlo: recorrer una carpeta grande para nada)
        backend.delete(rel)
        quota.invalidate(root)
        from . import files  # noqa: PLC0415 (files no depende de la papelera)
        files.path_deleted(conn, user, root["name"], rel)
        repo.create(conn, uid=uuid.uuid4().hex, is_dir=bool(entry and entry.is_dir), size=0, state=repo.PURGED,
                    purge_reason="forever" if forever else "direct", **common)
        return False
    # Una carpeta enorme no se termina de medir aquí: «al menos» y la tarea trash_measure la termina
    size, complete = quota.measure(backend, rel, seconds=MEASURE_SECONDS)
    uid = uuid.uuid4().hex
    folder = shard_of(uid)
    _ensure_dir(backend, TRASH_DIR)
    _ensure_dir(backend, backends.join_rel(TRASH_DIR, uid[:2]))
    backend.mkdir(backends.join_rel(TRASH_DIR, folder))
    try:
        backend.move(rel, backends.join_rel(TRASH_DIR, folder, common["name"]))
    except Exception:
        _remove_quietly(backend, backends.join_rel(TRASH_DIR, folder))
        raise
    item_id = repo.create(conn, uid=uid, is_dir=entry.is_dir, size=size, folder=folder, size_complete=complete,
                          ext=kind_of(common["name"], entry.is_dir), fold=fold(common["name"]), **common)
    repo.stash_favorites(conn, item_id, root["name"], rel, owner_id)
    links.deleted(conn, home_user or user, root["name"], rel)
    if not counts_quota(cfg):
        _account(root, -size, complete)     # ya no cuenta
    # Si se pasa del límite, lo más antiguo se va; aquí solo un momento (lo que quede, la limpieza de cada hora)
    removed = _enforce_size(conn, cfg, root, seconds=MEASURE_SECONDS)
    if removed:
        audit.log(conn, "trash_cleaned", None, username="system", detail=f"days=0 size={removed}")
    return True


def delete_item(conn: Connection, cfg: dict, user, root: dict, raw: str, ip: str | None = None,
                forever: bool = False, batch: str | None = None) -> bool:
    """Un elemento de «Eliminar» con varios elegidos (las tareas en segundo plano de ``core/jobs.py``): comprobar la
    ruta, :func:`discard` y la auditoría. Devuelve si fue a la papelera; :class:`TrashError` (con el nombre) si ese no
    se puede. Los permisos los comprueba quien llama."""
    name = backends.name_of(str(raw or ""))
    try:
        rel = backends.clean_rel(raw)
    except PathError as exc:
        raise TrashError(_("Invalid path: %(path)s", path=raw)) from exc
    try:
        if not rel or storage.is_hidden(cfg, rel) or root["backend"].stat(rel) is None:
            raise TrashError(_("«%(name)s» no longer exists.", name=name))
        to_trash = discard(conn, cfg, root, rel, user, forever=forever, batch=batch)
    except (PathError, FileNotFoundError) as exc:
        # Otra persona (u otra pestaña) lo borró o lo movió entre mirarlo y moverlo a la papelera
        raise TrashError(_("«%(name)s» no longer exists.", name=name)) from exc
    except backends.BackendError as exc:
        raise TrashError(f"{name}: {exc.message}") from exc
    except OSError as exc:
        raise TrashError(f"{name}: {backends.error_text(exc)}") from exc
    audit.log(conn, "delete", f"{root['name']}:/{rel}", username=user["username"], ip=ip,
              detail="trash" if to_trash else ("forever" if forever else None))
    return to_trash


def _base(root: dict) -> str:
    """La ruta de la carpeta de StorageWeb (en el disco o dentro de su ubicación), como la da ``storage.make_root``."""
    where = str(root.get("where") or "")
    return where.split(":", 1)[1] if ":" in where else str(root.get("path") or "")


def _ensure_dir(backend, rel: str) -> None:
    if backend.is_dir(rel):
        return
    try:
        backend.mkdir(rel)
    except FileExistsError:
        if not backend.is_dir(rel):
            raise


def _remove_quietly(backend, rel: str) -> None:
    try:
        if backend.stat(rel) is not None:
            backend.delete(rel)
    except Exception:  # noqa: BLE001 (limpieza tras un fallo: el fallo de verdad es el que se ve)
        _log.warning("Could not clean %s after a failed move to the trash", rel, exc_info=True)


# --------------------------------------------------------------------------- quién ve qué

def can_see(cfg: dict, user) -> bool:
    """Si la persona tiene papelera que ver (``Ver la papelera`` en algún rol, o es administradora)."""
    return user is not None and (is_admin(user) or "trash" in permissions_for(user, cfg))


def _user_roots(cfg: dict, user) -> dict[str, dict]:
    """Las carpetas de StorageWeb de la persona en las que puede ver la papelera (no las de solo lectura)."""
    perms = permissions_for(user, cfg)
    return {r["name"]: r for r in storage.available_roots(user, cfg) if "trash" in effective_for_root(perms, r)}


def scope(cfg: dict, user, folder: str = "") -> repo.Scope | None:
    """Lo que la persona ve en la papelera, para pedirlo a la base de datos (``folder``: solo esa carpeta,
    ``home:<id del dueño>`` o el nombre de la compartida); ``None`` si no ve nada."""
    if not can_see(cfg, user):
        return None
    root, owner = None, None
    if folder:
        root = HOME if folder.startswith("home:") else folder
        if root == HOME:
            try:
                owner = int(folder[5:])
            except ValueError:
                return None
    if is_admin(user):
        return repo.Scope(everyone=True, root=root, owner_id=owner)
    roots = _user_roots(cfg, user)
    shares = tuple(n for n in roots if n != HOME)
    if (HOME not in roots and not shares) or (root == HOME and (HOME not in roots or owner != user["id"])):
        return None
    if root is not None and root != HOME and root not in shares:
        return None
    return repo.Scope(user_id=user["id"], home=HOME in roots, shares=shares, root=root, owner_id=owner)


def visible(conn: Connection, cfg: dict, user, folder: str = "", *, query: str = "", sort: str = "name",
            descending: bool = False, limit: int = BATCH, offset: int = 0) -> list[dict]:
    """Un trozo de lo que la persona ve en la papelera, listo para la página (:func:`describe`): carpetas primero y
    por ``sort`` (``repo.SORTS``); ``query`` busca en el nombre sin mirar acentos ni mayúsculas."""
    found = scope(cfg, user, folder)
    if found is None:
        return []
    rows = repo.page(conn, found, query=fold(query) if query else "", sort=sort, descending=descending,
                     limit=limit, offset=offset)
    return [describe(cfg, row, user) for row in rows]


def folders(conn: Connection, cfg: dict, user) -> list[dict]:
    """Las carpetas de StorageWeb con algo que la persona ve en la papelera: ``key`` (para ``folder``), ``label``,
    ``count``, ``size``, ``partial`` y ``percent`` (cuánto de su límite ocupa la papelera de esa carpeta; ``None``
    sin límite, y en las compartidas para quien no es administrador: sería lo que borran los demás). Sin tocar el
    almacenamiento (:func:`_cheap_limit`)."""
    found = scope(cfg, user)
    if found is None:
        return []
    by_folder: dict[tuple, list] = {}
    for place in repo.places(conn):
        by_folder.setdefault((place["root"], place["owner_id"] if place["root"] == HOME else None), []).append(place)
    out = []
    for row in repo.folders(conn, found):
        owner_id = row["owner_id"] if row["root"] == HOME else None
        percent = None
        # Lo de todos: en una compartida, solo para un administrador (si no, dejaría ver cuánto borran los demás)
        places = by_folder.get((row["root"], owner_id), []) if row["root"] == HOME or is_admin(user) else []
        for place in places:
            limit = _cheap_limit(conn, cfg, place)
            if limit:
                percent = max(percent or 0, min(round(int(place["size"] or 0) * 100 / limit), 100))
        key = f"home:{owner_id}" if row["root"] == HOME else row["root"]
        out.append({"key": key, "label": folder_label(cfg, row, user), "count": int(row["items"] or 0),
                    "size": int(row["size"] or 0), "partial": int(row["partial"] or 0), "percent": percent})
    return sorted(out, key=lambda f: f["label"].lower())


def each_visible(conn: Connection, cfg: dict, user_of, folder: str = ""):
    """Todo lo que ve la persona en la papelera (``folder``: de esa carpeta), por tandas y sin leerlo todo de golpe
    (vaciar). ``user_of()`` da su cuenta leída otra vez (o ``None``: ya no puede, se para) antes de cada tanda: lo que
    ve se calcula con ella, así un rol o un grupo quitado a mitad se nota en la tanda siguiente."""
    last = 0
    while True:
        user = user_of()
        found = scope(cfg, user, folder) if user is not None else None
        rows = repo.after_id(conn, found, last, BATCH) if found is not None else []
        if not rows:
            return
        yield from rows
        last = rows[-1]["id"]


def describe(cfg: dict, row, user=None) -> dict:
    """Una fila de la papelera para enseñarla: además, ``folder_label`` (de qué carpeta), ``where`` (la carpeta dentro
    de ella), ``expires`` (cuándo la limpieza la eliminará, si hay límite de días) y ``days_left``."""
    days = int(section(cfg).get("keep_days") or 0)
    expires = _plus_days(row["deleted_at"], days) if days else None
    return {**dict(row), "folder_label": folder_label(cfg, row, user), "where": backends.parent_rel(row["rel"]),
            "expires": expires, "days_left": _days_until(expires) if expires else None,
            "ext": kind_of(row["name"], bool(row["is_dir"]))}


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


def kind_of(name: str, is_dir: bool) -> str:
    """El tipo para la columna Tipo: ``""`` en una carpeta (la plantilla dice «Carpeta») o la extensión en mayúsculas
    («PDF»), como el explorador; ``""`` también sin extensión o con una muy larga."""
    if is_dir:
        return ""
    from pathlib import PurePosixPath  # noqa: PLC0415
    ext = PurePosixPath(name).suffix.lstrip(".").upper()
    return ext if len(ext) <= 8 else ""


def _days_until(iso: str) -> int:
    """Días enteros que faltan hasta ``iso`` (0 = hoy o ya pasó)."""
    from datetime import datetime  # noqa: PLC0415
    from ..clock import utcnow  # noqa: PLC0415
    try:
        return max((datetime.fromisoformat(iso) - utcnow()).days, 0)
    except ValueError:
        return 0


def folder_label(cfg: dict, row, user=None) -> str:
    """De qué carpeta es: «Mi carpeta», «Carpeta personal de ana» (para un administrador) o la compartida."""
    if row["root"] == HOME:
        if user is not None and row["owner_id"] == user["id"]:
            return _("My folder")
        return _("Personal folder of %(name)s", name=row["owner"] or "?")
    share = next((s for s in cfg["storage"]["shares"] if s["name"] == row["root"]), None)
    return share["label"] if share else row["root"]


def _plus_days(iso: str, days: int) -> str:
    from datetime import datetime, timedelta  # noqa: PLC0415
    from ..clock import iso as to_iso  # noqa: PLC0415
    try:
        return to_iso(datetime.fromisoformat(iso) + timedelta(days=days))
    except ValueError:
        return iso


def find(conn: Connection, cfg: dict, user, uid: str):
    """La fila ``uid`` de la papelera si la persona la ve; ``None`` si no (o ya no está en la papelera)."""
    row = repo.get_by_uid(conn, str(uid or ""))
    if row is None or row["state"] != repo.TRASH or not can_see(cfg, user):
        return None
    if is_admin(user):
        return row
    roots = _user_roots(cfg, user)
    if row["root"] == HOME:
        return row if HOME in roots and row["owner_id"] == user["id"] else None
    return row if row["root"] in roots and row["deleted_by_id"] == user["id"] else None


def place_root(conn: Connection, cfg: dict, row) -> dict:
    """La carpeta de StorageWeb donde está ``row`` de verdad (su ubicación y su ruta al borrarlo), con la cuota y el
    «solo lectura» de ahora si sigue siendo la misma carpeta."""
    extra = {"read_only": False, "quota_mb": 0}
    if row["root"] == HOME:
        owner = users_repo.get_by_id(conn, row["owner_id"]) if row["owner_id"] else None
        extra["owner"] = owner if owner is not None else {"id": row["owner_id"], "username": row["owner"]}
        if owner is not None and storage.home_path_for(owner, cfg) == row["base"] and \
                (cfg["storage"].get("home_location") or "") == row["location"]:
            extra["quota_mb"] = storage.home_quota_mb(owner, cfg)
    else:
        share = next((s for s in cfg["storage"]["shares"] if s["name"] == row["root"]), None)
        if share is not None and share["path"] == row["base"] and (share.get("location") or "") == row["location"]:
            extra.update(read_only=share["read_only"], quota_mb=share.get("quota_mb", 0), trash=share.get("trash", True))
    return storage.make_root(cfg, row["root"], folder_label(cfg, row), row["location"], row["base"], **extra)


# --------------------------------------------------------------------------- restaurar, eliminar, vaciar

KEEP, REPLACE = "keep", "replace"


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
    root = roots.get(row["root"])
    return root is not None and "download" in effective_for_root(permissions_for(user, cfg), root)


def download_target(conn: Connection, cfg: dict, row, sub: str = "") -> tuple[dict, str]:
    """``(carpeta, ruta)`` para descargar ``row`` (o ``sub``, algo de dentro) sin restaurarlo: una carpeta de
    StorageWeb de solo lectura que empieza en su ``.sw-trash/<folder>`` (así lo de dentro no es «interno» y el ZIP no
    lo salta) y la ruta dentro de ella. :class:`TrashError` si la ruta no vale."""
    sub = clean_sub(cfg, row, sub)
    place = place_root(conn, cfg, row)
    base = str(_base(place)).rstrip("/\\")
    root = storage.make_root(cfg, place["name"], row["name"], place.get("location") or "",
                             f"{base}/{TRASH_DIR}/{row['folder'] or row['uid']}", read_only=True, quota_mb=0)
    return root, backends.join_rel(row["name"], sub) if sub else row["name"]


def _inner(row, sub: str = "") -> str:
    """Dónde está en ``.sw-trash`` lo borrado (``sub``: algo de dentro)."""
    return backends.join_rel(_in_trash(row), sub) if sub else _in_trash(row)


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
        if not backends.is_safe_name(entry.name) or internal_name(entry.name):
            continue
        inside = backends.join_rel(sub, entry.name)
        if storage.is_hidden(cfg, backends.join_rel(row["rel"], inside), entry.is_dir):
            continue
        entries.append({"name": entry.name, "is_dir": entry.is_dir, "size": 0 if entry.is_dir else entry.size,
                        "mtime": entry.mtime, "sub": inside, "ext": kind_of(entry.name, entry.is_dir)})
    return sorted(entries, key=lambda e: (not e["is_dir"], e["name"].lower()))


def restore(conn: Connection, cfg: dict, user, row, mode: str | None = None, ip: str | None = None,
            sub: str = "") -> tuple[dict, str]:
    """Devuelve ``row`` a su sitio (``sub``: solo algo de dentro, que vuelve a donde estaba dentro de su carpeta) y
    da ``(carpeta de StorageWeb, ruta)``. Si ya hay algo con ese nombre: :class:`TrashConflict` sin ``mode``; ``keep``
    lo restaura con otro nombre y ``replace`` manda lo que hay a la papelera. :class:`TrashError` si no se puede (solo
    lectura, cuota, la carpeta de encima es un archivo…)."""
    sub = clean_sub(cfg, row, sub)
    root = place_root(conn, cfg, row)
    if root.get("read_only"):
        raise TrashError(_("This folder is read-only."))
    backend = root["backend"]
    source = _inner(row, sub)
    name = backends.name_of(source)
    try:
        if backend.stat(source) is None:
            if not sub:
                repo.mark_purged(conn, row["id"], "system", "missing")
            raise TrashError(_("«%(name)s» is no longer in the trash.", name=name))
        target = backends.join_rel(row["rel"], sub) if sub else row["rel"]
        if storage.is_hidden(cfg, target):
            raise TrashError(_("«%(name)s» is not allowed here.", name=name))
        existing = backend.stat(target)
        if existing is not None:
            if mode == KEEP:
                target = _restored_name(backend, target)
            elif mode == REPLACE:
                discard(conn, cfg, root, target, user, via="restore")
            else:
                raise TrashConflict(_("There is already an item called «%(name)s» there.", name=name), name)
        size, complete = (int(row["size"] or 0), bool(row["size_complete"])) if not sub else \
            quota.measure(backend, source)
        _make_parents(backend, backends.parent_rel(target))
        if not counts_quota(cfg):
            quota.check(root, cfg, size)
        backend.move(source, target)
        if not sub:
            _remove_quietly(backend, _folder(row))
    except quota.QuotaExceeded as exc:
        raise TrashError(exc.message) from exc
    except backends.BackendError as exc:
        raise TrashError(exc.message) from exc
    except OSError as exc:
        raise TrashError(backends.error_text(exc)) from exc
    if sub:
        # Lo demás sigue en la papelera: su carpeta, un poco más pequeña
        repo.unstash_favorites(conn, row["id"], target, sub=sub)
        repo.shrink(conn, row["id"], size)
    else:
        repo.unstash_favorites(conn, row["id"], target)
        repo.delete(conn, row["id"])
    if not counts_quota(cfg):
        _account(root, size, complete)
    original = backends.join_rel(row["rel"], sub) if sub else row["rel"]
    audit.log(conn, "trash_restored", f"{row['root']}:/{target}", username=user["username"], ip=ip,
              detail=original if target != original else None)
    return root, target


def restore_to(conn: Connection, cfg: dict, user, row, dst_root: dict, dst_dir: str, sub: str = "",
               ip: str | None = None) -> str:
    """«Restaurar en otra carpeta…»: devuelve ``row`` (o ``sub``, algo de dentro) a la carpeta ``dst_dir`` de
    ``dst_root`` (cualquiera de las de la persona; los permisos de subir allí los comprueba quien llama). Si ya hay
    algo con ese nombre, se restaura con otro («nombre (restaurado).ext»): aquí no se reemplaza nada. Devuelve la
    ruta nueva; :class:`TrashError` si no se puede."""
    sub = clean_sub(cfg, row, sub)
    place = place_root(conn, cfg, row)
    source = _inner(row, sub)
    name = backends.name_of(source)
    src_backend, dst_backend = place["backend"], dst_root["backend"]
    same = _base(place) == _base(dst_root) and (place.get("location") or "") == (dst_root.get("location") or "")
    try:
        dst_dir = backends.clean_rel(dst_dir)
        if storage.is_hidden(cfg, dst_dir) or not dst_backend.is_dir(dst_dir):
            raise TrashError(_("The destination folder does not exist."))
        if src_backend.stat(source) is None:
            raise TrashError(_("«%(name)s» is no longer in the trash.", name=name))
        target = backends.join_rel(dst_dir, name)
        if storage.is_hidden(cfg, target):
            raise TrashError(_("«%(name)s» is not allowed here.", name=name))
        if dst_backend.stat(target) is not None:
            target = _restored_name(dst_backend, target)
        size, complete = (int(row["size"] or 0), bool(row["size_complete"])) if not sub else \
            quota.measure(src_backend, source)
        if not counts_quota(cfg) or not same:
            quota.check(dst_root, cfg, size)
        if same:
            src_backend.move(source, target)
        else:
            backends.copy_between(src_backend, source, dst_backend, target)   # a otra carpeta: copiar y quitar de aquí
            src_backend.delete(source)
        if not sub:
            _remove_quietly(src_backend, _folder(row))
    except quota.QuotaExceeded as exc:
        raise TrashError(exc.message) from exc
    except PathError as exc:
        raise TrashError(_("Invalid path: %(path)s", path=dst_dir)) from exc
    except backends.BackendError as exc:
        raise TrashError(exc.message) from exc
    except OSError as exc:
        raise TrashError(backends.error_text(exc)) from exc
    if sub:
        repo.unstash_favorites(conn, row["id"], target, sub=sub, root=dst_root["name"])
        repo.shrink(conn, row["id"], size)
    else:
        repo.unstash_favorites(conn, row["id"], target, root=dst_root["name"])
        repo.delete(conn, row["id"])
    if not counts_quota(cfg) or not same:
        _account(dst_root, size, complete)
    if counts_quota(cfg) and not same:
        _account(place, -size, complete)
    original = backends.join_rel(row["rel"], sub) if sub else row["rel"]
    audit.log(conn, "trash_restored", f"{dst_root['name']}:/{target}", username=user["username"], ip=ip,
              detail=f"{row['root']}:/{original}")
    return target


def restored_label(name: str, n: int = 1) -> str:
    """El nombre con el que se restaura algo si ya hay otro igual: «informe (restaurado).pdf», «informe (restaurado
    2).pdf»… (sin extensión, al final: «.config (restaurado)»)."""
    from pathlib import PurePosixPath  # noqa: PLC0415
    path = PurePosixPath(name)
    stem, suffix = (path.stem, path.suffix) if path.suffix and path.stem else (name, "")
    label = _("restored") if n == 1 else f"{_('restored')} {n}"
    return f"{stem} ({label}){suffix}"


def _restored_name(backend, rel: str) -> str:
    """Una ruta libre junto a ``rel`` con :func:`restored_label`."""
    folder, name = backends.parent_rel(rel), backends.name_of(rel)
    for n in range(1, 1000):
        candidate = backends.join_rel(folder, restored_label(name, n))
        if backend.stat(candidate) is None:
            return candidate
    raise TrashError(_("There is already an item called «%(name)s» there.", name=name))


def _make_parents(backend, rel: str) -> None:
    """Las carpetas de ``rel`` que falten (se borraron después); un archivo donde iba una carpeta, error."""
    done = ""
    for part in [p for p in rel.split("/") if p]:
        done = backends.join_rel(done, part)
        entry = backend.stat(done)
        if entry is None:
            backend.mkdir(done)
        elif not entry.is_dir:
            raise TrashError(_("«%(name)s» is a file now: the item cannot go back inside it.", name=part))


def purge(conn: Connection, cfg: dict, row, by: str, reason: str = "user", root: dict | None = None,
          ip: str | None = None, sub: str = "", log: bool = True) -> None:
    """Elimina ``row`` para siempre (de su ``.sw-trash`` y de la papelera); ``sub``: solo algo de dentro (lo demás
    sigue en la papelera). :class:`TrashError` si el almacenamiento falla (queda en la papelera). ``log=False``: sin
    una entrada de auditoría por elemento (vaciar y la limpieza apuntan una con cuántos)."""
    sub = clean_sub(cfg, row, sub)
    root = root or place_root(conn, cfg, row)
    backend = root["backend"]
    target = _inner(row, sub) if sub else _folder(row)
    size, complete = int(row["size"] or 0), bool(row["size_complete"])
    try:
        if sub:
            if backend.stat(target) is None:
                raise TrashError(_("«%(name)s» is no longer in the trash.", name=backends.name_of(sub)))
            size, complete = quota.measure(backend, target)
        if backend.stat(target) is not None:
            backend.delete(target)
    except backends.BackendError as exc:
        raise TrashError(exc.message) from exc
    except OSError as exc:
        raise TrashError(backends.error_text(exc)) from exc
    if sub:
        repo.drop_favorites(conn, row["id"], sub)
        repo.shrink(conn, row["id"], size)
    else:
        repo.mark_purged(conn, row["id"], by, reason)
    if counts_quota(cfg):
        _account(root, -size, complete)
    if log:
        rel = backends.join_rel(row["rel"], sub) if sub else row["rel"]
        audit.log(conn, "trash_purged", f"{row['root']}:/{rel}", username=by, ip=ip, detail=reason)


def roots_cache(conn: Connection, cfg: dict):
    """``root_of(row)``: :func:`place_root` de cada sitio una sola vez (vaciar y la limpieza, con muchos elementos)."""
    cache: dict[tuple[str, str], dict] = {}

    def root_of(row) -> dict:
        key = (row["location"] or "", row["base"])
        if key not in cache:
            cache[key] = place_root(conn, cfg, row)
        return cache[key]
    return root_of


# --------------------------------------------------------------------------- límites y limpieza

MB = 1024 * 1024


def size_limit(cfg: dict, root: dict) -> int:
    """Bytes que puede ocupar la papelera de ``root`` (0 = sin límite): lo menor de ``trash.max_mb`` y
    ``trash.max_percent`` (de su cuota; sin cuota, del tamaño de su almacenamiento si se sabe)."""
    opts = section(cfg)
    limits = []
    if int(opts.get("max_mb") or 0):
        limits.append(int(opts["max_mb"]) * MB)
    percent = int(opts.get("max_percent") or 0)
    if percent:
        base = quota.limit_bytes(root)
        if not base:
            try:
                space = root["backend"].space("") or {}
            except Exception:  # noqa: BLE001 (sin saberlo, ese límite no se aplica)
                space = {}
            base = 0 if space.get("unlimited") else int(space.get("total") or 0)
        if base:
            limits.append(base * percent // 100)
    return min(limits) if limits else 0


def _enforce_size(conn: Connection, cfg: dict, root: dict, seconds: float | None = None) -> int:
    """Mientras la papelera de ``root`` pase de su límite, elimina lo más antiguo (por tandas; ``seconds``: como
    mucho, lo demás en la siguiente). Lo que ocupa, de ``trash_places`` (sin recorrer). Devuelve cuántos."""
    limit = size_limit(cfg, root)
    if not limit:
        return 0
    location, base = root.get("location") or "", _base(root)
    place = repo.place(conn, location, base)
    total = int(place["size"] or 0) if place else 0
    deadline = _deadline(seconds)
    removed, after = 0, None
    while total > limit and not _late(deadline):
        batch = repo.oldest(conn, location, base, after)
        if not batch:
            break
        for item in batch:
            if total <= limit or _late(deadline):
                break
            after = (item["deleted_at"], item["id"])
            try:
                purge(conn, cfg, item, "system", "size", root=root, log=False)
            except TrashError:
                _log.warning("Could not purge %s from the trash", item["uid"], exc_info=True)
                continue
            total -= int(item["size"] or 0)
            removed += 1
    return removed





def summary(conn: Connection, cfg: dict) -> list[dict]:
    """Cada carpeta con algo en la papelera (para *Sistema → Papelera*): ``label``, ``count``, ``size``, ``oldest``,
    ``limit`` (bytes, 0 = sin límite) y ``percent`` del límite."""
    rows = []
    for place in repo.places(conn):
        limit = size_limit(cfg, place_root(conn, cfg, place))
        size = int(place["size"] or 0)
        rows.append({"label": folder_label(cfg, place), "count": place["items"], "size": size, "oldest": place["oldest"],
                     "partial": int(place["partial"] or 0), "limit": limit,
                     "percent": round(size * 100 / limit) if limit else None})
    return rows


def overview(conn: Connection, cfg: dict) -> dict:
    """Para el Resumen de la administración, de los totales de cada sitio (sin recorrer nada ni tocar el
    almacenamiento): ``count``, ``size``, ``partial`` (alguno sin terminar de medir: «al menos»), ``folders`` (con
    algo), ``near`` (las que pasan de :data:`NEAR_LIMIT`) y ``enabled``."""
    places = repo.places(conn)
    near = 0
    for place in places:
        limit = _cheap_limit(conn, cfg, place)
        if limit and int(place["size"] or 0) * 100 >= limit * NEAR_LIMIT:
            near += 1
    return {"count": sum(int(p["items"] or 0) for p in places), "size": sum(int(p["size"] or 0) for p in places),
            "partial": sum(int(p["partial"] or 0) for p in places), "folders": len(places), "near": near,
            "enabled": bool(section(cfg).get("enabled", True))}


NEAR_LIMIT = 90       # % de su límite desde el que se avisa en el Resumen


def _cheap_limit(conn: Connection, cfg: dict, place) -> int:
    """El límite de la papelera de un sitio sin tocar su almacenamiento (los avisos se calculan en cada página de la
    administración): en una ubicación remota, solo ``max_mb`` y el % de la cuota (no el del tamaño, que habría que
    preguntar); en el disco, :func:`size_limit` (medir el disco es inmediato)."""
    if not place["location"]:
        return size_limit(cfg, place_root(conn, cfg, place))
    opts = section(cfg)
    limits = [int(opts["max_mb"]) * MB] if int(opts.get("max_mb") or 0) else []
    percent = int(opts.get("max_percent") or 0)
    if percent:
        if place["root"] == HOME:
            owner = users_repo.get_by_id(conn, place["owner_id"]) if place["owner_id"] else None
            quota_mb = storage.home_quota_mb(owner, cfg) if owner is not None else 0
        else:
            share = next((s for s in cfg["storage"]["shares"] if s["name"] == place["root"]), None)
            quota_mb = int(share.get("quota_mb") or 0) if share else 0
        if quota_mb:
            limits.append(quota_mb * MB * percent // 100)
    return min(limits) if limits else 0


@alerts.source("trash", order=72)
def _near_limit(ctx) -> list[dict]:
    """Una papelera que pasa del 90 % de su límite: la limpieza va a empezar a eliminar lo más antiguo."""
    opts = ctx.cfg.get("trash") or {}
    if not (opts.get("max_mb") or opts.get("max_percent")) or not ctx.cfg.get("database"):
        return []
    from ..db.connection import connect  # noqa: PLC0415
    import sqlite3  # noqa: PLC0415
    try:
        conn = connect(ctx.cfg["database"])
        try:
            near = []
            for place in repo.places(conn):
                limit = _cheap_limit(conn, ctx.cfg, place)
                if limit and int(place["size"] or 0) * 100 >= limit * NEAR_LIMIT:
                    near.append(folder_label(ctx.cfg, place))
        finally:
            conn.close()
    except (sqlite3.Error, backends.BackendError, OSError):
        return []
    if not near:
        return []
    return [alerts.alert("warn", "trash_near_limit",
                         ngettext("The trash of %(num)s folder is almost full", "The trash of %(num)s folders is almost full",
                                  len(near)),
                         _("When it passes its limit, the cleanup deletes the oldest for good: %(names)s.",
                           names=", ".join(sorted(near))), "trash", _("See the trash"))]


def cleanup(conn: Connection, cfg: dict, seconds: float | None = None) -> dict:
    """Lo que hace la tarea ``trash_cleanup``: por días y por tamaño, por tandas (``seconds``: como mucho; lo que
    quede, en la siguiente). Una sola entrada de auditoría con cuántos (la tarea). Devuelve ``{"days": n, "size": n}``."""
    found = {"days": 0, "size": 0}
    deadline = _deadline(seconds)
    root_of = roots_cache(conn, cfg)
    days = int(section(cfg).get("keep_days") or 0)
    if days:
        before, after = iso_ago(days=days), None
        while not _late(deadline):
            batch = repo.older_than(conn, before, after)
            if not batch:
                break
            for item in batch:
                if _late(deadline):
                    break
                after = (item["deleted_at"], item["id"])
                try:
                    purge(conn, cfg, item, "system", "days", root=root_of(item), log=False)
                    found["days"] += 1
                except TrashError:
                    _log.warning("Could not purge %s from the trash", item["uid"], exc_info=True)
    if section(cfg).get("max_mb") or section(cfg).get("max_percent"):
        for place in repo.places(conn):
            if _late(deadline):
                break
            left = deadline - time.monotonic() if deadline is not None else None
            found["size"] += _enforce_size(conn, cfg, place_root(conn, cfg, place), seconds=left)
    return found


@maintenance.task("trash_cleanup", every=lambda cfg: 1, order=78)
def _cleanup_task(conn: Connection, cfg: dict) -> None:
    found = cleanup(conn, cfg, seconds=TASK_SECONDS)
    if any(found.values()):
        audit.log(conn, "trash_cleaned", username="system", detail=f"days={found['days']} size={found['size']}")


# --------------------------------------------------------------------------- comprobar que todo está

def _known_roots(conn: Connection, cfg: dict) -> list[dict]:
    """Los sitios donde puede haber papelera: los de la tabla, las compartidas y las carpetas personales."""
    seen: dict[tuple[str, str], dict] = {}

    def add(root: dict) -> None:
        seen.setdefault((root.get("location") or "", _base(root)), root)

    for place in repo.places(conn):
        add(place_root(conn, cfg, place))
    for share in cfg["storage"]["shares"]:
        add(storage.make_root(cfg, share["name"], share["label"], share.get("location", ""), share["path"],
                              read_only=share["read_only"], quota_mb=share.get("quota_mb", 0)))
    home_location = cfg["storage"].get("home_location", "")
    for user in users_repo.list_all(conn):
        try:
            add({**storage.make_root(cfg, HOME, user["username"], home_location, storage.home_path_for(user, cfg)),
                 "owner": user})
        except (ValueError, KeyError):
            continue
    return list(seen.values())


def _place_key(root: dict) -> str:
    return f"{root.get('location') or ''}\x00{_base(root)}"


def check(conn: Connection, cfg: dict, seconds: float | None = None, start: tuple[str, str] | None = None) -> dict:
    """Lo que hace la tarea ``trash_check``: lo apuntado que ya no está sale de la papelera (``missing``) y lo que
    hay en ``.sw-trash/`` sin apuntar se recupera (``adopted``; si estaba eliminado, se termina de borrar:
    ``leftover``). Un almacenamiento que no responde o una carpeta que no está no se tocan.

    Va sitio a sitio y trozo a trozo de ``.sw-trash`` (los dos primeros caracteres del uid: una carpeta y un trozo de
    la base de datos por el índice, nunca todo de golpe). ``seconds``: como mucho; ``found["cursor"]`` dice por dónde
    seguir (``start`` en la siguiente), ``None`` = vuelta terminada. En el disco se mira además que dentro siga lo
    borrado; en un almacenamiento remoto basta con su carpeta (una petición por elemento sería demasiado)."""
    found = {"missing": 0, "adopted": 0, "leftover": 0, "cursor": None}
    deadline = _deadline(seconds)
    for root in sorted(_known_roots(conn, cfg), key=_place_key):
        key = _place_key(root)
        if start and key < start[0]:
            continue
        backend = root["backend"]
        location, base = root.get("location") or "", _base(root)
        try:
            if not backend.root_exists():
                continue                    # desmontada, sin conexión…: mejor no concluir nada
            top = backend.listdir(TRASH_DIR) if backend.is_dir(TRASH_DIR) else []
            local = backend.local_path("") is not None
        except (backends.BackendError, OSError):
            continue
        names = {e.name for e in top if e.is_dir}
        if not names and not repo.has_rows(conn, location, base):
            continue                        # nada apuntado ni nada en el disco
        for prefix in PREFIXES:
            if start and key == start[0] and prefix < start[1]:
                continue
            if _late(deadline):
                found["cursor"] = (key, prefix)
                return found
            try:
                _check_part(conn, root, prefix, names, local, found)
            except (backends.BackendError, OSError, sqlite3.IntegrityError):
                _log.warning("Could not check the trash of %s", root.get("where"), exc_info=True)
    days = int((cfg.get("maintenance") or {}).get("audit_retention_days") or 0)
    if days:
        repo.purge_history(conn, iso_ago(days=days))
    return found


def _check_part(conn: Connection, root: dict, prefix: str, names: set[str], local: bool, found: dict) -> None:
    """Un trozo de :func:`check`: lo apuntado con uid ``prefix…`` frente a ``.sw-trash/<prefix>/`` y lo de antes de
    repartirlo (``.sw-trash/<uid>``, en ``names``: lo de primer nivel, que ya no se crea).

    Contra los borrados y restauraciones que pasan a la vez: primero las filas y después el disco (borrar mueve y
    luego apunta: una fila leída antes tiene ya su carpeta), cada caso se vuelve a mirar justo antes de decidir, lo
    recién llegado no se adopta (:data:`ADOPT_AFTER`) y lo que se dio por desaparecido y vuelve a estar se recupera
    (nunca se borra)."""
    backend = root["backend"]
    location, base = root.get("location") or "", _base(root)
    known = {row["uid"]: row for row in repo.uid_range(conn, location, base, prefix)}
    present = {n: None for n in names if _UID.match(n) and n.startswith(prefix)}      # lo de antes: «<uid>»
    shard = backends.join_rel(TRASH_DIR, prefix)
    if (prefix in names or known) and _SHARD.match(prefix) and backend.is_dir(shard):
        for e in backend.listdir(shard):
            if e.is_dir and _UID.match(e.name) and e.name.startswith(prefix):
                present[f"{prefix}/{e.name}"] = e.mtime
    for row in known.values():
        if row["state"] != repo.TRASH:
            continue
        there = (row["folder"] or row["uid"]) in present
        if not there or (local and backend.stat(_in_trash(row)) is None):
            _missing(conn, backend, row, local, found)
    for where, mtime in sorted(present.items()):
        uid = where.rsplit("/", 1)[-1]
        row = repo.get_by_uid(conn, uid)            # leída otra vez: un borrado que acaba de terminar
        try:
            if row is not None and row["state"] == repo.TRASH:
                continue
            if row is not None and row["purge_reason"] == "missing":
                repo.unpurge(conn, row["id"])          # se dio por desaparecido y está: vuelve a la papelera
                audit.log(conn, "trash_adopted", f"{row['root']}:/{row['rel']}", username="system", detail=uid)
                found["adopted"] += 1
            elif row is not None:              # se quedó a medias al eliminarlo
                backend.delete(backends.join_rel(TRASH_DIR, where))
                found["leftover"] += 1
            elif not _recent(mtime):
                found["adopted"] += _adopt(conn, root, where)
        except (backends.BackendError, OSError):
            _log.warning("Could not check %s in the trash", uid, exc_info=True)


def _missing(conn: Connection, backend, row, local: bool, found: dict) -> None:
    """``row`` no estaba al listar: se vuelve a mirar (fila y carpeta) y, si de verdad no está, sale de la papelera."""
    fresh = repo.get_by_uid(conn, row["uid"])
    if fresh is None or fresh["state"] != repo.TRASH:
        return                                  # restaurada o eliminada mientras tanto
    if backend.stat(_folder(fresh)) is not None and (not local or backend.stat(_in_trash(fresh)) is not None):
        return
    repo.mark_purged(conn, fresh["id"], "system", "missing")
    audit.log(conn, "trash_missing", f"{fresh['root']}:/{fresh['rel']}", username="system", detail=fresh["uid"])
    found["missing"] += 1


def _recent(mtime) -> bool:
    """Si algo de ``.sw-trash`` se tocó hace menos de :data:`ADOPT_AFTER` (``mtime`` en segundos o ``datetime``)."""
    if mtime is None:
        return False
    stamp = mtime.timestamp() if hasattr(mtime, "timestamp") else float(mtime)
    return time.time() - stamp < ADOPT_AFTER


def _adopt(conn: Connection, root: dict, where: str) -> int:
    """Una carpeta ``.sw-trash/<where>`` (``ab/<uid>`` o, lo de antes, ``<uid>``) sin fila: si tiene dentro
    exactamente lo borrado y nada se tocó hace poco (un borrado a medias), vuelve a la papelera (como borrado ahora,
    en la raíz de la carpeta: no se sabe de dónde era)."""
    backend = root["backend"]
    uid = where.rsplit("/", 1)[-1]
    children = [e for e in backend.listdir(backends.join_rel(TRASH_DIR, where)) if backends.is_safe_name(e.name)]
    if len(children) != 1 or _recent(children[0].mtime):
        return 0
    child = children[0]
    owner = root.get("owner")
    size, complete = quota.measure(backend, backends.join_rel(TRASH_DIR, where, child.name), seconds=MEASURE_SECONDS)
    try:
        repo.create(conn, uid=uid, root=root["name"], owner_id=owner["id"] if owner else None,
                    owner=owner["username"] if owner else None, location=root.get("location") or "", base=_base(root),
                    rel=child.name, name=child.name, is_dir=child.is_dir, size=size, deleted_by=None,
                    deleted_by_id=None, via="check", folder=where, ext=kind_of(child.name, child.is_dir),
                    fold=fold(child.name), size_complete=complete)
    except sqlite3.IntegrityError:
        conn.rollback()
        return 0                                # lo acaba de apuntar su borrado
    audit.log(conn, "trash_adopted", f"{root['name']}:/{child.name}", username="system", detail=uid)
    return 1


@maintenance.task("trash_check", every=lambda cfg: 1, order=79)
def _check_task(conn: Connection, cfg: dict) -> None:
    """Cada hora una pasada de :data:`TASK_SECONDS`, siguiendo donde se quedó la anterior, hasta completar la vuelta;
    luego, la siguiente vuelta a las :data:`CHECK_HOURS` horas."""
    progress = maintenance.state(conn).get(CHECK_STATE) or {}
    cursor = progress.get("cursor")
    if not cursor and progress.get("done") and progress["done"] >= iso_ago(hours=CHECK_HOURS):
        return
    found = check(conn, cfg, seconds=TASK_SECONDS, start=tuple(cursor) if cursor else None)
    maintenance.put_state(conn, CHECK_STATE, {"cursor": found["cursor"],
                                              "done": progress.get("done") if found["cursor"] else now_iso()})


# --------------------------------------------------------------------------- terminar de medir

def measure_pending(conn: Connection, cfg: dict, seconds: float | None = None, after: int = 0) -> tuple[int, int]:
    """Lo que hace la tarea ``trash_measure``: terminar de medir lo borrado que al borrarlo no dio tiempo, desde el id
    ``after`` (cada pasada sigue donde se quedó: lo que no se puede medir no atasca lo demás). Cada uno como mucho lo
    que le quede a la pasada (sin ``seconds``, :data:`MEASURE_TASK_SECONDS`); si ni así, se queda la medida mayor,
    todavía «al menos». Devuelve ``(cuántos se midieron, el último id visto: 0 = vuelta terminada)``."""
    deadline = _deadline(seconds)
    done, last = 0, after
    root_of = roots_cache(conn, cfg)
    rows = repo.unmeasured(conn, after=after)
    for row in rows:
        if _late(deadline):
            return done, last
        last = row["id"]
        root = root_of(row)
        budget = MEASURE_TASK_SECONDS if deadline is None else max(deadline - time.monotonic(), 1.0)
        try:
            size, complete = quota.measure(root["backend"], _in_trash(row), seconds=min(budget, MEASURE_TASK_SECONDS),
                                           max_entries=None)
        except (backends.BackendError, OSError):
            continue
        repo.set_size(conn, row["id"], max(size, int(row["size"] or 0)), complete)
        if not counts_quota(cfg):
            quota.invalidate(root)          # se liberó más de lo que se apuntó al borrar
        done += 1
    return done, (last if len(rows) == repo.UNMEASURED_BATCH else 0)


@maintenance.task("trash_measure", every=lambda cfg: 1, order=80)
def _measure_task(conn: Connection, cfg: dict) -> None:
    after = int((maintenance.state(conn).get(MEASURE_STATE) or {}).get("after") or 0)
    _done, last = measure_pending(conn, cfg, seconds=TASK_SECONDS, after=after)
    maintenance.put_state(conn, MEASURE_STATE, {"after": last})


# --------------------------------------------------------------------------- «Recientes»

def recent_states(conn: Connection, cfg: dict, user, items: list[dict]) -> list[dict]:
    """Los de «Recientes» con lo que pasó después: borrado y en la papelera, ``trash`` = su uid (``can_restore`` si
    la persona la ve); eliminado para siempre, fuera de la lista. Lo que se volvió a crear después, tal cual."""
    out = []
    roots: dict[str, dict] | None = None
    for item in items:
        owner_id = user["id"] if item["root"] == HOME else None
        row = repo.covering(conn, item["root"], owner_id, item["rel"])
        if row is None or row["deleted_at"] < item["ts"]:
            out.append(item)
            continue
        # Las fechas van al segundo: si ahora hay algo en su sitio, es uno nuevo (se creó después)
        if roots is None:
            roots = {r["name"]: r for r in storage.available_roots(user, cfg)}
        try:
            again = item["root"] in roots and roots[item["root"]]["backend"].stat(item["rel"]) is not None
        except (backends.BackendError, OSError):
            again = False
        if again:
            out.append(item)
            continue
        if row["state"] == repo.PURGED:
            continue
        # trash_name: lo que se restaura (la carpeta entera si se borró la carpeta que lo tenía)
        out.append({**item, "trash": row["uid"], "trash_name": row["name"],
                    "can_restore": find(conn, cfg, user, row["uid"]) is not None})
    return out
