"""El historial de búsquedas de cada persona (core/finder/history.py): la pestaña Historial (``GET /search/history``,
``?q=`` filtra) y lo que cambia sin recargar: ``POST /search/history/forget``, ``/pin`` (fijar o soltar) y
``/clear``. Cómo se enseña cada entrada (``history_view``) está en ``search.py``: también la usan el desplegable
de la página Buscar y el Inicio.
"""
from __future__ import annotations

from flask import g, jsonify, redirect, render_template, request, url_for

from ....core import finder
from ....i18n import _
from ....text import fold
from ...context import get_db, settings
from ...forms import query_arg
from ...guards import login_required, wants_json
from ..files import bp
from .search import _history_max, _tabs, history_view


def _yes(value) -> bool:
    return value is True or str(value or "").lower() in ("1", "true", "on")


def _history_args() -> tuple[str, str, bool]:
    data = request.get_json(silent=True) or request.form
    return str(data.get("q") or ""), str(data.get("match") or "all"), _yes(data.get("search_content"))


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
    """Fijar una búsqueda del historial (``pinned=1``) o soltarla: las fijadas van arriba y no se borran con el resto."""
    data = request.get_json(silent=True) or request.form
    pinned = _yes(data.get("pinned"))
    return _history_done(finder.history.pin(get_db(), g.user, *_history_args(), pinned=pinned),
                         _("Pinned: it stays on top.") if pinned else _("Unpinned."))


@bp.post("/search/history/clear")
@login_required
def search_history_clear():
    """Borrar el historial de búsquedas, menos las fijadas."""
    finder.history.clear(get_db(), g.user)
    return _history_done(True, _("History cleared. The pinned searches stay."))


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
    return render_template("files/search_history.html", tabs=_tabs("history"), q=q, total=len(items), loose=loose,
                           most=_history_max(settings()), pinned=[h for h in shown if h["pinned"]], days=days)
