"""Quedarse con una copia de cada grupo de duplicados (Buscar → Duplicados): las demás, a la papelera; sus enlaces
y favoritos pasan a la que se queda y, si se pide, en su sitio queda un acceso directo.
"""
from __future__ import annotations

from ...i18n import _, ngettext
from .. import audit, backends, people, storage, trash
from .. import files as files_core
from ..audit.details import detail_of
from .registry import CANCELLED, DONE, RUNNING, STOPPED, Job, JobError, _log, _still_allowed, create


def create_dedupe(user, plan: list[dict], move_links: bool = True, shortcut: bool = False) -> Job:
    """Reserva «Quedarme con una» (Buscar → Duplicados): de cada grupo de ``plan``, la que se queda y las que van a la
    papelera (:func:`_dedupe`)."""
    drops = sum(len(group["drop"]) for group in plan)
    if not drops:
        raise JobError(_("Nothing selected."))
    label = plan[0]["name"] if len(plan) == 1 else         ngettext("%(num)s duplicated file", "%(num)s duplicated files", len(plan))
    job = create(user, "dedupe", ["*"], label, total=drops)
    job.plan, job.move_links, job.shortcut = plan, move_links, shortcut
    return job


def _dedupe(conn, cfg: dict, job: Job, ip: str | None) -> None:
    """Cada copia que sobra, a la papelera, si sigue siendo igual (mismo tamaño que la que se queda, que tiene que
    seguir ahí): antes, sus enlaces y favoritos pasan a la que se queda (``move_links``) y, después, un acceso directo
    en su sitio (``shortcut``). Los permisos, otra vez antes de cada una (borrar donde está, ver la que se queda)."""
    for group in job.plan:
        keep_root_key, keep_rel = group["keep"]
        for drop_root_key, drop_rel in group["drop"]:
            if job.cancel:
                job.state = CANCELLED
                break
            user, reason = _still_allowed(conn, cfg, job, drop_root_key, keep_root_key)
            if user is None:
                job.state, job.reason = STOPPED, reason
                break
            job.current_item = backends.name_of(drop_rel)
            roots = {r["key"]: r for r in storage.available_roots(user, cfg)}       # el plan va por claves
            src_root, keep_root = roots[drop_root_key], roots[keep_root_key]
            try:
                entry, kept = src_root["backend"].stat(drop_rel), keep_root["backend"].stat(keep_rel)
                if entry is None or entry.is_dir:
                    raise trash.TrashError(_("«%(name)s» no longer exists.", name=job.current_item))
                if kept is None:
                    raise trash.TrashError(_("«%(name)s», the copy that stays, no longer exists: nothing was deleted.",
                                             name=backends.name_of(keep_rel)))
                if entry.size != group["size"] or kept.size != group["size"]:
                    raise trash.TrashError(_("«%(name)s» changed in the meantime: it was left as it is.",
                                             name=job.current_item))
                if job.move_links:
                    files_core.path_moved(conn, user, drop_root_key, drop_rel, keep_root_key, keep_rel)
                if trash.delete_item(conn, cfg, user, src_root, drop_rel, ip=ip, job_id=job.id):
                    job.trashed += 1
                if job.shortcut:
                    files_core.leave_shortcut(conn, cfg, user, src_root, drop_rel, keep_root, keep_rel)
                job.done += 1
            except (trash.TrashError, files_core.FilesError) as exc:
                job.fail(exc.message)
            except Exception:  # noqa: BLE001 (una copia que falla de forma inesperada no para las demás)
                _log.exception("Removing the duplicate %s failed", job.current_item)
                job.fail(_("Something went wrong on the server."))
        if job.state != RUNNING:
            break
    account = people.get_by_id(conn, job.user_id)
    audit.log(conn, "duplicates_resolved", None, username=account["username"] if account else None, ip=ip,
              detail=detail_of(group_count=len(job.plan), removed_count=job.done, trashed_count=job.trashed, error_count=len(job.errors)))
    if job.state == RUNNING:
        job.state = DONE
