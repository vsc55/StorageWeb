"""Borrar el índice de Buscar (*Sistema → Buscador*), por tandas.
"""
from __future__ import annotations

from ...i18n import _
from .. import audit, maintenance
from ..audit.details import detail_of
from ..permissions import is_admin
from .registry import CANCELLED, DONE, STOPPED, Job, JobError, _account, create


def create_index_clear(user, total: int) -> Job:
    """Reserva vaciar el índice de búsqueda (Sistema → Buscador): ``total`` = las filas que tiene. 409 si la tarea que
    lo rellena (o otro vaciado) está en marcha."""
    if maintenance.is_running("finder_index"):
        raise JobError(_("The index is being updated right now: wait for it to finish to empty it."), 409)
    return create(user, "finder_index_clear", ["*"], _("Search index"), total=max(int(total), 1))


def _index_clear(conn, job: Job, ip: str | None) -> None:
    """Vaciar el índice por tandas, con lo que lleva en la barra; «Cancelar» lo deja a medio vaciar. Solo un
    administrador (se mira otra vez al empezar). Una entrada de auditoría con cuántas filas quitó."""
    from ..finder import index as finder_index  # noqa: PLC0415 (finder importa core)
    user = _account(conn, job)
    if user is None or not user["enabled"] or not is_admin(user):
        job.state, job.reason = STOPPED, _("You are no longer allowed to do this here.")
        return

    def progress(done: int, total: int) -> None:
        job.done, job.total = done, max(total, 1)

    try:
        gone = finder_index.clear(conn, progress, stopped=lambda: job.cancel)
    except finder_index.IndexBusy:
        job.state, job.reason = STOPPED, _("The index is being updated right now: wait for it to finish to empty it.")
        return
    job.state = CANCELLED if job.cancel else DONE
    audit.log(conn, "finder_index_cleared", None, username=user["username"], ip=ip, detail=detail_of(count=gone))
