"""Sistema → Papelera (la sección ``trash``): *Ahora* (solo datos del periodo: ``core/trash/page``), los ajustes de
*General* y *Limpieza* (el formulario de ``access_forms._trash``), lo que hacen las tareas (con «Ejecutar ahora», un
trabajo en segundo plano como en Mantenimiento) y *Carpetas*, la papelera de cada carpeta con Exportar."""
from __future__ import annotations

from flask import abort, request

from ....core import periods, trash
from ....core.audit.details import detail_of
from ....core.trash import page as trash_page
from ....i18n import _l
from ...context import get_db, settings
from ...forms import remembered
from ...guards import admin_required, audit_event
from ... import downloads
from . import bp

# La tabla de Carpetas, en CSV o JSON
EXPORT_COLUMNS = ("root_label", "count", "size", "size_complete", "limit", "percent", "oldest_at")


def context(cfg: dict) -> dict:
    """Lo de la página: *Ahora* del periodo elegido (24 h, 7 días, 30 días o todo: core/periods, recordado), la
    papelera de cada carpeta, quién la ve, las tareas, lo que eliminó la limpieza en el último mes, las ubicaciones
    donde mandar a la papelera es lento y la banda."""
    conn = get_db()
    period = remembered("period", "trash_period", list(periods.PERIODS), periods.DEFAULT_PERIOD)
    folders = trash_page.usage(conn, cfg)
    who = trash_page.who_sees(conn, cfg)
    with_trash, shares = trash_page.shares_with_trash(cfg)
    totals = {"count": sum(p["count"] for p in folders), "size": sum(p["size"] for p in folders),
              "partial_items": sum(p["partial_items"] for p in folders), "folders": len(folders),
              "oldest_at": min((p["oldest_at"] for p in folders if p["oldest_at"]), default=None)}
    near = [p for p in folders if p["near"]]
    only_admins = trash_page.only_admins(who)
    # La banda: naranja si hay papeleras cerca de su límite o solo los administradores la ven (nadie más restaura)
    band = {"tone": "warn" if cfg["trash"]["enabled"] and (near or only_admins) else "ok", "only_admins": only_admins}
    return {"trash_now": trash_page.overview(conn, cfg, period), "trash_usage": folders, "trash_near": near, "trash_totals": totals,
            "trash_band": band, "trash_who": who, "trash_tasks": trash_page.tasks(conn), "trash_cleaned": trash_page.cleaned(conn),
            "trash_shares": {"with": with_trash, "of": shares}, "trash_slow": slow_locations(cfg),
            "trash_near_limit": trash.NEAR_LIMIT,
            "period_labels": periods.PERIOD_LABELS, "flow_labels": trash_page.FLOW_LABELS,
            "flow_series": trash_page.FLOW_SERIES, "why_labels": trash_page.REASON_LABELS, "why_series": trash_page.REASON_SERIES,
            "trash_export_options": downloads.export_options("settings.trash_usage_export",
                                                           _l("For programs: every folder with all its data"))}


def slow_locations(cfg: dict) -> list[str]:
    """Las ubicaciones donde mandar a la papelera copia cada archivo (S3, Azure)."""
    return [loc.get("label") or loc["uid"] for loc in cfg["storage"]["locations"] if trash.slow_location(cfg, loc["uid"])]


@bp.route("/trash/usage/export")
@admin_required
def trash_usage_export():
    """La tabla de Carpetas en CSV o JSON (``?format=``)."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    rows = [[p["label"], p["count"], p["size"], not p["partial_items"], p["limit"], p["percent"], p["oldest_at"] or ""]
            for p in trash_page.usage(get_db(), settings())]
    audit_event("trash_exported", None, detail_of(format=fmt, count=len(rows)))
    return downloads.table_response(fmt, EXPORT_COLUMNS, rows, "trash-folders")
