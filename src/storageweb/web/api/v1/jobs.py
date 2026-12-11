"""API v1: las tareas en segundo plano de cada persona (lo que una operación larga responde con 202: vaciar la
papelera, ejecutar tareas de mantenimiento…).

    GET    /api/v1/jobs                         mis tareas en segundo plano
    GET    /api/v1/jobs/{job_id}                cómo va una
    POST   /api/v1/jobs/{job_id}/cancel         cancelarla

Las mismas que la web (``web/views/jobs.py``, que da su forma con ``view_of``).
"""
from __future__ import annotations

from flask import abort, g

from ....core import jobs
from .common import bp, require_write


def _job(job_id: str):
    job = jobs.get(job_id, g.user["id"])
    if job is None:
        abort(404)
    return job


@bp.route("/jobs")
def jobs_list():
    from ...views.jobs import view_of  # noqa: PLC0415
    return {"jobs": [view_of(j) for j in jobs.for_user(g.user["id"])]}


@bp.route("/jobs/<job_id>")
def jobs_get(job_id: str):
    from ...views.jobs import view_of  # noqa: PLC0415
    return view_of(_job(job_id))


@bp.route("/jobs/<job_id>/cancel", methods=["POST"])
def jobs_cancel(job_id: str):
    from ...views.jobs import view_of  # noqa: PLC0415
    require_write()
    _job(job_id)
    return view_of(jobs.cancel(job_id, g.user["id"]))
