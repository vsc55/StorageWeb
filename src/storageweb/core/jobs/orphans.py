"""Eliminar una carpeta que no usa nadie de una ubicación (el explorador de ubicaciones): sin papelera, con su nombre
escrito para confirmar y comprobado otra vez al empezar.
"""
from __future__ import annotations

from ...i18n import _
from ...settings import store as settings_store
from .. import audit, backends
from ..audit.details import detail_of
from ..permissions import is_admin
from .registry import DONE, FAILED, STOPPED, Job, _account, create


def create_orphan_delete(user, location_uid: str, label: str, rel: str, confirm: str) -> Job:
    """Reserva borrar para siempre una carpeta de la ubicación ``location_uid`` que no usa ninguna carpeta de StorageWeb
    (Almacenamiento externo → Explorar). No se puede cancelar a medias: un borrado parcial dejaría media carpeta."""
    job = create(user, "orphan_delete", [rel], label)
    job.location_uid, job.confirm, job.cancellable = location_uid, confirm, False
    return job


def _orphan_delete(conn, cfg: dict, job: Job, rel: str, ip: str | None) -> None:
    """Borra la carpeta huérfana: la cuenta otra vez (activa y administradora) y la carpeta otra vez (que siga sin
    usarla nadie, con el estado de las ubicaciones de ahora) justo antes; audita lo que ocupaba."""
    from .. import locations  # noqa: PLC0415
    from ..locations import explorer as location_explorer  # noqa: PLC0415
    user = _account(conn, job)
    if user is None or not user["enabled"] or not is_admin(user):
        job.state, job.reason = STOPPED, _("You are no longer allowed to do this here.")
        return
    cfg = {**cfg, "location_modes": settings_store.read_location_modes(conn)}
    loc = locations.find(cfg["storage"].get("locations", []), job.location_uid)
    if loc is None:
        job.state, job.reason = FAILED, _("The storage location %(name)s does not exist.", name=job.location_uid)
        return
    job.current_item = backends.name_of(rel)
    try:
        size = location_explorer.delete_orphan(conn, cfg, loc, rel, job.confirm)
    except location_explorer.ExplorerError as exc:
        job.fail(exc.message)
        job.state, job.reason = FAILED, exc.message
        return
    job.done, job.state = 1, DONE
    detail = detail_of(size=size["used"], size_complete=None if size["size_complete"] else False) if size else None
    audit.log(conn, "location_folder_deleted", f"{loc.get('label') or loc['uid']}:{rel}", username=user["username"],
              ip=ip, detail=detail)
