"""Auditoría: consulta, exportación CSV y limpiar ya lo que pasa de la retención."""
from __future__ import annotations

from datetime import datetime, timezone

from flask import flash, redirect, render_template, request, url_for
from ...downloads import csv_response
from ...forms import choice, page_of, per_page

from .... import audit_levels
from .... import changes
from ....core import maintenance
from ....db.repositories import audit
from ....i18n import _, _l, ngettext
from ...context import get_db, settings
from ...guards import admin_required, audit_event
from ... import live, search
from . import bp


# --------------------------------------------------------------------------- auditoría


@bp.route("/audit")
@admin_required
def audit_log():
    username = request.args.get("user", "").strip() or None
    action = request.args.get("action", "").strip() or None
    level = _level_filter()
    size, sizes = per_page("audit_per_page")
    # Va por páginas: ordena el servidor (?sort=&order=, las cabeceras de la tabla: tables.js)
    sort = choice("sort", tuple(audit.SORTS), "ts")
    order = choice("order", ("asc", "desc"), "desc" if sort == "ts" else "asc")
    total = audit.count(get_db(), username=username, action=action, min_level=level)
    page, pages = page_of(total, size)
    rows = audit.recent(get_db(), limit=size, offset=(page - 1) * size, username=username, action=action,
                        min_level=level, sort=sort, descending=order == "desc")
    return render_template("admin/audit.html", rows=rows, user_filter=username or "", action_filter=action or "",
                           level_filter=level or "", total=total, page=page, pages=pages, page_size=size,
                           page_sizes=sizes, sort=sort, order=order,
                           retention_days=settings()["maintenance"]["audit_retention_days"],
                           last_purge=maintenance.state(get_db()).get("audit_purge"),
                           live=live.config([changes.AUDIT]))


@bp.route("/audit/purge", methods=["POST"])
@admin_required
def audit_purge():
    """Limpiar ya: borra las entradas más antiguas que la retención (lo mismo que hace cada día la tarea
    *Retención de la auditoría*)."""
    days = settings()["maintenance"]["audit_retention_days"]
    if not days:
        flash(_("Set the audit retention first."), "error")
    else:
        removed = maintenance.purge_audit(get_db(), days)
        audit_event("audit_purged", None, str(removed))
        flash(ngettext("%(num)s audit entry removed.", "%(num)s audit entries removed.", removed), "info")
    return redirect(url_for("admin.audit_log"))


def _level_filter() -> str | None:
    """``?level=``: de ese nivel hacia arriba (``debug`` o nada = todos)."""
    level = request.args.get("level", "").strip()
    return level if level in audit_levels.RANK and level != "debug" else None


@bp.route("/audit/export.csv")
@admin_required
def audit_export():
    """Toda la auditoría (o la filtrada) en CSV, con BOM para que Excel respete los acentos."""
    username = request.args.get("user", "").strip() or None
    action = request.args.get("action", "").strip() or None
    rows = audit.recent(get_db(), limit=1_000_000, username=username, action=action, min_level=_level_filter())
    audit_event("audit_exported", None, f"{len(rows)} rows")
    return csv_response(["ts", "level", "username", "action", "target", "ip", "detail"],
                        ([r["ts"], r["level"], r["username"] or "", r["action"], r["target"] or "", r["ip"] or "",
                          r["detail"] or ""] for r in rows),
                        f"storageweb-audit-{datetime.now(timezone.utc):%Y%m%d-%H%M}.csv")


search.action("audit", _l("Export the audit log (CSV)"), "admin.audit_export", words="auditoría exportar csv",
              order=90)
