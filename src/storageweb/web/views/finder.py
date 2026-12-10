"""La página Buscar (``/search``) y lo que usa su JavaScript: empezar una búsqueda en segundo plano, preguntar qué
lleva, pararla y el panel de un resultado. Mismo blueprint que el explorador (``files``); este módulo lo importa
``files`` al final, como el visor.

Rutas (todas de la persona con sesión; con un token o pidiendo JSON, ``/search`` contesta en JSON en el momento):

    GET  /search                       la página (q, match, inside; las fichas y las condiciones llevan aquí)
    POST /search/runs                  empezar una búsqueda en segundo plano → {id}
    GET  /search/runs/<id>?after=N     lo nuevo desde el resultado N, y cómo va
    POST /search/runs/<id>/cancel      pararla
    GET  /search/peek                  el panel de un resultado (sus líneas con lo que coincide)
    GET  /search/duplicates            la pestaña Duplicados (filtros, cifras, una fila por archivo repetido)
    GET  /search/duplicates.csv        lo mismo, en CSV
    GET  /search/duplicates/resolve    la ventana «Quedarme con una» de un grupo (?key=; la tarea: POST /jobs dedupe)
    GET  /search/history               la pestaña Historial (?q= filtra)
    POST /search/history/pin           fijar o soltar una búsqueda del historial
    GET  /search/about                 lo que el panel de detalles del explorador cuenta de un archivo: sus copias, su
                                       historia y su huella (calculada al momento si no la tiene y es pequeña)
    POST /search/about                 lo mismo, calculando su huella aunque tarde («Calcular la huella»)

La consulta va siempre como texto en ``q`` (:mod:`storageweb.core.finder.query`): las fichas de filtro, los filtros
del panel y las condiciones de la búsqueda avanzada escriben ``q`` y vuelven aquí (sin JavaScript, igual)."""
from __future__ import annotations

import threading

from flask import abort, current_app, g, jsonify, redirect, render_template, request, url_for

from ...clock import zone_of
from ...core import backends, finder, integrity, preview, storage, trash
from ...core.preview import thumbnails
from ...core import recent as recent_core
from ...core.finder import content as finder_content
from ...core.finder import duplicates as finder_dups
from ...core.finder import query as finder_query
from ...i18n import _, _l, format_datetime, format_number, format_size, get_locale
from ...text import fold
from ..context import boot_config, get_db, settings
from .. import downloads
from ..forms import page_of, per_page, query_arg
from ..guards import login_required, root_perms, wants_json
from .files import _audit, _entry_json, _perms, _rel, _root, _viewable, bp
from .viewer import view_url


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
    if query.duplicates:                               # «duplicados:»: los grupos de copias, del índice, al momento
        if api:
            return jsonify(error=_("«duplicados:» is only on the Search page of the web.")), 400
        return _duplicates_query(cfg, query, roots)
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
    if result is not None and not api:
        finder.history.found(get_db(), g.user, query, len(result.items), result.truncated)
    if api:
        return jsonify(query=query.text, truncated=bool(result and result.truncated), items=[
            _entry_json(i, root=i["root"]["name"], path=i["rel"]) for i in (result.items if result else [])
            if not i["in_trash"]])
    return render_template("search.html", query=query, result=result, missing=missing, roots=roots,
                           tabs=_tabs("search"), dups=None,
                           history=history_view(history),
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
               "duplicates": query.duplicates,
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
    blocked = _blocked_items(items)
    out = []
    for item in items:
        root = item["root"]
        is_blocked = not item["in_trash"] and (root["name"], item["rel"]) in blocked
        if item["in_trash"]:
            place = item.get("place") or ""
            href = url_for("trash.item", uid=item["uid"])
            folder_url = url_for("trash.index")
        else:
            place = root.get("label") or root["name"]
            perms = _perms(root)
            if item["is_dir"]:
                href = url_for("files.browse", root=root["name"], sub=item["rel"])
            elif is_blocked:
                href = None             # en cuarentena: ni el visor ni la descarga lo abren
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
                    "root_name": root["name"] if root else "", "blocked": is_blocked,
                    **({"snippet": None} if is_blocked else {}),
                    "thumb": (not item["in_trash"] and not item["is_dir"] and not is_blocked
                              and thumbnails.can_thumb(item["name"], cfg["preview"]))})
    return out


def _blocked_items(items: list[dict]) -> set[tuple[str, str]]:
    """De los resultados, los archivos en cuarentena (Integridad): ``(raíz, ruta)``."""
    return _blocked_of((item["root"], item["rel"]) for item in items if not item["in_trash"] and not item["is_dir"])


def _blocked_of(pairs) -> set[tuple[str, str]]:
    """De ``pairs`` (``(raíz, ruta)``), los que están en cuarentena (Integridad), como ``(nombre de la raíz, ruta)``:
    una consulta por raíz para toda una lista."""
    by_root: dict[str, tuple[dict, list[str]]] = {}
    for root, rel in pairs:
        by_root.setdefault(root["name"], (root, []))[1].append(rel)
    return {(name, rel) for name, (root, rels) in by_root.items()
            for rel in integrity.blocked(get_db(), settings(), root, rels)}


# --------------------------------------------------------------------------- la búsqueda en segundo plano

@bp.post("/search/runs")
@login_required
def search_start():
    cfg = settings()
    data = request.get_json(silent=True) or request.form
    query = _args_query(data)
    if query.empty or query.duplicates:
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

def history_view(items: list[dict]) -> list[dict]:
    """El historial listo para pintar (``_search_macros.html``): cada búsqueda con su enlace, sus fichas (la consulta
    leída como en la página Buscar), el texto para filtrarla (``fold``), su día y su hora. También el Inicio."""
    cfg = settings()
    zone, today = zone_of(cfg), recent_core.local_today(cfg)
    out = []
    for h in items:
        query = finder.parse(h["q"], match=h["match"], inside=h["inside"], zone=zone)
        day = recent_core.local_day(cfg, h["at"]) if h["at"] else None
        out.append({**h, "url": _url(h["q"], h["match"], h["inside"]), "terms": query.terms,
                    "fold": fold(h["q"]), "day": day, "day_label": recent_core.day_label(day, today) if day else "",
                    "time": format_datetime(h["at"], "HH:mm") if h["at"] else "",
                    "when": (format_datetime(h["at"], "HH:mm") if day == today
                             else recent_core.day_label(day, today) if day else "")})
    return out


def _yes(value) -> bool:
    return value is True or str(value or "").lower() in ("1", "true", "on")


def _history_args() -> tuple[str, str, bool]:
    data = request.get_json(silent=True) or request.form
    return str(data.get("q") or ""), str(data.get("match") or "all"), _yes(data.get("inside"))


def _history_done(ok: bool, message: str = ""):
    """La respuesta de quitar, fijar o borrar: JSON para el JavaScript (``message``: su aviso); sin él, de vuelta al
    Historial."""
    if wants_json():
        return jsonify(ok=ok, **({"message": message} if message and ok else {}))
    return redirect(url_for("files.search_history"))


@bp.post("/search/history/forget")
@login_required
def search_history_forget():
    """Quitar una búsqueda del historial (la X), también si está fijada."""
    return _history_done(finder.history.forget(get_db(), g.user, *_history_args()))


@bp.post("/search/history/pin")
@login_required
def search_history_pin():
    """Fijar una búsqueda del historial (``on=1``) o soltarla: las fijadas van arriba y no se borran con el resto."""
    data = request.get_json(silent=True) or request.form
    on = _yes(data.get("on"))
    return _history_done(finder.history.pin(get_db(), g.user, *_history_args(), on=on),
                         _("Pinned: it stays on top.") if on else _("Unpinned."))


@bp.post("/search/history/clear")
@login_required
def search_history_clear():
    """Borrar el historial de búsquedas, menos las fijadas."""
    finder.history.clear(get_db(), g.user)
    return _history_done(True, _("History cleared. The pinned searches stay."))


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
    if not entry.is_dir and _blocked_of([(r, rel)]):
        # En cuarentena (Integridad): ni su contenido ni con qué abrirlo, como en el explorador
        item.update(open_url=None, download_url=None, thumb_url=None, blocked=True)
        note = _("Blocked by Integrity: it changed outside StorageWeb or no longer matches. An administrator has to release it.")
    elif entry.is_dir:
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


# --------------------------------------------------------------------------- duplicados

DUP_QUERY_GROUPS = 20               # grupos que enseña la consulta «duplicados:» (el resto, en la pestaña Duplicados)
MIN_SIZES = (("", 0), ("100KB", 100 * 1024), ("1MB", 1024 ** 2), ("10MB", 10 * 1024 ** 2), ("100MB", 100 * 1024 ** 2))


def _tabs(active: str) -> list[dict]:
    """Las pestañas de Buscar: Buscar, Duplicados (solo con el índice) e Historial."""
    tabs = [{"key": "search", "label": _("Search"), "url": url_for("files.search"), "icon": "search"}]
    if finder_dups.available(settings()):
        tabs.append({"key": "duplicates", "label": _("Duplicates"), "url": url_for("files.search_duplicates"),
                     "icon": "copy"})
    tabs.append({"key": "history", "label": _("History"), "url": url_for("files.search_history"), "icon": "clock"})
    return [{**t, "on": t["key"] == active} for t in tabs]


def _can_remove(root: dict) -> bool:
    return "delete" in root_perms(root)


def _group_view(group: finder_dups.Group, facts: dict | None = None, back: str | None = None,
                blocked: set | None = None) -> dict:
    """Un grupo listo para las plantillas: sus copias con a dónde llevan, quién subió cada una y si se puede quitar.
    ``back``: la página desde la que se ve (con sus filtros), a la que vuelve el visor al abrir su contenido.
    ``blocked``: las más antiguas en cuarentena, de :func:`_blocked_oldest` (una consulta para toda la página)."""
    keep = group.oldest
    copies = []
    for c in group.copies:
        f = (facts or {}).get((c.root["name"], c.rel)) or {}
        by = f.get("by")
        copies.append({"root": c.root["name"], "rel": c.rel, "name": c.name, "where": c.where, "folder": c.folder,
                       "remote": bool(c.root.get("location")), "oldest": c is keep, "removable": _can_remove(c.root),
                       "mtime": storage.mtime_text(c.mtime) if c.mtime else "", "target": f"{c.root['name']}:/{c.rel}",
                       "by": by, "links": f.get("links", 0), "downloads": f.get("downloads", 0),
                       "folder_url": url_for("files.browse", root=c.root["name"], sub=c.folder, focus=c.name)})
    return {"key": group.key, "name": group.name, "ext": preview.extension(group.name), "size": format_size(group.size),
            "bytes": group.size, "count": len(group.copies), "extra": format_size(group.extra), "copies": copies,
            "roots": group.roots, "kind": _kind({"name": group.name, "is_dir": False}),
            "removable": sum(1 for c in copies if c["removable"] and not c["oldest"]),
            "resolve_url": url_for("files.search_duplicates_resolve", key=group.key),
            # Ver el contenido, como en el explorador: el de la más antigua, si el visor lo abre, se puede descargar y
            # no está en cuarentena (Integridad); solo ver (sin Editar) y de vuelta a esta página
            "view_url": (view_url(keep.root["name"], keep.rel, back=back, read_only=True)
                         if _viewable(keep.name) and "download" in _perms(keep.root)
                         and (keep.root["name"], keep.rel) not in
                         (blocked if blocked is not None else _blocked_oldest([group])) else "")}


def _blocked_oldest(groups: list[finder_dups.Group]) -> set[tuple[str, str]]:
    """Las copias más antiguas de ``groups`` que están en cuarentena (Integridad): ``(raíz, ruta)``."""
    return _blocked_of((group.oldest.root, group.oldest.rel) for group in groups)


def _here() -> str:
    """Esta página con su consulta (filtros, orden, página), para volver a ella desde el visor."""
    return request.full_path.rstrip("?")


def _facts_of(groups: list[finder_dups.Group]) -> dict:
    """Quién subió cada copia, sus enlaces y descargas (``browse_core.facts``, por carpeta: cuatro consultas cada una)."""
    from ...core import browse as browse_core  # noqa: PLC0415
    by_root: dict[str, tuple[dict, list[str]]] = {}
    for group in groups:
        for c in group.copies:
            by_root.setdefault(c.root["name"], (c.root, []))[1].append(c.rel)
    out = {}
    for name, (root, rels) in by_root.items():
        for rel, f in browse_core.facts(get_db(), g.user, root, rels).items():
            out[(name, rel)] = f
    return out


def _summary_view(found: list[finder_dups.Group]) -> dict:
    got = finder_dups.summary(found)
    return {**got, "extra_text": format_size(got["extra"]), "groups_text": format_number(got["groups"]),
            "copies_text": format_number(got["copies"]),
            "top": {**got["top"], "extra_text": format_size(got["top"]["extra"])} if got["top"] else None}


def _duplicates_query(cfg: dict, query: finder.Query, roots: list[dict]):
    """La consulta con ``duplicados:`` (H1): los grupos que cumplen el resto de la consulta, agrupados por archivo o
    por carpeta (``?group=folder``)."""
    history = finder.history.note(get_db(), g.user, query)
    finder_dups.freshen(get_db(), cfg, roots)
    found = finder_dups.groups(get_db(), cfg, roots, query=query) if finder_dups.available(cfg) else []
    shown = found[:DUP_QUERY_GROUPS]
    facts = _facts_of(shown)
    _audit("search", {"name": "*"}, "", f"{query.text} ({len(found)})")
    by_folder = request.args.get("group") == "folder"
    blocked = _blocked_oldest(shown)
    groups = [_group_view(gr, facts, back=_here(), blocked=blocked) for gr in shown]
    folders = []
    if by_folder:
        index: dict[str, dict] = {}
        for gv in groups:
            for c in gv["copies"]:
                folder = index.setdefault(c["root"], {"label": c["where"].split(" / ")[0], "groups": []})
                if gv not in folder["groups"]:
                    folder["groups"].append(gv)
        folders = list(index.values())
    return render_template("search.html", query=query, result=None, missing=[], roots=roots, tabs=_tabs("search"),
                           history=history_view(history),
                           ctx=_page_context(cfg, query, roots), rows=[],
                           dups={"available": finder_dups.available(cfg), "groups": groups, "folders": folders,
                                 "by_folder": by_folder, "summary": _summary_view(found),
                                 "more": max(0, len(found) - len(shown)),
                                 "group_url": {k: url_for("files.search", q=query.text, group=k if k == "folder" else None)
                                               for k in ("file", "folder")}})


def _dup_filters(cfg: dict, roots: list[dict]) -> dict:
    sizes = dict(MIN_SIZES)
    size = request.args.get("min", "")
    sort = request.args.get("sort", "extra")
    sort = sort if sort in finder_dups.SORTS else "extra"
    order = request.args.get("order", "")
    order = order if order in ("asc", "desc") else ("desc" if sort in finder_dups.SORT_DESC else "asc")
    return {"name": query_arg("q"), "root": request.args.get("root", ""), "kind": request.args.get("kind", ""),
            "min": size if size in sizes else "", "min_bytes": sizes.get(size, 0),
            "same": request.args.get("same") == "1", "sort": sort, "order": order}


def _dup_found(cfg: dict, roots: list[dict], f: dict) -> list[finder_dups.Group]:
    return finder_dups.groups(get_db(), cfg, roots, name=f["name"], root=f["root"],
                              kind=f["kind"] if f["kind"] in finder_query.KINDS else "",
                              min_size=f["min_bytes"], same_folder=f["same"], sort=f["sort"],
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
    f = _dup_filters(cfg, roots)
    found = _dup_found(cfg, roots, f)
    size, sizes = per_page("search_duplicates")
    page, pages = page_of(len(found), size)
    shown = found[(page - 1) * size:page * size]
    facts, blocked = _facts_of(shown), _blocked_oldest(shown)
    keep = {k: v for k, v in (("q", f["name"]), ("root", f["root"]), ("kind", f["kind"]), ("min", f["min"]),
                              ("same", "1" if f["same"] else ""), ("sort", f["sort"] if f["sort"] != "extra" else ""),
                              ("order", f["order"] if (f["sort"], f["order"]) != ("extra", "desc") else ""))}
    keep = {k: v for k, v in keep.items() if v}
    export_options = downloads.export_options("files.search_duplicates_export",
                                              _l("For programs: every copy with all its data"), **keep)
    return render_template("search_duplicates.html", tabs=_tabs("duplicates"), f=f, keep=keep,
                           export_options=export_options,
                           groups=[_group_view(gr, facts, back=_here(), blocked=blocked) for gr in shown],
                           summary=_summary_view(found),
                           coverage=finder_dups.coverage(get_db(), cfg, roots),
                           page=page, pages=pages, total=len(found), size=size, sizes=sizes,
                           roots=[{"name": r["name"], "label": r.get("label") or r["name"]}
                                  for r in finder_dups.places_of(cfg, roots).values()],
                           kinds=[(k, str(v)) for k, v in finder_query.KIND_LABELS.items() if k not in ("folder", "file")],
                           min_sizes=[(k, format_size(v) if v else _("Any size")) for k, v in MIN_SIZES])


DUPLICATE_COLUMNS = ("file", "bytes", "copies", "extra_bytes", "folder", "path", "modified", "oldest", "hash_kind",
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
    rows = [[gr.name, gr.size, len(gr.copies), gr.extra, c.place_label, c.rel, storage.mtime_text(c.mtime) if c.mtime else "",
             "1" if c is gr.oldest else "", gr.kind, gr.hash] for gr in found for c in gr.copies]
    _audit("download", {"name": "*"}, "", f"duplicates.{fmt}")
    return downloads.table_response(fmt, DUPLICATE_COLUMNS, rows, "duplicados")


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
    from ...core import favorites  # noqa: PLC0415
    view = _group_view(group, _facts_of([group]))
    for c in view["copies"]:
        c["favorites"] = favorites.count_at(get_db(), g.user, c["root"], c["rel"])
    return render_template("_dedupe_modal.html", group=view,
                           shortcut_ok=bool(cfg.get("network", {}).get("public_url")))


@bp.get("/search/history")
@login_required
def search_history():
    """Buscar → Historial: arriba las fijadas; debajo, las últimas por día (una línea de tiempo), con fijar, quitar y
    borrar las no fijadas."""
    items = history_view(finder.history.entries(g.user))
    q = query_arg()
    shown = [h for h in items if fold(q) in h["fold"]] if q else items
    days: list[dict] = []
    for h in shown:
        if h["pinned"]:
            continue
        if not days or days[-1]["day"] != h["day"]:
            days.append({"day": h["day"], "label": h["day_label"], "items": []})
        days[-1]["items"].append(h)
    loose = sum(1 for h in items if not h["pinned"])
    return render_template("search_history.html", tabs=_tabs("history"), q=q, total=len(items), loose=loose,
                           most=finder.history.MAX, pinned=[h for h in shown if h["pinned"]], days=days)


@bp.route("/search/about", methods=["GET", "POST"])
@login_required
def search_about():
    """Lo que el panel de detalles del explorador cuenta de un archivo (H3): sus copias idénticas, su historia
    (movido, renombrado, copiado, subido, editado: con quién) y su huella, que se guarda en el índice. Si no la
    tiene, se calcula ya cuando es pequeña y del disco del servidor; con ``POST`` («Calcular la huella»), aunque sea
    grande o de una ubicación externa (descargarlo). Un trozo de HTML; vacío si no hay nada."""
    cfg = settings()
    r = _root(request.values.get("root", ""))
    rel = backends.clean_rel(request.values.get("path", "") or "")
    if not rel or storage.is_hidden(cfg, rel):
        abort(404)
    if _blocked_of([(r, rel)]) and not integrity.can_analyse(cfg, g.user):
        return ""          # en cuarentena: nada (sus copias e historia, solo para quien puede analizarlo)
    roots = storage.available_roots(g.user, cfg)
    finder_dups.freshen(get_db(), cfg, roots)
    can_read = "download" in _perms(r)
    if can_read:
        finder.index.fingerprint_now(get_db(), cfg, r, rel, force=request.method == "POST")
    group = finder_dups.copies_of(get_db(), cfg, roots, r, rel)
    others = []
    if group is not None:
        others = [{"where": c.where, "remote": bool(c.root.get("location")),
                   "url": url_for("files.browse", root=c.root["name"], sub=c.folder, focus=c.name)}
                  for c in group.copies if not (c.root["name"] == r["name"] and c.rel == rel)]
    events = finder_dups.history(get_db(), r, rel)
    fingerprint = finder_dups.fingerprint(get_db(), r, rel)
    return render_template("_file_about.html", others=others, place=r.get("label") or r["name"],
                           extra=format_size(group.extra) if group is not None else "",
                           dups_url=url_for("files.search_duplicates", q=backends.name_of(rel)) if others else "",
                           events=events, fingerprint=fingerprint,
                           # Sin huella aún (grande o externa): el botón que la calcula (con el índice y si se puede leer)
                           compute_url=url_for("files.search_about") if (fingerprint is None and can_read
                                                                         and finder_dups.available(cfg)) else "",
                           root_name=r["name"], rel=rel, remote=bool(r.get("location")),
                           follows_id=bool(r["backend"].kind in ("local", "smb")))
