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
- **Mantenimiento** (``maintenance``, solo administradores): «Ejecutar ahora» una o varias tareas de *Sistema →
  Mantenimiento* (:func:`create_maintenance`), una detrás de otra. Lo que cuenta cada tarea (``maintenance.Run``) es
  la barra (sin total, sin medida) y lo que encontró, el resultado; «Cancelar» para antes de la siguiente y, en las que
  saben parar a medias, también la que va.
- Viven en la memoria del proceso: un reinicio del servicio las corta (lo hecho, hecho está). Como mucho
  :data:`MAX_RUNNING` a la vez por persona; las terminadas se guardan :data:`KEEP_SECONDS` para enseñar el resultado.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field

from ..clock import now_iso, zone_of
from ..db.connection import connect
from . import audit
from . import people
from ..i18n import _, get_locale, ngettext, reset_locale, reset_timezone, set_locale, set_timezone
from ..settings import store as settings_store
from . import backends, maintenance, storage, trash
from .permissions import effective_for_root, is_admin, permissions_for, without_admin
from . import files as files_core

_log = logging.getLogger(__name__)

ACTIONS = ("delete", "move", "copy", "restore", "purge", "empty", "maintenance", "orphan_delete", "search_index_clear",
           "dedupe")
WHOLE_ACTIONS = ("empty", "maintenance", "orphan_delete", "search_index_clear", "dedupe")  # no van elemento a elemento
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
    admin: bool = False        # quien la empezó actuaba como administrador (no con un token de lectura o escritura)
    runs: list = field(default_factory=list)       # mantenimiento: una maintenance.Run por tarea, en orden
    labels: list = field(default_factory=list)     # … y su nombre (para la ventana y el resultado)
    stoppable: set = field(default_factory=set)    # … las que saben parar a medias
    at: int = 0                                    # … la que va
    cancellable: bool = True
    summary: str = ""          # mantenimiento: lo que encontró, ya traducido
    location: str = ""         # orphan_delete: la ubicación y el nombre escrito para confirmar
    confirm: str = ""
    on_conflict: str = "fail"  # mover/copiar: si ya hay uno con ese nombre (files.CONFLICTS)…
    conflicts: dict = field(default_factory=dict)  # … y lo elegido para cada elemento, si no es lo de todos
    skipped: int = 0           # … los omitidos por eso
    plan: list = field(default_factory=list)       # dedupe: por grupo, {name, size, keep: [raíz, ruta], drop: [[raíz, ruta]]}
    move_links: bool = True    # … los enlaces y favoritos de las que se quitan pasan a la que se queda
    shortcut: bool = False     # … y en su sitio, un acceso directo (.url) a la que se queda
    t0: float = field(default_factory=time.monotonic)

    def _result(self) -> dict | None:
        """Lo que encontró: de la tarea, o de las que llegaron a hacerse si eran varias."""
        if len(self.runs) == 1:
            return maintenance.describe(self.runs[0].result())
        done = [(label, run) for label, run in zip(self.labels, self.runs) if run.figures or run.notes or run.error
                or run.cancel]
        return maintenance.describe_many(done) if done else None

    def view(self) -> dict:
        """Lo que ve la página (``GET /jobs/<id>``). En mantenimiento, ``total`` 0 = no se sabe cuánto falta
        (``percent`` ``None``: la barra va y viene); con varias tareas, ``total`` y ``done`` son tareas, ``current``
        la que va y el porcentaje, el de todas. Al acabar, ``result`` (``maintenance.describe``: titular, tono y
        cifras; con varias, ``describe_many``: una línea por tarea). ``elapsed``: segundos desde que empezó (hasta
        que acabó)."""
        result = None
        if self.runs:
            run, many = self.runs[min(self.at, len(self.runs) - 1)], len(self.runs) > 1
            if self.state != RUNNING:
                result = self._result()
            part = min(run.done, run.total) / run.total if run.total else None
            if self.state != RUNNING:
                percent = 100
            elif many:
                percent = round((self.at + (part or 0)) * 100 / len(self.runs))
            else:
                percent = round(part * 100) if part is not None else None
            if many:
                total, done = len(self.runs), self.at
                current = str(self.labels[self.at]) if self.state == RUNNING else ""
            else:
                total, done = run.total, min(run.done, run.total) if run.total else run.done
                current = run.current if self.state == RUNNING else ""
        else:
            total, done, current = self.total, self.done, self.current
            handled = self.done + len(self.errors)
            percent = round(handled * 100 / self.total) if self.total else 100
        return {"id": self.id, "action": self.action, "state": self.state, "total": total, "done": done,
                "trashed": self.trashed, "skipped": self.skipped, "failed": len(self.errors), "errors": self.errors[-50:],
                "current": current, "percent": percent, "source": self.src_label, "destination": self.dest_label,
                "reason": self.reason, "started": self.started, "finished": self.finished,
                "cancellable": self.cancellable, "summary": self.summary, "result": result,
                "tasks": [run.task for run in self.runs],
                "elapsed": round((self.ended_at or time.monotonic()) - self.t0)}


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


def everyone() -> list[Job]:
    """Todas, de todas las personas (Sistema → Mantenimiento → En segundo plano): en marcha y las terminadas que aún
    se guardan, las más nuevas primero."""
    _prune()
    with _LOCK:
        found = list(_JOBS.values())
    return sorted(found, key=lambda j: j.started, reverse=True)


def running() -> int:
    """Cuántas hay en marcha ahora, de todos (el Resumen de la administración)."""
    with _LOCK:
        return sum(1 for j in _JOBS.values() if j.state == RUNNING)


def cancel(job_id: str, user_id: int) -> Job | None:
    job = get(job_id, user_id)
    if job is not None and job.state == RUNNING and job.cancellable:
        job.cancel = True
        if job.runs:
            run = job.runs[min(job.at, len(job.runs) - 1)]
            if run.task in job.stoppable:
                run.cancel = True
    return job


def dismiss(job_id: str, user_id: int) -> bool:
    """Ya se vio el resultado: fuera de la lista (si no está en marcha)."""
    job = get(job_id, user_id)
    if job is None or job.state == RUNNING:
        return False
    with _LOCK:
        _JOBS.pop(job.id, None)
    return True


def _account(conn, job: Job):
    """La cuenta de quien empezó ``job``, leída otra vez, y como actuaba: sin los poderes de administrador si la
    empezó con un token de lectura o escritura (``permissions.without_admin``)."""
    user = people.get_by_id(conn, job.user_id)
    return user if job.admin else without_admin(user)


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
                  total=len(items) if total is None else total, src_label=src_label, dest_label=dest_label,
                  admin=is_admin(user))
        _JOBS[job.id] = job
    return job


def create_maintenance(user, tasks: list[maintenance.Task], ip: str | None = None) -> Job:
    """Reserva «Ejecutar ahora» las tareas de mantenimiento ``tasks``, una detrás de otra (:class:`JobError`: sin
    ninguna, o 409 si alguna ya está en marcha, la programada o la de otra persona)."""
    if not tasks:
        raise JobError(_("Nothing selected."))
    busy = [t for t in tasks if maintenance.is_running(t.name)]
    if busy:
        raise JobError(_("«%(name)s» is already running.", name=busy[0].label), 409)
    label = str(tasks[0].label) if len(tasks) == 1 else \
        ngettext("%(num)s maintenance task", "%(num)s maintenance tasks", len(tasks))
    job = create(user, "maintenance", [t.name for t in tasks], label)
    job.runs = [maintenance.Run(t.name, by=user["username"], by_hand=True, ip=ip) for t in tasks]
    job.labels = [t.label for t in tasks]
    job.stoppable = {t.name for t in tasks if t.cancellable}
    job.cancellable = len(tasks) > 1 or tasks[0].cancellable
    return job


def create_index_clear(user, total: int) -> Job:
    """Reserva vaciar el índice de búsqueda (Sistema → Buscador): ``total`` = las filas que tiene. 409 si la tarea que
    lo rellena (o otro vaciado) está en marcha."""
    if maintenance.is_running("search_index"):
        raise JobError(_("The index is being updated right now: wait for it to finish to empty it."), 409)
    return create(user, "search_index_clear", ["*"], _("Search index"), total=max(int(total), 1))


def _index_clear(conn, job: Job, ip: str | None) -> None:
    """Vaciar el índice por tandas, con lo que lleva en la barra; «Cancelar» lo deja a medio vaciar. Solo un
    administrador (se mira otra vez al empezar). Una entrada de auditoría con cuántas filas quitó."""
    from .finder import index as search_index  # noqa: PLC0415 (finder importa core)
    user = _account(conn, job)
    if user is None or not user["enabled"] or not is_admin(user):
        job.state, job.reason = STOPPED, _("You are no longer allowed to do this here.")
        return

    def progress(done: int, total: int) -> None:
        job.done, job.total = done, max(total, 1)

    try:
        gone = search_index.clear(conn, progress, stopped=lambda: job.cancel)
    except search_index.IndexBusy:
        job.state, job.reason = STOPPED, _("The index is being updated right now: wait for it to finish to empty it.")
        return
    job.state = CANCELLED if job.cancel else DONE
    audit.log(conn, "search_index_cleared", None, username=user["username"], ip=ip, detail=str(gone))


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
        keep_root, keep_rel = group["keep"]
        for drop_root, drop_rel in group["drop"]:
            if job.cancel:
                job.state = CANCELLED
                break
            user, reason = _still_allowed(conn, cfg, job, drop_root, keep_root)
            if user is None:
                job.state, job.reason = STOPPED, reason
                break
            job.current = backends.name_of(drop_rel)
            roots = {r["name"]: r for r in storage.available_roots(user, cfg)}
            src, keep = roots[drop_root], roots[keep_root]
            try:
                entry, kept = src["backend"].stat(drop_rel), keep["backend"].stat(keep_rel)
                if entry is None or entry.is_dir:
                    raise trash.TrashError(_("«%(name)s» no longer exists.", name=job.current))
                if kept is None:
                    raise trash.TrashError(_("«%(name)s», the copy that stays, no longer exists: nothing was removed.",
                                             name=backends.name_of(keep_rel)))
                if entry.size != group["size"] or kept.size != group["size"]:
                    raise trash.TrashError(_("«%(name)s» changed in the meantime: it was left as it is.",
                                             name=job.current))
                if job.move_links:
                    files_core.path_moved(conn, user, drop_root, drop_rel, keep_root, keep_rel)
                if trash.delete_item(conn, cfg, user, src, drop_rel, ip=ip, batch=job.id):
                    job.trashed += 1
                if job.shortcut:
                    files_core.leave_shortcut(conn, cfg, user, src, drop_rel, keep, keep_rel)
                job.done += 1
            except (trash.TrashError, files_core.FilesError) as exc:
                job.errors.append(str(getattr(exc, "message", "") or exc))
            except Exception:  # noqa: BLE001 (una copia que falla de forma inesperada no para las demás)
                _log.exception("Removing the duplicate %s failed", job.current)
                job.errors.append(f"{job.current}: {_('Something went wrong on the server.')}")
        if job.state != RUNNING:
            break
    account = people.get_by_id(conn, job.user_id)
    audit.log(conn, "duplicates_resolved", None, username=account["username"] if account else None, ip=ip,
              detail=f"groups={len(job.plan)} removed={job.done} trash={job.trashed} errors={len(job.errors)}")
    if job.state == RUNNING:
        job.state = DONE


def _maintenance(conn, cfg: dict, job: Job) -> None:
    """Las tareas de mantenimiento de ``job``, en orden y como la programada (``maintenance.run_task``: no dos a la
    vez, apunta cuándo y lo que encontró y lo audita, cada una), con la cuenta leída otra vez antes de cada una:
    activa y administradora. Con una sola, si falla, la tarea acaba como fallida; con varias, el fallo de una sale en
    el resultado y siguen las demás."""
    for i, run in enumerate(job.runs):
        if job.cancel:
            job.state = CANCELLED
            break
        job.at = i
        user = _account(conn, job)
        if user is None or not user["enabled"] or not is_admin(user):
            job.state, job.reason = STOPPED, _("You are no longer allowed to do this here.")
            break
        task = maintenance.find_task(run.task)
        if task is None or maintenance.run_task(conn, cfg, task, run) is None:
            run.error = _("«%(name)s» is already running.", name=job.labels[i])
        if len(job.runs) == 1:
            job.state, job.reason = (FAILED, run.error) if run.error else (CANCELLED if run.cancel else DONE, "")
        elif run.cancel:
            job.state = CANCELLED
            break
    else:
        if len(job.runs) > 1:
            job.state = DONE
    result = job._result()  # noqa: SLF001
    if result:
        job.summary = " ".join(part for part in (
            result["headline"] + ".", result.get("sub", ""),
            " · ".join(f"{one['label']}: {one['headline']}" for one in result.get("tasks", [])),
            " · ".join(f"{f['label']}: {f['text']}" for f in result["figures"]), *result["notes"]) if part)


def _needed(action: str, same: bool, replace: bool = False) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Los permisos de cada acción en el origen y en el destino (las mismas reglas que la web y WebDAV; reemplazar lo
    que ya hay en el destino pide además borrar en él)."""
    if replace and action in ("move", "copy"):
        src, dst = _needed(action, same)
        return src, (*dst, "delete")
    if action in ("delete", "dedupe"):
        return ("delete",), ()
    if action == "move":
        return (("rename",), ()) if same else (("download", "delete"), ("upload",))
    return ("download",), ("upload",)


def _still_allowed(conn, cfg: dict, job: Job, src: str, dst: str | None) -> tuple[object | None, str]:
    """La cuenta de la tarea, leída otra vez (nunca la de otra petición), y si sigue pudiendo: activa, con esas
    carpetas y con los permisos de la acción en ellas. ``(fila, "")`` o ``(None, motivo)``."""
    user = _account(conn, job)
    if user is None or not user["enabled"]:
        return None, _("Your account is disabled.")
    # El estado de las ubicaciones, de ahora (no el de cuando empezó): si una pasa a mantenimiento o a solo lectura,
    # la tarea se para antes del siguiente elemento
    cfg = {**cfg, "location_modes": settings_store.read_location_modes(conn)}
    roots = {r["name"]: r for r in storage.available_roots(user, cfg)}
    if src not in roots or (dst is not None and dst not in roots):
        return None, _("You no longer have access to this folder.")
    paused = next((roots[n]["backend"] for n in (src, dst) if n and getattr(roots[n]["backend"], "paused", False)), None)
    if paused is not None:
        return None, paused.message
    perms = permissions_for(user, cfg)
    on_src, on_dst = _needed(job.action, dst == src,
                             replace="replace" in (job.on_conflict, *job.conflicts.values()))
    if not all(p in effective_for_root(perms, roots[src]) for p in on_src) or \
            (dst is not None and not all(p in effective_for_root(perms, roots[dst]) for p in on_dst)):
        return None, _("You are no longer allowed to do this here.")
    return user, ""


def _trash_allowed(conn, cfg: dict, job: Job) -> tuple[object | None, str]:
    """Restaurar o eliminar de la papelera: la cuenta, activa y viendo la papelera (cada elemento se busca otra vez
    con ``trash.find``, que mira si lo sigue viendo)."""
    user = _account(conn, job)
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

    first = _account(conn, job)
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


def create_orphan_delete(user, location: str, label: str, rel: str, confirm: str) -> Job:
    """Reserva borrar para siempre una carpeta de la ubicación ``location`` que no usa ninguna carpeta de StorageWeb
    (Almacenamiento externo → Explorar). No se puede cancelar a medias: un borrado parcial dejaría media carpeta."""
    job = create(user, "orphan_delete", [rel], label)
    job.location, job.confirm, job.cancellable = location, confirm, False
    return job


def _orphan_delete(conn, cfg: dict, job: Job, rel: str, ip: str | None) -> None:
    """Borra la carpeta huérfana: la cuenta otra vez (activa y administradora) y la carpeta otra vez (que siga sin
    usarla nadie, con el estado de las ubicaciones de ahora) justo antes; audita lo que ocupaba."""
    from . import locations  # noqa: PLC0415
    from .locations import explorer as location_explorer  # noqa: PLC0415
    user = _account(conn, job)
    if user is None or not user["enabled"] or not is_admin(user):
        job.state, job.reason = STOPPED, _("You are no longer allowed to do this here.")
        return
    cfg = {**cfg, "location_modes": settings_store.read_location_modes(conn)}
    loc = locations.find(cfg["storage"].get("locations", []), job.location)
    if loc is None:
        job.state, job.reason = FAILED, _("The storage location %(name)s does not exist.", name=job.location)
        return
    job.current = backends.name_of(rel)
    try:
        size = location_explorer.delete_orphan(conn, cfg, loc, rel, job.confirm)
    except location_explorer.ExplorerError as exc:
        job.errors.append(exc.message)
        job.state, job.reason = FAILED, exc.message
        return
    job.done, job.state = 1, DONE
    detail = f"{size['used']}{'' if size['complete'] else '+'} B" if size else None
    audit.log(conn, "location_folder_deleted", f"{loc.get('label') or loc['uid']}:{rel}", username=user["username"],
              ip=ip, detail=detail)


def run(job: Job, database: str, cfg: dict, src: dict | None, items: list[str], dst: dict | None = None,
        dst_dir: str = "", ip: str | None = None, locale: str | None = None) -> Job:
    """Hace la tarea reservada con :func:`create`, elemento a elemento, y apunta cómo acaba pase lo que pase.
    ``locale``: el idioma de quien la empezó (un hilo nuevo empieza con el de serie: los motivos saldrían en otro)."""
    token = set_locale(locale or get_locale())
    zone = set_timezone(zone_of(cfg))                    # las fechas de lo que cuente, en la zona de StorageWeb
    conn = connect(database)
    try:
        if job.action == "empty":
            _empty(conn, cfg, job, items[0] if items and items[0] != "*" else "", ip)
            items = []
        elif job.action == "maintenance":
            _maintenance(conn, cfg, job)
            items = []
        elif job.action == "orphan_delete":
            _orphan_delete(conn, cfg, job, items[0], ip)
            items = []
        elif job.action == "search_index_clear":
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
                    choice = job.conflicts.get(str(raw), job.on_conflict)
                    if files_core.transfer_item(conn, cfg, user, src, raw, dst, dst_dir, move=job.action == "move",
                                                ip=ip, on_conflict=choice, note_recent=True) is None:
                        job.skipped += 1
                job.done += 1
            except (trash.TrashError, files_core.FilesError) as exc:
                job.errors.append(str(getattr(exc, "message", "") or exc))
            except Exception:  # noqa: BLE001 (un elemento que falla de forma inesperada no para los demás)
                _log.exception("The %s operation failed on %s", job.action, job.current)
                job.errors.append(f"{job.current}: {_('Something went wrong on the server.')}")
        else:
            if job.action not in WHOLE_ACTIONS:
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
        reset_timezone(zone)
    return job


def clear() -> None:
    with _LOCK:
        _JOBS.clear()
