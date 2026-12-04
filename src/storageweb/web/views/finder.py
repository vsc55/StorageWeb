"""La página Buscar (``/search``) y lo que usa su JavaScript: empezar una búsqueda en segundo plano, preguntar qué
lleva, pararla y el panel de un resultado. Mismo blueprint que el explorador (``files``); este módulo lo importa
``files`` al final, como el visor.

Rutas (todas de la persona con sesión; con un token o pidiendo JSON, ``/search`` contesta en JSON en el momento):

    GET  /search                       la página (q, match, inside; las fichas y las condiciones llevan aquí)
    POST /search/runs                  empezar una búsqueda en segundo plano → {id}
    GET  /search/runs/<id>?after=N     lo nuevo desde el resultado N, y cómo va
    POST /search/runs/<id>/cancel      pararla
    GET  /search/peek                  el panel de un resultado (sus líneas con lo que coincide)

La consulta va siempre como texto en ``q`` (:mod:`storageweb.core.finder.query`): las fichas de filtro, los filtros
del panel y las condiciones de la búsqueda avanzada escriben ``q`` y vuelven aquí (sin JavaScript, igual)."""
from __future__ import annotations

import threading

from flask import abort, current_app, g, jsonify, redirect, render_template, request, url_for

from ...clock import zone_of
from ...core import backends, finder, preview, storage, thumbnails, trash
from ...core.finder import content as finder_content
from ...core.finder import query as finder_query
from ...i18n import _, format_datetime, format_size, get_locale
from ...text import fold
from ..context import boot_config, get_db, settings
from ..forms import query_arg
from ..guards import login_required, wants_json
from .files import _audit, _entry_json, _perms, _rel, _root, _viewable, bp


# --------------------------------------------------------------------------- la consulta

def _args_query(source=None) -> finder.Query:
    source = request.args if source is None else source
    cfg = settings()
    return finder.parse(query_arg("q", source), match=str(source.get("match") or "all"),
                        inside=str(source.get("inside") or "") in ("1", "on", "true"), zone=zone_of(cfg))


def _url(q: str, match: str = "all", inside: bool = False, **extra) -> str:
    args = {"q": q.strip(), **({"match": match} if match == "any" else {}), **({"inside": "1"} if inside else {}),
            **{k: v for k, v in extra.items() if v}}
    return url_for("files.search", **args)


def _place_token(root: dict, path: str, roots: list[dict]) -> str:
    """``en:`` de una carpeta: por su nombre visible si no se repite (si no, por su nombre interno) y la ruta."""
    label = root.get("label") or root["name"]
    same = [r for r in roots if fold(r.get("label") or r["name"]) == fold(label)]
    first = label if len(same) == 1 else root["name"]
    return finder.token("in", f"{first}/{path}" if path else first)


# --- lo que añaden las fichas de filtro (sin JavaScript también: formularios GET) --------------------------------------

SIZE_PRESETS = (("<100KB", _("Less than 100 KB")), ("100KB-1MB", _("100 KB to 1 MB")), (">1MB", _("More than 1 MB")),
                (">100MB", _("More than 100 MB")), (">1GB", _("More than 1 GB")))
DATE_PRESETS = (("hoy", _("Today")), ("<7d", _("Last 7 days")), ("<30d", _("Last 30 days")),
                ("<365d", _("Last year")), (">365d", _("More than a year ago")))
FIELDS = ("name", "content", "ext", "kind", "size", "modified", "in")


def _added_tokens(source) -> list[str]:
    """Los filtros que trae un formulario de ficha (``add_<clave>``) o de condiciones (``c_field``/``c_not``/
    ``c_value``), escritos como consulta."""
    out = []
    for key in ("kind", "ext", "size", "modified", "content", "in", "trash", "name"):
        value = str(source.get(f"add_{key}") or "").strip()
        if value:
            out.append(finder.token(key, value))
    low, high = str(source.get("add_size_min") or "").strip(), str(source.get("add_size_max") or "").strip()
    unit = str(source.get("add_size_unit") or "MB")
    if low or high:
        if low and high:
            out.append(finder.token("size", f"{low}{unit}-{high}{unit}"))
        else:
            out.append(finder.token("size", f">={low}{unit}" if low else f"<={high}{unit}"))
    since, until = str(source.get("add_from") or "").strip(), str(source.get("add_to") or "").strip()
    if since or until:
        if since and until:
            out.append(finder.token("modified", f"{since}..{until}"))
        else:
            out.append(finder.token("modified", f">{since}" if since else f"<{until}"))
    return out


def _conditions(source) -> list[str] | None:
    """La búsqueda avanzada: una fila por condición (campo, «no», valor). ``None`` si no viene de ahí."""
    if "c_field" not in source:
        return None
    fields, values, nots = source.getlist("c_field"), source.getlist("c_value"), source.getlist("c_not")
    out = []
    for i, key in enumerate(fields):
        value = (values[i] if i < len(values) else "").strip()
        if key in FIELDS and value:
            out.append(finder.token(key, value, negate=(nots[i] if i < len(nots) else "") == "1"))
    return out


# --------------------------------------------------------------------------- la página

@bp.route("/search")
@login_required
def search():
    """Buscar en todas mis carpetas y en la papelera: la página (los resultados los trae su JavaScript) o, para un
    programa, el JSON en el momento."""
    cfg = settings()
    roots = storage.available_roots(g.user, cfg)
    # Lo que llega de las fichas, de las condiciones o de «buscar en esta carpeta» se escribe en q y se vuelve aquí
    api = g.get("api_token") is not None or wants_json()
    conditions = _conditions(request.args)
    added = _added_tokens(request.args)
    scope_root = request.args.get("root", "")
    if conditions is not None or added or (scope_root and not api):
        q = finder.join(*conditions) if conditions is not None else query_arg()
        if added:
            if request.args.get("add_trash"):        # la papelera, una sola vez: la nueva sustituye a la de antes
                q = " ".join(t.raw for t in finder.parse(q).terms if t.key != "trash")
            q = finder.join(q, *added)
        if scope_root:
            r = _root(scope_root)
            q = finder.join(q, _place_token(r, _rel(request.args.get("path", "")), roots))
        match = str(request.args.get("match") or "all")
        return redirect(_url(q, match, str(request.args.get("inside") or "") in ("1", "on")))
    query = _args_query()
    places, missing = finder.resolve_places(settings(), query, roots)
    if scope_root:                                     # un programa con root (y path): solo ahí, como siempre
        places = [(_root(scope_root), _rel(request.args.get("path", "")))]
    st = cfg["storage"]
    now = api or request.args.get("now") == "1"           # sin JavaScript (o un programa): en el momento
    result = None
    if now and not query.empty:
        result = finder.search(cfg, places, query, limit=st["search_max_results"], seconds=st["search_seconds"],
                               max_folders=st["search_max_folders"],
                               trash_rows=None if api else (lambda: finder.trash_items(get_db(), cfg, g.user, query,
                                                                                      st["search_max_results"])),
                               conn=get_db())
        _audit("search", {"name": "*"}, "", f"{query.text} ({len(result.items)})")
    # La página con una consulta la apunta en el historial (y ya sale en su lista); sin consulta, el de la cuenta
    # leída al empezar la petición
    history = finder.history.note(get_db(), g.user, query) if not api else []
    if api:
        return jsonify(query=query.text, truncated=bool(result and result.truncated), items=[
            _entry_json(i, root=i["root"]["name"], path=i["rel"]) for i in (result.items if result else [])
            if not i["in_trash"]])
    return render_template("search.html", query=query, result=result, missing=missing, roots=roots,
                           history=[{**h, "url": _url(h["q"], h["match"], h["inside"])} for h in history],
                           ctx=_page_context(cfg, query, roots), rows=_rows(result.items, query) if result else [])


def _page_context(cfg: dict, query: finder.Query, roots: list[dict]) -> dict:
    """Lo que la página necesita además de la consulta: las fichas (cada filtro con la consulta sin él), las filas de
    las condiciones, las opciones de cada ficha y lo que su JavaScript usa para el panel de filtros."""
    chips = [{"term": t, "url": _url(query.without(t), query.match, query.inside)} for t in query.terms]
    rows = [{"key": t.key, "not": t.negate, "value": t.raw.split(":", 1)[1].strip('"') if ":" in t.raw and t.key != "name"
             else t.raw.lstrip("-").strip('"')} for t in query.terms if t.key in FIELDS]
    kinds = [(k, str(v), finder_query.WRITE_KIND[k]) for k, v in finder_query.KIND_LABELS.items()]
    return {
        "chips": chips, "conditions": rows, "kinds": kinds, "size_presets": SIZE_PRESETS, "date_presets": DATE_PRESETS,
        "fields": [(k, str(finder_query.LABELS[k])) for k in FIELDS],
        "places": [{"token": _place_token(r, "", roots), "label": r.get("label") or r["name"]} for r in roots
                   if finder.index.searchable(cfg, r)],
        "content_on": bool(cfg["storage"].get("search_content", True)),
        "pdf": finder_content.pdf_available(),
        "base": {"q": query.text, "match": query.match, "inside": "1" if query.inside else ""},
        "js": {"q": query.text, "match": query.match, "inside": query.inside, "empty": query.empty,
               "runs": url_for("files.search_start"), "page": url_for("files.search"),
               "peek": url_for("files.search_peek"),
               "kinds": {k: {"label": str(v), "token": f"tipo:{finder_query.WRITE_KIND[k]}"}
                         for k, v in finder_query.KIND_LABELS.items()},
               "kind_of": {ext: k for k, exts in finder_query.KINDS.items() for ext in exts},
               "sizes": [{"label": str(lbl), "token": f"tamaño:{tok}"} for tok, lbl in SIZE_PRESETS],
               "dates": [{"label": str(lbl), "token": f"modificado:{tok}"} for tok, lbl in DATE_PRESETS]},
    }


def _kind(item: dict) -> str:
    if item["is_dir"]:
        return "folder"
    ext = preview.extension(item["name"])
    return next((k for k, exts in finder_query.KINDS.items() if ext in exts), "file")


def _rows(items: list[dict], query: finder.Query) -> list[dict]:
    """Los resultados listos para ``_search_rows.html``: el nombre en trozos (con lo que coincide marcado), dónde
    está, a dónde lleva y lo que el panel de filtros cuenta."""
    cfg = settings()
    needles = query.words()
    out = []
    for item in items:
        root = item["root"]
        if item["in_trash"]:
            place = item.get("place") or ""
            href = url_for("trash.item", uid=item["uid"])
            folder_url = url_for("trash.index")
        else:
            place = root.get("label") or root["name"]
            perms = _perms(root)
            if item["is_dir"]:
                href = url_for("files.browse", root=root["name"], sub=item["rel"])
            elif _viewable(item["name"]):
                href = url_for("files.view", root=root["name"], sub=item["rel"])
            elif "download" in perms:
                href = url_for("files.download", root=root["name"], sub=item["rel"])
            else:
                href = None
            folder_url = url_for("files.browse", root=root["name"], sub=item["folder"], focus=item["name"])
        out.append({**item, "parts": finder_content.highlight(item["name"], needles), "place": place,
                    "where": f"{place}{' / ' + item['folder'] if item['folder'] else ''}", "href": href,
                    "folder_url": folder_url, "kind": _kind(item), "ext": preview.extension(item["name"]),
                    "root_name": root["name"] if root else "",
                    "thumb": (not item["in_trash"] and not item["is_dir"]
                              and thumbnails.can_thumb(item["name"], cfg["preview"]))})
    return out


# --------------------------------------------------------------------------- la búsqueda en segundo plano

@bp.post("/search/runs")
@login_required
def search_start():
    cfg = settings()
    data = request.get_json(silent=True) or request.form
    query = _args_query(data)
    if query.empty:
        return jsonify(error=_("Write what you are looking for.")), 400
    roots = storage.available_roots(g.user, cfg)
    places, missing = finder.resolve_places(settings(), query, roots)
    st = cfg["storage"]
    found = finder.runs.create(g.user, query)
    _audit("search", {"name": "*"}, "", query.text)
    database = boot_config()["database"]
    args = (found, database, cfg, g.user, places)
    kwargs = {"limit": st["search_max_results"], "seconds": st["search_seconds"],
              "max_folders": st["search_max_folders"], "locale": get_locale()}
    if current_app.config.get("SW_SYNC_JOBS", current_app.testing):
        finder.runs.run(*args, **kwargs)
    else:
        threading.Thread(target=finder.runs.run, args=args, kwargs=kwargs, daemon=True,
                         name=f"storageweb-search-{found.id[:6]}").start()
    return jsonify(id=found.id, missing=missing, problems=query.problems), 201


@bp.get("/search/runs/<run_id>")
@login_required
def search_poll(run_id: str):
    found = finder.runs.get(g.user, run_id)
    if found is None:
        abort(404)
    try:
        after = max(0, int(request.args.get("after", 0)))
    except ValueError:
        after = 0
    items = found.since(after)
    html = render_template("_search_rows.html", rows=_rows(items, found.query)) if items else ""
    return jsonify(state=found.state, html=html, count=after + len(items), folders=found.folders, files=found.files,
                   read=found.read, current=found.current, truncated=found.truncated, reason=found.reason,
                   seconds=round(found.seconds(), 1))


@bp.post("/search/runs/<run_id>/cancel")
@login_required
def search_cancel(run_id: str):
    if not finder.runs.cancel(g.user, run_id):
        abort(404)
    return jsonify(ok=True)


# --------------------------------------------------------------------------- el historial

@bp.post("/search/history/forget")
@login_required
def search_history_forget():
    """Quitar una búsqueda del historial (la X de la lista). JSON para el JavaScript; sin él, vuelve a Buscar."""
    data = request.get_json(silent=True) or request.form
    found = finder.history.forget(get_db(), g.user, str(data.get("q") or ""), str(data.get("match") or "all"),
                                  str(data.get("inside") or "") in ("1", "true", "on"))
    if wants_json():
        return jsonify(ok=found)
    return redirect(url_for("files.search"))


@bp.post("/search/history/clear")
@login_required
def search_history_clear():
    """Borrar todo el historial de búsquedas."""
    finder.history.clear(get_db(), g.user)
    if wants_json():
        return jsonify(ok=True)
    return redirect(url_for("files.search"))


# --------------------------------------------------------------------------- el panel de un resultado

PEEK_LINES = 60


@bp.get("/search/peek")
@login_required
def search_peek():
    """El panel de un resultado: qué es, sus acciones y, si tiene texto, las líneas con lo que coincide."""
    cfg = settings()
    query = _args_query()
    needles = query.words()
    uid = request.args.get("uid", "")
    if uid:
        row = trash.find(get_db(), cfg, g.user, uid)
        if row is None:
            abort(404)
        row = trash.describe(cfg, row, g.user)
        item = {"name": row["name"], "is_dir": bool(row["is_dir"]), "size": format_size(int(row["size"] or 0)),
                "where": f"{row['folder_label']}{' / ' + row['where'] if row['where'] else ''}",
                "when": format_datetime(row["deleted_at"]), "by": row.get("deleted_by"), "in_trash": True,
                "href": url_for("trash.item", uid=uid)}
        return render_template("_search_peek.html", item=item, lines=[], note=_(
            "It is in the trash: restore it to open it or see what is inside."))
    r = _root(request.args.get("root", ""))
    rel = backends.clean_rel(request.args.get("path", "") or "")
    if storage.is_hidden(cfg, rel):
        abort(404)
    entry = r["backend"].stat(rel)
    if entry is None:
        abort(404)
    perms = _perms(r)
    name = backends.name_of(rel)
    folder = backends.parent_rel(rel)
    item = {"name": name, "is_dir": entry.is_dir, "size": "" if entry.is_dir else format_size(entry.size),
            "when": storage.mtime_text(entry.mtime), "in_trash": False,
            "where": f"{r.get('label') or r['name']}{' / ' + folder if folder else ''}",
            "folder_url": url_for("files.browse", root=r["name"], sub=folder, focus=name),
            "open_url": (url_for("files.browse", root=r["name"], sub=rel) if entry.is_dir else
                         url_for("files.view", root=r["name"], sub=rel) if _viewable(name) else None),
            "download_url": (url_for("files.download", root=r["name"], sub=rel)
                             if not entry.is_dir and "download" in perms else None),
            "thumb_url": (url_for("files.thumbnail", root=r["name"], sub=rel, v=int(entry.mtime or 0))
                          if not entry.is_dir and thumbnails.can_thumb(name, cfg["preview"]) else None)}
    lines, note = [], ""
    if entry.is_dir:
        note = _("A folder: open it to see what is inside.")
    elif "download" not in perms:
        note = _("You can see it is here, but not open it.")
    elif not needles:
        note = ""
    elif not finder.content_allowed(cfg, r):
        note = _("The text of the files in this place is not searched.")
    elif not finder_content.readable(name):
        note = _("This kind of file has no text to search.")
    else:
        text = finder_content.text_of(r["backend"], rel, name, entry.size, finder.engine.max_bytes(cfg))
        lines = finder_content.matching_lines(text, needles, limit=PEEK_LINES) if text else []
        if not text:
            note = _("No text could be read from it (too big, empty or damaged).")
        elif not lines:
            note = _("What you are looking for is in its name, not inside.")
    return render_template("_search_peek.html", item=item, lines=lines, note=note,
                           hits=sum(1 for ln in lines if ln.get("hit")))
