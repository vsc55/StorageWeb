"""Sistema → Apariencia → Explorador, como maestro y detalle: a la izquierda «Lo de serie» y quién tiene sus propios
ajustes; a la derecha, el editor de lo elegido (``?user_uid=<uid>``). Los dos se guardan con la barra de la página: lo de
serie son ajustes (``forms``) y lo de la persona elegida, campos con su uid en el nombre (``layout_<uid>_columns``…, así un
borrador nunca va a otra persona) que guarda :func:`save_person` después de los ajustes. Devolverle lo de serie (a una o
a todas) es una acción aparte."""
from __future__ import annotations

from flask import abort, flash, jsonify, redirect, request, url_for

from .... import changes
from ....core import browse as browse_core
from ....core import people
from ....core.audit.details import detail_of
from ....i18n import _, ngettext
from ....settings.defaults import DEFAULTS
from ...context import get_db, settings
from ...forms import split_list
from ... import live
from ...guards import admin_required, audit_event, wants_json
from . import bp


def parse_widths(text: str) -> dict:
    """«name:420, mtime:170» (el campo oculto de la tabla, admin/browse-defaults.js) → {clave: valor}; el valor, un
    número si lo es (si no, tal cual: lo rechaza quien lo valida)."""
    out = {}
    for item in split_list(text):
        key, _sep, value = item.partition(":")
        key, value = key.strip().lower(), value.strip()
        if value:
            try:
                out[key] = int(value)
            except ValueError:
                out[key] = value
    return out


def editor(cfg: dict, user=None) -> dict:
    """Lo que pinta la tabla de columnas (``_browse.html``) para lo de serie (``user=None``: el ancho vacío es el de
    StorageWeb) o para una persona (vacío = el de serie de aquí; ``changed``: lo que se aparta de lo de serie).
    ``default_pos``: dónde va cada columna en lo de serie (-1: no se ve), para el ↺ de cada fila."""
    layout = browse_core.browse_layout(user, cfg)
    if user is None:
        own, diff = cfg["tables"]["browse_widths"], None
        base = DEFAULTS["tables"]["browse_columns"]          # lo de serie de lo de serie: lo de StorageWeb
    else:
        own, diff = layout["own_widths"], browse_core.layout_differences(layout, cfg)
        base = cfg["tables"]["browse_columns"]
    keys = diff["keys"] if diff else set()
    rows = [{"key": c["key"], "label": c["label"], "visible": c["visible"], "keep": c["keep"],
             "value": own.get(c["key"], ""),
             "placeholder": c["builtin_width"] if user is None else c["default_width"],
             "changed": c["key"] in keys, "index": browse_core.COLUMN_KEYS.index(c["key"]),
             "default_pos": base.index(c["key"]) if c["key"] in base else -1}
            for c in layout["columns"]]
    columns, widths = ", ".join(layout["visible_columns"]), ", ".join(f"{k}:{v}" for k, v in own.items())
    return {"rows": rows, "columns": columns, "widths": widths, "details_open": layout["details_open"], "diff": diff,
            "own": user is not None and layout["custom"], "revision": layout["revision"],
            # Lo cargado, tal cual: al guardar dice si se tocó (save_person)
            "base": f"{columns}|{widths}|{'1' if layout['details_open'] else ''}"}


def context() -> dict:
    """La pestaña: lo de serie, quién tiene sus propios ajustes y, si se eligió a alguien, su editor. Se pone al día
    sola (``live``) cuando alguien cambia su explorador o lo de serie (si no se está a medias de algo: entonces avisa)."""
    cfg, conn = settings(), get_db()
    uid = request.args.get("user_uid", "")
    person = people.get_by_uid(conn, uid) if uid else None
    return {"browse": editor(cfg), "browse_people": browse_core.custom_layouts(conn, cfg),
            "browse_user": person, "browse_user_editor": editor(cfg, person) if person is not None else None,
            "live": live.config([changes.LAYOUTS, changes.BROWSE_DEFAULTS])}


def _person_or_404():
    user = people.get_by_uid(get_db(), request.form.get("user_uid", ""))
    if user is None:
        abort(404)
    return user


def _raw(columns: str, widths: str, with_details: bool) -> dict:
    shown = [k.strip().lower() for k in split_list(columns)]
    return {"order": shown, "visible_columns": shown, "details_open": with_details,
            "widths": {k: v for k, v in parse_widths(widths).items() if isinstance(v, int)}}


def save_person(before: dict) -> None:
    """Lo de la persona elegida en la pestaña (``user_uid`` y sus ``layout_<uid>_*``), al guardar la página, como si lo
    hubiera cambiado ella (después de los ajustes: se compara con lo de serie ya guardado); igual que lo de serie =
    deja de tener ajustes propios. Sin tocar (igual que ``layout_<uid>_base``, lo cargado), nada. Si la persona (u otra
    pestaña) lo cambió desde que se cargó (``layout_<uid>_revision``, con los ajustes de antes de guardar, ``before``), no se
    pisa: se avisa y queda lo suyo."""
    uid = request.form.get("user_uid", "")
    prefix = f"layout_{uid}_"
    if not uid or prefix + "columns" not in request.form:
        return
    conn, cfg = get_db(), settings()
    user = people.get_by_uid(conn, uid)
    if user is None:
        return
    raw = _raw(request.form.get(prefix + "columns", ""), request.form.get(prefix + "widths", ""),
               prefix + "details" in request.form)
    base_columns, _sep, rest = request.form.get(prefix + "base", "").partition("|")
    base_widths, _sep, base_details = rest.partition("|")
    if browse_core.clean_layout(raw, before) == browse_core.clean_layout(_raw(base_columns, base_widths,
                                                                            bool(base_details)), before):
        return                                         # no se tocó
    if request.form.get(prefix + "revision") != browse_core.browse_layout(user, before)["revision"]:
        flash(_("%(name)s changed their file browser while you were editing it: your changes to it were not saved. "
                "This is how it is now.", name=people.shown_name(user)), "error")
        return
    stored = people.ui_pref(user, "browse")
    if browse_core.clean_layout(raw, cfg) == browse_core.clean_layout(stored if stored is not None else {}, cfg):
        return
    layout = browse_core.save_browse_layout(conn, user, raw, cfg)
    audit_event("browse_layout_updated", user["username"],
                detail_of(browse=list(layout["visible_columns"]), details=None if layout["details_open"] else "off")
                + (f" widths={len(layout['own_widths'])}" if layout["own_widths"] else ""))


def defaults_saved(before: dict, after: dict) -> None:
    """Cambió lo de serie del explorador: los exploradores abiertos (y esta pestaña en otras ventanas) se ponen al día."""
    keys = ("browse_columns", "browse_widths", "browse_details")
    if any(before["tables"].get(k) != after["tables"].get(k) for k in keys):
        changes.bump(changes.BROWSE_DEFAULTS)


def _done(message: str, user_uid: str = ""):
    """Como :func:`common.action_done`, pero sin JavaScript (o por la navegación sin recarga) vuelve a lo elegido."""
    if wants_json():
        return jsonify(ok=True, message=message)
    flash(message, "info")
    return redirect(url_for("settings.page", page_key="appearance", **({"user_uid": user_uid} if user_uid else {}))
                    + "#f-tables-browse_columns")


@bp.route("/appearance/reset-browse", methods=["POST"])
@admin_required
def browse_reset():
    """``user_uid=<uid>``: esa persona vuelve a lo de serie; ``all=1``: todas las que tenían algo propio."""
    conn = get_db()
    if request.form.get("all"):
        users = [row["user"] for row in browse_core.custom_layouts(conn, settings())]
        done = browse_core.reset_layouts(conn, users)
        audit_event("browse_layout_reset", "*", detail_of(count=done))
        message = ngettext("%(num)s person sees the default file browser again.",
                           "%(num)s people see the default file browser again.", done)
        return _done(message, request.args.get("user_uid", ""))
    else:
        user = _person_or_404()
        browse_core.reset_layouts(conn, [user])
        audit_event("browse_layout_reset", user["username"])
        message = _("%(name)s sees the default file browser again.", name=people.shown_name(user))
        return _done(message, user["uid"])
    return _done(message)
