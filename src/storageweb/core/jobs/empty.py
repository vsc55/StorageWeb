"""Vaciar la papelera (o lo de una carpeta de ella) por tandas, sin leerla entera, con una sola entrada de
auditoría.
"""
from __future__ import annotations

from .. import audit, trash
from ..audit.details import detail_of
from .registry import CANCELLED, DONE, STOPPED, Job, _account, _trash_allowed


def _empty(conn, cfg: dict, job: Job, root_key: str, ip: str | None) -> None:
    """Vaciar: todo lo que la persona ve en la papelera (``root_key``: de esa carpeta), por tandas. La cuenta se lee otra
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
        for row in trash.each_visible(conn, cfg, user_of, root_key):
            if job.cancel:
                job.state = CANCELLED
                break
            job.current_item = row["name"]
            try:
                trash.purge(conn, cfg, row, who, root=root_of(row), ip=ip, log=False)
                job.done += 1
            except trash.TrashError as exc:
                job.fail(exc.message)
            job.total = max(job.total, job.done + len(job.errors))
        else:
            if state["user"] is None:
                job.state, job.reason = STOPPED, state["reason"]
            else:
                job.state = DONE
    finally:
        if job.done:
            audit.log(conn, "trash_emptied", None, username=who, ip=ip, detail=detail_of(count=job.done, root_key=root_key))
