"""*Recientes* (``core/recent.py``, ``files.recent``): lo último que cada persona subió, descargó o editó, en cuatro
vistas (por días, por carpetas, como historia y el calendario), por trozos al bajar; quitar uno o vaciar la lista.

Son rutas del blueprint ``files``, que este módulo amplía: ``files.py`` lo importa al final, como ``viewer.py`` y
``finder.py``.
"""
from __future__ import annotations

from datetime import date, timedelta

from flask import flash, g, jsonify, redirect, render_template, request, url_for

from ...core import storage, trash
from ...core import recent as recent_core
from ...i18n import _, format_date
from ..context import get_db, settings
from .. import live
from ...changes import RECENT, TRASH, recent_of
from ..forms import choice, date_arg, date_filter, next_url, query_arg, remembered
from ..guards import audit_event, login_required, wants_json
from ...clock import local_today
from ...core.audit.details import detail_of
from .files import _viewable, bp

RECENT_CHUNK = 40           # «Recientes»: cuántos trae cada trozo (la página, el primero; los demás, al bajar)


@bp.route("/recent")
@login_required
def recent():
    """Lo último que el usuario abrió, descargó, subió o editó desde la web (core/recent.py), en cuatro vistas
    (``?view=``, recordada en la sesión): por días, por carpeta y en frases (sin páginas: la página trae el primer trozo
    y ``?fragment=entries&offset=N`` cada siguiente, al bajar) y el calendario del mes (``?month=AAAA-MM``, ``?day=AAAA-MM-DD``).
    Todas con buscador (``?q=``) y el filtro por acción (``?action=``); las tres primeras, también por fechas (``?when=``
    hoy, 7, 30 o ``custom`` con ``?from=``/``?to=``). Lo que está en la papelera, en gris con *Restaurar*
    (trash.recent_states)."""
    cfg, conn, user = settings(), get_db(), g.user
    view = remembered("view", "recent_view", recent_core.VIEWS, "days")
    action = choice("action", recent_core.ACTIONS, "")
    query = query_arg()
    dated = date_filter(cfg) if view != "calendar" else {"when": "", "range": (None, None), "args": {}}
    dates, dates_args = dated["range"], dated["args"]
    back = url_for("files.recent", view=view, q=query or None, action=action or None, **dates_args)
    ctx = {"view": view, "action": action, "query": query, "when": dated["when"], "dated": dated,
           "dates_args": dates_args, "back": back,
           "viewable": _viewable, "live": live.config([recent_of(user["id"]), RECENT, TRASH])}
    if view == "calendar":
        ctx["counts"] = recent_core.counts(conn, user, cfg, query)
        ctx.update(_recent_calendar(cfg, conn, user, query, action))
        return render_template("files/recent.html", **ctx)
    offset = max(request.args.get("offset", 0, type=int), 0)
    found = recent_core.page(conn, user, cfg, query, limit=RECENT_CHUNK, offset=offset, action=action, dates=dates)
    # Lo eliminado para siempre que aún quedara apuntado se quita al verlo (trash.recent_states lo borra de la lista):
    # lo que sigue se corre hacia arriba, así que el trozo siguiente empieza en lo que se enseña de este
    items = trash.recent_states(conn, cfg, user, found)
    recent_core.marks(cfg, user, items)         # «Modificado después» y «Reciente»
    groups = recent_core.by_folder(items) if view == "folders" else recent_core.by_day(cfg, items)
    next_url = (url_for("files.recent", view=view, q=query or None, action=action or None, fragment="entries",
                    offset=offset + len(items), **dates_args) if len(found) == RECENT_CHUNK else "")
    ctx.update(items=items, groups=groups, next_url=next_url)
    if request.args.get("fragment") == "entries":
        return render_template("files/_recent_chunk.html", **ctx)
    ctx["counts"] = recent_core.counts(conn, user, cfg, query, dates)
    return render_template("files/recent.html", **ctx)


def _recent_calendar(cfg: dict, conn, user, query: str, action: str) -> dict:
    """La vista Calendario: el mes (``?month=``, de serie el del día elegido o el de hoy), cuántos hay cada día y lo
    del día elegido (``?day=``; de serie hoy si es de ese mes, si no el último día del mes con algo)."""
    now = local_today(cfg)

    selected = date_arg("day")
    month = request.args.get("month", "")
    first = (date_arg("m", {"m": month + "-01"}) if len(month) == 7 else None) or (selected or now).replace(day=1)
    per_day = recent_core.month(conn, user, cfg, first, query, action)
    if selected is None or selected.replace(day=1) != first:
        with_items = sorted(per_day)
        selected = now if now.replace(day=1) == first else (date.fromisoformat(with_items[-1]) if with_items else first)
    items = trash.recent_states(conn, cfg, user, recent_core.day(conn, user, cfg, selected, query, action))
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
    root_key, rel = request.form.get("root_key", ""), request.form.get("path", "")
    if recent_core.remove(get_db(), g.user, root_key, rel):
        audit_event("recent_removed", storage.target_of(settings(), root_key, rel.strip("/")))
    if wants_json():
        return jsonify(ok=True)
    return redirect(next_url(url_for("files.recent")))


@bp.route("/recent/clear", methods=["POST"])
@login_required
def recent_clear():
    """Limpia «Recientes» (solo la lista: los archivos y la auditoría no se tocan)."""
    removed = recent_core.clear(get_db(), g.user)
    audit_event("recent_cleared", None, detail_of(count=removed))
    flash(_("The Recent list was cleared."), "info")
    return redirect(url_for("files.recent"))
