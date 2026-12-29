"""Mover y copiar entre carpetas de StorageWeb (también de una a otra), con las reglas de permisos de la unidad de red
y sin sobrescribir salvo que se pida (``CONFLICTS``: fallar, sustituir, quedarse con los dos, saltar).
"""
from __future__ import annotations

from ... import patterns
from ...i18n import _
from .. import audit, backends, quota, recent, storage
from ..audit.details import detail_of
from ..safe_paths import NameNotAllowed, PathError
from . import locks
from .common import FilesError, ItemInUse
from .operations import relocating
from .placing import place


CONFLICTS = ("fail", "replace", "keep", "skip")    # si ya hay algo con ese nombre en el destino


def transfer(conn, cfg: dict, user, src_root: dict, rel: str, dst_root: dict, dst_dir: str, *, move: bool,
             on_conflict: str = "fail", replaced=None) -> str | None:
    """Mueve o copia ``rel`` (archivo o carpeta) dentro de la carpeta ``dst_dir`` de ``dst_root``, con el mismo
    nombre. Si ya hay algo con ese nombre (``on_conflict``): ``fail`` (de serie) = :class:`FilesError`; ``keep`` =
    conservar los dos, con otro nombre («informe (1).pdf»); ``skip`` = no hacer nada (``None``); ``replace`` = lo
    que había se quita con ``replaced(ruta)`` (a la papelera: lo hace quien llama) cuando lo nuevo ya está copiado
    (:func:`placing.place`) — nunca él mismo. Lo que señalaba a lo que se mueve lo sigue. Devuelve la ruta nueva."""
    rel = backends.clean_rel(rel)
    dst_dir = backends.clean_rel(dst_dir)
    if not rel:
        raise FilesError(_("A whole folder of StorageWeb cannot be moved or copied."))
    name = backends.name_of(rel)
    dst_rel = backends.join_rel(dst_dir, name)
    same = src_root["key"] == dst_root["key"]
    if storage.is_hidden(cfg, rel) or src_root["backend"].stat(rel) is None:
        raise FilesError(_("«%(name)s» no longer exists.", name=name))
    storage.check_visible_name(cfg, dst_rel)  # NameNotAllowed si el destino estaría oculto
    if same and move and backends.parent_rel(rel) == dst_dir:
        raise FilesError(_("«%(name)s» is already in that folder.", name=name))
    if same and (dst_dir == rel or dst_dir.startswith(rel + "/")):
        raise FilesError(_("«%(name)s» cannot be moved or copied into itself.", name=name))
    if not dst_root["backend"].is_dir(dst_dir):
        raise FilesError(_("The destination folder does not exist."))
    existing = dst_root["backend"].stat(dst_rel)
    if existing is not None:
        itself = same and dst_rel == rel                # copiarlo en su misma carpeta: chocaría consigo mismo
        if on_conflict == "skip":
            return None
        if on_conflict == "keep" or (on_conflict == "replace" and itself):
            dst_rel, existing = dst_root["backend"].unique_rel(dst_dir, name), None
        elif on_conflict != "replace" or replaced is None:
            raise FilesError(_("«%(name)s» already exists in the destination folder.", name=name))
    if move:
        storage.check_nothing_hidden_inside(cfg, src_root["backend"], rel)   # NameNotAllowed, como el destino oculto
    try:
        # Al copiar, lo oculto para todos se queda fuera (en otro sitio podría dejar de estarlo); al mover entre
        # carpetas se lleva todo (lo que depende de la ruta ya se ha descartado arriba)
        with relocating(conn, user, src_root, rel, dst_root, dst_rel, move=move,
                        replaces=existing is not None) as spots:
            place(src_root, rel, dst_root, dst_rel, move=move, existing=existing, retire=replaced,
                  skip=None if move else patterns.of(cfg), spots=spots)
    except FileExistsError as exc:
        raise FilesError(_("«%(name)s» already exists in the destination folder.", name=name)) from exc
    except (backends.BackendError, OSError) as exc:
        reason = backends.error_text(exc)
        message = (_("Could not move «%(name)s»: %(error)s", name=name, error=reason) if move
                   else _("Could not copy «%(name)s»: %(error)s", name=name, error=reason))
        raise FilesError(message) from exc
    return dst_rel


def conflicts(cfg: dict, src_root: dict, items: list[str], dst_root: dict, dst_dir: str) -> list[dict]:
    """Lo de ``items`` que ya tiene uno con su nombre en ``dst_dir`` (antes de copiar o mover, para preguntar qué
    hacer): ``{path, name, is_dir, itself, size, mtime, dst_is_dir, dst_size, dst_mtime}`` (``itself``: copiarlo en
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
        out.append({"path": rel, "name": name, "is_dir": here.is_dir, "size": here.size, "mtime": here.mtime,
                    "itself": src_root["key"] == dst_root["key"] and dst_rel == rel,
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
    from .. import integrity  # noqa: PLC0415 (integrity importa core)
    try:                                       # lo bloqueado por Integridad no se mueve ni se copia (ni lo de dentro)
        integrity.refuse(conn, cfg, user, src_root, rel, is_dir=True, attempt="move" if move else "copy", ip=ip)
    except integrity.QuarantinedError as exc:
        raise FilesError(exc.message) from exc
    size, size_complete = 0, True               # mover dentro de la misma carpeta no ocupa más
    try:
        if not (move and src_root["key"] == dst_root["key"]):
            size, size_complete = quota.measure(src_root["backend"], rel)

        def replaced(old: str) -> None:
            from ..trash import deleting  # noqa: PLC0415 (la papelera importa este módulo)
            deleting.discard(conn, cfg, dst_root, old, user)
            audit.log(conn, "delete", f"{dst_root['address']}:/{old}", username=user["username"], ip=ip,
                      detail=detail_of(reason="replaced", action=action))
        with quota.reserve(dst_root, cfg, size) as room:
            room.uncertain = not size_complete
            new_rel = transfer(conn, cfg, user, src_root, rel, dst_root, dst_dir, move=move, on_conflict=on_conflict,
                               replaced=replaced)
            if new_rel is None:
                room.resize(0)
                return None
    except quota.QuotaExceeded as exc:
        audit.log(conn, "quota_exceeded", f"{dst_root['address']}:/{backends.join_rel(dst_dir, name)}",
                  username=user["username"], ip=ip, detail=detail_of(size=size, action=action))
        raise FilesError(f"{name}: {exc.message}") from exc
    except (PathError, FileNotFoundError) as exc:
        # Otra persona lo movió o lo borró entre mirarlo y moverlo (el disco lo dice con PathError)
        raise FilesError(_("«%(name)s» no longer exists.", name=name)) from exc
    except NameNotAllowed as exc:
        raise FilesError(exc.message) from exc
    except locks.LockedError as exc:
        raise ItemInUse(exc.message) from exc
    except backends.BackendError as exc:
        raise FilesError(f"{name}: {exc}") from exc
    if move and size:
        quota.record(src_root, -size)
        if not size_complete:
            quota.invalidate(src_root)
    if move:                               # «move»: donde estaba, y a dónde fue en el detalle
        audit.log(conn, "move", f"{src_root['address']}:/{rel}", username=user["username"], ip=ip,
                  detail=detail_of(to=f"{dst_root['address']}:/{new_rel}"))
    else:                                  # «copy»: el archivo nuevo, y de dónde viene en el detalle
        audit.log(conn, "copy", f"{dst_root['address']}:/{new_rel}", username=user["username"], ip=ip,
                  detail=detail_of(from_=f"{src_root['address']}:/{rel}"))
        if note_recent and not dst_root["backend"].is_dir(new_rel):        # (una carpeta copiada, no)
            recent.note(conn, user, dst_root["key"], new_rel, "copy")
    return new_rel
