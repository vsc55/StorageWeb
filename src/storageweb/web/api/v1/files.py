"""API REST versionada (``/api/v1``): los archivos.

Recursos (``{root}``: ``home`` o una carpeta compartida; ``{path}``: la ruta dentro, con barras):

    GET    /api/v1/roots                            mis carpetas de StorageWeb
    GET    /api/v1/files/{root}/{path}              un archivo, o una carpeta con su contenido (limit, offset)
    POST   /api/v1/files/{root}/{path}              en una carpeta: crear una subcarpeta (JSON {"folder"}) o subir
                                                    archivos (multipart «files», nunca sobrescribe)
    PATCH  /api/v1/files/{root}/{path}              renombrar ({"name"}) o mover ({"destination": {root, path}})
    DELETE /api/v1/files/{root}/{path}[?forever=true]   a la papelera (o para siempre)
    GET    /api/v1/content/{root}/{path}            descargar (Range, ETag)
    PUT    /api/v1/content/{root}/{path}            escribir el archivo en esa ruta (crea o sustituye)
    POST   /api/v1/transfers                        mover o copiar varios ({action, items, destination})
    GET    /api/v1/zip/{root}/{path}                una carpeta en ZIP
    POST   /api/v1/zip                              varios elementos en un ZIP ({items})
    GET    /api/v1/search?q=…[&match=any&inside=1&root=…&path=…]   buscar (la consulta de la página Buscar)
    POST   /api/v1/uploads                          empezar una subida por partes ({name, size, root, path})
    GET    /api/v1/uploads/{upload_id}              cuánto ha llegado (para reanudar)
    PUT    /api/v1/uploads/{upload_id}              enviar una parte (Content-Range)
    DELETE /api/v1/uploads/{upload_id}              cancelarla
    POST   /api/v1/uploads/{upload_id}/complete     terminarla (las vistas de web/api/uploads.py)

Se entra con un token (``Authorization: Bearer``) o con la sesión de la web y ``X-CSRF-Token``. Todo responde JSON
(salvo las descargas), también los errores (``{"error"}``, y ``X-StorageWeb-Reason`` si el motivo es de los
conocidos). Las rutas de la web (``/f/…``, ``/download/…``) siguen siendo de la web. Documentada en
web/api/openapi.yaml y docs/uso/api.md.
"""

from flask import abort, g, request, url_for

from .... import patterns
from ....clock import zone_of
from ....core import backends, files as files_core, finder, quota, storage, trash
from ....core.security import PathError, safe_filename
from ....i18n import _
from ...context import get_db, settings
from ...downloads import etag, send_entry, zip_response
from ...guards import audit_path, client_ip, deny, require_unblocked, root_perms, transfer_guard
from ... import writing
from .. import uploads
from .common import (MAX_LIMIT, _created, _entry, _existing, _int_arg, _json, _of_child, _of_entry, _place, _rel,
                     _require, _require_dir, _root, _stat, _stored, _transfer_perms, bp)

# --------------------------------------------------------------------------- consultar

@bp.route("/roots")
def roots():
    return {"roots": [{"name": r["name"], "label": str(r["label"]), "read_only": bool(r["read_only"]),
                       "permissions": sorted(root_perms(r))} for r in storage.available_roots(g.user, settings())]}


@bp.route("/files/<root>/", defaults={"sub": ""}, methods=["GET", "POST", "PATCH", "DELETE"])
@bp.route("/files/<root>/<path:sub>", methods=["GET", "POST", "PATCH", "DELETE"])
def files(root, sub):
    if request.method == "POST":
        return _post_into(root, sub)
    if request.method == "PATCH":
        return _patch(root, sub)
    if request.method == "DELETE":
        return _delete(root, sub)
    r, rel, entry = _existing(root, sub)
    if not entry.is_dir:
        return _of_entry(r, rel, entry)
    sort = request.args.get("sort", "name")
    if sort not in storage.SORT_KEYS:
        abort(400, description=_("«sort» must be one of: %(keys)s.", keys=", ".join(storage.SORT_KEYS)))
    try:
        children = storage.list_directory(r, rel, settings()["storage"]["show_hidden"], sort,
                                          request.args.get("order") == "desc", hidden=patterns.of(settings()))
    except PermissionError:
        abort(403, description=_("The service is not allowed to read this folder."))
    except backends.BackendError as exc:
        abort(502, description=exc.message)
    offset = _int_arg("offset", 0, len(children))
    limit = _int_arg("limit", MAX_LIMIT, MAX_LIMIT)
    audit_path("folder_listed", r, rel, "api")
    space = storage.space_of(r, rel)
    q = quota.status(r)
    return {**_of_entry(r, rel, entry), "permissions": sorted(root_perms(r)),
            "space": {k: space[k] for k in ("unlimited", "total", "free") if k in space} if space else None,
            "quota": {"used": q["used"], "limit": q["limit"], "complete": q["complete"]} if q else None,
            "total": len(children), "offset": offset,
            "entries": [_of_child(r, c) for c in children[offset:offset + limit]]}


@bp.route("/search")
def search():
    cfg = settings()
    query = request.args.get("q", "").strip()
    if not query:
        abort(400, description=_("«q» is required."))
    # La consulta como en la página Buscar (palabras del nombre, ext:, tamaño:, modificado:, contenido:…, con
    # match=any e inside=1); root (y path) acota, como siempre. Sin la papelera
    found = finder.parse(query, match=request.args.get("match", "all"),
                         inside=request.args.get("inside", "") in ("1", "true"), zone=zone_of(cfg))
    if found.duplicates:
        abort(400, description=_("«duplicados:» is only on the Search page of the web."))
    places, _missing = finder.resolve_places(cfg, found, storage.available_roots(g.user, cfg))
    if request.args.get("root"):
        r = _root(request.args["root"])
        places = [(r, _rel(request.args.get("path", "")))]
    st = cfg["storage"]
    result = finder.search(cfg, places, found, limit=st["search_max_results"], seconds=st["search_seconds"],
                           max_folders=st["search_max_folders"], conn=get_db())
    audit_path("search", places[0][0] if len(places) == 1 else {"name": "*"},
               places[0][1] if len(places) == 1 else "", f"{query} ({len(result.items)}) api")
    return {"query": query, "truncated": result.truncated, "items": [
        _entry(i["root"], i["rel"], i["name"], i["is_dir"], i["bytes"], i["ts"],
               backends.Entry(i["name"], i["is_dir"], i["bytes"], i["ts"])) for i in result.items]}


# --------------------------------------------------------------------------- contenido

@bp.route("/content/<root>/<path:sub>", methods=["GET", "PUT"])
def content(root, sub):
    if request.method == "PUT":
        return _put(root, sub)
    r, rel, entry = _existing(root, sub)
    _require(r, "download")
    if entry.is_dir:
        abort(400, description=_("It is a folder: download it with /api/v1/zip."))
    audit_path("download", r, rel, "api")
    return send_entry(r, rel, entry, head=request.method == "HEAD", guard=transfer_guard([(r, rel)]))


def _preconditions(entry) -> None:
    """``If-Match`` (la versión que se conoce) e ``If-None-Match: *`` (solo si no existe): 412 si no se cumplen,
    para no pisar el cambio de otro."""
    current = etag(entry) if entry is not None else None
    wanted = {t.strip().removeprefix("W/").strip('"') for t in (request.headers.get("If-Match") or "").split(",")
              if t.strip()}
    if wanted and (entry is None or ("*" not in wanted and current not in wanted)):
        abort(412, description=_("The file changed (or does not exist): read it again."))
    if request.headers.get("If-None-Match", "").strip() == "*" and entry is not None:
        abort(412, description=_("It already exists."))


def _put(root_name: str, sub: str):
    r = _root(root_name)
    rel = _rel(sub)
    if not rel:
        abort(400, description=_("Give the path of the file."))
    name = backends.name_of(rel)
    try:
        if safe_filename(name) != name:
            raise ValueError(_("Invalid name: %(name)s", name=name))
        storage.check_visible_name(settings(), rel)
    except ValueError as exc:
        abort(400, description=str(exc))
    entry = _stat(r, rel)
    if entry is not None and entry.is_dir:
        abort(409, description=_("There is a folder with that name."))
    _require(r, "upload", *(("delete",) if entry is not None else ()))   # sustituir = eliminar lo de antes
    if entry is not None:
        require_unblocked(r, rel)                   # sobrescribir lo bloqueado por Integridad: no
    _preconditions(entry)
    if not r["backend"].is_dir(backends.parent_rel(rel)):
        abort(409, description=_("The folder does not exist: create it first."))
    try:
        writing.write_body(r, rel, entry.size if entry is not None else 0, "api")
    except writing.TooLarge:
        deny(413, "too_large", _("The file is larger than the maximum allowed."))
    except writing.NoSpace as exc:
        abort(507, description=exc.message or _("There is not enough space."))
    except backends.BackendError as exc:
        abort(502, description=exc.message)
    body = _stored(r, rel)
    headers = {"ETag": f'"{body["etag"]}"'} if body.get("etag") else {}
    if entry is not None:
        return body, 200, headers
    return body, 201, {**headers, "Location": url_for("api_v1.files", root=r["name"], sub=rel)}


# --------------------------------------------------------------------------- cambiar

def _post_into(root_name: str, sub: str):
    """En la carpeta ``{path}``: una subcarpeta (JSON ``{"folder": nombre}``) o archivos (multipart ``files``)."""
    r, rel, entry = _existing(root_name, sub)
    if not entry.is_dir:
        abort(400, description=_("It is not a folder."))
    if request.mimetype == "multipart/form-data":
        return _upload_files(r, rel)
    data = _json()
    if not isinstance(data.get("folder"), str):
        abort(400, description=_("Send JSON {\"folder\": name} or the files as multipart/form-data."))
    _require(r, "mkdir")
    try:
        name = safe_filename(data["folder"])
        new_rel = backends.join_rel(rel, name)
        storage.check_visible_name(settings(), new_rel)
        r["backend"].mkdir(new_rel)
    except ValueError as exc:
        abort(400, description=str(exc))
    except FileExistsError:
        abort(409, description=_("An item with that name already exists."))
    except (OSError, backends.BackendError) as exc:
        abort(502, description=_("Could not create the folder: %(error)s", error=backends.error_text(exc)))
    audit_path("mkdir", r, new_rel, "api")
    return _created(_stored(r, new_rel))


def _upload_files(r: dict, rel: str):
    _require(r, "upload")
    cfg = settings()
    saved, errors = [], []
    for item in request.files.getlist("files"):
        if not item or not item.filename:
            continue
        try:
            final, size = files_core.receive(cfg, r, rel, item.filename, item.save)
        except files_core.UploadRefused as exc:
            if exc.reason == "quota":
                audit_path("quota_exceeded", r, backends.join_rel(rel, exc.name), str(exc.size))
            errors.append({"name": exc.name, "error": exc.message})
            continue
        quota.record(r, size)
        audit_path("upload", r, final, f"api:{size}")
        saved.append(_stored(r, final))
    if not saved and not errors:
        abort(400, description=_("No files: send them as multipart/form-data in «files»."))
    return {"saved": saved, "errors": errors}, (201 if saved else 400)


def _patch(root_name: str, sub: str):
    """Renombrar (``{"name"}``) o mover a otra carpeta (``{"destination": {root, path}}``)."""
    r, rel, _entry_ = _existing(root_name, sub)
    if not rel:
        abort(400, description=_("A folder of StorageWeb cannot be renamed or moved."))
    data = _json()
    if ("name" in data) == ("destination" in data):
        abort(400, description=_("Send «name» (rename) or «destination» (move), one of the two."))
    require_unblocked(r, rel, folder=True)          # lo bloqueado por Integridad no se renombra ni se mueve
    if "name" in data:
        _require(r, "rename")
        parent = backends.parent_rel(rel)
        try:
            new_name = safe_filename(str(data["name"]))
            new_rel = backends.join_rel(parent, new_name)
            storage.check_visible_name(settings(), new_rel)
            storage.check_nothing_hidden_inside(settings(), r["backend"], rel)
            r["backend"].rename(rel, new_name)
        except ValueError as exc:
            abort(400, description=str(exc))
        except FileExistsError:
            abort(409, description=_("An item with that name already exists."))
        except (OSError, backends.BackendError) as exc:
            abort(502, description=_("Could not rename: %(error)s", error=backends.error_text(exc)))
        files_core.path_moved(get_db(), g.user, r["name"], rel, r["name"], new_rel)
        audit_path("rename", r, rel, f"{new_name} api")
        return _stored(r, new_rel)
    dst, dst_dir = _place(data["destination"], "destination")
    _require_dir(dst, dst_dir)
    _transfer_perms(r, dst, move=True)
    try:
        new_rel = files_core.transfer_item(get_db(), settings(), g.user, r, rel, dst, dst_dir, move=True,
                                           ip=client_ip())
    except files_core.FilesError as exc:
        abort(409, description=str(exc))
    return _stored(dst, new_rel)


def _delete(root_name: str, sub: str):
    r, rel, _entry_ = _existing(root_name, sub)
    if not rel:
        abort(400, description=_("A folder of StorageWeb cannot be deleted."))
    _require(r, "delete")
    require_unblocked(r, rel, folder=True)
    forever = request.args.get("forever", "").lower() in ("1", "true", "yes")
    if forever and not trash.can_skip(settings(), g.user, r):
        deny(403, "no_permission", _("You are not allowed to delete for good (only who can see the trash)."))
    try:
        to_trash = trash.discard(get_db(), settings(), r, rel, g.user, via="api", forever=forever)
    except (PathError, FileNotFoundError):
        abort(404)
    except (OSError, backends.BackendError) as exc:
        abort(502, description=_("Could not delete: %(error)s", error=backends.error_text(exc)))
    audit_path("delete", r, rel, "api:trash" if to_trash else ("api:forever" if forever else "api"))
    return {"root": r["name"], "path": rel, "trash": to_trash}


@bp.route("/transfers", methods=["POST"])
def transfers():
    """Mover o copiar varios: ``{"action": "move"|"copy", "items": [{root, path}…], "destination": {root, path}}``.
    Nunca sobrescribe: lo que ya existe en el destino va en ``errors``."""
    data = _json()
    action = data.get("action")
    if action not in ("move", "copy"):
        abort(400, description=_("«action» must be «move» or «copy»."))
    items = data.get("items")
    if not isinstance(items, list) or not items:
        abort(400, description=_("«items» must be a non-empty list."))
    dst, dst_dir = _place(data.get("destination"), "destination")
    _require_dir(dst, dst_dir)
    move = action == "move"
    done, errors = [], []
    for item in items:
        src, rel = _place(item, "items")
        _transfer_perms(src, dst, move)
        try:
            new_rel = files_core.transfer_item(get_db(), settings(), g.user, src, rel, dst, dst_dir, move=move,
                                               ip=client_ip())
        except files_core.FilesError as exc:
            errors.append({"root": src["name"], "path": rel, "error": str(exc)})
            continue
        done.append(_stored(dst, new_rel))
    return {"done": done, "errors": errors}, (200 if done or not errors else 400)


# --------------------------------------------------------------------------- ZIP

@bp.route("/zip/<root>/", defaults={"sub": ""})
@bp.route("/zip/<root>/<path:sub>")
def zip_folder(root, sub):
    r = _root(root)
    rel = _rel(sub)
    if rel and _stat(r, rel) is None:
        abort(404)
    return _zip([(r, rel)])


@bp.route("/zip", methods=["POST"])
def zip_items():
    """Varios en un ZIP: ``{"items": [{root, path}…]}`` (pueden ser de carpetas de StorageWeb distintas)."""
    items = _json().get("items")
    if not isinstance(items, list) or not items:
        abort(400, description=_("«items» must be a non-empty list."))
    chosen = []
    for item in items:
        r, rel = _place(item, "items")
        if not rel or _stat(r, rel) is None:
            where = f"{r['name']}/{rel}"        # fuera de _(): el extractor de textos no admite un f-string dentro
            abort(404, description=_("«%(path)s» does not exist.", path=where))
        chosen.append((r, rel))
    return _zip(chosen)


def _zip(items: list[tuple[dict, str]]):
    for r, _rel_ in items:
        _require(r, "download")
    response = zip_response(settings(), items, guard=transfer_guard(items))
    for r, rel in items:
        audit_path("download", r, rel, "zip api")
    return response


# --------------------------------------------------------------------------- subidas por partes

# Las mismas vistas que /api/uploads (las usa el navegador), con su dirección en la API versionada
bp.add_url_rule("/uploads", "uploads_start", uploads.init, methods=["POST"])
bp.add_url_rule("/uploads/<upload_id>", "uploads_status", uploads.status, methods=["GET"])
bp.add_url_rule("/uploads/<upload_id>", "uploads_chunk", uploads.put_chunk, methods=["PUT"])
bp.add_url_rule("/uploads/<upload_id>", "uploads_cancel", uploads.cancel, methods=["DELETE"])
bp.add_url_rule("/uploads/<upload_id>/complete", "uploads_complete", uploads.complete, methods=["POST"])
