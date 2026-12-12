"""*Mi perfil → Mi actividad* (``core/activity.py``): la tabla y la línea de tiempo (por trozos), el detalle de un
suceso y exportarla."""
from __future__ import annotations

from flask import abort, g, render_template, request, url_for

from ... import downloads, live
from .... import changes
from ....clock import file_stamp
from ....core import activity
from ....i18n import _l, format_size
from ...context import get_db, settings
from ...forms import choice, page_of, per_page, query_arg, remembered
from ...guards import audit_event, login_required
from .common import _render, bp


def _activity_filters() -> tuple[str, str, str]:
    """Los filtros de «Mi actividad»: tipo, periodo y lo buscado (los mismos para la página y para exportar)."""
    return (choice("kind", activity.KINDS, "all"), choice("period", activity.PERIODS, "30"), query_arg())


def _activity_detail(items: list[dict]) -> dict:
    """Lo que enseña el diálogo de cada entrada (static/js/profile/activity.js), por su id."""
    detail = {}
    for e in items:
        # Lo borrado ya no está en esa carpeta: abrirla no lleva a nada (si está en la papelera, el botón de la papelera)
        folder_url = (url_for("files.browse", root=e["root"], sub=e["folder"])
                      if e["root"] and e["kind"] != "account" and not e["gone"] else "")
        detail[e["id"]] = {"text": activity.plain(e), "note": activity.note(e), "icon": e["icon"], "tone": e["tone"],
                           "ts": e["ts"], "where": e["where"], "folder_url": folder_url,
                           "via": str(activity.VIA_LABELS.get(e["via"], e["via"])),
                           "ip": "" if e["by"] == "admin" else e["ip"],
                           "size": format_size(e["size"]) if e["size"] is not None else "",
                           "trash_url": url_for("trash.index", q=e["name"]) if e["to_trash"] else "",
                           "hint": e["hint"]}
    return detail


def _timeline_part(conn, cfg, user, kind: str, period: str, query: str, offset: int) -> dict:
    """Un trozo de la línea de tiempo: los días, los datos del detalle de lo que trae y la dirección del siguiente."""
    groups, following = activity.timeline(conn, cfg, user, kind, period, query, offset)
    items = [i for g in groups for i in g["run"]]
    more = (url_for("profile.activity_view", view="timeline", kind=kind, period=period, q=query or None,
                    offset=following, part=1) if following is not None else "")
    return {"activity_days": activity.days(groups, cfg), "activity_detail": _activity_detail(items),
            "activity_more": more}


def activity_context(user, cfg) -> dict:
    """«Mi actividad»: la cabecera (la semana y la cuenta), los filtros con cuántas hay de cada tipo y lo de la vista:
    una página de la tabla o el primer trozo de la línea de tiempo (por días, lo seguido junto; «Mostrar más»)."""
    conn = get_db()
    view = remembered("view", "activity_view", activity.VIEWS, "table")
    kind, period, query = _activity_filters()
    counts = {k: activity.count(conn, cfg, user, k, period, query) for k in activity.KINDS}
    context = {"activity_view": view, "activity_kind": kind, "activity_period": period, "activity_query": query,
               "activity_counts": counts, "activity_summary": activity.summary(conn, cfg, user),
               "activity_export": downloads.export_options(
                   "profile.activity_export", _l("For programs: every entry with all its data"), kind=kind, period=period,
                   q=query or None),
               "KIND_LABELS": activity.KIND_LABELS,
               "PERIOD_LABELS": activity.PERIOD_LABELS, "VIA_LABELS": activity.VIA_LABELS,
               "retention_days": cfg["maintenance"]["audit_retention_days"],
               "live": live.config([changes.activity_of(user["uid"])])}
    if view == "timeline":
        context.update(_timeline_part(conn, cfg, user, kind, period, query, 0), activity_items=counts[kind] > 0)
        return context
    size, sizes = per_page("activity_per_page")
    page, pages = page_of(counts[kind], size)
    # Va por páginas: ordena el servidor (?sort=&order=, las cabeceras de la tabla: tables.js)
    sort = choice("sort", activity.SORTS, "ts")
    order = choice("order", ("asc", "desc"), "desc" if sort == "ts" else "asc")
    items = activity.entries(conn, cfg, user, kind, period, query, limit=size, offset=(page - 1) * size, sort=sort,
                             descending=order == "desc")
    context.update(activity_items=items, activity_detail=_activity_detail(items), activity_page=page,
                   activity_pages=pages, activity_size=size, activity_sizes=sizes, activity_sort=sort,
                   activity_order=order)
    return context


@bp.route("/profile/activity")
@login_required
def activity_view():
    """«Mi actividad»: lo de la persona, sacado de la auditoría (core/activity). Con ``?part=1&offset=N``, solo el
    trozo siguiente de la línea de tiempo («Mostrar más», static/js/profile/activity.js)."""
    if request.args.get("part"):
        cfg = settings()
        if not cfg["audit"]["own_activity"]:
            abort(404)
        kind, period, query = _activity_filters()
        offset = max(0, min(request.args.get("offset", 0, type=int), 10_000_000))
        return render_template("profile/_activity_timeline.html", **_timeline_part(get_db(), cfg, g.user, kind, period, query,
                                                                             offset), VIA_LABELS=activity.VIA_LABELS)
    return _render("activity")


@bp.route("/profile/activity/export")
@login_required
def activity_export():
    """Exportar «Mi actividad» con los filtros que tenga puestos, en CSV o JSON (``downloads.EXPORT_FORMATS``)."""
    cfg = settings()
    if not cfg["audit"]["own_activity"]:
        abort(404)
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    kind, period, query = _activity_filters()
    rows = activity.export(get_db(), cfg, g.user, kind, period, query)
    audit_event("activity_exported", None, f"{fmt} {len(rows)}")
    return downloads.table_response(fmt, activity.EXPORT_HEADER, rows, f"mi-actividad-{file_stamp()}")
