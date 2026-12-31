"""Explorador de archivos: listar, subir, descargar, crear carpetas, renombrar y borrar (el visor y el editor, en
``viewer.py``, son rutas de este mismo blueprint).

Las operaciones van al ``backend`` de cada raíz (disco local, S3 o SMB) con rutas relativas a ella.
"""
from __future__ import annotations

import time

from flask import (Blueprint, abort, current_app, flash, g, jsonify, make_response, redirect, render_template, request,
                   session, url_for)

from ... import patterns
from ... import metrics
from ...core import backends, favorites, links, preview, storage, trash
from ...core.preview import thumbnails
from ...core import home as home_core
from ...core import uploads as uploads_core
from ...core import browse as browse_core
from ...core import files as files_core
from ...core import quota
from ...core.audit.details import detail_of, pair
from ...core.files import locks
from ...core.finder import duplicates as finder_dups
from ...core.permissions import PERMISSION_LABELS
from ...core.safe_paths import NameNotAllowed, PathError, safe_filename
from ...i18n import _, format_size, format_time, ngettext
from ..errors import storage_failed
from ..context import boot_config, get_db, people_for, person, person_name, settings, vscode_link
from ...settings.errors import UserError
from .. import live
from ..downloads import send_entry, zip_response
from ..forms import choice, flash_outcome, page_of
from ..guards import (audit_event, audit_path, client_ip, login_required, rel_or_404, request_via, require_dir, require_perms, require_transfer_perms, require_unblocked,
                      release_locks, require_write,
                      root_or_404, root_perms, safe_next, stat_or_fail, transfer_guard, wants_json)
from ..receiving import before_body, takes_files
from ...clock import iso_from_ts

bp = Blueprint("files", __name__)
# Los envíos que solo leen (descargar varios en un ZIP): un token de solo lectura sí puede
READING_POSTS = frozenset({"files.zip_selection"})


@bp.before_request
def _read_tokens_only_read():
    """Con un token de solo lectura, nada de lo que cambia algo: ni los archivos (eso ya lo recortan los permisos)
    ni lo de la cuenta (favoritos, «Recientes»). Para todo el blueprint: una ruta nueva no puede olvidarlo."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.endpoint not in READING_POSTS:
        require_write()


# La carpeta, la ruta, el elemento y los permisos de una petición: los mismos que la API, la unidad de red y los
# trabajos (guards)
_root = root_or_404
_rel = rel_or_404
_stat = stat_or_fail
_require = require_perms


def _perms(root: dict) -> frozenset[str]:
    return root_perms(root)


_audit = audit_path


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


# Lo que se puede hacer con una fila del explorador y su ruta de este blueprint
_ROW_ENDPOINTS = {"browse": "browse", "download": "download", "view": "view", "thumbnail": "thumbnail",
                  "zip": "zip_folder", "rename": "rename", "release": "release", "delete": "delete"}


def _row_urls(root: dict, entries: list[dict], perms: frozenset[str], blocked, can_analyze: bool) -> dict[str, dict]:
    """Las direcciones de cada fila del explorador, por su ruta: ``""`` si no se puede (sin permiso, no se ve o está
    en cuarentena; un administrador que puede analizarla sí la descarga). En una carpeta solo cambia el final, así que
    cada dirección se pide una vez y no una por fila."""
    base = {key: url_for(f"files.{endpoint}", address=root["address"], path="-")[:-1]
            for key, endpoint in _ROW_ENDPOINTS.items()}
    write = current_app.url_map.converters["path"](current_app.url_map).to_url          # como escribe url_for una ruta
    can_download, out = "download" in perms, {}
    for e in entries:
        rel, name, is_dir, is_blocked = e["rel"], e["name"], e["is_dir"], e["rel"] in (blocked or ())
        tail = write(rel)
        can = {"browse": is_dir, "download": not is_dir and can_download and (not is_blocked or can_analyze),
               "view": can_download and not is_blocked and _viewable(name),
               "thumbnail": not is_dir and can_download and not is_blocked and _thumbable(name),
               "zip": can_download and not is_blocked}
        out[rel] = {key: start + tail if can.get(key, True) else "" for key, start in base.items()}
        if out[rel]["thumbnail"]:
            out[rel]["thumbnail"] += f"?v={int(e['mtime'] or 0)}"
    return out


def _back(root: dict, rel: str):
    return redirect(url_for("files.browse", address=root["address"], path=rel))


def _in_use(held: list) -> dict:
    """Lo que dice el explorador de algo en uso desde la unidad de red: quién, hasta cuándo y si esta persona puede
    soltarlo (core/files/locks.py)."""
    first = held[0]
    return {"text": _("In use by %(user)s until %(time)s, from the network drive.",
                      user=person_name(first["username"], id=first["user_id"]), time=format_time(first["expires_at"])),
            "can_release": any(locks.can_release(g.user, lock) for lock in held)}


def _file(address: str, path: str, *perms: str, analysis: bool = False) -> tuple[dict, str, backends.Entry]:
    """Lo que piden las vistas de un archivo: su raíz, los permisos (``download`` y los que se añadan), la ruta
    limpia y el archivo (404 si no existe o es una carpeta; 423 si Integridad lo bloquea: ver, descargar, editar)."""
    r = _root(address)
    for perm in ("download", *perms):
        _require(r, perm)
    rel = _rel(path)
    entry = _stat(r, rel)
    if entry is None or entry.is_dir:
        abort(404)
    require_unblocked(r, rel, analysis=analysis)
    return r, rel, entry


def _entry_json(e: dict, **extra) -> dict:
    """Un elemento de un listado o de una búsqueda en el JSON de la API (el mismo formato en los dos)."""
    return {"name": e["name"], "type": "dir" if e["is_dir"] else "file", "size": e["size"],
            "modified_at": iso_from_ts(e["mtime"]), **extra}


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



@bp.route("/")
@login_required
def index():
    return redirect(url_for("home.index"))


LAST_FOLDER = "last_folder"     # la carpeta que se vio por última vez (la sesión): a ella vuelve «Archivos»


@bp.route("/files")
@login_required
def resume():
    """«Archivos» de la barra lateral: la carpeta en la que se estaba (al volver de Recientes, la papelera, la
    administración…), si sigue existiendo y se puede abrir; si no, la carpeta personal o, con las personales apagadas,
    la primera compartida. Sin ninguna, una página que lo dice."""
    last = session.get(LAST_FOLDER)
    if isinstance(last, list) and len(last) == 2:
        try:
            root = storage.root_by_key(g.user, settings(), last[0])       # su clave: sigue aunque se renombre
            rel = backends.clean_rel(last[1])
            entry = root["backend"].stat(rel) if not storage.is_hidden(settings(), rel) else None
        except (storage.RootNotFound, PathError, OSError, backends.BackendError):
            entry = None
        if entry is not None and entry.is_dir:
            return redirect(url_for("files.browse", address=root["address"], path=rel))
        session.pop(LAST_FOLDER, None)
    first = next(iter(storage.available_roots(g.user, settings())), None)
    if first is None:
        return render_template("files/no_folders.html")
    return redirect(url_for("files.browse", address=first["address"], path=""))


@bp.route("/f/<address>/", defaults={"path": ""})
@bp.route("/f/<address>/<path:path>")
@login_required
def browse(address, path):
    """Una carpeta en el explorador; si es un archivo, lleva a su descarga. ``sort`` y ``order`` (la columna se
    recuerda), ``page`` y ``q``.

    Con ``fragment=rows``, solo las filas que siguen, con el total y la dirección de las próximas en cabeceras. A un
    programa (JSON o un token), todo lo que hay, sin páginas."""
    r = _root(address)
    rel = _rel(path)
    entry = _stat(r, rel)
    if entry is not None and not entry.is_dir:
        return redirect(url_for("files.download", address=address, path=rel))
    if entry is None:
        abort(404)
    try:
        sort = choice("sort", browse_core.COLUMN_KEYS, "name")
        descending = request.args.get("order") == "desc"
        hidden = patterns.of(settings())
        entries = storage.list_directory(r, rel, settings()["storage"]["show_dotfiles"],
                                         sort if sort in storage.SORT_KEYS else "name", descending, hidden=hidden)
    except PermissionError:
        abort(403, description=_("The service is not allowed to read this folder."))
    except backends.BackendError as exc:
        raise storage_failed(exc) from exc
    if wants_json() or g.get("api_token") is not None:
        _audit("folder_listed", r, rel)
        space = storage.space_of(r, rel)
        q = quota.status(r)
        return jsonify(address=r["address"], path=rel, permissions=sorted(_perms(r)),
                       space={k: space[k] for k in ("unlimited", "total", "free") if k in space} if space else None,
                       quota={"used": q["used"], "limit": q["limit"], "size_complete": q["size_complete"]} if q else None,
                       entries=[_entry_json(e, path=e["rel"]) for e in entries])
    starred = favorites.list_for_user(get_db(), g.user)           # una lectura para las estrellas y la lista del lateral
    favorite_keys = favorites.keys(get_db(), g.user, starred)
    every = None
    if sort in browse_core.FACT_SORTS:
        # Ordenar por quién lo subió, las descargas…: lo de toda la carpeta (las mismas cuatro consultas, por trozos)
        every = browse_core.facts(get_db(), g.user, r, [e["rel"] for e in entries])
        _with_copies(r, every)
        people_for([x for f in every.values() for x in (f["added"], f["edited"]) if x], uid_column="user_uid")
        entries = browse_core.sort_entries(
            entries, every, sort, descending, favorites={k for root_key, k in favorite_keys if root_key == r["key"]},
            name_of=lambda row: getattr(person(row["username"], uid=row["user_uid"]), "name", None) or row["username"] or "")
    listing = _listing(entries, sort, descending)
    _audit("folder_listed", r, rel, detail_of(page=request.args.get("page"), query=request.args.get("q"),
                                                 fragment=request.args.get("fragment")))
    shown = storage.with_texts(listing["rows"])
    facts = {e["rel"]: every[e["rel"]] for e in shown} if every is not None else         browse_core.facts(get_db(), g.user, r, [e["rel"] for e in shown])          # cuatro consultas para el trozo
    layout = browse_core.browse_layout(g.user, settings())
    if "copies" in layout["visible_columns"] and every is None:
        _with_copies(r, facts)
    from ...core import integrity  # noqa: PLC0415
    locks_of = locks.in_folder(get_db(), r, rel)
    perms, can_analyze = _perms(r), integrity.can_analyze(settings(), g.user)
    blocked = integrity.blocked(get_db(), settings(), r, [e["rel"] for e in shown if not e["is_dir"]])
    rows = {"root": r, "rows": shown, "perms": perms, "facts": facts, "blocked": blocked, "can_analyze": can_analyze,
            "urls": _row_urls(r, shown, perms, blocked, can_analyze),
            "in_use": {e["rel"]: _in_use(held) for e in shown if (held := locks_of(e["rel"]))},
            "columns": layout["visible_columns"],
            "favorite_keys": favorite_keys,
            "focus": request.args.get("focus", ""),
            "recent_after": time.time() - settings()["storage"]["recent_hours"] * 3600
                            if settings()["storage"]["recent_hours"] else None,
            "to_trash": trash.enabled_for(settings(), r), "slow_trash": trash.slow(r),
            "can_forever": trash.enabled_for(settings(), r) and trash.can_skip(settings(), g.user, r)}
    if request.args.get("fragment") == "rows":
        # Solo las filas (explorador: cargar más al bajar o filtrar entre todos), con lo que falta en cabeceras
        resp = make_response(render_template("files/_file_rows.html", **rows))
        resp.headers["X-StorageWeb-Total"] = str(listing["total"])
        resp.headers["X-StorageWeb-Next"] = listing["next_rows"] or ""
        return resp
    if session.get(LAST_FOLDER) != [r["key"], rel]:
        session[LAST_FOLDER] = [r["key"], rel]
    if r["key"] != storage.HOME:             # una compartida «nueva» deja de serlo al abrirla (el Inicio)
        home_core.share_opened(get_db(), g.user, r["key"])
    # «Sincronizar con VS Code»: la extensión va por la unidad de red (WebDAV)
    vscode_sync = vscode_link("sync", root_key=r["key"], path=rel) if settings()["security"].get("webdav_enabled", True) else ""
    about_url = url_for("files.search_about", address=r["address"]) if finder_dups.available(settings()) else ""
    return render_template("files/browse.html", roots=storage.available_roots(g.user, settings()), vscode_sync=vscode_sync,
                           about_url=about_url, viewable=_viewable,
                           rel=rel, crumbs=storage.breadcrumbs(rel), entries=entries,
                           listing=listing, **rows,
                           tree=storage.folder_tree(r, rel, settings()["storage"]["show_dotfiles"], hidden, entries),
                           space=storage.space_of(r, rel), quota_status=quota.status(r),
                           max_request_mb=boot_config()["server"]["max_request_mb"],
                           sort=sort, descending=descending, layout=layout,
                           favorites=favorites.listing(get_db(), g.user, settings(), starred), link_config=_link_config(r),
                           max_file_size_mb=settings()["uploads"]["max_file_size_mb"], live=live.folder(r, rel),
                           resume=_resume(r, rel))


def _resume(root: dict, rel: str) -> dict | None:
    """La subida a medias que el Inicio manda continuar aquí (``?upload_id=<id>``): solo una de esta persona, de esta
    carpeta y con su parte aún guardada."""
    wanted = request.args.get("upload_id", "")
    if not wanted:
        return None
    return next((u for u in uploads_core.list_for_user(get_db(), g.user["id"])
                 if u["id"] == wanted and u["root_key"] == root["key"] and u["dir_rel"] == rel), None)


@bp.route("/files/layout", methods=["POST"])
@login_required
def layout_save():
    """Cómo quiere ver la persona el explorador (columnas visibles, su orden y su ancho, el panel de detalles), que
    manda static/js/files/columns.js en JSON; ``{"reset": true}``: lo de serie. Se guarda en su cuenta. Con ``revision``
    (la revisión de lo que tiene la página): si ya no es la de ahora (lo cambió la administración, lo de serie u otra
    pestaña), 409 y no se guarda: la página se pone al día en vez de pisarlo."""
    raw = request.get_json(silent=True)
    if isinstance(raw, dict) and raw.get("revision") and not raw.get("reset") \
            and raw["revision"] != browse_core.browse_layout(g.user, settings())["revision"]:
        return jsonify(error=_("Your file browser was changed somewhere else: here is how it is now."),
                       conflict=True), 409
    try:
        layout = browse_core.save_browse_layout(get_db(), g.user, raw, settings())
    except UserError as exc:
        return jsonify(error=exc.message), 400
    audit_event("preferences_updated", None, detail_of(browse=list(layout["visible_columns"]),
                                                          details=None if layout["details_open"] else "off"))
    return jsonify(visible_columns=layout["visible_columns"], details_open=layout["details_open"], revision=layout["revision"])


def _link_config(root: dict) -> dict | None:
    """Lo que necesita el botón «Compartir enlace» (js/files/links.js), o None si aquí no se puede compartir."""
    cfg = settings()
    if g.get("api_token") is not None or not links.can_create(cfg, g.user, root):
        return None
    perms = _perms(root)
    opts = cfg["links"]
    return {"url": url_for("links.create"), "address": root["address"], "days": links.allowed_days(cfg),
            "default_days": opts["default_days"], "require_password": opts["require_password"],
            "download": "download" in perms, "upload": bool(opts["drop_boxes_enabled"]) and "upload" in perms,
            "password_min": links.MIN_PASSWORD_CHARS, "links_url": url_for("profile.page", page_key="links")}


def _listing(entries: list[dict], sort: str, descending: bool) -> dict:
    """El trozo del listado que se pinta (``tables.folder_page_size``, ``tables.listing_mode``): ``?q=`` filtra por
    nombre entre todos (el filtro del explorador cuando la carpeta no está entera en la página) y ``?page=`` es
    la página. ``next_rows``: la URL de las filas siguientes (cargar más), o ``None``."""
    options = settings()["tables"]
    size, mode = options["folder_page_size"], options["listing_mode"]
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
        return url_for("files.browse", address=request.view_args["address"], path=request.view_args["path"],
                       page=n, **args, **extra)

    more = page < pages and (mode != "search" or bool(query))
    return {"rows": rows, "total": total, "all": len(entries), "page": page, "pages": pages, "size": size,
            "mode": mode, "query": query, "first": start + 1 if rows else 0, "last": start + len(rows),
            "partial": len(entries) > size,     # la carpeta no cabe entera: el filtro pregunta al servidor
            "prev_url": url(page - 1) if page > 1 else None, "next_url": url(page + 1) if page < pages else None,
            "next_rows": url(page + 1, fragment="rows") if more else None,
            "filter_rows": url_for("files.browse", address=request.view_args["address"], path=request.view_args["path"],
                                   fragment="rows", **({"sort": sort} if sort != "name" else {}),
                                   **({"order": "desc"} if descending else {}))}


@bp.route("/download/<address>/<path:path>")
@login_required
def download(address, path):
    r, rel, entry = _file(address, path, analysis=True)        # (en cuarentena: solo quien puede analizarlo)
    rv = send_entry(r, rel, entry, guard=transfer_guard([(r, rel)]), analysis=True)
    _audit("download", r, rel)
    return rv


# --------------------------------------------------------------------------- subir, crear, renombrar, eliminar


@bp.route("/upload/<address>/", defaults={"path": ""}, methods=["POST"])
@bp.route("/upload/<address>/<path:path>", methods=["POST"])
@login_required
@takes_files("POST")
def upload(address, path):
    """Guarda los archivos del formulario, cada uno por su lado: los que no se pueden se dicen con su motivo y los
    demás se suben. Es la vía sin JavaScript; con él, el explorador sube por partes (``/api/uploads``)."""
    r = _root(address)
    _require(r, "upload")
    rel = _rel(path)
    require_dir(r, rel)
    before_body()

    saved, errors = [], []
    cfg = settings()
    for item in request.files.getlist("files"):
        if not item or not item.filename:
            continue
        try:
            final, size = files_core.receive(get_db(), cfg, r, rel, item.filename, item.save)
        except files_core.UploadRefused as exc:
            if exc.reason == "quota_exceeded":
                _audit("quota_exceeded", r, backends.join_rel(rel, exc.name), detail_of(size=exc.size))
            elif exc.reason == "too_large":
                _audit("upload_failed", r, backends.join_rel(rel, exc.name), detail_of(status=413, error=exc.message))
            elif exc.reason == "write":
                current_app.logger.error("Error saving %s", exc.name, exc_info=exc.__cause__)
            errors.append({"name": exc.name, "error": exc.message})
            continue
        saved.append(backends.name_of(final))
        metrics.inc("storageweb_upload_bytes_total", size, via=request_via())
        _audit("upload", r, final, detail=detail_of(size=size))

    if _api():
        return jsonify(saved=saved, errors=errors), (200 if saved or not errors else 400)
    flash_outcome(ngettext("%(num)d file uploaded.", "%(num)d files uploaded.", len(saved)) if saved else None,
                  [f"{e['name']}: {e['error']}" for e in errors])
    return _back(r, rel)


_reason = backends.error_text


@bp.route("/mkdir/<address>/", defaults={"path": ""}, methods=["POST"])
@bp.route("/mkdir/<address>/<path:path>", methods=["POST"])
@login_required
def mkdir(address, path):
    """Crea una carpeta dentro de ``path``. A la página le contesta en JSON; sin JavaScript, vuelve a la carpeta con
    el aviso."""
    r = _root(address)
    _require(r, "mkdir")
    rel = _rel(path)
    require_dir(r, rel)
    try:
        name = safe_filename(request.form.get("name", ""))
        new_rel = backends.join_rel(rel, name)
        storage.check_visible_name(settings(), new_rel)
        files_core.make_folder(get_db(), r, new_rel)
        _audit("mkdir", r, new_rel)
        if _api():
            return jsonify(name=name, path=new_rel), 201
        flash(_("Folder «%(name)s» created.", name=name), "ok")
    except NameNotAllowed as exc:
        answer = _failed(exc.message, 400)
    except FileExistsError:
        answer = _failed(_("An item with that name already exists."), 409)
    except (OSError, backends.BackendError) as exc:
        answer = _failed(_("Could not create the folder: %(error)s", error=_reason(exc)), getattr(exc, "status", 502))
    else:
        answer = None
    return answer or _back(r, rel)


@bp.route("/rename/<address>/<path:path>", methods=["POST"])
@login_required
def rename(address, path):
    """Cambia el nombre de un archivo o de una carpeta, en su sitio; sus favoritos y enlaces lo siguen. No se deja si
    dentro hay algo oculto para todos, que con otro nombre podría dejar de estarlo."""
    r = _root(address)
    _require(r, "rename")
    rel = _rel(path)
    if not rel or _stat(r, rel) is None:
        abort(404)
    require_unblocked(r, rel, is_dir=True)
    parent = backends.parent_rel(rel)
    try:
        new_name = safe_filename(request.form.get("name", ""))
        new_rel = backends.join_rel(parent, new_name)
        storage.check_visible_name(settings(), new_rel)
        storage.check_nothing_hidden_inside(settings(), r["backend"], rel)
        with files_core.relocating(get_db(), g.user, r, rel, r, new_rel, move=True):
            r["backend"].rename(rel, new_name)
        _audit("rename", r, rel, detail=pair("to", new_name))
        if _api():
            return jsonify(name=new_name, path=backends.join_rel(parent, new_name))
        flash(_("Renamed."), "ok")
    except NameNotAllowed as exc:
        answer = _failed(exc.message, 400)
    except FileExistsError:
        answer = _failed(_("An item with that name already exists."), 409)
    except (OSError, backends.BackendError) as exc:
        answer = _failed(_("Could not rename: %(error)s", error=_reason(exc)), getattr(exc, "status", 502))
    else:
        answer = None
    return answer or _back(r, parent)


@bp.route("/release/<address>/<path:path>", methods=["POST"])
@login_required
def release(address, path):
    """Suelta lo que alguien tiene en uso desde la unidad de red: quien lo tiene o un administrador."""
    r = _root(address)
    rel = _rel(path)
    if not rel or _stat(r, rel) is None:
        abort(404)
    message = _("Released: it can be changed again.") if release_locks(r, rel) else _("It was not in use any more.")
    if _api():
        return jsonify(ok=True, message=message)
    flash(message, "ok")
    return _back(r, backends.parent_rel(rel))


@bp.route("/delete/<address>/<path:path>", methods=["POST"])
@login_required
def delete(address, path):
    """Elimina un archivo o una carpeta: a la papelera si la hay, o para siempre. ``forever=1`` se la salta, y solo
    puede quien podría vaciarla. También quita un enlace simbólico roto."""
    r = _root(address)
    _require(r, "delete")
    rel = _rel(path)
    if not rel:
        abort(404)
    if _stat(r, rel) is None and not _is_broken_link(r, rel):
        abort(404)
    require_unblocked(r, rel, is_dir=True)
    parent = backends.parent_rel(rel)
    # «Eliminar para siempre» (sin papelera): solo quien podría eliminarlo luego de ella (trash.can_skip)
    forever = request.form.get("forever") == "1"
    if forever and not trash.can_skip(settings(), g.user, r):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["view_trash"]).lower()))
    try:
        to_trash = trash.discard(get_db(), settings(), r, rel, g.user, via=request_via(), forever=forever)
        _audit("delete", r, rel, detail_of(mode="trash" if to_trash else ("forever" if forever else None)))
        if _api():
            return jsonify(path=rel, trashed=to_trash)
        flash(_("«%(name)s» moved to the trash.", name=backends.name_of(rel)) if to_trash
              else _("«%(name)s» deleted for good.", name=backends.name_of(rel)) if forever
              else _("«%(name)s» deleted.", name=backends.name_of(rel)), "ok")
    except (OSError, backends.BackendError, PathError) as exc:
        return (_failed(_("Could not delete: %(error)s", error=_reason(exc)), getattr(exc, "status", 502))
                or _back(r, parent))
    return _back(r, parent)


def _is_broken_link(root: dict, rel: str) -> bool:
    """Un symlink roto en el disco local: no tiene ``stat`` pero se puede borrar."""
    local = root["backend"].local_path(backends.parent_rel(rel))
    return bool(local is not None and (local / backends.name_of(rel)).is_symlink())


# --------------------------------------------------------------------------- mover y copiar


@bp.route("/transfer", methods=["POST"])
@login_required
def transfer():
    """Mover o copiar los elementos elegidos (``items``, rutas en ``address``) a la carpeta ``dest_path`` de
    ``dest_address``. Si ya hay uno con ese nombre, ``on_conflict`` (fail —de serie: no se hace—, replace —lo de antes,
    a la papelera; pide poder borrar en el destino—, keep —los dos, con otro nombre— o skip); lo que no se puede, se
    cuenta en ``errors``."""
    action = request.form.get("action", "")
    if action not in ("move", "copy"):
        abort(400)
    move = action == "move"
    src_root = _root(request.form.get("address", ""))
    dst_root = _root(request.form.get("dest_address", ""))
    dst_dir = _rel(request.form.get("dest_path", ""))
    require_dir(dst_root, dst_dir)
    require_transfer_perms(src_root, dst_root, move)
    on_conflict = request.form.get("on_conflict", "fail")
    if on_conflict not in files_core.CONFLICTS:
        abort(400)
    if on_conflict == "replace":
        _require(dst_root, "delete")
    cfg = settings()
    transferred, errors = [], []
    for raw in request.form.getlist("items"):
        try:
            new_rel = files_core.transfer_item(get_db(), cfg, g.user, src_root, raw, dst_root, dst_dir, move=move, ip=client_ip(),
                                               on_conflict=on_conflict, note_recent=g.get("api_token") is None)
        except files_core.FilesError as exc:
            errors.append({"path": raw, "error": exc.message})
            continue
        if new_rel is not None:
            transferred.append(backends.name_of(new_rel))
    if _api():
        return jsonify(transferred=transferred, errors=errors), (200 if transferred or not errors else 400)
    count = len(transferred)
    flash_outcome((ngettext("%(num)d item moved.", "%(num)d items moved.", count) if move
                   else ngettext("%(num)d item copied.", "%(num)d items copied.", count)) if count else None,
                  [e["error"] for e in errors])
    return redirect(safe_next(request.form.get("next")))


@bp.post("/transfer/conflicts")
@login_required
def transfer_conflicts():
    """Antes de mover o copiar (``static/js/files/transfer.js``): lo que ya tiene uno con su nombre en el destino, para
    preguntar qué hacer con cada uno, y si se puede reemplazar (borrar en el destino). JSON ``{action, address, items,
    dest_address, dest_path}`` → ``{conflicts: [...], can_replace, to_trash, where}`` (``to_trash``: si lo reemplazado va a la papelera; ``where``:
    la carpeta de destino, para leerla). Los mismos permisos que la tarea."""
    data = request.get_json(silent=True) or {}
    action = str(data.get("action") or "")
    if action not in ("move", "copy"):
        abort(400)
    src_root, dst_root = _root(str(data.get("address") or "")), _root(str(data.get("dest_address") or ""))
    dst_dir = _rel(str(data.get("dest_path") or ""))
    require_dir(dst_root, dst_dir)
    require_transfer_perms(src_root, dst_root, action == "move")
    items = [str(i) for i in data.get("items") or [] if isinstance(i, str) and i][:500]
    found = files_core.conflicts(settings(), src_root, items, dst_root, dst_dir)
    where = (dst_root.get("label") or dst_root["address"]) + (" / " + dst_dir.replace("/", " / ") if dst_dir else "")
    return jsonify(can_replace="delete" in _perms(dst_root), to_trash=trash.enabled_for(settings(), dst_root),
                   where=where, conflicts=[
        {**{k: v for k, v in c.items() if k not in ("is_dir", "dst_is_dir")},
         "type": "dir" if c["is_dir"] else "file", "dst_type": "dir" if c["dst_is_dir"] else "file",
         "size_text": "" if c["is_dir"] else format_size(c["size"]),
         "dst_size_text": "" if c["dst_is_dir"] else format_size(c["dst_size"]),
         "mtime_text": storage.mtime_text(c["mtime"]) if c["mtime"] else "",
         "dst_mtime_text": storage.mtime_text(c["dst_mtime"]) if c["dst_mtime"] else ""} for c in found])


@bp.route("/roots")
@login_required
def roots_json():
    """Las carpetas de StorageWeb del usuario, con sus permisos (para elegir el destino de mover o copiar)."""
    return jsonify(roots=[{"address": r["address"], "label": str(r["label"]), "read_only": bool(r["read_only"]),
                           "permissions": sorted(_perms(r))}
                          for r in storage.available_roots(g.user, settings())])


# --------------------------------------------------------------------------- ZIP

def _zip_response(items: list[tuple[dict, str]]):
    for root, _rel_ in items:
        _require(root, "download")
    rv = zip_response(settings(), items, guard=transfer_guard(items))
    for root, rel in items:
        _audit("download", root, rel, detail=detail_of(mode="zip"))
    return rv


@bp.route("/zip/<address>/", defaults={"path": ""})
@bp.route("/zip/<address>/<path:path>")
@login_required
def zip_folder(address, path):
    """Una carpeta (o un archivo) como ZIP."""
    r = _root(address)
    rel = _rel(path)
    if rel and _stat(r, rel) is None:
        abort(404)
    return _zip_response([(r, rel)])


@bp.route("/zip", methods=["POST"])
@login_required
def zip_selection():
    """Los elementos elegidos (``items``, rutas en ``address``) en un solo ZIP."""
    r = _root(request.form.get("address", ""))
    cfg = settings()
    items = []
    for raw in request.form.getlist("items"):
        try:
            rel = backends.clean_rel(raw)
        except PathError:
            continue
        name = backends.name_of(rel)
        # Como en la web: ni lo oculto para todos ni, si la web los oculta, lo que empieza por punto
        if not rel or storage.is_hidden(cfg, rel) or (name.startswith(".") and not cfg["storage"]["show_dotfiles"]):
            continue
        if _stat(r, rel) is not None:
            items.append((r, rel))
    if not items:
        abort(404)
    return _zip_response(items)


# El visor, el editor y las miniaturas (files.view, files.edit, files.thumbnail…): rutas de este blueprint, cada
# página en su propio módulo
from . import viewer  # noqa: E402,F401
from . import editor  # noqa: E402,F401
# (con otro nombre: favorites y thumbnails, aquí, son los del núcleo)
from . import thumbnails as thumbnail_routes  # noqa: E402,F401
# Los favoritos (files.favorite_toggle)
from . import favorites as favorite_routes  # noqa: E402,F401
# La página Buscar (files.search, la búsqueda en segundo plano, el panel de un resultado)
from . import finder  # noqa: E402,F401
# Recientes (files.recent, quitar y vaciar la lista)
from . import recent  # noqa: E402,F401
