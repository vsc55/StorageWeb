"""La página Buscar (``/search``) y lo que usa su JavaScript: empezar una búsqueda en segundo plano, preguntar qué
lleva, pararla y el panel de un resultado. Mismo blueprint que el explorador (``files``). Sus pestañas Historial y
Duplicados y el panel de detalles del explorador, en sus propios módulos (``__init__.py``).

Rutas (todas de la persona con sesión; con un token o pidiendo JSON, ``/search`` contesta en JSON en el momento):

    GET  /search                       la página (q, match, search_content; las fichas y las condiciones llevan aquí)
    POST /search/runs                  empezar una búsqueda en segundo plano → {id}
    GET  /search/runs/<id>?after=N     lo nuevo desde el resultado N, y cómo va
    POST /search/runs/<id>/cancel      pararla
    GET  /search/peek                  el panel de un resultado (sus líneas con lo que coincide)

La consulta va siempre como texto en ``q`` (:mod:`storageweb.core.finder.query`): las fichas de filtro, los filtros
del panel y las condiciones de la búsqueda avanzada escriben ``q`` y vuelven aquí (sin JavaScript, igual)."""
from __future__ import annotations

from flask import abort, g, jsonify, redirect, render_template, request, url_for

from ....clock import zone_of
from ....core import backends, finder, integrity, preview, storage, trash, workers
from ....core.preview import thumbnails
from ....core import recent as recent_core
from ....core.audit.details import detail_of
from ....core.finder import content as finder_content
from ....core.finder import duplicates as finder_dups
from ....core.finder import query as finder_query
from ....i18n import _, _l, format_datetime, format_number, format_size, get_locale
from ....text import fold
from ... import background
from ...context import boot_config, get_db, settings
from ...forms import query_arg
from ...guards import audit_event, login_required, root_perms, wants_json
from ..files import _entry_json, _perms, _rel, _root, _viewable, bp
from ..viewer import view_url


# --------------------------------------------------------------------------- la consulta

def _args_query(source=None) -> finder.Query:
    source = request.args if source is None else source
    cfg = settings()
    return finder.parse(query_arg("q", source), match=str(source.get("match") or "all"),
                        search_content=str(source.get("search_content") or "") in ("1", "on", "true"), zone=zone_of(cfg))


def _url(q: str, match: str = "all", search_content: bool = False, **extra) -> str:
    args = {"q": q.strip(), **({"match": match} if match == "any" else {}), **({"search_content": "1"} if search_content else {}),
            **{k: v for k, v in extra.items() if v}}
    return url_for("files.search", **args)


def _place_token(root: dict, path: str, roots: list[dict]) -> str:
    """``en:`` de una carpeta: por su nombre visible si no se repite (si no, por su nombre interno) y la ruta."""
    label = root.get("label") or root["address"]
    same = [r for r in roots if fold(r.get("label") or r["address"]) == fold(label)]
    first = label if len(same) == 1 else root["address"]
    return finder.token("in", f"{first}/{path}" if path else first)


# --- lo que añaden las fichas de filtro (sin JavaScript también: formularios GET) --------------------------------------

SIZE_PRESETS = (("<100KB", _l("Less than 100 KB")), ("100KB-1MB", _l("100 KB to 1 MB")), (">1MB", _l("More than 1 MB")),
                (">100MB", _l("More than 100 MB")), (">1GB", _l("More than 1 GB")))
DATE_PRESETS = (("today", _l("Today")), ("<7d", _l("Last 7 days")), ("<30d", _l("Last 30 days")),
                ("<365d", _l("Last year")), (">365d", _l("More than a year ago")))
FIELDS = ("name", "content", "ext", "kind", "size", "modified", "in")


def _added_tokens(source) -> list[str]:
    """Los filtros que trae un formulario de ficha (``add_<clave>``) o de condiciones (``condition_field``/``condition_not``/
    ``condition_value``), escritos como consulta."""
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
    if "condition_field" not in source:
        return None
    fields, values, nots = source.getlist("condition_field"), source.getlist("condition_value"), source.getlist("condition_not")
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
    scope_address = request.args.get("address", "")
    if conditions is not None or added or (scope_address and not api):
        q = finder.join(*conditions) if conditions is not None else query_arg()
        if added:
            if request.args.get("add_trash"):        # la papelera, una sola vez: la nueva sustituye a la de antes
                q = " ".join(t.raw for t in finder.parse(q).terms if t.key != "trash")
            q = finder.join(q, *added)
        if scope_address:
            r = _root(scope_address)
            q = finder.join(q, _place_token(r, _rel(request.args.get("path", "")), roots))
        match = str(request.args.get("match") or "all")
        return redirect(_url(q, match, str(request.args.get("search_content") or "") in ("1", "on")))
    parsed = _args_query()
    if parsed.duplicates:                               # «duplicados:»: los grupos de copias, del índice, al momento
        if api:
            return jsonify(error=_("«duplicates:» is only on the Search page of the web.")), 400
        return _duplicates_query(cfg, parsed, roots)
    places, missing = finder.resolve_places(settings(), parsed, roots)
    if scope_address:                                     # un programa con address (y path): solo ahí, como siempre
        places = [(_root(scope_address), _rel(request.args.get("path", "")))]
    st = cfg["finder"]
    now = api or request.args.get("wait") == "1"           # sin JavaScript (o un programa): en el momento
    result = None
    if now and not parsed.empty:
        result = finder.search(cfg, g.user, places, parsed, limit=st["max_results"], seconds=st["max_seconds"],
                               max_folders=st["max_folders"],
                               trash_rows=None if api else (lambda: finder.trash_items(get_db(), cfg, g.user, parsed,
                                                                                      st["max_results"])),
                               conn=get_db())
        audit_event("search", "*:/", detail_of(query=parsed.text, count=len(result.items)))
    # La página con una consulta la apunta en el historial (y ya sale en su lista); sin consulta, el de la cuenta
    # leída al empezar la petición
    history = finder.history.note(get_db(), g.user, parsed, _history_max(cfg)) if not api else []
    if result is not None and not api:
        finder.history.found(get_db(), g.user, parsed, len(result.items), result.truncated)
    if api:
        return jsonify(query=parsed.text, truncated=bool(result and result.truncated), items=[
            _entry_json(i, address=i["root"]["address"], path=i["rel"]) for i in (result.items if result else [])
            if not i["in_trash"]])
    return render_template("files/finder.html", parsed=parsed, result=result, missing=missing, roots=roots,
                           tabs=_tabs("search"), duplicates=None,
                           history=history_view(history),
                           ctx=_page_context(cfg, parsed, roots), rows=_rows(result.items, parsed) if result else [])


def _page_context(cfg: dict, parsed: finder.Query, roots: list[dict]) -> dict:
    """Lo que la página necesita además de la consulta: las fichas (cada filtro con la consulta sin él), las filas de
    las condiciones, las opciones de cada ficha y lo que su JavaScript usa para el panel de filtros."""
    chips = [{"term": t, "url": _url(parsed.without(t), parsed.match, parsed.search_content)} for t in parsed.terms]
    rows = [{"key": t.key, "not": t.negate, "value": t.raw.split(":", 1)[1].strip('"') if ":" in t.raw and t.key != "name"
             else t.raw.lstrip("-").strip('"')} for t in parsed.terms if t.key in FIELDS]
    kind_words = finder_query.written(finder_query.WRITE_KIND)
    kinds = [(k, str(v), kind_words[k]) for k, v in finder_query.KIND_LABELS.items()]
    dates = [(finder_query.written(finder_query.WRITE_TODAY) if tok == "today" else tok, str(lbl)) for tok, lbl in DATE_PRESETS]
    return {
        "chips": chips, "conditions": rows, "kinds": kinds, "size_presets": SIZE_PRESETS, "date_presets": dates,
        "fields": [(k, str(finder_query.FIELD_LABELS[k])) for k in FIELDS],
        "places": [{"token": _place_token(r, "", roots), "label": r.get("label") or r["address"]} for r in roots
                   if finder.index.searchable(cfg, r)],
        "content_on": bool(cfg["finder"].get("content", True)),
        "pdf": finder_content.pdf_available(),
        "key_names": {k: f"{word}:" for k, word in finder_query.written(finder_query.WRITE).items()},
        "examples": {"kind": finder.token("kind", kind_words["image"]), "size": finder.token("size", ">10MB"),
                     "modified": finder.token("modified", "<7d"), "content": finder.token("content", _("purchase order")),
                     "trash": finder.token("trash", finder_query.written(finder_query.WRITE_TRASH)["only"]),
                     "duplicates": finder.token("duplicates", "")},
        "trash_words": finder_query.written(finder_query.WRITE_TRASH),
        "base": {"q": parsed.text, "match": parsed.match, "search_content": "1" if parsed.search_content else ""},
        "js": {"q": parsed.text, "match": parsed.match, "search_content": parsed.search_content, "empty": parsed.empty,
               "duplicates": parsed.duplicates,
               "runs": url_for("files.search_start"), "page": url_for("files.search"),
               "peek": url_for("files.search_peek"),
               "kinds": {k: {"label": str(v), "token": finder.token("kind", kind_words[k])}
                         for k, v in finder_query.KIND_LABELS.items()},
               "kind_of": {ext: k for k, exts in finder_query.KIND_EXTENSIONS.items() for ext in exts},
               "sizes": [{"label": str(lbl), "token": finder.token("size", tok)} for tok, lbl in SIZE_PRESETS],
               "dates": [{"label": str(lbl), "token": finder.token("modified", tok)} for tok, lbl in dates]},
    }


def _kind(item: dict) -> str:
    if item["is_dir"]:
        return "folder"
    ext = preview.extension(item["name"])
    return next((k for k, exts in finder_query.KIND_EXTENSIONS.items() if ext in exts), "file")


def _rows(items: list[dict], parsed: finder.Query) -> list[dict]:
    """Los resultados listos para ``files/_finder_rows.html``: el nombre en trozos (con lo que coincide marcado), dónde
    está, a dónde lleva y lo que el panel de filtros cuenta."""
    cfg = settings()
    needles = parsed.words()
    blocked = _blocked_items(items)
    out = []
    for item in items:
        root = item["root"]
        is_blocked = not item["in_trash"] and (root["address"], item["rel"]) in blocked
        if item["in_trash"]:
            root_label = item["root_label"]
            href = url_for("trash.item", uid=item["uid"])
            folder_url = url_for("trash.index")
        else:
            root_label = root.get("label") or root["address"]
            perms = _perms(root)
            if item["is_dir"]:
                href = url_for("files.browse", address=root["address"], path=item["rel"])
            elif is_blocked:
                href = None             # en cuarentena: ni el visor ni la descarga lo abren
            elif _viewable(item["name"]):
                href = url_for("files.view", address=root["address"], path=item["rel"])
            elif "download" in perms:
                href = url_for("files.download", address=root["address"], path=item["rel"])
            else:
                href = None
            folder_url = url_for("files.browse", address=root["address"], path=item["parent_rel"], focus=item["name"])
        out.append({**item, "parts": finder_content.highlight(item["name"], needles), "root_label": root_label,
                    "where": f"{root_label}{' / ' + item['parent_rel'] if item['parent_rel'] else ''}", "href": href,
                    "folder_url": folder_url, "kind": _kind(item), "ext": preview.extension(item["name"]),
                    "address": root["address"] if root else "", "blocked": is_blocked,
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
        by_root.setdefault(root["address"], (root, []))[1].append(rel)
    return {(name, rel) for name, (root, rels) in by_root.items()
            for rel in integrity.blocked(get_db(), settings(), root, rels)}


# --------------------------------------------------------------------------- la búsqueda en segundo plano

@bp.post("/search/runs")
@login_required
def search_start():
    """Empieza una búsqueda en segundo plano y contesta enseguida con su ``id`` (``201``; ``503`` si ya esperan
    demasiadas): los resultados se piden aparte. ``missing``: las carpetas de la consulta que no
    existen; ``problems``: lo que no se entendió. En las pruebas busca aquí mismo."""
    cfg = settings()
    data = request.get_json(silent=True) or request.form
    parsed = _args_query(data)
    if parsed.empty or parsed.duplicates:
        return jsonify(error=_("Write what you are looking for.")), 400
    roots = storage.available_roots(g.user, cfg)
    places, missing = finder.resolve_places(settings(), parsed, roots)
    st = cfg["finder"]
    found = finder.runs.create(g.user, parsed)
    audit_event("search", "*:/", detail_of(query=parsed.text))
    database = boot_config()["database"]
    args = (found, database, cfg, g.user, places)
    kwargs = {"limit": st["max_results"], "seconds": st["max_seconds"],
              "max_folders": st["max_folders"], "locale": get_locale()}
    try:
        background.launch("search", finder.runs.run, *args, cancel=lambda: finder.runs.stop(found),
                          turn=background.Turn(workers.SEARCHES, g.user["id"], found), **kwargs)
    except workers.QueueFullError as exc:
        finder.runs.discard(found)
        return jsonify(error=exc.message), 503
    return jsonify(id=found.id, missing=missing, problems=parsed.problems), 201


@bp.get("/search/runs/<run_id>")
@login_required
def search_poll(run_id: str):
    cfg = settings()
    found = finder.runs.get(g.user, run_id, zone_of(cfg))
    if found is None:
        abort(404)
    try:
        after = max(0, int(request.args.get("after", 0)))
    except ValueError:
        after = 0
    items, count = finder.runs.items_since(found, after, storage.available_roots(g.user, cfg))
    html = render_template("files/_finder_rows.html", rows=_rows(items, found.parsed)) if items else ""
    return jsonify(state=found.state, waiting=found.waiting, html=html, count=count,
                   folder_count=found.folder_count, files=found.files, read=found.read,
                   current_item=found.current_item, truncated=found.truncated, reason=found.reason,
                   duration_seconds=round(found.seconds(), 1))


@bp.post("/search/runs/<run_id>/cancel")
@login_required
def search_cancel(run_id: str):
    if not finder.runs.cancel(g.user, run_id):
        abort(404)
    return jsonify(ok=True)


# --------------------------------------------------------------------------- el historial (sus rutas: history.py)

def history_view(items: list[dict]) -> list[dict]:
    """El historial listo para pintar (``files/_finder_macros.html``): cada búsqueda con su enlace, sus fichas (la consulta
    leída como en la página Buscar), el texto para filtrarla (``fold``), su día y su hora. También el Inicio."""
    cfg = settings()
    zone, today = zone_of(cfg), recent_core.local_today(cfg)
    out = []
    for h in items:
        parsed = finder.parse(h["q"], match=h["match"], search_content=h["search_content"], zone=zone)
        day = recent_core.local_day(cfg, h["at"]) if h["at"] else None
        out.append({**h, "url": _url(h["q"], h["match"], h["search_content"]), "terms": parsed.terms,
                    "fold": fold(h["q"]), "day": day, "day_label": recent_core.day_label(day, today) if day else "",
                    "time_text": format_datetime(h["at"], "HH:mm") if h["at"] else "",
                    "at_text": (format_datetime(h["at"], "HH:mm") if day == today
                                else recent_core.day_label(day, today) if day else "")})
    return out


# --------------------------------------------------------------------------- el panel de un resultado

PEEK_LINES = 60


@bp.get("/search/peek")
@login_required
def search_peek():
    """El panel de un resultado: qué es, sus acciones y, si tiene texto, las líneas con lo que coincide."""
    cfg = settings()
    parsed = _args_query()
    needles = parsed.words()
    uid = request.args.get("trash_uid", "")
    if uid:
        row = trash.find(get_db(), cfg, g.user, uid)
        if row is None:
            abort(404)
        row = trash.describe(cfg, row, g.user)
        item = {"name": row["name"], "is_dir": bool(row["is_dir"]), "size_text": format_size(int(row["size"] or 0)),
                "where": f"{row['root_label']}{' / ' + row['parent_rel'] if row['parent_rel'] else ''}",
                "at_text": format_datetime(row["deleted_at"]), "deleted_by": row.get("deleted_by"), "in_trash": True,
                "href": url_for("trash.item", uid=uid)}
        return render_template("files/_finder_peek.html", item=item, lines=[], note=_(
            "It is in the trash: restore it to open it or see what is inside."))
    r = _root(request.args.get("address", ""))
    rel = backends.clean_rel(request.args.get("path", "") or "")
    if storage.is_hidden(cfg, rel):
        abort(404)
    entry = r["backend"].stat(rel)
    if entry is None:
        abort(404)
    perms = _perms(r)
    name = backends.name_of(rel)
    parent_rel = backends.parent_rel(rel)
    item = {"name": name, "is_dir": entry.is_dir, "size_text": "" if entry.is_dir else format_size(entry.size),
            "at_text": storage.mtime_text(entry.mtime), "in_trash": False,
            "where": f"{r.get('label') or r['address']}{' / ' + parent_rel if parent_rel else ''}",
            "folder_url": url_for("files.browse", address=r["address"], path=parent_rel, focus=name),
            "open_url": (url_for("files.browse", address=r["address"], path=rel) if entry.is_dir else
                         url_for("files.view", address=r["address"], path=rel) if _viewable(name) else None),
            "download_url": (url_for("files.download", address=r["address"], path=rel)
                             if not entry.is_dir and "download" in perms else None),
            "thumb_url": (url_for("files.thumbnail", address=r["address"], path=rel, v=int(entry.mtime or 0))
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
    return render_template("files/_finder_peek.html", item=item, lines=lines, note=note,
                           hits=sum(1 for ln in lines if ln.get("hit")))


# --------------------------------------------------------------------------- duplicados (la pestaña: duplicates.py)

DUP_QUERY_GROUPS = 20               # grupos que enseña la consulta «duplicados:» (el resto, en la pestaña Duplicados)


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
        f = (facts or {}).get((c.root["address"], c.rel)) or {}
        author = f.get("author")
        copies.append({"address": c.root["address"], "root_key": c.root["key"], "rel": c.rel, "name": c.name, "where": c.where,
                       "parent_rel": c.parent_rel,
                       "remote": bool(c.root.get("location_uid")), "oldest": c is keep, "removable": _can_remove(c.root),
                       "to_trash": trash.enabled_for(settings(), c.root),
                       "mtime_text": storage.mtime_text(c.mtime) if c.mtime else "", "target": f"{c.root['address']}:/{c.rel}",
                       "author": author, "links": f.get("links", 0), "downloads": f.get("downloads", 0),
                       "folder_url": url_for("files.browse", address=c.root["address"], path=c.parent_rel, focus=c.name)})
    return {"key": group.key, "name": group.name, "ext": preview.extension(group.name), "size": group.size, "size_text": format_size(group.size),
            "count": len(group.copies), "extra": format_size(group.extra), "copies": copies,
            "roots": group.roots, "kind": _kind({"name": group.name, "is_dir": False}),
            "removable_count": sum(1 for c in copies if c["removable"] and not c["oldest"]),
            "resolve_url": url_for("files.search_duplicates_resolve", key=group.key),
            # Ver el contenido, como en el explorador: el de la más antigua, si el visor lo abre, se puede descargar y
            # no está en cuarentena (Integridad); solo ver (sin Editar) y de vuelta a esta página
            "view_url": (view_url(keep.root["address"], keep.rel, next_url=back, read_only=True)
                         if _viewable(keep.name) and "download" in _perms(keep.root)
                         and (keep.root["address"], keep.rel) not in
                         (blocked if blocked is not None else _blocked_oldest([group])) else "")}


def _blocked_oldest(groups: list[finder_dups.Group]) -> set[tuple[str, str]]:
    """Las copias más antiguas de ``groups`` que están en cuarentena (Integridad): ``(raíz, ruta)``."""
    return _blocked_of((group.oldest.root, group.oldest.rel) for group in groups)


def _here() -> str:
    """Esta página con su consulta (filtros, orden, página), para volver a ella desde el visor."""
    return request.full_path.rstrip("?")


def _facts_of(groups: list[finder_dups.Group]) -> dict:
    """Quién subió cada copia, sus enlaces y descargas (``browse_core.facts``, por carpeta: cuatro consultas cada una)."""
    from ....core import browse as browse_core  # noqa: PLC0415
    by_root: dict[str, tuple[dict, list[str]]] = {}
    for group in groups:
        for c in group.copies:
            by_root.setdefault(c.root["address"], (c.root, []))[1].append(c.rel)
    out = {}
    for name, (root, rels) in by_root.items():
        for rel, f in browse_core.facts(get_db(), g.user, root, rels).items():
            out[(name, rel)] = f
    return out


def _summary_view(found: list[finder_dups.Group]) -> dict:
    got = finder_dups.summary(found)
    return {**got, "extra_text": format_size(got["extra"]), "group_count_text": format_number(got["group_count"]),
            "copy_count_text": format_number(got["copy_count"]),
            "top": {**got["top"], "extra_text": format_size(got["top"]["extra"])} if got["top"] else None}


def _history_max(cfg: dict) -> int:
    """Las búsquedas que recuerda el historial de cada persona (``finder.max_history``)."""
    return int(cfg["finder"].get("max_history", finder.history.MAX_SEARCHES))


def _duplicates_query(cfg: dict, parsed: finder.Query, roots: list[dict]):
    """La consulta con ``duplicados:`` (H1): los grupos que cumplen el resto de la consulta, agrupados por archivo o
    por carpeta (``?group_by=folder``)."""
    history = finder.history.note(get_db(), g.user, parsed, _history_max(cfg))
    finder_dups.freshen(get_db(), cfg, roots)
    found = finder_dups.groups(get_db(), cfg, roots, parsed=parsed) if finder_dups.available(cfg) else []
    shown = found[:DUP_QUERY_GROUPS]
    facts = _facts_of(shown)
    audit_event("search", "*:/", detail_of(query=parsed.text, count=len(found)))
    by_folder = request.args.get("group_by") == "folder"
    blocked = _blocked_oldest(shown)
    groups = [_group_view(gr, facts, back=_here(), blocked=blocked) for gr in shown]
    folders = []
    if by_folder:
        index: dict[str, dict] = {}
        for gv in groups:
            for c in gv["copies"]:
                folder = index.setdefault(c["address"], {"label": c["where"].split(" / ")[0], "groups": []})
                if gv not in folder["groups"]:
                    folder["groups"].append(gv)
        folders = list(index.values())
    return render_template("files/finder.html", parsed=parsed, result=None, missing=[], roots=roots, tabs=_tabs("search"),
                           history=history_view(history),
                           ctx=_page_context(cfg, parsed, roots), rows=[],
                           duplicates={"available": finder_dups.available(cfg), "groups": groups, "folders": folders,
                                 "by_folder": by_folder, "summary": _summary_view(found),
                                 "more_count": max(0, len(found) - len(shown)),
                                 "group_url": {k: url_for("files.search", q=parsed.text, group_by=k if k == "folder" else None)
                                               for k in ("file", "folder")}})


