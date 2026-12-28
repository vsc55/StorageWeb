"""La papelera (``core/trash/``): lo que cada uno ve, restaurar, eliminar para siempre y vaciar.

``/trash`` tiene dos vistas (``?view=``, se recuerda en la sesión):

- ``list``: una tabla con las carpetas desplegables (``/trash/<uid>/rows?path=`` da sus filas), buscador y elegir varios
  para restaurarlos o eliminarlos de una vez (tareas en segundo plano, ``core/jobs.py``);
- ``explorer``: tres paneles como el explorador: las carpetas de StorageWeb con lo que ocupa su papelera, el contenido
  navegable (``?uid=<uid>&path=``) y el detalle, con «Restaurar en otra carpeta…» (``POST /trash/<uid>/restore-to``).

**Por trozos** (puede haber millones): cada página pinta ``tables.folder_page_size`` filas, ordenadas (``?sort=&order=``,
carpetas siempre primero) y buscadas (``?q=``) en la base de datos; ``?offset=`` es desde dónde y ``?fragment=rows`` devuelve
solo las filas (con la fila «Mostrar más» al final si hay más) para que ``static/js/files/trash.js`` las añada. Lo de dentro
de una carpeta borrada se lista entero del almacenamiento (como el explorador) y se pinta por trozos igual.

``?root_key=`` = de una carpeta (``home:<dueño>`` o la compartida). ``POST /trash/<uid>/restore`` (``on_conflict`` = ``keep`` o
``replace`` cuando ya hay algo con ese nombre: sin él se pregunta; ``path`` = algo de dentro), ``POST
/trash/<uid>/purge`` y ``POST /trash/empty`` (lo que se ve con el filtro: una tarea en segundo plano). Hace falta el
permiso *Ver la papelera* (los administradores, siempre: y ven todas).
"""
from __future__ import annotations

from flask import Blueprint, abort, flash, g, make_response, redirect, render_template, request, url_for

from .. import live
from ...changes import TRASH
from ...core import backends, jobs, storage, trash
from ...core.audit.details import detail_of
from ...core.permissions import PERMISSION_LABELS, is_admin
from ...i18n import _, format_size, ngettext
from ..context import get_db, settings
from ..forms import date_filter, flash_outcome, next_url, query_arg, remembered
from ..downloads import send_entry, zip_response
from ..guards import audit_event, client_ip, login_required, root_perms

VIEWS = ("list", "explorer")
ITEM_SORTS = ("name", "type", "size")     # dentro de una carpeta borrada (lo demás es lo de su carpeta)

bp = Blueprint("trash", __name__)


def _require_see() -> None:
    if not trash.can_see(settings(), g.user):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["view_trash"]).lower()))


def _item(uid: str):
    _require_see()
    row = trash.find(get_db(), settings(), g.user, uid)
    if row is None:
        abort(404)
    return row


def _back():
    return redirect(next_url(url_for("trash.index")))


def _page_size() -> int:
    return int(settings()["tables"]["folder_page_size"])


MAX_OFFSET = 1 << 40        # más que cualquier papelera; lo de encima no cabe en SQLite


def _offset() -> int:
    try:
        return min(max(int(request.args.get("offset", 0)), 0), MAX_OFFSET)
    except ValueError:
        return 0


def _sorting(allowed) -> tuple[str, bool]:
    sort = request.args.get("sort", "name")
    return (sort if sort in allowed else "name"), request.args.get("order") == "desc"


def _more(endpoint: str, shown: int, left: int | None, **args) -> dict | None:
    """La fila «Mostrar más»: ``rows`` (para trash.js: solo las filas) y ``page`` (sin JavaScript: la página desde
    ahí). ``left``: cuántos quedan (``None``: no se sabe, al buscar)."""
    args = {k: v for k, v in args.items() if v not in (None, "", False)}
    offset = _offset() + shown
    return {"rows": url_for(endpoint, fragment="rows", offset=offset, **args), "page": url_for(endpoint, offset=offset, **args),
            "left": left}


def _rows_response(template: str, more: dict | None, **ctx):
    """Solo las filas (``?fragment=rows``), con ``X-StorageWeb-Next`` = las siguientes."""
    resp = make_response(render_template(template, more=more, back=_page_url(), **ctx))
    if more:
        resp.headers["X-StorageWeb-Next"] = more["rows"]
    return resp


def _page_url() -> str:
    """Esta página sin ``fragment``/``offset``: adónde vuelven los botones de las filas que llegan después."""
    view_args = request.view_args or {}
    # Solo los de la página: nada de «_scheme»/«_external» ni lo que ya va en la ruta (url_for los tomaría como suyos)
    args = {k: v for k, v in request.args.items()
            if k not in ("fragment", "offset", "endpoint") and not k.startswith("_") and k not in view_args}
    if request.endpoint == "trash.rows":
        return url_for("trash.index")
    return url_for(request.endpoint, **view_args, **args)


def _crumbs(sub: str) -> list[dict]:
    crumbs, acc = [], ""
    for part in [p for p in sub.split("/") if p]:
        acc = backends.join_rel(acc, part)
        crumbs.append({"name": part, "path": acc})
    return crumbs


@bp.route("/trash")
@login_required
def index():
    """La papelera, en lista o en explorador (la vista se recuerda), con la búsqueda, el orden y las fechas de la
    dirección. Con ``fragment=rows``, solo las filas que siguen."""
    _require_see()
    cfg, conn = settings(), get_db()
    folders = trash.folders(conn, cfg, g.user)
    keys = {f["root_key"] for f in folders}
    root_key = request.args.get("root_key", "")
    if root_key not in keys:
        root_key = ""
    view = remembered("view", "trash_view", VIEWS, "list")
    explore = root_key or (folders[0]["root_key"] if folders else "")
    shown = [f for f in folders if f["root_key"] == (explore if view == "explorer" else root_key)] if \
        (root_key or view == "explorer") else folders
    sort, descending = _sorting(trash.SORTS)
    size = _page_size()
    ctx = {"folders": folders, "root_key": root_key, "view": view, "admin": is_admin(g.user),
           "all_count": sum(f["count"] for f in folders),
           "count": sum(f["count"] for f in shown), "partial_items": sum(f["partial_items"] for f in shown),
           "total": format_size(sum(f["size"] for f in shown)),
           "keep_days": int(trash.section(cfg).get("keep_days") or 0),
           "enabled": bool(trash.section(cfg).get("enabled", True)), "sort": sort,
           "order": "desc" if descending else "asc", "query": query_arg(),
           "dated": date_filter(cfg)}          # por la fecha en que se borró: hoy, 7 o 30 días, entre dos fechas
    if view == "explorer":
        ctx.update(_explorer(cfg, explore, size, folders, ctx["query"], ctx["dated"]))
        if request.args.get("fragment") == "rows":
            return _rows_response("files/_trash_pick_rows.html", ctx.pop("more"), **ctx)
        return render_template("files/trash.html", back=_page_url(), live=live.config([TRASH]), **ctx)
    query, dated = ctx["query"], ctx["dated"]
    items = trash.visible(conn, cfg, g.user, root_key, query=query, sort=sort, descending=descending, limit=size + 1,
                          offset=_offset(), dates=dated["range"])
    left = None if query or dated["when"] else ctx["count"] - _offset() - min(len(items), size)
    more = _more("trash.index", size, left, view="list", root_key=root_key, q=query,
                 sort=sort if sort != "name" else None, order="desc" if descending else None, **dated["args"]) \
        if len(items) > size else None
    ctx.update(items=items[:size])
    if request.args.get("fragment") == "rows":
        return _rows_response("files/_trash_list_rows.html", more, **ctx)
    return render_template("files/trash.html", more=more, back=_page_url(), live=live.config([TRASH]), **ctx)


def _explorer(cfg: dict, root_key: str, size: int, folders: list[dict], query: str, dated: dict) -> dict:
    """La vista de tres paneles: lo de la carpeta ``root_key`` (de ``folders``; con el buscador ``query`` y el filtro de
    fechas ``dated``) o, con ``?uid=``, lo de dentro de una carpeta borrada (por trozos de ``size``)."""
    uid = request.args.get("uid", "")
    current = trash.find(get_db(), cfg, g.user, uid) if uid else None
    offset = _offset()
    if current is None:
        sort, descending = _sorting(trash.SORTS)
        entries = trash.visible(get_db(), cfg, g.user, root_key, query=query, sort=sort, descending=descending,
                                limit=size + 1, offset=offset, dates=dated["range"])
        total = next((f["count"] for f in folders if f["root_key"] == root_key), 0)
        left = None if query or dated["when"] else total - offset - min(len(entries), size)
        more = _more("trash.index", size, left, view="explorer", root_key=root_key, q=query,
                     sort=sort if sort != "name" else None, order="desc" if descending else None, **dated["args"]) \
            if len(entries) > size else None
        return {"current": None, "entries": entries[:size], "crumbs": [], "sub": "", "explore_root_key": root_key,
                "more": more, "sort_keys": trash.SORTS}
    current = trash.describe(cfg, current, g.user)
    sort, descending = _sorting(ITEM_SORTS)
    try:
        sub = trash.clean_sub(cfg, current, request.args.get("path", ""))
        entries = trash.sort_entries(trash.browse(get_db(), cfg, current, sub), sort, descending)
    except trash.TrashError as exc:
        flash(exc.message, "error")
        sub, entries = "", []
    root_key = f"home:{current['owner_id']}" if current["root_key"] == storage.HOME else current["root_key"]
    more = _more("trash.index", size, len(entries) - offset - size, view="explorer", root_key=root_key,
                 uid=current["uid"], path=sub, sort=sort if sort != "name" else None,
                 order="desc" if descending else None) if len(entries) > offset + size else None
    return {"current": current, "entries": entries[offset:offset + size], "crumbs": _crumbs(sub), "sub": sub,
            "explore_root_key": root_key, "more": more, "sort": sort, "order": "desc" if descending else "asc",
            "sort_keys": ITEM_SORTS}


@bp.route("/trash/<uid>/rows")
@login_required
def rows(uid: str):
    """Las filas de lo de dentro de una carpeta borrada (``?path=``: una subcarpeta; ``?offset=``: desde dónde), para
    desplegarla en la vista Lista sin cambiar de página."""
    row = _item(uid)
    cfg = settings()
    try:
        sub = trash.clean_sub(cfg, row, request.args.get("path", ""))
        entries = trash.sort_entries(trash.browse(get_db(), cfg, row, sub))
    except trash.TrashError as exc:
        return exc.message, 400
    size, offset = _page_size(), _offset()
    more = _more("trash.rows", size, len(entries) - offset - size, uid=uid, path=sub) \
        if len(entries) > offset + size else None
    if more:
        more["page"] = url_for("trash.item", uid=uid, path=sub or None, offset=offset + size)
    depth = len([p for p in sub.split("/") if p]) + 1
    return _rows_response("files/_trash_rows.html", more, item=trash.describe(cfg, row, g.user),
                          entries=entries[offset:offset + size], depth=depth)


@bp.route("/trash/<uid>/download")
@login_required
def download(uid: str):
    """Descargar lo de la papelera sin restaurarlo (``?path=`` = algo de dentro): un archivo tal cual; una carpeta, en
    ZIP. Hace falta poder verlo en la papelera y poder descargar en su carpeta de StorageWeb."""
    row = _item(uid)
    cfg = settings()
    if not trash.can_download(cfg, g.user, row):
        abort(403, description=_("You are not allowed to: %(action)s.", action=str(PERMISSION_LABELS["download"]).lower()))
    try:
        root, rel = trash.download_target(get_db(), cfg, row, request.args.get("path", ""))
        entry = root["backend"].stat(rel)
    except trash.TrashError:
        abort(404)
    except (backends.BackendError, OSError):
        abort(404)
    if entry is None:
        abort(404)
    sub = request.args.get("path", "")
    audit_event("download", storage.target_of(settings(), row["root_key"], backends.join_rel(row['rel'], sub) if sub else row['rel']), detail_of(mode="trash"))
    if entry.is_dir:
        return zip_response(cfg, [(root, rel)])
    return send_entry(root, rel, entry)


@bp.route("/trash/<uid>/restore-to", methods=["POST"])
@login_required
def restore_to(uid: str):
    """«Restaurar en otra carpeta…»: a la carpeta ``dest_path`` de ``dest_address`` (una de las de la persona, donde
    pueda subir)."""
    row = _item(uid)
    cfg = settings()
    try:
        dst_root = storage.root_at(g.user, cfg, request.form.get("dest_address", ""))
    except storage.RootNotFound:
        abort(404)
    if "upload" not in root_perms(dst_root):
        abort(403, description=_("You are not allowed to upload files here"))
    try:
        target = trash.restore_to(get_db(), cfg, g.user, row, dst_root, request.form.get("dest_path", ""),
                                  sub=request.form.get("path", ""), ip=client_ip())
    except trash.TrashError as exc:
        flash(exc.message, "error")
        return _back()
    folder = backends.parent_rel(target)
    flash(_("«%(name)s» restored to %(where)s.", name=backends.name_of(target),
            where=str(dst_root["label"]) + (f" / {folder}" if folder else "")), "ok")
    return _back()


@bp.route("/trash/<uid>")
@login_required
def item(uid: str):
    """Dentro de una carpeta borrada (``?path=`` = una carpeta de dentro): para restaurar o eliminar solo algo. Por
    trozos (``?offset=``) y ordenado por nombre, tipo o tamaño (``?sort=``)."""
    row = _item(uid)
    cfg = settings()
    if not row["is_dir"]:
        return redirect(url_for("trash.index"))
    sort, descending = _sorting(ITEM_SORTS)
    try:
        sub = trash.clean_sub(cfg, row, request.args.get("path", ""))
        entries = trash.sort_entries(trash.browse(get_db(), cfg, row, sub), sort, descending)
    except trash.TrashError as exc:
        flash(exc.message, "error")
        return redirect(url_for("trash.item", uid=uid))
    size, offset = _page_size(), _offset()
    more = _more("trash.item", size, len(entries) - offset - size, uid=uid, path=sub,
                 sort=sort if sort != "name" else None, order="desc" if descending else None) \
        if len(entries) > offset + size else None
    ctx = {"item": trash.describe(cfg, row, g.user), "sub": sub, "crumbs": _crumbs(sub),
           "entries": entries[offset:offset + size],
           "sort": sort, "order": "desc" if descending else "asc"}
    if request.args.get("fragment") == "rows":
        return _rows_response("files/_trash_item_rows.html", more, **ctx)
    return render_template("files/trash_item.html", more=more, back=_page_url(), live=live.config([TRASH]), **ctx)


def _sub() -> str:
    return request.form.get("path", "")


@bp.route("/trash/<uid>/restore", methods=["POST"])
@login_required
def restore(uid: str):
    """Devuelve a su sitio un elemento o algo de dentro. Si ya hay otro con ese nombre pregunta qué hacer (``409``) y
    la respuesta vuelve en ``on_conflict``."""
    row = _item(uid)
    cfg = settings()
    sub = _sub()
    try:
        _root, target = trash.restore(get_db(), cfg, g.user, row, request.form.get("on_conflict") or None, ip=client_ip(),
                                      sub=sub)
    except trash.TrashConflict as exc:
        place = trash.place_root(get_db(), cfg, row)
        # Ya hay algo con ese nombre: se pregunta qué hacer (conservar los dos, reemplazar o nada)
        return render_template("files/trash_conflict.html", item=trash.describe(cfg, row, g.user), sub=sub, name=exc.name,
                               where=trash.folder_label(cfg, row, g.user) + _folder_of(row, sub),
                               restored=trash.restored_label(exc.name), next_url=request.form.get("next", ""),
                               can_replace=trash.can_replace(cfg, g.user, place),
                               to_trash=trash.enabled_for(cfg, place)), 409
    except trash.TrashError as exc:
        flash(exc.message, "error")
        return _back()
    folder = backends.parent_rel(target)
    flash(_("«%(name)s» restored to %(where)s.", name=backends.name_of(target),
            where=trash.folder_label(cfg, row, g.user) + (f" / {folder}" if folder else "")), "ok")
    return _back()


def _folder_of(row, sub: str) -> str:
    """« / carpeta» donde estaba (o iría) algo de la papelera, para los mensajes."""
    folder = backends.parent_rel(backends.join_rel(row["rel"], sub) if sub else row["rel"])
    return f" / {folder}" if folder else ""


@bp.route("/trash/<uid>/purge", methods=["POST"])
@login_required
def purge(uid: str):
    row = _item(uid)
    sub = _sub()
    try:
        trash.purge(get_db(), settings(), row, g.user["username"], ip=client_ip(), sub=sub)
    except trash.TrashError as exc:
        flash(_("Could not delete: %(error)s", error=exc.message), "error")
        return _back()
    flash(_("«%(name)s» deleted for good.", name=backends.name_of(sub) if sub else row["name"]), "ok")
    return _back()


@bp.route("/trash/empty", methods=["POST"])
@login_required
def empty():
    """Vaciar (lo que se ve, o lo de una carpeta con ``root_key``): una tarea en segundo plano, puede ser mucho. Con
    JavaScript se empieza desde ``POST /jobs`` y se ve su barra; sin él, aquí, y se avisa."""
    _require_see()
    from .jobs import start_empty  # noqa: PLC0415 (jobs importa las vistas de archivos)
    root_key = request.form.get("root_key", "")
    try:
        job = start_empty(root_key)
    except jobs.JobError as exc:
        flash(exc.message, "error")
        return redirect(url_for("trash.index", root_key=root_key or None))
    if job.state == jobs.RUNNING:
        flash(_("Emptying the trash in the background (%(num)s items).", num=job.total), "info")
    else:
        flash_outcome(ngettext("%(num)d item deleted for good.", "%(num)d items deleted for good.", job.done)
                      if job.done else None,
                      [ngettext("%(num)d item could not be deleted.", "%(num)d items could not be deleted.",
                                len(job.errors))] if job.errors else [])
    return redirect(url_for("trash.index", root_key=root_key or None))
