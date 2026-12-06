"""Explorador de archivos: listar, subir, descargar, crear carpetas, renombrar y borrar (el visor y el editor, en
``viewer.py``, son rutas de este mismo blueprint).

Las operaciones van al ``backend`` de cada raíz (disco local, S3 o SMB) con rutas relativas a ella.
"""
from __future__ import annotations

import time
from datetime import date, timedelta

from flask import (Blueprint, abort, current_app, flash, g, jsonify, make_response, redirect, render_template, request,
                   session, url_for)

from ... import patterns
from ... import metrics
from ...core import backends, favorites, links, preview, storage, thumbnails, trash
from ...core import recent as recent_core
from ...core import home as home_core
from ...core import uploads as uploads_core
from ...core import files as files_core
from ...core import quota
from ...core.finder import duplicates as finder_dups
from ...core.permissions import PERMISSION_LABELS
from ...core.security import PathError, safe_filename
from ...i18n import _, format_date, format_size, ngettext
from ..context import boot_config, get_db, people_for, person, settings, vscode_link
from ...settings.errors import UserError
from .. import live
from ...changes import RECENT, TRASH, recent_of
from ..downloads import send_entry, zip_response
from ..forms import choice, date_arg, date_filter, flash_outcome, next_url, page_of, query_arg, remembered
from ..guards import (audit_event, audit_path, client_ip, deny, login_required, missing_reason, require_available,
                      require_unblocked,
                      require_write,
                      root_perms, safe_next, transfer_guard, wants_json)
from ...clock import iso_from_ts, local_today

bp = Blueprint("files", __name__)
# Los envíos que solo leen (descargar varios en un ZIP): un token de solo lectura sí puede
READING_POSTS = frozenset({"files.zip_selection"})


@bp.before_request
def _read_tokens_only_read():
    """Con un token de solo lectura, nada de lo que cambia algo: ni los archivos (eso ya lo recortan los permisos)
    ni lo de la cuenta (favoritos, «Recientes»). Para todo el blueprint: una ruta nueva no puede olvidarlo."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.endpoint not in READING_POSTS:
        require_write()


def _root(name: str) -> dict:
    try:
        return require_available(storage.find_root(g.user, settings(), name))
    except storage.RootNotFound as exc:
        abort(404, description=str(exc) or None)


def _rel(sub: str) -> str:
    try:
        rel = backends.clean_rel(sub)
    except PathError:
        abort(404)
    if storage.is_hidden(settings(), rel):
        abort(404)  # oculto para todos (storage.hidden): como si no existiera
    return rel


def _stat(root: dict, rel: str):
    try:
        return root["backend"].stat(rel)
    except backends.BackendError as exc:
        abort(502, description=exc.message)


def _perms(root: dict) -> frozenset[str]:
    return root_perms(root)


def _require(root: dict, perm: str) -> None:
    if perm in _perms(root):
        return
    reason = missing_reason(root, (perm,))    # en X-StorageWeb-Reason, como en la unidad de red (read_only…)
    if root["read_only"] and perm != "download":
        deny(403, reason, _("This folder is read-only."))
    deny(403, reason, _("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS[perm]).lower()))


_audit = audit_path
RECENT_CHUNK = 40           # «Recientes»: cuántos trae cada trozo (la página, el primero; los demás, al bajar)


def _viewable(name: str) -> bool:
    """Si el archivo se abre en el visor (según ``preview.*``); para las plantillas del explorador y la búsqueda."""
    return preview.kind_of(name, settings()["preview"]) is not None


def _with_copies(root: dict, facts: dict) -> None:
    """La columna *Copias*: cuántas veces está cada archivo (con él) en lo que ve esta persona (del índice)."""
    counts = finder_dups.counts(get_db(), settings(), storage.available_roots(g.user, settings()), root, list(facts))
    for rel, item in facts.items():
        item["copies"] = counts.get(rel, 0)


def _thumbable(name: str) -> bool:
    """Si el archivo tiene miniatura (``preview.thumbnails``, Pillow y una imagen que abre el visor)."""
    return thumbnails.can_thumb(name, settings()["preview"])


def _back(root: dict, rel: str):
    return redirect(url_for("files.browse", root=root["name"], sub=rel))


def _file(root_name: str, sub: str, *perms: str, analysis: bool = False) -> tuple[dict, str, backends.Entry]:
    """Lo que piden las vistas de un archivo: su raíz, los permisos (``download`` y los que se añadan), la ruta
    limpia y el archivo (404 si no existe o es una carpeta; 423 si Integridad lo bloquea: ver, descargar, editar)."""
    r = _root(root_name)
    for perm in ("download", *perms):
        _require(r, perm)
    rel = _rel(sub)
    entry = _stat(r, rel)
    if entry is None or entry.is_dir:
        abort(404)
    require_unblocked(r, rel, analysis=analysis)
    return r, rel, entry


def _entry_json(e: dict, **extra) -> dict:
    """Un elemento de un listado o de una búsqueda en el JSON de la API (el mismo formato en los dos)."""
    return {"name": e["name"], "type": "dir" if e["is_dir"] else "file", "size": e["bytes"],
            "modified": iso_from_ts(e["ts"]), **extra}


def _api() -> bool:
    """La petición es de un programa (token de API) o del JavaScript (pide JSON): la respuesta, en JSON y con su código
    HTTP. Si no, la web: un aviso y vuelta a la carpeta."""
    return g.get("api_token") is not None or wants_json()


def _failed(message: str, status: int):
    """Un fallo de una acción: JSON con su código para un programa; un aviso para la web (la página vuelve)."""
    if _api():
        return jsonify(error=message), status
    flash(message, "error")
    return None


def _require_dir(root: dict, rel: str) -> None:
    entry = _stat(root, rel)
    if entry is None or not entry.is_dir:
        abort(404)


@bp.route("/")
@login_required
def index():
    return redirect(url_for("home.index"))


LAST_FOLDER = "last_folder"     # la carpeta que se vio por última vez (la sesión): a ella vuelve «Archivos»


@bp.route("/files")
@login_required
def resume():
    """«Archivos» de la barra lateral: la carpeta en la que se estaba (al volver de Recientes, la papelera, la
    administración…), si sigue existiendo y se puede abrir; si no, la carpeta personal."""
    last = session.get(LAST_FOLDER)
    if isinstance(last, list) and len(last) == 2:
        try:
            root = storage.find_root(g.user, settings(), last[0])
            rel = backends.clean_rel(last[1])
            entry = root["backend"].stat(rel) if not storage.is_hidden(settings(), rel) else None
        except (storage.RootNotFound, PathError, OSError, backends.BackendError):
            entry = None
        if entry is not None and entry.is_dir:
            return redirect(url_for("files.browse", root=root["name"], sub=rel))
        session.pop(LAST_FOLDER, None)
    return redirect(url_for("files.browse", root=storage.HOME, sub=""))


@bp.route("/f/<root>/", defaults={"sub": ""})
@bp.route("/f/<root>/<path:sub>")
@login_required
def browse(root, sub):
    r = _root(root)
    rel = _rel(sub)
    entry = _stat(r, rel)
    if entry is not None and not entry.is_dir:
        return redirect(url_for("files.download", root=root, sub=rel))
    if entry is None:
        abort(404)
    try:
        sort = choice("sort", files_core.BROWSE_SORTS, "name")
        descending = request.args.get("order") == "desc"
        hidden = patterns.of(settings())
        entries = storage.list_directory(r, rel, settings()["storage"]["show_hidden"],
                                         sort if sort in storage.SORT_KEYS else "name", descending, hidden=hidden)
    except PermissionError:
        abort(403, description=_("The service is not allowed to read this folder."))
    except backends.BackendError as exc:
        abort(502, description=exc.message)
    if wants_json() or g.get("api_token") is not None:
        _audit("folder_listed", r, rel, "api")
        space = storage.space_of(r, rel)
        q = quota.status(r)
        return jsonify(root=r["name"], path=rel, permissions=sorted(_perms(r)),
                       space={k: space[k] for k in ("unlimited", "total", "free") if k in space} if space else None,
                       quota={"used": q["used"], "limit": q["limit"], "complete": q["complete"]} if q else None,
                       entries=[_entry_json(e, path=e["rel"]) for e in entries])
    starred = favorites.rows_of(get_db(), g.user)           # una lectura para las estrellas y la lista del lateral
    favorite_keys = favorites.keys(get_db(), g.user, starred)
    every = None
    if sort in files_core.FACT_SORTS:
        # Ordenar por quién lo subió, las descargas…: lo de toda la carpeta (las mismas cuatro consultas, por trozos)
        every = files_core.facts(get_db(), g.user, r, [e["rel"] for e in entries])
        _with_copies(r, every)
        people_for([x for f in every.values() for x in (f["added"], f["edited"]) if x], uid="user_uid")
        entries = files_core.sort_entries(
            entries, every, sort, descending, favorites={k for root_name, k in favorite_keys if root_name == r["name"]},
            name_of=lambda row: getattr(person(row["username"], uid=row["user_uid"]), "name", None) or row["username"] or "")
    listing = _listing(entries, sort, descending)
    _audit("folder_listed", r, rel, ", ".join(f"{k}={request.args[k]}" for k in ("page", "q", "rows")
                                              if request.args.get(k)) or None)
    shown = listing["rows"]
    facts = {e["rel"]: every[e["rel"]] for e in shown} if every is not None else         files_core.facts(get_db(), g.user, r, [e["rel"] for e in shown])          # cuatro consultas para el trozo
    layout = files_core.browse_layout(g.user, settings())
    if "copies" in layout["shown"] and every is None:
        _with_copies(r, facts)
    from ...core import integrity  # noqa: PLC0415
    rows = {"root": r, "rows": shown, "perms": _perms(r), "viewable": _viewable, "facts": facts,
            "blocked": integrity.blocked(get_db(), settings(), r, [e["rel"] for e in shown if not e["is_dir"]]),
            "can_analyse": integrity.can_analyse(settings(), g.user),
            "columns": layout["shown"],
            "thumbable": _thumbable, "favorite_keys": favorite_keys,
            "focus": request.args.get("focus", ""),
            "recent_after": time.time() - settings()["storage"]["recent_hours"] * 3600
                            if settings()["storage"]["recent_hours"] else None,
            "to_trash": trash.enabled_for(settings(), r), "slow_trash": trash.slow(r),
            "can_forever": trash.enabled_for(settings(), r) and trash.can_skip(settings(), g.user, r)}
    if request.args.get("rows") == "1":
        # Solo las filas (explorador: cargar más al bajar o filtrar entre todos), con lo que falta en cabeceras
        resp = make_response(render_template("_file_rows.html", **rows))
        resp.headers["X-Total"] = str(listing["total"])
        resp.headers["X-Next"] = listing["next_rows"] or ""
        return resp
    if session.get(LAST_FOLDER) != [r["name"], rel]:
        session[LAST_FOLDER] = [r["name"], rel]
    if r["name"] != storage.HOME:            # una compartida «nueva» deja de serlo al abrirla (el Inicio)
        home_core.share_opened(get_db(), g.user, r["name"])
    # «Sincronizar con VS Code»: la extensión va por la unidad de red (WebDAV)
    vscode_sync = vscode_link("sync", folder="/".join(p for p in (r["name"], rel) if p))         if settings()["security"].get("webdav", True) else ""
    about_url = url_for("files.search_about", root=r["name"]) if finder_dups.available(settings()) else ""
    return render_template("browse.html", roots=storage.available_roots(g.user, settings()), vscode_sync=vscode_sync,
                           about_url=about_url,
                           rel=rel, crumbs=storage.breadcrumbs(rel), entries=entries,
                           listing=listing, **rows,
                           tree=storage.folder_tree(r, rel, settings()["storage"]["show_hidden"], hidden, entries),
                           space=storage.space_of(r, rel), quota_status=quota.status(r),
                           max_upload_mb=boot_config()["server"]["max_upload_mb"],
                           sort=sort, descending=descending, layout=layout,
                           favorites=favorites.listing(get_db(), g.user, settings(), starred), share=_share_config(r),
                           max_file_size_mb=settings()["storage"]["max_file_size_mb"], live=live.folder(r, rel),
                           resume=_resume(r, rel))


def _resume(root: dict, rel: str) -> dict | None:
    """La subida a medias que el Inicio manda continuar aquí (``?resume=<id>``): solo una de esta persona, de esta
    carpeta y con su parte aún guardada."""
    wanted = request.args.get("resume", "")
    if not wanted:
        return None
    return next((u for u in uploads_core.pending(get_db(), g.user["id"])
                 if u["id"] == wanted and u["root"] == root["name"] and u["dir_rel"] == rel), None)


@bp.route("/files/layout", methods=["POST"])
@login_required
def layout_save():
    """Cómo quiere ver la persona el explorador (columnas visibles, su orden y su ancho, el panel de detalles), que
    manda static/js/files/columns.js en JSON; ``{"reset": true}``: lo de serie. Se guarda en su cuenta. Con ``rev``
    (la revisión de lo que tiene la página): si ya no es la de ahora (lo cambió la administración, lo de serie u otra
    pestaña), 409 y no se guarda: la página se pone al día en vez de pisarlo."""
    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and raw.get("rev") and not raw.get("reset")             and raw["rev"] != files_core.browse_layout(g.user, settings())["rev"]:
        return jsonify(error=_("Your file browser was changed somewhere else: here is how it is now."),
                       conflict=True), 409
    try:
        layout = files_core.save_browse_layout(get_db(), g.user, raw, settings())
    except UserError as exc:
        return jsonify(error=exc.message), 400
    audit_event("preference_changed", None, "browse=" + ",".join(layout["shown"]) + ("" if layout["details"] else
                                                                                       " details=off"))
    return jsonify(shown=layout["shown"], details=layout["details"], rev=layout["rev"])


def _share_config(root: dict) -> dict | None:
    """Lo que necesita el botón «Compartir enlace» (js/files/share.js), o None si aquí no se puede compartir."""
    cfg = settings()
    if g.get("api_token") is not None or not links.can_share(cfg, g.user, root):
        return None
    perms = _perms(root)
    opts = cfg["sharing"]
    return {"url": url_for("links.create"), "root": root["name"], "days": links.allowed_days(cfg),
            "default_days": opts["default_days"], "require_password": opts["require_password"],
            "download": "download" in perms, "upload": bool(opts["upload_links"]) and "upload" in perms,
            "password_min": links.PASSWORD_MIN, "mine": url_for("profile.section", section="links")}


def _listing(entries: list[dict], sort: str, descending: bool) -> dict:
    """El trozo del listado que se pinta (``storage.page_size``, ``storage.listing_mode``): ``?q=`` filtra por
    nombre entre todos (el filtro del explorador cuando la carpeta no está entera en la página) y ``?page=`` es
    la página. ``next_rows``: la URL de las filas siguientes (cargar más), o ``None``."""
    options = settings()["storage"]
    size, mode = options["page_size"], options["listing_mode"]
    query = request.args.get("q", "").strip()
    matching = files_core.filter_by_name(entries, query) if query else entries
    total = len(matching)
    page, pages = page_of(total, size)
    if mode == "search" and not query:
        page = 1                       # sin filtro, solo los primeros
    start, end = (page - 1) * size, page * size
    # ?focus=<nombre> («Ir» de Recientes): que ese archivo esté en lo que se pinta, aunque la carpeta sea grande
    focus = request.args.get("focus", "")
    at = next((i for i, e in enumerate(matching) if e["name"] == focus), None) \
        if focus and not query and "page" not in request.args else None
    if at is not None and at >= size:
        if mode == "pages":
            page = at // size + 1                                    # su página
            start, end = (page - 1) * size, page * size
        elif mode == "scroll":
            page = at // size + 1                                    # desde el principio hasta su trozo; más, al bajar
            start, end = 0, page * size
        else:                                                        # solo los primeros: con el filtro, él
            query = focus
            matching = files_core.filter_by_name(entries, query)
            total, page = len(matching), 1
            pages = max(-(-total // size), 1)
            start, end = 0, size
    rows = matching[start:end]

    def url(n: int, **extra) -> str:
        args = {k: v for k, v in (("sort", sort if sort != "name" else None),
                                  ("order", "desc" if descending else None), ("q", query or None)) if v}
        return url_for("files.browse", root=request.view_args["root"], sub=request.view_args["sub"],
                       page=n, **args, **extra)

    more = page < pages and (mode != "search" or bool(query))
    return {"rows": rows, "total": total, "all": len(entries), "page": page, "pages": pages, "size": size,
            "mode": mode, "query": query, "first": start + 1 if rows else 0, "last": start + len(rows),
            "partial": len(entries) > size,     # la carpeta no cabe entera: el filtro pregunta al servidor
            "prev_url": url(page - 1) if page > 1 else None, "next_url": url(page + 1) if page < pages else None,
            "next_rows": url(page + 1, rows=1) if more else None,
            "filter_rows": url_for("files.browse", root=request.view_args["root"], sub=request.view_args["sub"],
                                   rows=1, **({"sort": sort} if sort != "name" else {}),
                                   **({"order": "desc"} if descending else {}))}


@bp.route("/download/<root>/<path:sub>")
@login_required
def download(root, sub):
    r, rel, entry = _file(root, sub, analysis=True)        # (en cuarentena: solo quien puede analizarlo)
    _audit("download", r, rel)
    return send_entry(r, rel, entry, guard=transfer_guard([(r, rel)]), analysis=True)


# --------------------------------------------------------------------------- favoritos y recientes

@bp.route("/favorites", methods=["POST"])
@login_required
def favorite_toggle():
    """Marca o quita la estrella de una carpeta o un archivo (formulario o JSON desde el panel de detalle).
    ``action=remove`` (la X de la lista de favoritos) solo lo quita, aunque lo que señalaba ya no exista."""
    if request.form.get("action") == "remove":
        try:
            rel = backends.clean_rel(request.form.get("path", ""))
        except PathError:
            abort(404)
        favorites.remove(get_db(), g.user, request.form.get("root", ""), rel)
        _audit("favorite_removed", {"name": request.form.get("root", "")}, rel, "list")
        if wants_json():
            return jsonify(favorite=False)
        return redirect(next_url(url_for("files.index")))
    r = _root(request.form.get("root", ""))
    rel = _rel(request.form.get("path", ""))
    entry = _stat(r, rel) if rel else None
    if rel and entry is None:
        abort(404)
    if entry is not None and not entry.is_dir:
        require_unblocked(r, rel)              # en cuarentena (Integridad): ni a favoritos (quitarlo, por la X, sí)
    on = favorites.toggle(get_db(), g.user, r["name"], rel, True if not rel else entry.is_dir)
    _audit("favorite_added" if on else "favorite_removed", r, rel)
    if wants_json():
        return jsonify(favorite=on)
    return redirect(next_url(url_for("files.browse", root=r["name"], sub=rel if not entry or entry.is_dir
                                 else backends.parent_rel(rel))))


@bp.route("/recent")
@login_required
def recent():
    """Lo último que el usuario abrió, descargó, subió o editó desde la web (core/recent.py), en cuatro vistas
    (``?view=``, recordada en la sesión): por días, por carpeta y en frases (sin páginas: la página trae el primer trozo
    y ``?part=1&offset=N`` cada siguiente, al bajar) y el calendario del mes (``?month=AAAA-MM``, ``?day=AAAA-MM-DD``).
    Todas con buscador (``?q=``) y el filtro por acción (``?what=``); las tres primeras, también por fechas (``?when=``
    hoy, 7, 30 o ``custom`` con ``?from=``/``?to=``). Lo que está en la papelera, en gris con *Restaurar*
    (trash.recent_states)."""
    cfg, conn, user = settings(), get_db(), g.user
    view = remembered("view", "recent_view", recent_core.VIEWS, "days")
    what = choice("what", recent_core.ACTIONS, "")
    query = query_arg()
    dated = date_filter(cfg) if view != "calendar" else {"when": "", "range": (None, None), "args": {}}
    dates, dates_args = dated["range"], dated["args"]
    back = url_for("files.recent", view=view, q=query or None, what=what or None, **dates_args)
    ctx = {"view": view, "what": what, "query": query, "when": dated["when"], "dated": dated,
           "dates_args": dates_args, "back": back,
           "viewable": _viewable, "live": live.config([recent_of(user["id"]), RECENT, TRASH])}
    if view == "calendar":
        ctx["counts"] = recent_core.counts(conn, user, cfg, query)
        ctx.update(_recent_calendar(cfg, conn, user, query, what))
        return render_template("recent.html", **ctx)
    offset = max(request.args.get("offset", 0, type=int), 0)
    found = recent_core.page(conn, user, cfg, query, limit=RECENT_CHUNK, offset=offset, what=what, dates=dates)
    # Lo eliminado para siempre que aún quedara apuntado se quita al verlo (trash.recent_states lo borra de la lista):
    # lo que sigue se corre hacia arriba, así que el trozo siguiente empieza en lo que se enseña de este
    items = trash.recent_states(conn, cfg, user, found)
    recent_core.marks(cfg, user, items)         # «Modificado después» y «Reciente»
    groups = recent_core.by_folder(items) if view == "folders" else recent_core.by_day(cfg, items)
    more = (url_for("files.recent", view=view, q=query or None, what=what or None, part=1,
                    offset=offset + len(items), **dates_args) if len(found) == RECENT_CHUNK else "")
    ctx.update(items=items, groups=groups, more=more)
    if request.args.get("part"):
        return render_template("_recent_chunk.html", **ctx)
    ctx["counts"] = recent_core.counts(conn, user, cfg, query, dates)
    return render_template("recent.html", **ctx)


def _recent_calendar(cfg: dict, conn, user, query: str, what: str) -> dict:
    """La vista Calendario: el mes (``?month=``, de serie el del día elegido o el de hoy), cuántos hay cada día y lo
    del día elegido (``?day=``; de serie hoy si es de ese mes, si no el último día del mes con algo)."""
    now = local_today(cfg)

    selected = date_arg("day")
    month = request.args.get("month", "")
    first = (date_arg("m", {"m": month + "-01"}) if len(month) == 7 else None) or (selected or now).replace(day=1)
    per_day = recent_core.month(conn, user, cfg, first, query, what)
    if selected is None or selected.replace(day=1) != first:
        with_items = sorted(per_day)
        selected = now if now.replace(day=1) == first else (date.fromisoformat(with_items[-1]) if with_items else first)
    items = trash.recent_states(conn, cfg, user, recent_core.day(conn, user, cfg, selected, query, what))
    recent_core.marks(cfg, user, items)
    previous = (first - timedelta(days=1)).replace(day=1)
    following = (first + timedelta(days=32)).replace(day=1)
    monday = date(2024, 1, 1)                       # un lunes cualquiera: las iniciales de la semana, en su idioma
    return {"items": items, "weeks": recent_core.calendar(first, per_day, selected, now), "month_first": first,
            "month_title": format_date(first.isoformat(), "LLLL y").capitalize(),
            "weekdays": [format_date((monday + timedelta(days=n)).isoformat(), "EEEEE") for n in range(7)],
            "selected": selected, "month_total": sum(per_day.values()),
            "previous_month": previous.isoformat()[:7], "next_month": following.isoformat()[:7],
            "next_is_future": following > now}


@bp.route("/recent/remove", methods=["POST"])
@login_required
def recent_remove():
    """Quita un elemento de «Recientes» (solo de la lista: el archivo no se toca)."""
    root, rel = request.form.get("root", ""), request.form.get("path", "")
    if recent_core.remove(get_db(), g.user, root, rel):
        audit_event("recent_removed", f"{root}:/{rel.strip('/')}")
    if wants_json():
        return jsonify(ok=True)
    return redirect(next_url(url_for("files.recent")))


@bp.route("/recent/clear", methods=["POST"])
@login_required
def recent_clear():
    """Limpia «Recientes» (solo la lista: los archivos y la auditoría no se tocan)."""
    removed = recent_core.clear(get_db(), g.user)
    audit_event("recent_cleared", None, str(removed))
    flash(_("Recent cleared."), "info")
    return redirect(url_for("files.recent"))


@bp.route("/upload/<root>/", defaults={"sub": ""}, methods=["POST"])
@bp.route("/upload/<root>/<path:sub>", methods=["POST"])
@login_required
def upload(root, sub):
    r = _root(root)
    _require(r, "upload")
    rel = _rel(sub)
    _require_dir(r, rel)

    saved, errors = [], []
    cfg = settings()
    for item in request.files.getlist("files"):
        if not item or not item.filename:
            continue
        try:
            final, size = files_core.receive(cfg, r, rel, item.filename, item.save)
        except files_core.UploadRefused as exc:
            if exc.reason == "quota":
                _audit("quota_exceeded", r, backends.join_rel(rel, exc.name), str(exc.size))
            elif exc.reason == "write":
                current_app.logger.error("Error saving %s", exc.name, exc_info=exc.__cause__)
            errors.append(f"{exc.name}: {exc.message}")
            continue
        saved.append(backends.name_of(final))
        quota.record(r, size)
        metrics.inc("storageweb_upload_bytes_total", size, via="web")
        _audit("upload", r, final, detail=str(size))

    if _api():
        return jsonify(saved=saved, errors=errors), (200 if saved or not errors else 400)
    flash_outcome(ngettext("%(num)d file uploaded.", "%(num)d files uploaded.", len(saved)) if saved else None,
                  errors)
    return _back(r, rel)


_reason = backends.error_text


@bp.route("/mkdir/<root>/", defaults={"sub": ""}, methods=["POST"])
@bp.route("/mkdir/<root>/<path:sub>", methods=["POST"])
@login_required
def mkdir(root, sub):
    r = _root(root)
    _require(r, "mkdir")
    rel = _rel(sub)
    _require_dir(r, rel)
    try:
        name = safe_filename(request.form.get("name", ""))
        new_rel = backends.join_rel(rel, name)
        storage.check_visible_name(settings(), new_rel)
        r["backend"].mkdir(new_rel)
        _audit("mkdir", r, new_rel)
        if _api():
            return jsonify(name=name, path=new_rel), 201
        flash(_("Folder «%(name)s» created.", name=name), "info")
    except ValueError as exc:
        answer = _failed(str(exc), 400)
    except FileExistsError:
        answer = _failed(_("An item with that name already exists."), 409)
    except (OSError, backends.BackendError) as exc:
        answer = _failed(_("Could not create the folder: %(error)s", error=_reason(exc)), 502)
    else:
        answer = None
    return answer or _back(r, rel)


@bp.route("/rename/<root>/<path:sub>", methods=["POST"])
@login_required
def rename(root, sub):
    r = _root(root)
    _require(r, "rename")
    rel = _rel(sub)
    if not rel or _stat(r, rel) is None:
        abort(404)
    require_unblocked(r, rel, folder=True)
    parent = backends.parent_rel(rel)
    try:
        new_name = safe_filename(request.form.get("name", ""))
        storage.check_visible_name(settings(), backends.join_rel(parent, new_name))
        storage.check_nothing_hidden_inside(settings(), r["backend"], rel)
        r["backend"].rename(rel, new_name)
        files_core.path_moved(get_db(), g.user, r["name"], rel, r["name"], backends.join_rel(parent, new_name))
        _audit("rename", r, rel, detail=new_name)
        if _api():
            return jsonify(name=new_name, path=backends.join_rel(parent, new_name))
        flash(_("Renamed."), "info")
    except ValueError as exc:
        answer = _failed(str(exc), 400)
    except FileExistsError:
        answer = _failed(_("An item with that name already exists."), 409)
    except (OSError, backends.BackendError) as exc:
        answer = _failed(_("Could not rename: %(error)s", error=_reason(exc)), 502)
    else:
        answer = None
    return answer or _back(r, parent)


@bp.route("/delete/<root>/<path:sub>", methods=["POST"])
@login_required
def delete(root, sub):
    r = _root(root)
    _require(r, "delete")
    rel = _rel(sub)
    if not rel:
        abort(404)
    if _stat(r, rel) is None and not _is_broken_link(r, rel):
        abort(404)
    require_unblocked(r, rel, folder=True)
    parent = backends.parent_rel(rel)
    # «Eliminar para siempre» (sin papelera): solo quien podría eliminarlo luego de ella (trash.can_skip)
    forever = request.form.get("forever") == "1"
    if forever and not trash.can_skip(settings(), g.user, r):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["trash"]).lower()))
    try:
        to_trash = trash.discard(get_db(), settings(), r, rel, g.user, forever=forever)
        _audit("delete", r, rel, "trash" if to_trash else ("forever" if forever else None))
        if _api():
            return jsonify(path=rel, trash=to_trash)
        flash(_("«%(name)s» moved to the trash.", name=backends.name_of(rel)) if to_trash
              else _("«%(name)s» deleted for good.", name=backends.name_of(rel)) if forever
              else _("«%(name)s» deleted.", name=backends.name_of(rel)), "info")
    except (OSError, backends.BackendError, PathError) as exc:
        return _failed(_("Could not delete: %(error)s", error=_reason(exc)), 502) or _back(r, parent)
    return _back(r, parent)


def _is_broken_link(root: dict, rel: str) -> bool:
    """Un symlink roto en el disco local: no tiene ``stat`` pero se puede borrar."""
    local = root["backend"].local_path(backends.parent_rel(rel))
    return bool(local is not None and (local / backends.name_of(rel)).is_symlink())


# --------------------------------------------------------------------------- mover y copiar

def _transfer_perms(src: dict, dst: dict, move: bool) -> None:
    """Las mismas reglas que WebDAV: mover en la misma carpeta de StorageWeb es renombrar; entre carpetas es
    descargar + borrar en el origen y subir en el destino; copiar es descargar y subir."""
    same = src["name"] == dst["name"]
    if move and same:
        _require(src, "rename")
        return
    _require(src, "download")
    if move:
        _require(src, "delete")
    _require(dst, "upload")


@bp.route("/transfer", methods=["POST"])
@login_required
def transfer():
    """Mover o copiar los elementos elegidos (``items``, rutas en ``root``) a la carpeta ``dest_path`` de
    ``dest_root``. Si ya hay uno con ese nombre, ``on_conflict`` (fail —de serie: no se hace—, replace —lo de antes,
    a la papelera; pide poder borrar en el destino—, keep —los dos, con otro nombre— o skip); lo que no se puede, se
    cuenta en ``errors``."""
    action = request.form.get("action", "")
    if action not in ("move", "copy"):
        abort(400)
    move = action == "move"
    src = _root(request.form.get("root", ""))
    dst = _root(request.form.get("dest_root", ""))
    dst_dir = _rel(request.form.get("dest_path", ""))
    _require_dir(dst, dst_dir)
    _transfer_perms(src, dst, move)
    on_conflict = request.form.get("on_conflict", "fail")
    if on_conflict not in files_core.CONFLICTS:
        abort(400)
    if on_conflict == "replace":
        _require(dst, "delete")
    cfg = settings()
    done, errors = [], []
    for raw in request.form.getlist("items"):
        try:
            new_rel = files_core.transfer_item(get_db(), cfg, g.user, src, raw, dst, dst_dir, move=move, ip=client_ip(),
                                               on_conflict=on_conflict, note_recent=g.get("api_token") is None)
        except files_core.FilesError as exc:
            errors.append(str(exc))
            continue
        if new_rel is not None:
            done.append(backends.name_of(new_rel))
    if _api():
        return jsonify(done=done, errors=errors), (200 if done or not errors else 400)
    flash_outcome((ngettext("%(num)d item moved.", "%(num)d items moved.", len(done)) if move
                   else ngettext("%(num)d item copied.", "%(num)d items copied.", len(done))) if done else None, errors)
    return redirect(safe_next(request.form.get("next")))


@bp.post("/transfer/conflicts")
@login_required
def transfer_conflicts():
    """Antes de mover o copiar (``static/js/files/transfer.js``): lo que ya tiene uno con su nombre en el destino, para
    preguntar qué hacer con cada uno, y si se puede reemplazar (borrar en el destino). JSON ``{action, root, items,
    dest_root, dest_path}`` → ``{conflicts: [...], can_replace, where}`` (``where``: la carpeta de destino, para leerla). Los mismos permisos que la tarea."""
    data = request.get_json(silent=True) or {}
    action = str(data.get("action") or "")
    if action not in ("move", "copy"):
        abort(400)
    src, dst = _root(str(data.get("root") or "")), _root(str(data.get("dest_root") or ""))
    dst_dir = _rel(str(data.get("dest_path") or ""))
    _require_dir(dst, dst_dir)
    _transfer_perms(src, dst, action == "move")
    items = [str(i) for i in data.get("items") or [] if isinstance(i, str) and i][:500]
    found = files_core.conflicts(settings(), src, items, dst, dst_dir)
    where = (dst.get("label") or dst["name"]) + (" / " + dst_dir.replace("/", " / ") if dst_dir else "")
    return jsonify(can_replace="delete" in _perms(dst), where=where, conflicts=[
        {**c, "size_text": "" if c["is_dir"] else format_size(c["size"]),
         "dst_size_text": "" if c["dst_is_dir"] else format_size(c["dst_size"]),
         "mtime_text": storage.mtime_text(c["mtime"]) if c["mtime"] else "",
         "dst_mtime_text": storage.mtime_text(c["dst_mtime"]) if c["dst_mtime"] else ""} for c in found])


@bp.route("/roots")
@login_required
def roots_json():
    """Las carpetas de StorageWeb del usuario, con sus permisos (para elegir el destino de mover o copiar)."""
    return jsonify(roots=[{"name": r["name"], "label": str(r["label"]), "read_only": bool(r["read_only"]),
                           "permissions": sorted(_perms(r))}
                          for r in storage.available_roots(g.user, settings())])


# --------------------------------------------------------------------------- ZIP

def _zip_response(items: list[tuple[dict, str]]):
    for root, _rel_ in items:
        _require(root, "download")
    rv = zip_response(settings(), items, guard=transfer_guard(items))
    for root, rel in items:
        _audit("download", root, rel, detail="zip")
    return rv


@bp.route("/zip/<root>/", defaults={"sub": ""})
@bp.route("/zip/<root>/<path:sub>")
@login_required
def zip_folder(root, sub):
    """Una carpeta (o un archivo) como ZIP."""
    r = _root(root)
    rel = _rel(sub)
    if rel and _stat(r, rel) is None:
        abort(404)
    return _zip_response([(r, rel)])


@bp.route("/zip", methods=["POST"])
@login_required
def zip_selection():
    """Los elementos elegidos (``items``, rutas en ``root``) en un solo ZIP."""
    r = _root(request.form.get("root", ""))
    cfg = settings()
    items = []
    for raw in request.form.getlist("items"):
        try:
            rel = backends.clean_rel(raw)
        except PathError:
            continue
        name = backends.name_of(rel)
        # Como en la web: ni lo oculto para todos ni, si la web los oculta, lo que empieza por punto
        if not rel or storage.is_hidden(cfg, rel) or (name.startswith(".") and not cfg["storage"]["show_hidden"]):
            continue
        if _stat(r, rel) is not None:
            items.append((r, rel))
    if not items:
        abort(404)
    return _zip_response(items)


# El visor y el editor (files.view, files.edit…): mismas rutas de este blueprint, en su propio módulo
from . import viewer  # noqa: E402,F401
# La página Buscar (files.search, la búsqueda en segundo plano, el panel de un resultado)
from . import finder  # noqa: E402,F401
