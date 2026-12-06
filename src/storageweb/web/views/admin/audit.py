"""Auditoría: consulta, exportación CSV y limpiar ya lo que pasa de la retención."""
from __future__ import annotations

from datetime import datetime, timezone

from flask import abort, flash, redirect, render_template, request, url_for
from ... import downloads
from ...forms import choice, page_of, per_page

from .... import audit_levels
from .... import changes
from ....core import integrity, maintenance, people
from ....core import audit
from ....i18n import _, _l, ngettext
from ...context import get_db, settings
from ...guards import admin_required, audit_event
from ... import live, search
from . import bp


# --------------------------------------------------------------------------- auditoría


def _who_filter() -> tuple[str | None, str | None, str]:
    """De quién (``?u=`` el uid de una cuenta, o ``?user=`` un nombre escrito): ``(username, user_uid, el texto del
    campo)``. Una cuenta sale con todo lo suyo, también lo de antes de renombrarse (core/people.filter_of). El
    paginador y la exportación llevan los dos (``u`` manda); el formulario, solo el texto."""
    uid = request.args.get("u", "").strip() or None
    name = request.args.get("user", "").strip() or None
    username, user_uid = people.filter_of(get_db(), uid=uid, name=name)
    shown = name or ""
    if uid and not name:
        found = people.one(get_db(), uid=uid)
        shown = found.username if found is not None else ""
    return username, user_uid, shown


@bp.route("/audit")
@admin_required
def audit_log():
    username, user_uid, user_text = _who_filter()
    action = request.args.get("action", "").strip() or None
    level = _level_filter()
    size, sizes = per_page("audit_per_page")
    # Va por páginas: ordena el servidor (?sort=&order=, las cabeceras de la tabla: tables.js)
    sort = choice("sort", tuple(audit.SORTS), "ts")
    order = choice("order", ("asc", "desc"), "desc" if sort == "ts" else "asc")
    total = audit.count(get_db(), username=username, action=action, min_level=level, user_uid=user_uid)
    page, pages = page_of(total, size)
    rows = audit.recent(get_db(), limit=size, offset=(page - 1) * size, username=username, action=action,
                        min_level=level, sort=sort, descending=order == "desc", user_uid=user_uid)
    return render_template("admin/audit.html", rows=rows, user_filter=user_text, action_filter=action or "",
                           export_options=export_options(), uid_filter=request.args.get("u", "").strip(),
                           level_filter=level or "", total=total, page=page, pages=pages, page_size=size,
                           page_sizes=sizes, sort=sort, order=order,
                           retention_days=settings()["maintenance"]["audit_retention_days"],
                           last_purge=maintenance.state(get_db()).get("audit_purge"),
                           detail_names=_detail_names(), live=live.config([changes.AUDIT]))


def _detail_names() -> dict:
    """Cómo se llaman, en el modal de una entrada, las claves conocidas de un detalle «clave=valor» y algunos de sus
    valores (admin/audit.js; las demás, tal cual)."""
    return {"keys": {"change": _("What happened"), "size": _("Size"),
                     "sha256_before": _("Fingerprint before (SHA-256)"), "sha256_after": _("Fingerprint now (SHA-256)")},
            "values": {"change": {k: str(v) for k, v in integrity.SHORT.items()}}}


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


def export_options() -> list[dict]:
    """Las opciones del desplegable Exportar (CSV, JSON), con los filtros que hay puestos."""
    return downloads.export_options(
        "admin.audit_export", _l("For programs: every event with all its data"), u=request.args.get("u") or None,
        user=request.args.get("user") or None, action=request.args.get("action") or None,
        level=request.args.get("level") or None)


@bp.route("/audit/export")
@admin_required
def audit_export():
    """Toda la auditoría (o la filtrada) en CSV (con BOM para que Excel respete los acentos) o JSON (``?format=``);
    las fechas en UTC."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    username, user_uid, _text = _who_filter()
    action = request.args.get("action", "").strip() or None
    rows = audit.recent(get_db(), limit=1_000_000, username=username, action=action, min_level=_level_filter(),
                        user_uid=user_uid)
    audit_event("audit_exported", None, f"{fmt} {len(rows)} rows")
    cells = audit.csv_cells(rows) if fmt == "csv" else ([r[c] for c in audit.CSV_COLUMNS] for r in rows)
    return downloads.table_response(fmt, audit.CSV_COLUMNS, cells,
                                    f"storageweb-audit-{datetime.now(timezone.utc):%Y%m%d-%H%M}")


search.action("audit", _l("Export the audit log (CSV)"), "admin.audit_export", words="auditoría exportar csv",
              order=90)
