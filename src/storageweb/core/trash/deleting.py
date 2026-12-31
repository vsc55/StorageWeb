"""Borrar: a la papelera (o para siempre) y «Eliminar» con varios elegidos."""
from __future__ import annotations

import uuid
from collections.abc import Callable

from .. import audit
from ...db.types import Connection
from ...db.repositories import trash as repo
from ...i18n import _
from ...text import fold
from .. import backends, links, quota, storage
from ..audit.details import detail_of
from ..permissions import effective_for_root, is_admin, permissions_for
from ..safe_paths import TRASH_DIR, PathError
from . import limits
from .common import (HOME, MEASURE_SECONDS, TrashError, _account, _base, _ensure_dir, _move, _put_back, _remove_quietly,
                     counts_quota, enabled_for, kind_of, shard_of)


# --------------------------------------------------------------------------- borrar

def can_skip(cfg: dict, user, root: dict) -> bool:
    """Si la persona puede borrar en ``root`` sin pasar por la papelera («Eliminar para siempre»): quien de todos
    modos podría eliminarlo luego de ella (administradores y el permiso «Ver la papelera» en esa carpeta). Al resto,
    la papelera le protege también de sí mismo (y de un borrado malintencionado)."""
    return user is not None and (is_admin(user) or "view_trash" in effective_for_root(permissions_for(user, cfg), root))


def discard(conn: Connection, cfg: dict, root: dict, rel: str, user, via: str = "web", forever: bool = False,
            job_id: str | None = None, then: Callable[[], object] | None = None) -> bool:
    """Borra ``rel`` de ``root``: a la papelera si la hay (``True``) o para siempre (``False``; también con
    ``forever``, que quien llama ya comprobó con :func:`can_skip`). Se ocupa de los favoritos, los enlaces y la cuota.
    ``job_id``: la tarea de «Eliminar» con varios a la que pertenece (se apunta para poder deshacerla entera).
    :class:`OSError` o :class:`backends.BackendError` si no se puede.

    ``then``: pone otra cosa en su lugar. Si falla, lo de antes vuelve a su sitio, y como si no se hubiera borrado nada;
    hasta que acaba bien no se elimina, tampoco sin papelera. Entonces la cuota y el límite de la papelera
    (:func:`limits.keep_within`) los lleva quien llama."""
    backend = root["backend"]
    rel = backends.clean_rel(rel)
    if not rel:
        raise PathError(rel)            # la carpeta de StorageWeb entera, nunca
    entry = backend.stat(rel)
    # La carpeta personal es de su dueño (la de quien borra; la de otro si un administrador restaura encima)
    home_user = (root.get("owner") or user) if root["key"] == HOME else None
    owner_id = home_user["id"] if home_user else None
    common = {"root_key": root["key"], "owner_id": owner_id, "owner": home_user["username"] if home_user else None,
              "location_uid": root.get("location_uid") or "", "base": _base(root), "rel": rel, "name": backends.name_of(rel),
              "deleted_by": user["username"], "deleted_by_id": user["id"], "via": via, "job_id": job_id}
    from .. import files  # noqa: PLC0415 (files no depende de la papelera)
    direct = entry is None or forever or not enabled_for(cfg, root)
    with files.deleting(conn, home_user or user, root, rel, aside=direct and then is not None) as aside:
        if direct:
            # Sin papelera (o un enlace simbólico roto: no hay qué mover): se elimina ya. La fila «purged» es solo
            # para que «Recientes» no lo enseñe (sin medirlo: recorrer una carpeta grande para nada)
            if then is None:
                backend.delete(rel)
                quota.invalidate(root)
            else:
                _move(backend, rel, aside)
                try:
                    then()
                except BaseException:
                    _put_back(backend, aside, rel)
                    raise
            files.path_deleted(conn, user, root["key"], rel)
            repo.create(conn, uid=uuid.uuid4().hex, is_dir=bool(entry and entry.is_dir), size=0, state=repo.PURGED,
                        purge_reason="forever" if forever else "direct", **common)
            return False
        # Una carpeta enorme no se termina de medir aquí: «al menos» y la tarea trash_measure la termina
        size, size_complete = quota.measure(backend, rel, seconds=MEASURE_SECONDS)
        uid = uuid.uuid4().hex
        stored_rel = shard_of(uid)
        _ensure_dir(backend, TRASH_DIR)
        _ensure_dir(backend, backends.join_rel(TRASH_DIR, uid[:2]))
        folder = backends.join_rel(TRASH_DIR, stored_rel)
        stored = backends.join_rel(folder, common["name"])
        backend.mkdir(folder)

        def listed() -> int:
            return repo.create(conn, uid=uid, is_dir=entry.is_dir, size=size, stored_rel=stored_rel,
                               size_complete=size_complete, ext=kind_of(common["name"], entry.is_dir),
                               name_fold=fold(common["name"]), **common)
        try:
            backend.move(rel, stored)
            if then is not None:
                then()
        except BaseException:
            if _put_back(backend, stored, rel):
                _remove_quietly(backend, folder)
            else:                       # lo que no ha podido volver, que se vea en la papelera
                listed()
                quota.invalidate(root)
            raise
        item_id = listed()
        repo.stash_favorites(conn, item_id, root["key"], rel, owner_id)
        links.deleted(conn, home_user or user, root["key"], rel)
        files.properties.moved(conn, root, rel, root, stored)          # vuelven con él si se restaura
        if then is None and not counts_quota(cfg):
            _account(root, -size, size_complete)     # ya no cuenta
    if then is None:
        limits.keep_within(conn, cfg, root)
    return True


def delete_item(conn: Connection, cfg: dict, user, root: dict, raw: str, ip: str | None = None,
                forever: bool = False, job_id: str | None = None) -> bool:
    """Un elemento de «Eliminar» con varios elegidos (las tareas en segundo plano de ``core/jobs/``): comprobar la
    ruta, :func:`discard` y la auditoría. Devuelve si fue a la papelera; :class:`TrashError` (con el nombre) si ese no
    se puede. Los permisos los comprueba quien llama."""
    name = backends.name_of(str(raw or ""))
    try:
        rel = backends.clean_rel(raw)
    except PathError as exc:
        raise TrashError(_("Invalid path: %(path)s", path=raw)) from exc
    from .. import files, integrity  # noqa: PLC0415
    try:                                       # lo bloqueado por Integridad no se borra hasta que lo liberen
        integrity.refuse(conn, cfg, user, root, rel, is_dir=True, attempt="delete", ip=ip)
    except integrity.QuarantinedError as exc:
        raise TrashError(exc.message) from exc
    try:
        if not rel or storage.is_hidden(cfg, rel) or root["backend"].stat(rel) is None:
            raise TrashError(_("«%(name)s» no longer exists.", name=name))
        to_trash = discard(conn, cfg, root, rel, user, forever=forever, job_id=job_id)
    except (PathError, FileNotFoundError) as exc:
        # Otra persona (u otra pestaña) lo borró o lo movió entre mirarlo y moverlo a la papelera
        raise TrashError(_("«%(name)s» no longer exists.", name=name)) from exc
    except files.LockedError as exc:
        raise TrashError(exc.message) from exc
    except backends.BackendError as exc:
        raise TrashError(f"{name}: {exc.message}") from exc
    except OSError as exc:
        raise TrashError(f"{name}: {backends.error_text(exc)}") from exc
    audit.log(conn, "delete", f"{root['address']}:/{rel}", username=user["username"], ip=ip,
              detail=detail_of(mode="trash" if to_trash else ("forever" if forever else None)))
    return to_trash
