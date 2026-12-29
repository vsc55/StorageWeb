"""Hacer una tarea (:func:`run`, en su hilo): las de varios elementos, uno a uno (eliminar, mover o copiar con
``files.transfer_item``, restaurar o purgar de la papelera), comprobando antes de cada uno que la cuenta sigue
activa y con esas carpetas; las enteras, con la función de su clase.
"""
from __future__ import annotations

import time

from ...clock import now_iso, zone_of
from ...db.connection import connect, reset_actor, set_actor
from ...i18n import _, get_locale, reset_locale, reset_timezone, set_locale, set_timezone
from .. import backends, people, trash
from .. import files as files_core
from .dedupe import _dedupe
from .empty import _empty
from .index import _index_clear
from .maintenance import _maintenance
from .orphans import _orphan_delete
from .registry import (CANCELLED, DONE, FAILED, RUNNING, STOPPED, TRASH_ACTIONS, WHOLE_ACTIONS, Job, _log,
                       _still_allowed, _trash_allowed)


def _trash_item(conn, cfg: dict, user, job: Job, raw: str, ip: str | None) -> None:
    """Un elemento de restaurar o eliminar de la papelera: ``uid`` (entero) o ``uid/ruta`` (algo de dentro). Al
    restaurar, si ya hay algo con ese nombre, se conservan los dos (aquí no se pregunta)."""
    uid, _sep, sub = str(raw).partition("/")
    row = trash.find(conn, cfg, user, uid)
    if row is None:
        raise trash.TrashError(_("«%(name)s» is no longer in the trash.", name=backends.name_of(raw) or uid))
    job.current_item = backends.name_of(sub) if sub else row["name"]
    if job.action == "restore":
        trash.restore(conn, cfg, user, row, on_conflict=trash.RESTORE_KEEP, ip=ip, sub=sub)
    else:
        trash.purge(conn, cfg, row, user["username"], ip=ip, sub=sub)


def run(job: Job, db_path: str, cfg: dict, src_root: dict | None, items: list[str], dst_root: dict | None = None,
        dst_dir: str = "", ip: str | None = None, locale: str | None = None) -> Job:
    """Hace la tarea reservada con :func:`create`, elemento a elemento, y apunta cómo acaba pase lo que pase.
    ``locale``: el idioma de quien la empezó (un hilo nuevo empieza con el de serie: los motivos saldrían en otro)."""
    token = set_locale(locale or get_locale())
    zone = set_timezone(zone_of(cfg))                    # las fechas de lo que cuente, en la zona de StorageWeb
    conn = connect(db_path)
    starter = people.get_by_id(conn, job.user_id)        # lo que cambie, a nombre de quien la lanzó (autoría)
    who = set_actor(job.user_id if starter else None, starter["username"] if starter else None)
    job.begin()
    try:
        if job.cancel:                       # cancelada mientras esperaba su turno
            job.state, items = CANCELLED, []
        elif job.action == "empty":
            _empty(conn, cfg, job, items[0] if items and items[0] != "*" else "", ip)
            items = []
        elif job.action == "maintenance":
            _maintenance(conn, cfg, job)
            items = []
        elif job.action == "orphan_delete":
            _orphan_delete(conn, cfg, job, items[0], ip)
            items = []
        elif job.action == "finder_index_clear":
            _index_clear(conn, job, ip)
            items = []
        elif job.action == "dedupe":
            _dedupe(conn, cfg, job, ip)
            items = []
        for raw in items:
            if job.cancel:
                job.state = CANCELLED
                break
            if job.action in TRASH_ACTIONS:
                user, reason = _trash_allowed(conn, cfg, job)
            else:
                user, reason = _still_allowed(conn, cfg, job, src_root["key"], dst_root["key"] if dst_root else None)
            if user is None:
                job.state, job.reason = STOPPED, reason
                break
            job.current_item = backends.name_of(str(raw))
            try:
                if job.action in TRASH_ACTIONS:
                    _trash_item(conn, cfg, user, job, raw, ip)
                elif job.action == "delete":
                    if job.forever and not trash.can_skip(cfg, user, src_root):
                        job.state, job.reason = STOPPED, _("You are no longer allowed to do this here.")
                        break
                    if trash.delete_item(conn, cfg, user, src_root, raw, ip=ip, forever=job.forever, job_id=job.id):
                        job.trashed += 1
                else:
                    choice = job.conflicts.get(str(raw), job.on_conflict)
                    if files_core.transfer_item(conn, cfg, user, src_root, raw, dst_root, dst_dir, move=job.action == "move",
                                                ip=ip, on_conflict=choice, note_recent=True) is None:
                        job.skipped += 1
                job.done += 1
            except (trash.TrashError, files_core.FilesError) as exc:
                job.fail(exc.message)
            except Exception:  # noqa: BLE001 (un elemento que falla de forma inesperada no para los demás)
                _log.exception("The %s operation failed on %s", job.action, job.current_item)
                job.fail(_("Something went wrong on the server."))
        else:
            if job.action not in WHOLE_ACTIONS and job.state == RUNNING:
                job.state = DONE
    except Exception:  # noqa: BLE001 (un fallo inesperado no deja la tarea «en marcha» para siempre)
        _log.exception("The %s operation failed", job.action)
        job.state, job.reason = FAILED, _("Something went wrong on the server.")
    finally:
        job.current_item = ""
        job.finished_at = now_iso()
        job.finished_mono = time.monotonic()
        conn.close()
        reset_actor(who)
        reset_locale(token)
        reset_timezone(zone)
    return job
