"""*Acceso → Carpetas compartidas*, vista *Matriz*: qué grupo entra en qué carpeta compartida y con qué nivel, en una
tabla que se cambia de una vez (core/groups.apply_access). La otra vista de la página es la Lista (``access.shares``);
la elegida se recuerda (``access.FOLDER_VIEW_KEY``). Sus rutas son del blueprint ``access``.
"""
from __future__ import annotations

from flask import flash, redirect, render_template, request, session, url_for

from ...core import groups as group_core
from ...core.audit.details import detail_of
from ...i18n import _
from ...settings import runtime_view
from ...settings.layers import CONFIG_ORIGINS
from ..context import get_db, settings
from ..guards import admin_required
from .access import FOLDER_VIEW_KEY, bp, page_rows
from .groups import _audit, _shares
from .settings.common import save_partial


def _matrix(rows, shares) -> list[dict]:
    return [{"group": r, "cells": [{"share": s, "access_level": group_core.share_level(r, s),
                                     "everyone": group_core.open_to_everyone(s)} for s in shares]}
            for r in rows]


@bp.route("/shares/matrix", methods=["GET", "POST"])
@admin_required
def matrix_view():
    """La matriz de grupos y carpetas, y guardarla de una vez. Solo se cambian las casillas que llegan y son
    distintas; las carpetas para todos y las fijadas en la configuración no se tocan. Si una no vale, no se guarda
    ninguna."""
    rows = group_core.list_all(get_db())
    if request.method == "POST":
        shares = runtime_view(settings())["storage"]["shares"]
        changes = []
        for row in rows:
            for share in list(shares):
                value = request.form.get(f"access_{row['uid']}_{share['uid']}")      # grupo y carpeta, por su uid
                if value is None or group_core.open_to_everyone(share) or share.get("origin") in CONFIG_ORIGINS:
                    continue
                current = next(s for s in shares if s["uid"] == share["uid"])
                if value != group_core.share_level(row, current):
                    try:
                        shares = group_core.apply_access(shares, row, share["uid"], value)
                    except group_core.GroupError as exc:
                        flash(exc.message, "error")
                        return redirect(url_for("access.matrix_view"))
                    changes.append(f"{group_core.label(row)}@{share['address']}:{value}")
        if changes:
            _draft, error = save_partial(lambda: {"storage": {"shares": shares}}, strict=True)
            if error:
                flash(_("The changes were not saved: %(error)s", error=error.message), "error")
                return redirect(url_for("access.matrix_view"))
            _audit("group_access_updated", None, detail_of(access=", ".join(changes)[:500]))
            flash(_("Access saved: %(count)s changes.", count=len(changes)), "ok")
        else:
            flash(_("There were no changes."), "info")
        return redirect(url_for("access.matrix_view"))
    session[FOLDER_VIEW_KEY] = "matrix"
    shares = _shares()
    names = group_core.refs(rows)
    unregistered = sorted({ref for s in shares for ref in s["groups"] if ref not in names})
    items, band = page_rows()
    return render_template("admin/groups/matrix.html", shares=shares, matrix=_matrix(rows, shares),
                           columns={r["share"]["uid"]: r for r in items}, band=band,
                           unregistered=unregistered, locked_message="",
                           group_source_labels=group_core.group_source_labels())
