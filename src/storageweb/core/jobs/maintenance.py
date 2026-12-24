"""«Ejecutar ahora» tareas de *Sistema → Mantenimiento* (solo administradores), una detrás de otra: la barra y el
resultado son los de cada ``maintenance.Run``.
"""
from __future__ import annotations

from ...i18n import _, ngettext
from .. import maintenance
from ..permissions import is_admin
from .registry import CANCELLED, DONE, FAILED, STOPPED, Job, JobError, _account, create


def create_maintenance(user, tasks: list[maintenance.Task], ip: str | None = None, location: str = "") -> Job:
    """Reserva «Ejecutar ahora» las tareas de mantenimiento ``tasks``, una detrás de otra (:class:`JobError`: sin
    ninguna, o 409 si alguna ya está en marcha, la programada o la de otra persona). ``location``: acotadas a eso
    (``maintenance.Run.location``)."""
    if not tasks:
        raise JobError(_("Nothing selected."))
    busy = [t for t in tasks if maintenance.is_running(t.name)]
    if busy:
        raise JobError(_("«%(name)s» is already running.", name=busy[0].label), 409)
    label = str(tasks[0].shown_hand) if len(tasks) == 1 else \
        ngettext("%(num)s maintenance task", "%(num)s maintenance tasks", len(tasks))
    job = create(user, "maintenance", [t.name for t in tasks], label)
    job.runs = [maintenance.Run(t.name, by=user["username"], by_hand=True, ip=ip, location=location) for t in tasks]
    job.labels = [t.shown_hand for t in tasks]
    job.stoppable = {t.name for t in tasks if t.cancellable}
    job.cancellable = len(tasks) > 1 or tasks[0].cancellable
    return job


def _maintenance(conn, cfg: dict, job: Job) -> None:
    """Las tareas de mantenimiento de ``job``, en orden y como la programada (``maintenance.run_task``: no dos a la
    vez, apunta cuándo y lo que encontró y lo audita, cada una), con la cuenta leída otra vez antes de cada una:
    activa y administradora. Con una sola, si falla, la tarea acaba como fallida; con varias, el fallo de una sale en
    el resultado y siguen las demás."""
    for i, run in enumerate(job.runs):
        if job.cancel:
            job.state = CANCELLED
            break
        job.current_run = i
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
            result["headline"] + ".", result.get("detail", ""),
            " · ".join(f"{one['label']}: {one['headline']}" for one in result.get("tasks", [])),
            " · ".join(f"{f['label']}: {f['text']}" for f in result["figures"]), *result["notes"]) if part)
