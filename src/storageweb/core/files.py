"""Operaciones sobre varios archivos: mover y copiar, descargar como ZIP y buscar por nombre.

Funcionan sobre cualquier almacenamiento (disco, S3, SMB…) a través de los backends de cada carpeta, y
respetan lo oculto para todos (``storage.hidden``). Los permisos los comprueba quien llama (la web).
"""
from __future__ import annotations

import json
import time
import zipfile
from collections import deque
from dataclasses import dataclass
from typing import Iterator

from .. import changes, patterns
from . import audit
from ..clock import now_iso
from ..text import fold, sha256_hex
from ..i18n import _, _l, format_size
from . import backends, favorites, links, people, quota, recent, storage
from ..settings.defaults import BROWSE_COLUMN_KEYS, BROWSE_WIDTH_RANGE
from ..settings.errors import UserError
from .security import UPLOAD_TMP_PREFIX, PathError, safe_filename

CHUNK = 1024 * 1024


class FilesError(Exception):
    """Algo que no se puede hacer con un elemento concreto (el mensaje es para el usuario)."""


# --------------------------------------------------------------------------- lo que va por ruta

def path_moved(conn, user, src_root: str, rel: str, dst_root: str, new_rel: str) -> None:
    """Algo se movió o se renombró (web o WebDAV): los favoritos, los enlaces para compartir y «Recientes» que lo
    señalaban (también lo de dentro) lo siguen."""
    favorites.moved(conn, user, src_root, rel, dst_root, new_rel)
    links.moved(conn, user, src_root, rel, dst_root, new_rel)
    recent.moved(conn, user, src_root, rel, dst_root, new_rel)


def leave_shortcut(conn, cfg: dict, user, root: dict, rel: str, target: dict, target_rel: str) -> str | None:
    """En el sitio de ``rel`` (que se acaba de quitar), un acceso directo de Windows (``<nombre>.url``) que abre en
    StorageWeb la carpeta de ``target_rel`` con él elegido: «Quedarme con una» de los duplicados. Necesita la dirección
    pública (``network.public_url``) y poder subir ahí (y su cuota); si no, no se deja nada (``None``)."""
    from urllib.parse import quote, urlencode  # noqa: PLC0415
    from .permissions import effective_for_root, permissions_for  # noqa: PLC0415
    base = str(cfg.get("network", {}).get("public_url") or "").rstrip("/")
    if not base or "upload" not in effective_for_root(permissions_for(user, cfg), root):
        return None
    folder, name = backends.parent_rel(target_rel), backends.name_of(target_rel)
    url = f"{base}/f/{quote(target['name'])}/{quote(folder)}?{urlencode({'focus': name})}"
    body = ("[InternetShortcut]" + chr(13) + chr(10) + f"URL={url}" + chr(13) + chr(10)).encode()
    backend, dir_rel = root["backend"], backends.parent_rel(rel)
    new_rel = backend.unique_rel(dir_rel, safe_filename(backends.name_of(rel) + ".url"))
    if storage.is_hidden(cfg, new_rel, False):
        return None
    try:
        quota.check(root, cfg, len(body))
    except quota.QuotaExceeded:
        return None
    staging = backend.staging_file(dir_rel)
    try:
        staging.write_bytes(body)
        backend.store(staging, new_rel)
    finally:
        staging.unlink(missing_ok=True)
    quota.record(root, len(body))
    audit.log(conn, "upload", f"{root['name']}:/{new_rel}", username=user["username"], detail="shortcut")
    return new_rel


def path_deleted(conn, user, root: str, rel: str) -> None:
    """Algo se eliminó para siempre: fuera sus favoritos, sus enlaces para compartir y de «Recientes» (también lo de
    dentro)."""
    favorites.deleted(conn, user, root, rel)
    links.deleted(conn, user, root, rel)
    recent.deleted(conn, user, root, rel)


# --------------------------------------------------------------------------- recibir un archivo subido

class UploadRefused(FilesError):
    """Un archivo subido que no se guarda. ``reason``: ``name`` (nombre no válido u oculto), ``too_large``,
    ``quota`` o ``write`` (error al escribir: la excepción original va en ``__cause__``); ``name``: el nombre
    limpio (o el recibido, si no valía); ``size``: lo que ocupa (0 si no se llegó a saber)."""

    def __init__(self, message: str, reason: str, name: str, size: int = 0):
        super().__init__(message)
        self.message, self.reason, self.name, self.size = message, reason, name, size


# Lo que cambia un archivo o crea una carpeta: «Subido por», «Editado por», «Creada por»
AUTHOR_ACTIONS = ("upload", "copy", "edit", "mkdir")


def facts(conn, user, root: dict, rels) -> dict[str, dict]:
    """Lo que StorageWeb sabe de cada ruta de ``rels`` en ``root`` (el explorador: los detalles y sus columnas
    opcionales), por ruta: ``added`` (la última subida o creación) y ``edited`` (la última edición), cada una
    ``{ts, username, user_uid, action}``; ``by`` (la más reciente de las dos), ``downloads`` (las descargas que guarda
    la auditoría), ``links`` (enlaces activos) y ``opened`` (cuándo la usó esta persona: Recientes). Cuatro
    consultas para todo el trozo. Lo puesto en el disco por otra vía no consta. La carpeta personal tiene el mismo
    objetivo (``home:/…``) para todos: ahí, solo cuenta lo de su dueño."""
    rels = list(rels)
    mine = storage.home_owner(user, root["name"]) is not None
    targets = {f"{root['name']}:/{rel}": rel for rel in rels}
    owner_uid = user["uid"] if mine else None
    out = {rel: {"added": None, "edited": None, "by": None, "downloads": 0, "links": 0, "opened": None} for rel in rels}
    for row in audit.last_on_targets(conn, targets, AUTHOR_ACTIONS, owner_uid):
        item = out[targets[row["target"]]]
        item["edited" if row["action"] == "edit" else "added"] = dict(row)
        if item["by"] is None or row["ts"] > item["by"]["ts"]:
            item["by"] = dict(row)
    for row in audit.count_on_targets(conn, targets, "download", owner_uid):
        out[targets[row["target"]]]["downloads"] = row["n"]
    for row in links.active_on(conn, root["name"], rels, now_iso(), user["id"] if mine else None):
        out[row["rel"]]["links"] = row["n"]
    for row in recent.times_of(conn, user["id"], root["name"], rels):
        out[row["rel"]]["opened"] = row["ts"]
    return out


# --------------------------------------------------------------------------- las columnas del explorador
@dataclass(frozen=True)
class Column:
    """Una columna del explorador además de Nombre: su clave (la de ?sort= y la de lo guardado), su título, la clase
    de sus celdas y su ancho de serie en píxeles."""
    key: str
    label: object
    cls: str = ""
    width: int = 120


_COLUMNS = {c.key: c for c in (
    Column("type", _l("Type"), "", 110),
    Column("size", _l("Size"), "num", 110),
    Column("mtime", _l("Modified"), "col-date", 150),
    Column("added_by", _l("Uploaded by"), "", 160),
    Column("added_at", _l("Upload date"), "col-date", 150),
    Column("edited_by", _l("Edited by"), "", 160),
    Column("edited_at", _l("Edit date"), "col-date", 150),
    Column("downloads", _l("Downloads"), "num", 110),
    Column("links", _l("Shared"), "", 110),
    Column("favorite", _l("Favorite"), "", 100),
    Column("opened", _l("Used by you"), "col-date", 150),
    Column("copies", _l("Copies"), "num", 90),          # del índice de Buscar (web/views/files._with_copies)
)}
assert set(_COLUMNS) == set(BROWSE_COLUMN_KEYS), "core/files: una columna sin su clave en settings/defaults"
BROWSE_COLUMNS = tuple(_COLUMNS[k] for k in BROWSE_COLUMN_KEYS)     # en su orden de serie
BROWSE_KEYS = BROWSE_COLUMN_KEYS
NAME_WIDTH = 360                  # el ancho de serie de Nombre (lo que sobra va a la columna de sacrificio del final)
# Nombre es una columna más del orden (va donde se ponga), pero siempre se ve
NAME_COLUMN = Column("name", _l("Name"), "", NAME_WIDTH)
ORDER_KEYS = ("name", *BROWSE_KEYS)


def column(key: str) -> Column:
    """La columna ``key`` (también ``name``)."""
    return NAME_COLUMN if key == "name" else _COLUMNS[key]
BROWSE_SORTS = ("name", *BROWSE_KEYS)
FACT_SORTS = frozenset(BROWSE_KEYS) - {"size", "mtime"}     # las que ordena sort_entries (no storage.list_directory)
WIDTH_RANGE = BROWSE_WIDTH_RANGE


def builtin_width(key: str) -> int | None:
    """El ancho de serie de StorageWeb de una columna (``name``: Nombre); ``None`` si no existe."""
    return NAME_WIDTH if key == "name" else (_COLUMNS[key].width if key in _COLUMNS else None)


def clean_layout(raw, cfg: dict) -> dict | None:
    """Lo que manda la página (o lo guardado), validado: ``order`` (todas las claves, las que falten al final),
    ``shown`` (las visibles), ``widths`` (píxeles por clave, también ``name``: solo las que la persona cambió) y
    ``details`` (el panel de la derecha abierto). Lo que falte, lo de serie de este servidor
    (``storage.browse_columns``/``browse_details``). ``None`` si no es un objeto."""
    if not isinstance(raw, dict):
        return None
    st = cfg["storage"]
    order = [k for k in dict.fromkeys(str(k) for k in raw.get("order") or st["browse_columns"]) if k in ORDER_KEYS]
    if "name" not in order:                     # lo guardado antes de poder moverla: la primera, como era
        order.insert(0, "name")
    order += [k for k in ORDER_KEYS if k not in order]
    shown = raw.get("shown")
    shown = {str(s) for s in shown} if isinstance(shown, list) else set(st["browse_columns"])
    shown.add("name")                           # Nombre siempre se ve
    # Solo los anchos propios: uno igual al de serie de ahora no lo es (sigue a lo que se ponga en el servidor)
    widths = {}
    for key, value in (raw.get("widths") or {}).items() if isinstance(raw.get("widths"), dict) else ():
        if key in ORDER_KEYS and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = int(min(max(value, WIDTH_RANGE[0]), WIDTH_RANGE[1]))
            if value != st["browse_widths"].get(key, builtin_width(key)):
                widths[key] = value
    details = raw.get("details")
    return {"order": order, "shown": [k for k in order if k in shown], "widths": widths,
            "details": details if isinstance(details, bool) else st["browse_details"]}


def browse_layout(user, cfg: dict) -> dict:
    """Cómo ve esta persona el explorador (lo suyo, ``users.ui[browse]``, sobre lo de serie de este servidor;
    ``user=None``: solo lo de serie, para *Sistema → Apariencia*): ``columns`` (Nombre y las de
    :data:`BROWSE_COLUMNS` en su orden, cada una con ``visible``, ``keep`` —Nombre: siempre se ve—, ``width``,
    ``default_width`` —el de serie aquí— y ``builtin_width`` —el de StorageWeb—), ``shown`` (las claves visibles,
    en orden, Nombre incluida), ``name_width``/``name_default``, ``custom_widths``
    (alguna con su ancho propio) y ``details`` (el panel de la derecha abierto)."""
    mine = people.ui(user, "browse") if user is not None else None
    layout = clean_layout(mine or {}, cfg)
    system = cfg["storage"]["browse_widths"]
    columns = [{"key": k, "label": column(k).label, "cls": column(k).cls,
                "width": layout["widths"].get(k, system.get(k, column(k).width)),
                "default_width": system.get(k, column(k).width), "builtin_width": column(k).width,
                "visible": k in layout["shown"], "keep": k == "name"}
               for k in layout["order"]]
    name_default = system.get("name", NAME_WIDTH)
    name_width = layout["widths"].get("name", name_default)
    # La revisión de lo que ve (lo suyo sobre lo de serie): cambia si cambia cualquiera de los dos; con ella el
    # explorador abierto sabe si lo que va a guardar parte de lo de ahora (files.layout_save) y si ponerse al día
    seen = {"columns": [(c["key"], c["visible"], c["width"]) for c in columns], "details": layout["details"]}
    rev = sha256_hex(json.dumps(seen, separators=(",", ":")))[:12]
    return {"rev": rev, "columns": columns, "shown": layout["shown"], "name_width": name_width,
            "name_default": name_default, "name_builtin": NAME_WIDTH, "custom_widths": bool(layout["widths"]),
            "own_widths": layout["widths"],
            "details": layout["details"], "custom": mine is not None}


def save_browse_layout(conn, user, raw, cfg: dict) -> dict:
    """Guarda la disposición del explorador de esta persona (``None`` o ``{"reset": true}``: la de serie)."""
    if raw is None or (isinstance(raw, dict) and raw.get("reset")):
        people.set_ui(conn, user, "browse", None)
    else:
        clean = clean_layout(raw, cfg)
        if clean is None:
            raise UserError(_("The layout of the table is not valid."))
        # Igual que lo de serie: no es suyo (seguirá a lo que se ponga en el servidor)
        people.set_ui(conn, user, "browse", None if clean == clean_layout({}, cfg) else clean)
    changes.bump(changes.layout_of(user["id"]), changes.LAYOUTS)
    return browse_layout(people.get_by_id(conn, user["id"]), cfg)


def layout_differences(layout: dict, cfg: dict) -> dict:
    """En qué se aparta una disposición (:func:`browse_layout`) de lo de serie de este servidor: ``keys`` (las
    columnas con otra visibilidad, posición o ancho propio, y ``name`` con ancho propio), ``columns`` (otras o en otro
    orden), ``widths`` (cuántos anchos propios) y ``details`` (el panel distinto)."""
    default = clean_layout({}, cfg)
    keys = set(layout["own_widths"])
    for key in ORDER_KEYS:
        mine = layout["shown"].index(key) if key in layout["shown"] else None
        base = default["shown"].index(key) if key in default["shown"] else None
        if mine != base:
            keys.add(key)
    return {"keys": keys, "columns": layout["shown"] != default["shown"], "widths": len(layout["own_widths"]),
            "details": layout["details"] != default["details"]}


def custom_layouts(conn, cfg: dict) -> list[dict]:
    """Quién tiene su propio explorador (``users.ui[browse]``), para *Sistema → Apariencia → Explorador*: la cuenta
    (``user``), las columnas que ve (``labels``) y :func:`layout_differences`."""
    out = []
    for user in people.with_ui(conn, "browse"):
        layout = browse_layout(user, cfg)
        out.append({"user": user, "labels": [column(k).label for k in layout["shown"]],
                    **layout_differences(layout, cfg)})
    return out


def reset_layouts(conn, users) -> int:
    """Devuelve a lo de serie el explorador de esas personas (lo que hace *Volver a las columnas de serie*);
    cuántas tenían algo propio."""
    done = 0
    for user in users:
        if people.ui(user, "browse") is not None:
            people.set_ui(conn, user, "browse", None)
            changes.bump(changes.layout_of(user["id"]), changes.LAYOUTS)
            done += 1
    return done


def sort_entries(entries: list[dict], facts: dict[str, dict], key: str, descending: bool, *,
                 favorites: set[str] = frozenset(), name_of=None) -> list[dict]:
    """Ordena lo de una carpeta por una de :data:`FACT_SORTS` (``facts``: :func:`facts` de todas). Las carpetas
    siguen primero; lo que no tiene ese dato va al final en los dos sentidos; desempate por nombre. ``name_of(row)``:
    cómo se llama la persona de una fila de la auditoría (de serie, su nombre de cuenta)."""
    name_of = name_of or (lambda row: row["username"] or "")

    def value(e):
        f = facts.get(e["rel"]) or {}
        if key == "type":
            return "" if e["is_dir"] else fold(e.get("ext") or "")
        if key in ("added_by", "edited_by"):
            row = f.get("added" if key == "added_by" else "edited")
            return fold(name_of(row)) if row else None
        if key in ("added_at", "edited_at"):
            row = f.get("added" if key == "added_at" else "edited")
            return row["ts"] if row else None
        if key == "opened":
            return f.get("opened")
        if key == "favorite":
            return 1 if e["rel"] in favorites else None
        return f.get(key) or None                           # downloads, links: 0 = sin dato

    ordered = sorted(entries, key=lambda e: e["name"].lower())
    known = [e for e in ordered if value(e) is not None]
    known.sort(key=value, reverse=descending)
    rest = [e for e in ordered if value(e) is None]
    return [e for e in known + rest if e["is_dir"]] + [e for e in known + rest if not e["is_dir"]]


def receive(cfg: dict, root: dict, rel: str, filename: str, save, max_bytes: int = 0) -> tuple[str, int]:
    """Guarda en la carpeta ``rel`` de ``root`` un archivo subido en un formulario (el explorador, el buzón de un
    enlace): ``save(ruta)`` lo escribe en un temporal local; se comprueban el nombre (``storage.hidden``), el tamaño
    (``max_bytes``, 0 = sin límite) y la cuota, y se guarda **sin sobrescribir** (``nombre (1).ext``). Devuelve
    ``(ruta final, tamaño)``; :class:`UploadRefused` si no se guarda (el temporal se borra siempre). Quien llama
    apunta lo guardado (``quota.record``, auditoría)."""
    try:
        name = safe_filename(filename)
        storage.check_visible_name(cfg, backends.join_rel(rel, name))
    except ValueError as exc:
        raise UploadRefused(str(exc), "name", filename) from exc
    backend = root["backend"]
    tmp = backend.staging_file(rel)
    size = 0
    try:
        save(tmp)
        size = tmp.stat().st_size
        if max_bytes and size > max_bytes:
            raise UploadRefused(_("It is larger than %(size)s.", size=format_size(max_bytes)), "too_large", name, size)
        quota.check(root, cfg, size)
        final = backend.unique_rel(rel, name)
        backend.store(tmp, final)
    except UploadRefused:
        tmp.unlink(missing_ok=True)
        raise
    except quota.QuotaExceeded as exc:
        tmp.unlink(missing_ok=True)
        raise UploadRefused(exc.message, "quota", name, size) from exc
    except (OSError, backends.BackendError) as exc:
        tmp.unlink(missing_ok=True)
        raise UploadRefused(backends.error_text(exc), "write", name, size) from exc
    return final, size


# --------------------------------------------------------------------------- mover y copiar

CONFLICTS = ("fail", "replace", "keep", "skip")    # si ya hay algo con ese nombre en el destino


def transfer(cfg: dict, src_root: dict, rel: str, dst_root: dict, dst_dir: str, *, move: bool,
             on_conflict: str = "fail", replaced=None) -> str | None:
    """Mueve o copia ``rel`` (archivo o carpeta) dentro de la carpeta ``dst_dir`` de ``dst_root``, con el mismo
    nombre. Si ya hay algo con ese nombre (``on_conflict``): ``fail`` (de serie) = :class:`FilesError`; ``keep`` =
    conservar los dos, con otro nombre («informe (1).pdf»); ``skip`` = no hacer nada (``None``); ``replace`` = lo
    que había se quita antes con ``replaced(ruta)`` (a la papelera: lo hace quien llama) — nunca él mismo. Devuelve
    la ruta nueva."""
    rel = backends.clean_rel(rel)
    dst_dir = backends.clean_rel(dst_dir)
    if not rel:
        raise FilesError(_("A whole folder of StorageWeb cannot be moved or copied."))
    name = backends.name_of(rel)
    dst_rel = backends.join_rel(dst_dir, name)
    same = src_root["name"] == dst_root["name"]
    if storage.is_hidden(cfg, rel) or src_root["backend"].stat(rel) is None:
        raise FilesError(_("«%(name)s» no longer exists.", name=name))
    storage.check_visible_name(cfg, dst_rel)  # ValueError si el destino estaría oculto
    if same and move and backends.parent_rel(rel) == dst_dir:
        raise FilesError(_("«%(name)s» is already in that folder.", name=name))
    if same and (dst_dir == rel or dst_dir.startswith(rel + "/")):
        raise FilesError(_("«%(name)s» cannot be moved or copied into itself.", name=name))
    if not dst_root["backend"].is_dir(dst_dir):
        raise FilesError(_("The destination folder does not exist."))
    if dst_root["backend"].stat(dst_rel) is not None:
        itself = same and dst_rel == rel                # copiarlo en su misma carpeta: chocaría consigo mismo
        if on_conflict == "skip":
            return None
        if on_conflict == "keep" or (on_conflict == "replace" and itself):
            dst_rel = dst_root["backend"].unique_rel(dst_dir, name)
        elif on_conflict == "replace" and replaced is not None:
            replaced(dst_rel)
        else:
            raise FilesError(_("«%(name)s» already exists in the destination folder.", name=name))
    if move:
        storage.check_nothing_hidden_inside(cfg, src_root["backend"], rel)   # ValueError, como el destino oculto
    try:
        if move and same:
            src_root["backend"].move(rel, dst_rel)
        else:
            # Al copiar, lo oculto para todos se queda fuera (en otro sitio podría dejar de estarlo); al mover entre
            # carpetas se lleva todo (lo que depende de la ruta ya se ha descartado arriba)
            backends.copy_between(src_root["backend"], rel, dst_root["backend"], dst_rel,
                                  skip=None if move else patterns.of(cfg))
            if move:
                src_root["backend"].delete(rel)
    except FileExistsError as exc:
        raise FilesError(_("«%(name)s» already exists in the destination folder.", name=name)) from exc
    except (backends.BackendError, OSError) as exc:
        reason = exc.message if isinstance(exc, backends.BackendError) else (exc.strerror or str(exc))
        message = (_("Could not move «%(name)s»: %(error)s", name=name, error=reason) if move
                   else _("Could not copy «%(name)s»: %(error)s", name=name, error=reason))
        raise FilesError(message) from exc
    return dst_rel


def conflicts(cfg: dict, src_root: dict, items: list[str], dst_root: dict, dst_dir: str) -> list[dict]:
    """Lo de ``items`` que ya tiene uno con su nombre en ``dst_dir`` (antes de copiar o mover, para preguntar qué
    hacer): ``{item, name, is_dir, itself, size, mtime, dst_is_dir, dst_size, dst_mtime}`` (``itself``: copiarlo en
    su misma carpeta, chocaría consigo mismo). Lo que ya no existe o no vale se deja: la tarea lo dirá."""
    out = []
    dst_dir = backends.clean_rel(dst_dir)
    for raw in items:
        try:
            rel = backends.clean_rel(raw)
        except PathError:
            continue
        name = backends.name_of(rel)
        dst_rel = backends.join_rel(dst_dir, name)
        if not rel or storage.is_hidden(cfg, dst_rel):
            continue
        try:
            there, here = dst_root["backend"].stat(dst_rel), src_root["backend"].stat(rel)
        except (backends.BackendError, PathError, OSError):
            continue
        if there is None or here is None:
            continue
        out.append({"item": rel, "name": name, "is_dir": here.is_dir, "size": here.size, "mtime": here.mtime,
                    "itself": src_root["name"] == dst_root["name"] and dst_rel == rel,
                    "dst_is_dir": there.is_dir, "dst_size": there.size, "dst_mtime": there.mtime})
    return out


def transfer_item(conn, cfg: dict, user, src_root: dict, raw: str, dst_root: dict, dst_dir: str, *, move: bool,
                  ip: str | None = None, on_conflict: str = "fail", note_recent: bool = False) -> str | None:
    """Un elemento de «Mover a…» o «Copiar a…» (la web, y las tareas en segundo plano de ``core/jobs.py``): la cuota
    del destino, :func:`transfer`, los favoritos y enlaces que lo siguen, el uso de la cuota y la auditoría. Devuelve
    la ruta nueva (``None``: omitido porque ya había uno, ``on_conflict="skip"``); :class:`FilesError` (con el
    nombre) si ese no se puede. Con ``replace``, lo que había en el destino va a la papelera (``trash.discard``,
    también su auditoría). ``note_recent``: la copia entra en *Recientes* de quien la hizo (desde la web, no un
    programa con un token). Los permisos los comprueba quien llama (reemplazar pide además borrar en el destino)."""
    action = "move" if move else "copy"
    name = backends.name_of(str(raw or ""))
    try:
        rel = backends.clean_rel(raw)
    except PathError as exc:
        raise FilesError(_("Invalid path: %(path)s", path=raw)) from exc
    from . import integrity  # noqa: PLC0415 (integrity importa core)
    try:                                       # lo bloqueado por Integridad no se mueve ni se copia (ni lo de dentro)
        integrity.refuse(conn, cfg, user, src_root, rel, folder=True, attempt="move" if move else "copy", ip=ip)
    except integrity.Blocked as exc:
        raise FilesError(exc.message) from exc
    size = 0
    try:
        size = 0 if move and src_root["name"] == dst_root["name"] else quota.size_of(src_root["backend"], rel)
        quota.check(dst_root, cfg, size)  # mover dentro de la misma carpeta no ocupa más

        def replaced(old: str) -> None:
            from .trash import deleting  # noqa: PLC0415 (la papelera importa este módulo)
            deleting.discard(conn, cfg, dst_root, old, user)
            audit.log(conn, "delete", f"{dst_root['name']}:/{old}", username=user["username"], ip=ip,
                      detail=f"replaced:{action}")
        new_rel = transfer(cfg, src_root, rel, dst_root, dst_dir, move=move, on_conflict=on_conflict,
                           replaced=replaced)
        if new_rel is None:
            return None
    except quota.QuotaExceeded as exc:
        audit.log(conn, "quota_exceeded", f"{dst_root['name']}:/{backends.join_rel(dst_dir, name)}",
                  username=user["username"], ip=ip, detail=f"{action}:{size}")
        raise FilesError(f"{name}: {exc.message}") from exc
    except (PathError, FileNotFoundError) as exc:
        # Otra persona lo movió o lo borró entre mirarlo y moverlo (el disco lo dice con PathError)
        raise FilesError(_("«%(name)s» no longer exists.", name=name)) from exc
    except ValueError as exc:
        raise FilesError(str(exc)) from exc
    except backends.BackendError as exc:
        raise FilesError(f"{name}: {exc}") from exc
    if move:
        path_moved(conn, user, src_root["name"], rel, dst_root["name"], new_rel)
    if size:
        quota.record(dst_root, size)
        if move:
            quota.record(src_root, -size)
    if move:                               # «move»: donde estaba, y a dónde fue en el detalle
        audit.log(conn, "move", f"{src_root['name']}:/{rel}", username=user["username"], ip=ip,
                  detail=f"{dst_root['name']}:/{new_rel}")
    else:                                  # «copy»: el archivo nuevo, y de dónde viene en el detalle
        audit.log(conn, "copy", f"{dst_root['name']}:/{new_rel}", username=user["username"], ip=ip,
                  detail=f"{src_root['name']}:/{rel}")
        if note_recent and not dst_root["backend"].is_dir(new_rel):        # (una carpeta copiada, no)
            recent.note(conn, user, dst_root["name"], new_rel, "copy")
    return new_rel


# --------------------------------------------------------------------------- ZIP

# Ya comprimidos: se guardan tal cual (comprimirlos otra vez solo gasta CPU)
_STORED = {"zip", "gz", "tgz", "bz2", "xz", "zst", "7z", "rar", "jpg", "jpeg", "png", "gif", "webp", "heic", "avif",
           "mp3", "mp4", "m4a", "m4v", "mov", "mkv", "avi", "webm", "ogg", "opus", "flac", "aac", "pdf", "docx",
           "xlsx", "pptx", "odt", "ods", "odp", "epub", "jar", "apk", "whl", "msi", "dmg", "iso"}


class _Pipe:
    """Destino del ZipFile que no admite seek: lo escrito se va sacando por trozos (streaming)."""

    def __init__(self):
        self.parts: deque[bytes] = deque()

    def write(self, data) -> int:
        if data:
            self.parts.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out = b"".join(self.parts)
        self.parts.clear()
        return out


def _walk_files(cfg: dict, root: dict, rel: str, base: str):
    """(ruta en el almacenamiento, nombre dentro del ZIP, mtime) de cada archivo bajo ``rel``, como se ven en la
    web (sin lo oculto para todos ni, si la web los oculta, los que empiezan por punto)."""
    hidden = patterns.of(cfg)
    show_dot = cfg["storage"]["show_hidden"]
    entry = root["backend"].stat(rel) if rel else None  # la raíz de la carpeta de StorageWeb no tiene entrada
    if rel and entry is None:
        return
    if entry is not None and not entry.is_dir:
        yield rel, base, entry.mtime
        return
    yield None, base + "/", entry.mtime if entry else 0  # la carpeta, también vacía
    pending = [(rel, base)]
    while pending:
        dir_rel, dir_base = pending.pop()
        try:
            children = storage.list_directory(root, dir_rel, show_dot, hidden=hidden)
        except (PathError, OSError, backends.BackendError):
            continue  # una carpeta que ya no está o no se puede leer: el resto del ZIP sigue
        for child in children:
            arc = f"{dir_base}/{child['name']}"
            if child["is_dir"]:
                yield None, arc + "/", child["ts"]
                pending.append((child["rel"], arc))
            else:
                yield child["rel"], arc, child["ts"]


def zip_stream(cfg: dict, items: list[tuple[dict, str]]) -> Iterator[bytes]:
    """El ZIP de esos elementos (archivos o carpetas enteras), generado mientras se descarga: sin archivo
    temporal y sin límite de tamaño (ZIP64). ``items``: (carpeta de StorageWeb, ruta)."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", allowZip64=True) as zf:
        used: set[str] = set()
        for root, rel in items:
            base = backends.name_of(rel) or str(root.get("label") or root["name"])
            name, n = base, 1
            while name in used:  # dos elementos con el mismo nombre (de carpetas distintas)
                n += 1
                name = f"{base} ({n})"
            used.add(name)
            for src_rel, arc, mtime in _walk_files(cfg, root, rel, name):
                date = time.localtime(mtime or time.time())[:6]
                info = zipfile.ZipInfo(arc, date_time=date if date[0] >= 1980 else (1980, 1, 1, 0, 0, 0))
                if src_rel is None:
                    info.external_attr = 0o40755 << 16 | 0x10
                    zf.writestr(info, b"")
                else:
                    ext = arc.rsplit(".", 1)[-1].lower() if "." in arc else ""
                    info.compress_type = zipfile.ZIP_STORED if ext in _STORED else zipfile.ZIP_DEFLATED
                    info.external_attr = 0o644 << 16
                    src, _size, _mtime = root["backend"].open(src_rel)
                    try:
                        with zf.open(info, "w", force_zip64=True) as dst:
                            while True:
                                chunk = src.read(CHUNK)
                                if not chunk:
                                    break
                                dst.write(chunk)
                                if len(pipe.parts) > 4:
                                    yield pipe.take()
                    finally:
                        src.close()
                yield pipe.take()
    yield pipe.take()


def zip_name(items: list[tuple[dict, str]]) -> str:
    """«informe.zip» para un solo elemento; «StorageWeb-AAAAMMDD-HHMM.zip» para varios."""
    if len(items) == 1:
        root, rel = items[0]
        return f"{backends.name_of(rel) or root.get('label') or root['name']}.zip"
    return time.strftime("StorageWeb-%Y%m%d-%H%M.zip")


# --------------------------------------------------------------------------- buscar
# (la página Buscar y la API: storageweb.core.finder)

def filter_by_name(entries: list[dict], query: str) -> list[dict]:
    """Las entradas de un listado cuyo nombre contiene todas las palabras de ``query`` (como :func:`search`, sin
    distinguir mayúsculas ni tildes); el filtro del explorador en una carpeta que no se muestra entera."""
    words = [fold(w) for w in query.split() if w.strip()]
    if not words:
        return entries
    return [e for e in entries if all(w in fold(e["name"]) for w in words)]


    hidden = patterns.of(cfg)
    show_dot = cfg["storage"]["show_hidden"]
    deadline = time.monotonic() + seconds
    for root, start in places:
        pending = [backends.clean_rel(start)]
        while pending:
            if len(result.items) >= limit or time.monotonic() > deadline or result.folders_scanned >= max_folders:
                result.truncated = True
                return result
            dir_rel = pending.pop()
            result.folders_scanned += 1
            try:
                children = storage.list_directory(root, dir_rel, show_dot, hidden=hidden)
            except (backends.BackendError, PermissionError, OSError, PathError):
                continue  # una carpeta que no se puede leer no para la búsqueda
            for child in children:
                if child["name"].startswith(UPLOAD_TMP_PREFIX):
                    continue
                if child["is_dir"]:
                    pending.append(child["rel"])
                folded = fold(child["name"])
                if all(w in folded for w in words):
                    result.items.append({"root": root, "rel": child["rel"], "name": child["name"],
                                         "is_dir": child["is_dir"], "size": child["size"], "bytes": child["bytes"],
                                         "mtime": child["mtime"], "ts": child["ts"],
                                         "folder": backends.parent_rel(child["rel"])})
                    if len(result.items) >= limit:
                        result.truncated = True
                        return result
    return result
