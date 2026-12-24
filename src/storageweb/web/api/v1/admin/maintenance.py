"""API de administración: las tareas de mantenimiento (*Sistema → Mantenimiento*) y compactar la base de datos.

    GET    /api/v1/admin/maintenance/tasks                  las tareas, con su última ejecución y lo que encontraron
    GET    /api/v1/admin/maintenance/tasks/{name}/history   las últimas ejecuciones de una
    POST   /api/v1/admin/maintenance/runs                   ejecutar tareas ya (202: se siguen en /api/v1/jobs/{id})
    POST   /api/v1/admin/maintenance/vacuum                 compactar la base de datos

Mismas funciones que ``web/views/settings/maintenance.py``, y misma auditoría.
"""
from __future__ import annotations

from flask import abort

from .....core import database, jobs, maintenance, people
from .....i18n import _
from ....context import get_db, settings
from ....guards import audit_event
from ..common import _int_arg, _json
from .common import admin_bp


@admin_bp.route("/maintenance/tasks")
def maintenance_tasks():
    cfg, state = settings(), maintenance.state(get_db())
    results = state.get(maintenance.RESULTS_KEY) or {}
    return {"tasks": [{"name": t.name, "label": str(t.label), "available": t.available(cfg),
                       "interval_hours": t.hours(cfg),
                       "last_run_at": state.get(t.name) if isinstance(state.get(t.name), str) else None,
                       "running": maintenance.is_running(t.name),
                       "result": maintenance.describe(results.get(t.name)) if results.get(t.name) else None}
                      for t in maintenance.tasks()]}


@admin_bp.route("/maintenance/tasks/<task>/history")
def maintenance_history(task: str):
    if maintenance.find_task(task) is None:
        abort(404)
    runs = maintenance.history(get_db(), task, limit=_int_arg("limit", 50, 200))
    found = people.of_rows(get_db(), runs, id_column="created_by_id")
    return {"task": task, "runs": [_run(run, found) for run in runs]}


def _run(run: dict, found) -> dict:
    """Una ejecución como la da la API: quién la lanzó, por el uid de su cuenta (el id es interno; ``None``: la
    programada, o una cuenta que ya no existe)."""
    person = found.get(run["created_by"], id=run["created_by_id"]) if run["created_by_id"] else None
    return {**{k: v for k, v in run.items() if k != "created_by_id"}, "created_by_uid": person.uid if person else None}


@admin_bp.route("/maintenance/runs", methods=["POST"])
def maintenance_run():
    """Lanza tareas (``{"tasks": [...]}`` o ``{"all": true}``, las activas) en segundo plano: 202 con la tarea, que
    se sigue en ``/api/v1/jobs/{id}``."""
    from ....views.jobs import start_maintenance, view_of  # noqa: PLC0415 (jobs importa las vistas)
    data = _json()
    names = data.get("tasks") or []
    if not isinstance(names, list):
        abort(400, description=_("«tasks» must be a list of task names."))
    try:
        job = start_maintenance([str(n) for n in names], everything=data.get("all") is True)
    except jobs.JobError as exc:
        return {"error": exc.message}, exc.status
    return view_of(job), 202


@admin_bp.route("/maintenance/vacuum", methods=["POST"])
def maintenance_vacuum():
    before, after = database.vacuum(get_db())
    audit_event("db_vacuumed", None, database.vacuum_detail(before, after))
    return {"before": before, "after": after}
