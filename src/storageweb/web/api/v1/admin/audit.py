"""API de administración: la auditoría (*Seguridad → Auditoría*): leerla, exportarla y borrar lo más viejo.

    GET    /api/v1/admin/audit[?user=&action=&min_level=&sort=&order=&limit=&offset=]   la auditoría, por páginas
    GET    /api/v1/admin/audit/export[?format=csv|json&user=&action=&min_level=]   exportarla
    POST   /api/v1/admin/audit/cleanup                borrar lo más viejo que la retención

Mismas funciones que ``web/views/admin/audit.py``, y misma auditoría.
"""
from __future__ import annotations

from flask import abort, request

from .....audit_levels import RANK
from .....clock import utcnow
from .....core import audit, people
from .....core.audit.details import detail_of
from .....i18n import _
from ....context import get_db, settings
from ....downloads import EXPORT_FORMATS, table_response
from ....guards import audit_event
from ..common import _int_arg
from .common import admin_bp


def _audit_filters() -> dict:
    args = request.args
    level = args.get("min_level") or None
    if level is not None and level not in RANK:
        abort(400, description=_("«min_level» must be one of: %(names)s.", names=", ".join(RANK)))
    # De quién: ``user_uid`` (una cuenta: todo lo suyo, también con el nombre de antes) o ``user`` (un nombre; si
    # es el de una cuenta, esa cuenta)
    username, user_uid = people.filter_of(get_db(), uid=args.get("user_uid") or None, name=args.get("user") or None)
    return {"username": username, "user_uid": user_uid, "action": args.get("action") or None,
            "min_level": None if level == "debug" else level}


@admin_bp.route("/audit")
def audit_list():
    filters, conn = _audit_filters(), get_db()
    sort = request.args.get("sort", "at")
    if sort not in audit.SORTS:
        abort(400, description=_("«sort» must be one of: %(keys)s.", keys=", ".join(audit.SORTS)))
    total = audit.count(conn, **filters)
    offset, limit = _int_arg("offset", 0, total), _int_arg("limit", 100, 1000)
    rows = audit.recent(conn, limit=limit, offset=offset, sort=sort,
                        descending=request.args.get("order", "desc") == "desc", **filters)
    return {"total": total, "offset": offset, "events": [
        {k: r[k] for k in ("id", *audit.EXPORT_COLUMNS)} for r in rows]}


@admin_bp.route("/audit/export")
def audit_export():
    fmt = request.args.get("format", "csv")
    if fmt not in EXPORT_FORMATS:
        abort(400, description=_("Unknown format: %(format)s.", format=fmt))
    rows = audit.recent(get_db(), limit=1_000_000, **_audit_filters())
    audit_event("audit_exported", None, detail_of(format=fmt, count=len(rows)))
    cells = audit.csv_cells(rows) if fmt == "csv" else ([r[c] for c in audit.EXPORT_COLUMNS] for r in rows)
    return table_response(fmt, audit.EXPORT_COLUMNS, cells, f"storageweb-audit-{utcnow():%Y%m%d-%H%M}")


@admin_bp.route("/audit/cleanup", methods=["POST"])
def audit_cleanup():
    """Borra lo más antiguo que la retención (``maintenance.audit_keep_days``; sin ella, 400)."""
    days = int(settings()["maintenance"]["audit_keep_days"] or 0)
    if not days:
        abort(400, description=_("Set the audit retention first."))
    removed = audit.delete_before_days(get_db(), days)
    audit_event("audit_cleaned", None, detail_of(count=removed))
    return {"removed_count": removed}
