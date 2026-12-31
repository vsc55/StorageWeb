"""Las tareas en segundo plano: qué es una (``Job``: cómo va, lo que ve la página), crearla (como mucho ``MAX_RUNNING``
a la vez por persona), verlas, cancelarlas y olvidar las terminadas. Cada proceso lleva las suyas en su memoria; las de
los demás, si son varios, se ven por ``core/processes.py``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import threading
import time
import uuid

from ...clock import now_iso, parse_iso, utcnow
from ...i18n import _
from ...settings.errors import UserError
from ...settings import store as settings_store
from .. import maintenance, people, processes, storage, trash, workers
from ..permissions import effective_for_root, is_admin, permissions_for, without_admin


_log = logging.getLogger(__name__)


ACTIONS = ("delete", "move", "copy", "restore", "purge", "empty", "maintenance", "orphan_delete", "finder_index_clear",
           "dedupe")


WHOLE_ACTIONS = ("empty", "maintenance", "orphan_delete", "finder_index_clear", "dedupe")  # no van elemento a elemento


TRASH_ACTIONS = ("restore", "purge")     # sobre lo de la papelera: cada elemento es «uid» o «uid/ruta de dentro»


MAX_ITEMS = 10_000


MAX_RUNNING = 3


KEEP_SECONDS = 3600


ERRORS_SHOWN = 50


KIND = "job"               # en core/processes.py


RUNNING, DONE, CANCELLED, STOPPED, FAILED = "running", "done", "cancelled", "stopped", "failed"


class JobError(UserError):
    """No se puede empezar la tarea (``message`` es para la persona)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Job:
    """Una tarea en marcha o terminada. La escribe el hilo que la hace y la página lee :meth:`view`. Para pararla se
    pone ``cancel``: el hilo lo mira entre un elemento y el siguiente. Algunos campos son solo de un tipo de tarea."""

    id: str
    user_id: int
    action: str
    total: int
    src_label: str
    dst_label: str = ""
    done: int = 0
    trashed: int = 0
    current_item: str = ""
    failed: int = 0
    errors: list[dict] = field(default_factory=list)        # lo que no se pudo: {name, error} (:meth:`fail`)
    state: str = RUNNING
    waiting: bool = True       # aún no le ha tocado (``core/workers.py``): empieza al dejar de esperar (:meth:`begin`)
    reason: str = ""
    started_at: str = field(default_factory=now_iso)
    finished_at: str | None = None
    cancel: bool = False
    finished_mono: float = 0.0
    forever: bool = False      # eliminar sin pasar por la papelera (comprobado al empezar: trash.can_skip)
    is_admin: bool = False        # quien la empezó actuaba como administrador (no con un token de lectura o escritura)
    runs: list = field(default_factory=list)       # mantenimiento: una maintenance.Run por tarea, en orden
    labels: list = field(default_factory=list)     # … y su nombre (para la ventana y el resultado)
    stoppable: set = field(default_factory=set)    # … las que saben parar a medias
    current_run: int = 0                                    # … la que va
    cancellable: bool = True
    summary: str = ""          # mantenimiento: lo que encontró, ya traducido
    location_uid: str = ""             # orphan_delete: la ubicación y el nombre escrito para confirmar
    confirm: str = ""
    on_conflict: str = "fail"  # mover/copiar: si ya hay uno con ese nombre (files.CONFLICTS)…
    conflicts: dict = field(default_factory=dict)  # … y lo elegido para cada elemento, si no es lo de todos
    skipped: int = 0           # … los omitidos por eso
    plan: list = field(default_factory=list)       # dedupe: por grupo, {name, size, keep: [raíz, ruta], drop: [[raíz, ruta]]}
    move_links: bool = True    # … los enlaces y favoritos de las que se quitan pasan a la que se queda
    shortcut: bool = False     # … y en su sitio, un acceso directo (.url) a la que se queda
    started_mono: float = field(default_factory=time.monotonic)

    def begin(self) -> None:
        """Le ha tocado: empieza ahora."""
        self.waiting, self.started_at, self.started_mono = False, now_iso(), time.monotonic()

    def _result(self) -> dict | None:
        """Lo que encontró: de la tarea, o de las que llegaron a hacerse si eran varias."""
        if len(self.runs) == 1:
            return maintenance.describe(self.runs[0].result())
        done = [(label, run) for label, run in zip(self.labels, self.runs, strict=True)
                if run.figures or run.notes or run.error or run.cancel]
        return maintenance.describe_many(done) if done else None

    def fail(self, error: str) -> None:
        """No se pudo con el elemento de ahora (``current_item``): se apunta por qué y se sigue."""
        self.failed += 1
        self.errors.append({"name": self.current_item, "error": error})

    def view(self) -> dict:
        """Lo que ve la página (``GET /jobs/<id>``). En mantenimiento, ``total`` 0 = no se sabe cuánto falta
        (``percent`` ``None``: la barra va y viene); con varias tareas, ``total`` y ``done`` son tareas, ``current``
        la que va y el porcentaje, el de todas. Al acabar, ``result`` (``maintenance.describe``: titular, tono y
        cifras; con varias, ``describe_many``: una línea por tarea). ``duration_seconds``: desde que empezó (hasta
        que acabó; ``waiting``: desde que se pidió, porque espera su turno). ``plan``: los pasos de una
        tarea que los sabe de antemano (``Run.plan``; el de ahora, ``done``)."""
        result, plan = None, []
        if self.runs:
            run, many = self.runs[min(self.current_run, len(self.runs) - 1)], len(self.runs) > 1
            if self.state != RUNNING:
                result = self._result()
            part = min(run.done, run.total) / run.total if run.total else None
            if self.state != RUNNING:
                percent = 100
            elif many:
                percent = round((self.current_run + (part or 0)) * 100 / len(self.runs))
            else:
                percent = round(part * 100) if part is not None else None
            if many:
                total, done = len(self.runs), self.current_run
                current = str(self.labels[self.current_run]) if self.state == RUNNING else ""
            else:
                total, done = run.total, min(run.done, run.total) if run.total else run.done
                current = run.current_item if self.state == RUNNING else ""
                plan = [str(step) for step in run.plan]
        else:
            total, done, current = self.total, self.done, self.current_item
            handled = self.done + self.failed
            percent = round(handled * 100 / self.total) if self.total else 100
        return {"id": self.id, "action": self.action, "state": self.state, "waiting": self.waiting,
                "total": total, "done": done,
                "trashed": self.trashed, "skipped": self.skipped, "failed": self.failed,
                "errors": self.errors[-ERRORS_SHOWN:],
                "current_item": current, "percent": percent, "source_label": self.src_label, "destination_label": self.dst_label,
                "reason": self.reason, "started_at": self.started_at, "finished_at": self.finished_at,
                "cancellable": self.cancellable, "summary": self.summary, "result": result,
                "tasks": [run.task for run in self.runs], "plan": plan,
                "duration_seconds": round((self.finished_mono or time.monotonic()) - self.started_mono)}


# Lo que necesita otro proceso para enseñar un trabajo y sus tareas de mantenimiento (:meth:`Job.view`)
_JOB_FIELDS = ("id", "user_id", "action", "total", "src_label", "dst_label", "done", "trashed", "current_item",
               "failed", "state", "waiting", "reason", "started_at", "finished_at", "current_run", "cancellable",
               "summary", "skipped")
_RUN_FIELDS = ("task", "total", "done", "current_item", "figures", "notes", "error", "cancel")


def _dump(job: Job) -> dict:
    duration = round(job.finished_mono - job.started_mono, 1) if job.finished_mono else None
    return {**{name: getattr(job, name) for name in _JOB_FIELDS}, "duration_seconds": duration,
            "errors": job.errors[-ERRORS_SHOWN:],
            "runs": [{**{name: getattr(run, name) for name in _RUN_FIELDS}, "plan": [str(step) for step in run.plan]}
                     for run in job.runs]}


def _load(value: dict) -> Job:
    """Un trabajo que hace otro proceso, tal como lo dejó la última vez."""
    duration = value.pop("duration_seconds")
    runs = [maintenance.Run(**run) for run in value["runs"]]
    tasks = [maintenance.find_task(run.task) for run in runs]
    job = Job(**{**value, "runs": runs},
              labels=[task.shown_hand if task else run.task for task, run in zip(tasks, runs, strict=True)])
    job.started_mono = time.monotonic() - (utcnow() - parse_iso(job.started_at)).total_seconds()
    job.finished_mono = job.started_mono + duration if duration is not None else 0.0
    return job


_JOBS: dict[str, Job] = {}


_LOCK = threading.Lock()


def _mine() -> list[Job]:
    """Los de este proceso."""
    _prune()
    with _LOCK:
        return list(_JOBS.values())


def _prune() -> None:
    """Mira cuándo acabó y no ``state``, que se pone un poco antes."""
    before = time.monotonic() - KEEP_SECONDS
    with _LOCK:
        for key in [k for k, j in _JOBS.items() if j.finished_mono and j.finished_mono < before]:
            _JOBS.pop(key, None)


def _here(job_id: str) -> Job | None:
    with _LOCK:
        return _JOBS.get(job_id)


def get(job_id: str, user_id: int) -> Job | None:
    job = _here(job_id)
    if job is None:
        value = processes.other_work(KIND, job_id)
        job = _load(value) if value else None
    return job if job is not None and job.user_id == user_id else None


def for_user(user_id: int) -> list[Job]:
    """Las de la persona: en marcha y las terminadas que aún se guardan (las más nuevas primero)."""
    found = [j for j in _mine() if j.user_id == user_id]
    found += [_load(value) for value in processes.others_work(KIND, user_id)]
    return sorted(found, key=lambda j: j.started_at, reverse=True)


def everyone() -> list[Job]:
    """Todas, de todas las personas (Sistema → Mantenimiento → En segundo plano): en marcha y las terminadas que aún
    se guardan, las más nuevas primero."""
    found = [*_mine(), *(_load(value) for value in processes.others_work(KIND))]
    return sorted(found, key=lambda j: j.started_at, reverse=True)


def running() -> int:
    """Cuántas hay en marcha ahora, de todos (el Resumen de la administración)."""
    return sum(1 for j in everyone() if j.state == RUNNING)


def cancel(job_id: str, user_id: int) -> Job | None:
    """Pide que se pare una tarea de esa persona y la devuelve (``None`` si no es suya o no existe). No espera a que
    pare, y si ya acabó o no se puede parar, no hace nada."""
    job = get(job_id, user_id)
    if job is not None and job.state == RUNNING and job.cancellable:
        if _here(job_id) is job:
            ask_to_stop(job)
        else:
            processes.cancel_work(job.id)
    return job


def ask_to_stop(job: Job) -> None:
    """Que ``job`` acabe en cuanto pueda: antes del siguiente elemento o, si sabe, a medias de la tarea que va."""
    job.cancel = True
    if job.runs:
        run = job.runs[min(job.current_run, len(job.runs) - 1)]
        if run.task in job.stoppable:
            run.cancel = True
    workers.JOBS.hurry(job)              # si esperaba su turno, que acabe ya


def dismiss(job_id: str, user_id: int) -> bool:
    """Ya se vio el resultado: fuera de la lista (si no está en marcha)."""
    job = get(job_id, user_id)
    if job is None or job.state == RUNNING:
        return False
    discard(job)
    return True


def discard(job: Job) -> None:
    """Fuera de la lista. También si ``job`` no llega a hacerse (no cabe ni esperando): como si no se hubiera pedido."""
    _drop(job)
    processes.drop_work(job.id)


def _drop(job: Job) -> None:
    with _LOCK:
        _JOBS.pop(job.id, None)


def _account(conn, job: Job):
    """La cuenta de quien empezó ``job``, leída otra vez, y como actuaba: sin los poderes de administrador si la
    empezó con un token de lectura o escritura (``permissions.without_admin``)."""
    user = people.get_by_id(conn, job.user_id)
    return user if job.is_admin else without_admin(user)


def create(user, action: str, items: list[str], src_label: str, dst_label: str = "",
           total: int | None = None) -> Job:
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
        too_many = JobError(_("You already have %(num)s jobs running: wait for one to finish.", num=MAX_RUNNING), 429)
        if sum(1 for j in _JOBS.values() if j.user_id == user["id"] and j.state == RUNNING) >= MAX_RUNNING:
            raise too_many
        job = Job(id=uuid.uuid4().hex, user_id=user["id"], action=action,
                  total=len(items) if total is None else total, src_label=src_label, dst_label=dst_label,
                  is_admin=is_admin(user))
        _JOBS[job.id] = job
    if not processes.add_work(KIND, job, most=MAX_RUNNING):
        _drop(job)
        raise too_many
    return job


def _needed(action: str, same: bool, replace: bool = False) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Los permisos de cada acción en el origen y en el destino (las mismas reglas que la web y WebDAV; reemplazar lo
    que ya hay en el destino pide además borrar en él)."""
    if replace and action in ("move", "copy"):
        on_src, on_dst = _needed(action, same)
        return on_src, (*on_dst, "delete")
    if action in ("delete", "dedupe"):
        return ("delete",), ()
    if action == "move":
        return (("rename",), ()) if same else (("download", "delete"), ("upload",))
    return ("download",), ("upload",)


def _still_allowed(conn, cfg: dict, job: Job, src_root_key: str, dst_root_key: str | None) -> tuple[object | None, str]:
    """La cuenta de la tarea, leída otra vez (nunca la de otra petición), y si sigue pudiendo: activa, con esas
    carpetas y con los permisos de la acción en ellas. ``(fila, "")`` o ``(None, motivo)``."""
    user = _account(conn, job)
    if user is None or not user["enabled"]:
        return None, _("Your account is disabled.")
    # El estado de las ubicaciones, de ahora (no el de cuando empezó): si una pasa a mantenimiento o a solo lectura,
    # la tarea se para antes del siguiente elemento
    cfg = {**cfg, "location_modes": settings_store.read_location_modes(conn)}
    roots = {r["key"]: r for r in storage.available_roots(user, cfg)}       # ``src``/``dst``: claves de carpeta
    if src_root_key not in roots or (dst_root_key is not None and dst_root_key not in roots):
        return None, _("You no longer have access to this folder.")
    paused = next((roots[n]["backend"] for n in (src_root_key, dst_root_key) if n and getattr(roots[n]["backend"], "paused", False)), None)
    if paused is not None:
        return None, paused.message
    perms = permissions_for(user, cfg)
    on_src, on_dst = _needed(job.action, dst_root_key == src_root_key,
                             replace="replace" in (job.on_conflict, *job.conflicts.values()))
    if not all(p in effective_for_root(perms, roots[src_root_key]) for p in on_src) or \
            (dst_root_key is not None and not all(p in effective_for_root(perms, roots[dst_root_key]) for p in on_dst)):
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


def clear_cache() -> None:
    with _LOCK:
        _JOBS.clear()


processes.share_work(KIND, mine=_mine, dump=_dump, stop=ask_to_stop, drop=_drop)
