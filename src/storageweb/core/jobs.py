"""Tareas de archivos en segundo plano: eliminar, mover y copiar varios elementos; restaurar, eliminar y vaciar la
papelera.

El explorador manda **una** petición con todo lo elegido (``web/views/jobs.py``) y el servidor lo hace en un hilo
aparte, elemento a elemento, con su propia conexión a la base de datos y una copia de los ajustes de ese momento. La
página pregunta cómo va (``status``): una barra con cuántos lleva, el que está haciendo y los que no pudo, que se puede
dejar en segundo plano y seguir viendo en cualquier página, al cambiar de carpeta o al volver más tarde.

- Cada elemento hace lo mismo que si se hiciera solo: ``trash.delete_item`` (a la papelera, auditoría) o
  ``files.transfer_item`` (cuota, favoritos, enlaces, auditoría). Lo que no se puede se apunta y se sigue.
- **Cancelar** para antes del siguiente elemento (el que está a medias termina).
- **Se vuelve a comprobar** antes de cada elemento que la cuenta sigue activa y que sigue teniendo esas carpetas:
  si no, la tarea para (``stopped``).
- **Vaciar** (``empty``) no lleva la lista: recorre lo que la persona ve en la papelera (de una carpeta, con
  ``items = [carpeta]``) por tandas, sin leerlo todo, y deja una sola entrada de auditoría con cuántos.
- Viven en la memoria del proceso: un reinicio del servicio las corta (lo hecho, hecho está). Como mucho
  :data:`MAX_RUNNING` a la vez por persona; las terminadas se guardan :data:`KEEP_SECONDS` para enseñar el resultado.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field

from ..clock import now_iso
from ..db.connection import connect
from ..db.repositories import audit
from ..db.repositories import users as users_repo
from ..i18n import _, get_locale, reset_locale, set_locale
from . import backends, storage, trash
from .permissions import effective_for_root, permissions_for
from . import files as files_core

_log = logging.getLogger(__name__)

ACTIONS = ("delete", "move", "copy", "restore", "purge", "empty")
TRASH_ACTIONS = ("restore", "purge")     # sobre lo de la papelera: cada elemento es «uid» o «uid/ruta de dentro»
MAX_ITEMS = 10_000
MAX_RUNNING = 3
KEEP_SECONDS = 3600
RUNNING, DONE, CANCELLED, STOPPED, FAILED = "running", "done", "cancelled", "stopped", "failed"


class JobError(Exception):
    """No se puede empezar la tarea (``message`` es para la persona)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


@dataclass
class Job:
    id: str
    user_id: int
    action: str
    total: int
    src_label: str
    dest_label: str = ""
    done: int = 0
    trashed: int = 0
    current: str = ""
    errors: list[str] = field(default_factory=list)
    state: str = RUNNING
    reason: str = ""
    started: str = field(default_factory=now_iso)
    finished: str | None = None
    cancel: bool = False
    ended_at: float = 0.0
    forever: bool = False      # eliminar sin pasar por la papelera (comprobado al empezar: trash.can_skip)

    def view(self) -> dict:
        """Lo que ve la página (``GET /jobs/<id>``)."""
        handled = self.done + len(self.errors)
        return {"id": self.id, "action": self.action, "state": self.state, "total": self.total, "done": self.done,
                "trashed": self.trashed, "failed": len(self.errors), "errors": self.errors[-50:],
                "current": self.current, "percent": round(handled * 100 / self.total) if self.total else 100,
                "source": self.src_label, "destination": self.dest_label, "reason": self.reason,
                "started": self.started, "finished": self.finished}


_JOBS: dict[str, Job] = {}
_LOCK = threading.Lock()


def _prune() -> None:
    now = time.monotonic()
    with _LOCK:
        for key in [k for k, j in _JOBS.items() if j.state != RUNNING and now - j.ended_at > KEEP_SECONDS]:
            _JOBS.pop(key, None)


def get(job_id: str, user_id: int) -> Job | None:
    with _LOCK:
        job = _JOBS.get(str(job_id or ""))
    return job if job is not None and job.user_id == user_id else None


def for_user(user_id: int) -> list[Job]:
    """Las de la persona: en marcha y las terminadas que aún se guardan (las más nuevas primero)."""
    _prune()
    with _LOCK:
        found = [j for j in _JOBS.values() if j.user_id == user_id]
    return sorted(found, key=lambda j: j.started, reverse=True)


def running() -> int:
    """Cuántas hay en marcha ahora, de todos (el Resumen de la administración)."""
    with _LOCK:
        return sum(1 for j in _JOBS.values() if j.state == RUNNING)


def cancel(job_id: str, user_id: int) -> Job | None:
    job = get(job_id, user_id)
    if job is not None and job.state == RUNNING:
        job.cancel = True
    return job


def dismiss(job_id: str, user_id: int) -> bool:
    """Ya se vio el resultado: fuera de la lista (si no está en marcha)."""
    job = get(job_id, user_id)
    if job is None or job.state == RUNNING:
        return False
    with _LOCK:
        _JOBS.pop(job.id, None)
    return True


def create(user, action: str, items: list[str], src_label: str, dest_label: str = "", total: int | None = None) -> Job:
    """Reserva una tarea nueva (:class:`JobError` si la acción no vale, no hay nada o ya tiene demasiadas).
    ``total``: cuántos son si no es la lista (vaciar)."""
    if action not in ACTIONS:
        raise JobError(_("Unknown action."))
    if not items or total == 0:
        raise JobError(_("Nothing selected."))
    if total is None and len(items) > MAX_ITEMS:
        raise JobError(_("Too many items at once (at most %(num)s).", num=MAX_ITEMS))
    _prune()
    with _LOCK:
        if sum(1 for j in _JOBS.values() if j.user_id == user["id"] and j.state == RUNNING) >= MAX_RUNNING:
            raise JobError(_("You already have %(num)s operations running: wait for one to finish.", num=MAX_RUNNING),
                           429)
        job = Job(id=uuid.uuid4().hex, user_id=user["id"], action=action,
                  total=len(items) if total is None else total, src_label=src_label, dest_label=dest_label)
        _JOBS[job.id] = job
    return job


def _needed(action: str, same: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Los permisos de cada acción en el origen y en el destino (las mismas reglas que la web y WebDAV)."""
    if action == "delete":
        return ("delete",), ()
    if action == "move":
        return (("rename",), ()) if same else (("download", "delete"), ("upload",))
    return ("download",), ("upload",)


def _still_allowed(conn, cfg: dict, job: Job, src: str, dst: str | None) -> tuple[object | None, str]:
    """La cuenta de la tarea, leída otra vez (nunca la de otra petición), y si sigue pudiendo: activa, con esas
    carpetas y con los permisos de la acción en ellas. ``(fila, "")`` o ``(None, motivo)``."""
    user = users_repo.get_by_id(conn, job.user_id)
    if user is None or not user["enabled"]:
        return None, _("Your account is disabled.")
    roots = {r["name"]: r for r in storage.available_roots(user, cfg)}
    if src not in roots or (dst is not None and dst not in roots):
        return None, _("You no longer have access to this folder.")
    perms = permissions_for(user, cfg)
    on_src, on_dst = _needed(job.action, dst == src)
    if not all(p in effective_for_root(perms, roots[src]) for p in on_src) or \
            (dst is not None and not all(p in effective_for_root(perms, roots[dst]) for p in on_dst)):
        return None, _("You are no longer allowed to do this here.")
    return user, ""


def _trash_allowed(conn, cfg: dict, job: Job) -> tuple[object | None, str]:
    """Restaurar o eliminar de la papelera: la cuenta, activa y viendo la papelera (cada elemento se busca otra vez
    con ``trash.find``, que mira si lo sigue viendo)."""
    user = users_repo.get_by_id(conn, job.user_id)
    if user is None or not user["enabled"]:
        return None, _("Your account is disabled.")
    if not trash.can_see(cfg, user):
        return None, _("You are no longer allowed to do this here.")
    return user, ""


def _trash_item(conn, cfg: dict, user, job: Job, raw: str, ip: str | None) -> None:
    """Un elemento de restaurar o eliminar de la papelera: ``uid`` (entero) o ``uid/ruta`` (algo de dentro). Al
    restaurar, si ya hay algo con ese nombre, se conservan los dos (aquí no se pregunta)."""
    uid, _sep, inside = str(raw).partition("/")
    row = trash.find(conn, cfg, user, uid)
    if row is None:
        raise trash.TrashError(_("«%(name)s» is no longer in the trash.", name=backends.name_of(raw) or uid))
    job.current = backends.name_of(inside) if inside else row["name"]
    if job.action == "restore":
        trash.restore(conn, cfg, user, row, mode=trash.KEEP, ip=ip, sub=inside)
    else:
        trash.purge(conn, cfg, row, user["username"], ip=ip, sub=inside)


def _empty(conn, cfg: dict, job: Job, folder: str, ip: str | None) -> None:
    """Vaciar: todo lo que la persona ve en la papelera (``folder``: de esa carpeta), por tandas. La cuenta se lee otra
    vez antes de cada tanda y lo que ve se calcula con ella (un rol o un grupo quitado a mitad se nota en la
    siguiente). Lo que aparezca mientras (otro borrado) también se va: cuenta de más, la barra no pasa del 100 %. Una
    sola entrada de auditoría con cuántos, pase lo que pase (también si se para o falla a mitad)."""
    state = {"user": None, "reason": ""}

    def user_of():
        state["user"], state["reason"] = _trash_allowed(conn, cfg, job)
        return state["user"]

    first = users_repo.get_by_id(conn, job.user_id)
    who = first["username"] if first is not None else None
    root_of = trash.roots_cache(conn, cfg)
    try:
        for row in trash.each_visible(conn, cfg, user_of, folder):
            if job.cancel:
                job.state = CANCELLED
                break
            job.current = row["name"]
            try:
                trash.purge(conn, cfg, row, who, root=root_of(row), ip=ip, log=False)
                job.done += 1
            except trash.TrashError as exc:
                job.errors.append(f"{row['name']}: {exc.message}")
            job.total = max(job.total, job.done + len(job.errors))
        else:
            if state["user"] is None:
                job.state, job.reason = STOPPED, state["reason"]
            else:
                job.state = DONE
    finally:
        if job.done:
            audit.log(conn, "trash_emptied", None, username=who, ip=ip, detail=f"{job.done} {folder}".strip())


def run(job: Job, database: str, cfg: dict, src: dict | None, items: list[str], dst: dict | None = None,
        dst_dir: str = "", ip: str | None = None, locale: str | None = None) -> Job:
    """Hace la tarea reservada con :func:`create`, elemento a elemento, y apunta cómo acaba pase lo que pase.
    ``locale``: el idioma de quien la empezó (un hilo nuevo empieza con el de serie: los motivos saldrían en otro)."""
    token = set_locale(locale or get_locale())
    conn = connect(database)
    try:
        if job.action == "empty":
            _empty(conn, cfg, job, items[0] if items and items[0] != "*" else "", ip)
            items = []
        for raw in items:
            if job.cancel:
                job.state = CANCELLED
                break
            if job.action in TRASH_ACTIONS:
                user, reason = _trash_allowed(conn, cfg, job)
            else:
                user, reason = _still_allowed(conn, cfg, job, src["name"], dst["name"] if dst else None)
            if user is None:
                job.state, job.reason = STOPPED, reason
                break
            job.current = backends.name_of(str(raw))
            try:
                if job.action in TRASH_ACTIONS:
                    _trash_item(conn, cfg, user, job, raw, ip)
                elif job.action == "delete":
                    if job.forever and not trash.can_skip(cfg, user, src):
                        job.state, job.reason = STOPPED, _("You are no longer allowed to do this here.")
                        break
                    if trash.delete_item(conn, cfg, user, src, raw, ip=ip, forever=job.forever, batch=job.id):
                        job.trashed += 1
                else:
                    files_core.transfer_item(conn, cfg, user, src, raw, dst, dst_dir, move=job.action == "move",
                                             ip=ip)
                job.done += 1
            except (trash.TrashError, files_core.FilesError) as exc:
                job.errors.append(str(getattr(exc, "message", "") or exc))
            except Exception:  # noqa: BLE001 (un elemento que falla de forma inesperada no para los demás)
                _log.exception("The %s operation failed on %s", job.action, job.current)
                job.errors.append(f"{job.current}: {_('Something went wrong on the server.')}")
        else:
            if job.action != "empty":
                job.state = DONE
    except Exception:  # noqa: BLE001 (un fallo inesperado no deja la tarea «en marcha» para siempre)
        _log.exception("The %s operation failed", job.action)
        job.state, job.reason = FAILED, _("Something went wrong on the server.")
    finally:
        job.current = ""
        job.finished = now_iso()
        job.ended_at = time.monotonic()
        conn.close()
        reset_locale(token)
    return job


def clear() -> None:
    with _LOCK:
        _JOBS.clear()
