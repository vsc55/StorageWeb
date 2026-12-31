"""Restaurar (a su sitio o a otra carpeta) y eliminar para siempre."""
from __future__ import annotations

from .. import audit
from ...db.types import Connection
from ...db.repositories import trash as repo
from ...i18n import _
from .. import backends, files, integrity, quota, recent, storage
from ..audit.details import detail_of
from ..permissions import effective_for_root, permissions_for
from ..safe_paths import PathError
from . import deleting, limits, listing
from .common import (MEASURE_SECONDS, RESTORE_KEEP, RESTORE_REPLACE, TrashConflict, TrashError, _account, _base, _folder,
                     _inner, _move, _remove_quietly, _room, counts_quota)


def can_replace(cfg: dict, user, root: dict) -> bool:
    """Si la persona puede restaurar sustituyendo lo que haya con ese nombre en ``root`` (mandarlo a la papelera):
    quien puede eliminar en esa carpeta."""
    return "delete" in effective_for_root(permissions_for(user, cfg), root)


def restore(conn: Connection, cfg: dict, user, row, on_conflict: str | None = None, ip: str | None = None,
            sub: str = "") -> tuple[dict, str]:
    """Devuelve ``row`` a su sitio (``sub``: solo algo de dentro, que vuelve a donde estaba dentro de su carpeta) y
    da ``(carpeta de StorageWeb, ruta)``. Si ya hay algo con ese nombre: :class:`TrashConflict` sin ``on_conflict``; ``keep``
    lo restaura con otro nombre y ``replace`` manda lo que hay a la papelera, y si algo falla se queda donde estaba.
    :class:`TrashError` si no se puede (solo lectura, cuota, la carpeta de encima es un archivo…)."""
    sub = listing.clean_sub(cfg, row, sub)
    root = listing.place_root(conn, cfg, row)
    if not root.get("in_place"):
        # La carpeta ya no está donde estaba al borrarlo (se cambió la ruta de la compartida, la carpeta personal…):
        # en esa ruta puede haber ahora la de otra persona
        raise TrashError(_("The folder «%(name)s» is no longer where it was when this was deleted: restore it to "
                           "another folder.", name=root["label"]))
    if root.get("read_only"):
        raise TrashError(_("This folder is read-only."))
    perms = effective_for_root(permissions_for(user, cfg), root)
    if "upload" not in perms:
        raise TrashError(_("You are not allowed to upload files here, so it cannot be restored here."))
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
        existing, replaces = backend.stat(target), False
        if existing is not None:
            if on_conflict == RESTORE_KEEP:
                target = _restored_name(backend, target)
            elif on_conflict == RESTORE_REPLACE:
                if not can_replace(cfg, user, root):
                    # Sustituir es borrar lo que hay (quizá de otra persona): hace falta poder eliminar ahí
                    raise TrashError(_("You cannot delete «%(name)s» here, so it cannot be replaced.",
                                       name=backends.name_of(target)))
                integrity.refuse(conn, cfg, user, root, target, is_dir=existing.is_dir, attempt="restore", ip=ip)
                replaces = True
            else:
                raise TrashConflict(_("There is already an item called «%(name)s» there.", name=name), name)
        size, size_complete = (int(row["size"] or 0), bool(row["size_complete"])) if not sub else \
            quota.measure(backend, source)
        _make_parents(conn, root, backends.parent_rel(target), "mkdir" in perms)
        files.require_free(conn, root, target, member=not replaces, inside=replaces)
        freed, freed_complete = quota.measure(backend, target, seconds=MEASURE_SECONDS) if replaces else (0, True)
        with _room(root, cfg, size, size_complete and freed_complete, counted=counts_quota(cfg), freed=freed):
            if replaces:
                kept = deleting.discard(conn, cfg, root, target, user, via="restore",
                                        then=lambda: _move(backend, source, target))
            else:
                _move(backend, source, target)
        if not sub:
            _remove_quietly(backend, _folder(row))
    except (quota.QuotaExceeded, files.LockedError, integrity.QuarantinedError) as exc:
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
    files.properties.moved(conn, root, source, root, target)
    if replaces:                        # ahora, que lo restaurado ya no está en ella: si no, sería lo primero en irse
        if kept:
            limits.keep_within(conn, cfg, root)
        elif counts_quota(cfg):
            quota.invalidate(root)      # lo sustituido se ha borrado: deja de contar
    original = backends.join_rel(row["rel"], sub) if sub else row["rel"]
    if target != original:              # con otro nombre («restaurado»): «Recientes» lo sigue
        recent.moved(conn, user, row["root_key"], original, row["root_key"], target)
    audit.log(conn, "trash_restored", f"{root['address']}:/{target}", username=user["username"], ip=ip,
              detail=detail_of(from_=f"{root['address']}:/{original}" if target != original else None))
    return root, target


def restore_to(conn: Connection, cfg: dict, user, row, dst_root: dict, dst_dir: str, sub: str = "",
               ip: str | None = None) -> str:
    """«Restaurar en otra carpeta…»: devuelve ``row`` (o ``sub``, algo de dentro) a la carpeta ``dst_dir`` de
    ``dst_root`` (cualquiera de las de la persona; los permisos de subir allí los comprueba quien llama). Si ya hay
    algo con ese nombre, se restaura con otro («nombre (restaurado).ext»): aquí no se reemplaza nada. Devuelve la
    ruta nueva; :class:`TrashError` si no se puede."""
    sub = listing.clean_sub(cfg, row, sub)
    place = listing.place_root(conn, cfg, row)
    source = _inner(row, sub)
    name = backends.name_of(source)
    src_backend, dst_backend = place["backend"], dst_root["backend"]
    same = _base(place) == _base(dst_root) and (place.get("location_uid") or "") == (dst_root.get("location_uid") or "")
    try:
        dst_dir = backends.clean_rel(dst_dir)
        if storage.is_hidden(cfg, dst_dir) or not dst_backend.is_dir(dst_dir):
            raise TrashError(_("The destination folder does not exist."))
        if src_backend.stat(source) is None:
            raise TrashError(_("«%(name)s» is no longer in the trash.", name=name))
        target = backends.join_rel(dst_dir, name)
        if storage.is_hidden(cfg, target):
            raise TrashError(_("«%(name)s» is not allowed here.", name=name))
        original = backends.join_rel(row["rel"], sub) if sub else row["rel"]
        if storage.hidden_inside(cfg, src_backend, source, original) is not None:
            # En otra carpeta, lo oculto para todos de dentro (oculto en su sitio de antes) dejaría de estarlo
            raise TrashError(_("«%(name)s» has items hidden for everyone inside: it can only go back where it was.",
                               name=name))
        if dst_backend.stat(target) is not None:
            target = _restored_name(dst_backend, target)
        size, size_complete = (int(row["size"] or 0), bool(row["size_complete"])) if not sub else \
            quota.measure(src_backend, source)
        files.require_free(conn, dst_root, target, member=True)
        with _room(dst_root, cfg, size, size_complete, counted=counts_quota(cfg) and same):
            if same:
                src_backend.move(source, target)
            else:                            # a otra carpeta: copiar y quitar de aquí
                backends.copy_between(src_backend, source, dst_backend, target)
                src_backend.delete(source)
        if not sub:
            _remove_quietly(src_backend, _folder(row))
    except (quota.QuotaExceeded, files.LockedError) as exc:
        raise TrashError(exc.message) from exc
    except PathError as exc:
        raise TrashError(_("Invalid path: %(path)s", path=dst_dir)) from exc
    except backends.BackendError as exc:
        raise TrashError(exc.message) from exc
    except OSError as exc:
        raise TrashError(backends.error_text(exc)) from exc
    if sub:
        repo.unstash_favorites(conn, row["id"], target, sub=sub, root_key=dst_root["key"])
        repo.shrink(conn, row["id"], size)
    else:
        repo.unstash_favorites(conn, row["id"], target, root_key=dst_root["key"])
        repo.delete(conn, row["id"])
    files.properties.moved(conn, place, source, dst_root, target)
    if counts_quota(cfg) and not same:
        _account(place, -size, size_complete)
    original = backends.join_rel(row["rel"], sub) if sub else row["rel"]
    recent.moved(conn, user, row["root_key"], original, dst_root["key"], target)     # en otra carpeta: lo sigue
    audit.log(conn, "trash_restored", f"{dst_root['address']}:/{target}", username=user["username"], ip=ip,
              detail=detail_of(from_=f"{place['address']}:/{original}"))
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


def _make_parents(conn: Connection, root: dict, rel: str, may_create: bool = True) -> None:
    """Las carpetas de ``rel`` que falten (se borraron después); un archivo donde iba una carpeta, error. Sin
    ``may_create`` (sin el permiso de crear carpetas), que falte alguna también es error."""
    done, backend = "", root["backend"]
    for part in [p for p in rel.split("/") if p]:
        done = backends.join_rel(done, part)
        entry = backend.stat(done)
        if entry is None:
            if not may_create:
                raise TrashError(_("The folder «%(name)s» no longer exists and you are not allowed to create folders "
                                   "here: restore it to another folder.", name=part))
            files.make_folder(conn, root, done)
        elif not entry.is_dir:
            raise TrashError(_("«%(name)s» is a file now: the item cannot go back inside it.", name=part))


def purge(conn: Connection, cfg: dict, row, by: str, reason: str = "user", root: dict | None = None,
          ip: str | None = None, sub: str = "", log: bool = True) -> None:
    """Elimina ``row`` para siempre (de su ``.sw-trash`` y de la papelera); ``sub``: solo algo de dentro (lo demás
    sigue en la papelera). :class:`TrashError` si el almacenamiento falla (queda en la papelera). ``log=False``: sin
    una entrada de auditoría por elemento (vaciar y la limpieza apuntan una con cuántos)."""
    sub = listing.clean_sub(cfg, row, sub)
    root = root or listing.place_root(conn, cfg, row)
    backend = root["backend"]
    target = _inner(row, sub) if sub else _folder(row)
    size, size_complete = int(row["size"] or 0), bool(row["size_complete"])
    try:
        if sub:
            if backend.stat(target) is None:
                raise TrashError(_("«%(name)s» is no longer in the trash.", name=backends.name_of(sub)))
            size, size_complete = quota.measure(backend, target)
        if backend.stat(target) is not None:
            backend.delete(target)
    except backends.BackendError as exc:
        raise TrashError(exc.message) from exc
    except OSError as exc:
        raise TrashError(backends.error_text(exc)) from exc
    files.properties.drop(conn, root, target)
    if sub:
        repo.drop_favorites(conn, row["id"], sub)
        repo.shrink(conn, row["id"], size)
    else:
        repo.mark_purged(conn, row["id"], by, reason)
    recent.purged(conn, row["root_key"], row["owner_id"], backends.join_rel(row["rel"], sub) if sub else row["rel"])
    if counts_quota(cfg):
        _account(root, -size, size_complete)
    if log:
        rel = backends.join_rel(row["rel"], sub) if sub else row["rel"]
        audit.log(conn, "trash_purged", f"{root['address']}:/{rel}", username=by, ip=ip, detail=detail_of(reason=reason))
