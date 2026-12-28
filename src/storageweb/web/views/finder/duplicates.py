"""La pestaña Duplicados de Buscar (core/finder/duplicates.py): ``GET /search/duplicates`` (filtros, cifras, una fila
por archivo repetido), ``/search/duplicates/export`` (CSV o JSON) y ``/search/duplicates/resolve`` (la ventana
«Quedarme con una» de un grupo, ``?key=``; la tarea, ``POST /jobs`` dedupe). Lo que comparte con la consulta
``duplicados:`` de la página Buscar está en ``search.py``.
"""
from __future__ import annotations

from flask import abort, g, redirect, render_template, request, url_for

from ....clock import iso_from_ts
from ....core import storage, trash
from ....core.audit.details import detail_of
from ....core.finder import duplicates as finder_dups
from ....core.finder import query as finder_query
from ....i18n import _, _l, format_size
from ... import downloads
from ...context import get_db, settings
from ...forms import page_of, per_page, query_arg
from ...guards import audit_event, login_required
from ..files import bp
from .search import _blocked_oldest, _can_remove, _facts_of, _group_view, _here, _summary_view, _tabs


MIN_SIZES = (("", 0), ("100KB", 100 * 1024), ("1MB", 1024 ** 2), ("10MB", 10 * 1024 ** 2), ("100MB", 100 * 1024 ** 2))


def _dup_filters(cfg: dict, roots: list[dict]) -> dict:
    sizes = dict(MIN_SIZES)
    size = request.args.get("min_size", "")
    sort = request.args.get("sort", "extra")
    sort = sort if sort in finder_dups.SORTS else "extra"
    order = request.args.get("order", "")
    order = order if order in ("asc", "desc") else ("desc" if sort in finder_dups.SORT_DESC else "asc")
    return {"name": query_arg("q"), "address": request.args.get("address", ""), "kind": request.args.get("kind", ""),
            "min_size": size if size in sizes else "", "min_bytes": sizes.get(size, 0),
            "same_folder": request.args.get("same_folder") == "1", "sort": sort, "order": order}


def _dup_found(cfg: dict, roots: list[dict], f: dict) -> list[finder_dups.Group]:
    return finder_dups.groups(get_db(), cfg, roots, name=f["name"], address=f["address"],
                              kind=f["kind"] if f["kind"] in finder_query.KIND_EXTENSIONS else "",
                              min_size=f["min_bytes"], same_folder=f["same_folder"], sort=f["sort"],
                              descending=f["order"] == "desc")


@bp.get("/search/duplicates")
@login_required
def search_duplicates():
    """Buscar → Duplicados (H2): las cifras, los filtros y una fila por archivo repetido (sus copias, al desplegarla),
    con «Dejar la más antigua» para los elegidos."""
    cfg = settings()
    if not finder_dups.available(cfg):
        return redirect(url_for("files.search"))
    roots = storage.available_roots(g.user, cfg)
    finder_dups.freshen(get_db(), cfg, roots)
    filters = _dup_filters(cfg, roots)
    found = _dup_found(cfg, roots, filters)
    size, sizes = per_page("search_duplicates_per_page")
    page, pages = page_of(len(found), size)
    shown = found[(page - 1) * size:page * size]
    facts, blocked = _facts_of(shown), _blocked_oldest(shown)
    keep = {k: v for k, v in (("q", filters["name"]), ("address", filters["address"]), ("kind", filters["kind"]),
                              ("min_size", filters["min_size"]), ("same_folder", "1" if filters["same_folder"] else ""),
                              ("sort", filters["sort"] if filters["sort"] != "extra" else ""),
                              ("order", filters["order"] if (filters["sort"], filters["order"]) != ("extra", "desc") else ""))}
    keep = {k: v for k, v in keep.items() if v}
    export_options = downloads.export_options("files.search_duplicates_export",
                                              _l("For programs: every copy with all its data"), **keep)
    return render_template("files/finder_duplicates.html", tabs=_tabs("duplicates"), filters=filters, keep=keep,
                           export_options=export_options,
                           groups=[_group_view(gr, facts, back=_here(), blocked=blocked) for gr in shown],
                           summary=_summary_view(found),
                           all_to_trash=all(trash.enabled_for(cfg, r) for r in roots if _can_remove(r)),
                           coverage=finder_dups.coverage(get_db(), cfg, roots),
                           page=page, pages=pages, total=len(found), size=size, sizes=sizes,
                           roots=[{"address": r["address"], "label": r.get("label") or r["address"]}
                                  for r in finder_dups.places_of(cfg, roots).values()],
                           kinds=[(k, str(v)) for k, v in finder_query.KIND_LABELS.items() if k not in ("folder", "file")],
                           min_sizes=[(k, format_size(v) if v else _("Any size")) for k, v in MIN_SIZES])


EXPORT_COLUMNS = ("name", "size", "count", "extra_size", "root_label", "path", "modified_at", "is_oldest", "hash_kind",
                  "hash")


@bp.get("/search/duplicates/export")
@login_required
def search_duplicates_export():
    """Lo de la pestaña Duplicados, con sus filtros, en CSV o JSON (``?format=``): una fila por copia."""
    fmt = request.args.get("format", "csv")
    if fmt not in downloads.EXPORT_FORMATS:
        abort(404)
    cfg = settings()
    roots = storage.available_roots(g.user, cfg)
    found = _dup_found(cfg, roots, _dup_filters(cfg, roots)) if finder_dups.available(cfg) else []
    rows = [[gr.name, gr.size, len(gr.copies), gr.extra, c.place_label, c.rel, iso_from_ts(c.mtime) if c.mtime else "",
             c is gr.oldest, gr.kind, gr.hash] for gr in found for c in gr.copies]
    audit_event("duplicates_exported", None, detail_of(format=fmt, count=len(rows)))
    return downloads.table_response(fmt, EXPORT_COLUMNS, rows, "duplicates")


@bp.get("/search/duplicates/resolve")
@login_required
def search_duplicates_resolve():
    """La ventana «Quedarme con una» de un grupo (H4): cuál se queda, qué se sabe de cada copia (enlaces, descargas,
    favoritos) y qué pasa con las otras. La tarea la empieza su formulario con ``POST /jobs`` (``dedupe``)."""
    cfg = settings()
    roots = storage.available_roots(g.user, cfg)
    group = finder_dups.find(get_db(), cfg, roots, request.args.get("key", ""))
    if group is None:
        abort(404)
    from ....core import favorites  # noqa: PLC0415
    view = _group_view(group, _facts_of([group]))
    for c in view["copies"]:
        c["favorites"] = favorites.count_at(get_db(), g.user, c["root_key"], c["rel"])
    return render_template("files/_dedupe_modal.html", group=view,
                           shortcut_ok=bool(cfg.get("network", {}).get("public_url")))
