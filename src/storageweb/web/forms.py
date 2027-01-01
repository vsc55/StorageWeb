"""Piezas comunes para leer formularios y volver a la página de origen."""
from __future__ import annotations

import re

from flask import flash, redirect, request, session

from .guards import safe_next


def split_list(value: str) -> list[str]:
    """Lista de un campo de texto separado por comas o líneas."""
    return [x.strip() for x in re.split(r"[,\n]", value or "") if x.strip()]


def checked(name: str) -> bool:
    """Si la casilla ``name`` del formulario está marcada."""
    return request.form.get(name) == "on"


def yes_no(arg: str) -> bool | None:
    """Un filtro de sí o no de la dirección (``?enabled=1`` u ``0``); ``None`` si no se pide."""
    return {"1": True, "0": False}.get(request.args.get(arg, ""))


def next_url(default: str) -> str:
    """``next`` (del formulario o de la URL) si es local; si no, ``default``."""
    target = request.form.get("next") or request.args.get("next")
    return safe_next(target) if target else default


def back(default: str):
    """Vuelve a ``next`` (del formulario o de la URL) si es local; si no, a ``default``."""
    return redirect(next_url(default))


def split_lines(name: str) -> list[str]:
    """Un campo del formulario con un valor por línea, sin las vacías."""
    return [line.strip() for line in request.form.get(name, "").splitlines() if line.strip()]


def uploaded(name: str):
    """El archivo elegido en el campo ``name`` del formulario, o ``None`` si no se eligió ninguno."""
    item = request.files.get(name)
    return item if item and item.filename else None


def choice(arg: str, allowed, default, *, type=None, source=None):
    """``?arg=`` si es uno de ``allowed``; si no, ``default`` (filtros, pestañas, orden…). ``type``: convertirlo
    (``int``); ``source``: otro sitio de donde leerlo (``request.values``). Sin recordarlo: para eso,
    :func:`remembered`."""
    source = request.args if source is None else source
    value = source.get(arg, default, type=type) if type else source.get(arg, default)
    return value if value in allowed else default


MAX_QUERY = 200     # lo que se busca, como mucho (más largo, SQLite lo rechaza: «LIKE pattern too complex»)


def query_arg(arg: str = "q", source=None) -> str:
    """Lo que se busca (``?q=``, o ``source``: ``request.values``), sin espacios alrededor y como mucho
    :data:`MAX_QUERY` caracteres: todos los buscadores igual."""
    source = request.args if source is None else source
    return str(source.get(arg, "") or "").strip()[:MAX_QUERY]


def posted_search(key: str) -> tuple[str, bool]:
    """Lo buscado en una página que busca por POST (Importar personas, Importar grupos): lo escrito nunca va en la
    URL, que queda en los registros del proxy y del servidor y en el historial. ``(texto, es_búsqueda)``:
    ``es_búsqueda`` = un POST de su buscador (``search_only=1``, también el de ``admin/directory-import.js``), no la acción
    de la página. Después de la acción (importar), lo buscado vuelve de la sesión (``key``, :func:`keep_search`)."""
    if request.method == "POST":
        return query_arg(source=request.form), request.form.get("search_only") == "1"
    return str(session.pop(key, "") or "")[:MAX_QUERY], False


def keep_search(key: str, query: str) -> None:
    """Lo buscado, para la página a la que se vuelve tras la acción (:func:`posted_search`), sin ponerlo en la URL."""
    if query:
        session[key] = query


def per_page(key: str, default: int | None = None, arg: str = "per_page") -> tuple[int, tuple[int, ...]]:
    """``(tamaño, opciones)`` del «Por página» de una lista: ``?per_page=`` (o ``arg``: dos listas en una página) y
    recordado en la sesión (``key``) hasta cambiarlo; las opciones son las del ajuste ``tables.page_sizes`` más
    ``default`` (de serie, ``tables.per_page``) si no es una de ellas."""
    from .context import settings  # noqa: PLC0415 (context importa de aquí)
    tables = settings()["tables"]
    default = tables["per_page"] if default is None else default
    sizes = tuple(sorted(set(tables["page_sizes"]) | {default}))
    return int(remembered(arg, key, [str(n) for n in sizes], str(default))), sizes


def page_of(total: int, page_size: int, arg: str = "page") -> tuple[int, int]:
    """``(página, páginas)`` de una lista de ``total`` elementos de ``page_size`` en ``page_size``: ``?page=`` (o ``arg``)
    acotada."""
    pages = max(-(-total // page_size), 1)
    return min(max(request.args.get(arg, 1, type=int), 1), pages), pages


def pick(rows, wanted, key: str = "uid"):
    """En la vista Paneles, el elegido (``wanted``, por ``key``) o, si no está, el primero; ``None`` si no hay."""
    return next((r for r in rows if r[key] == wanted), None) or (rows[0] if rows else None)


SIDE_ROWS = 100      # la lista de la izquierda de una ficha: como mucho estos (con miles de personas, no todas)


def around(rows: list, current, limit: int = SIDE_ROWS) -> list:
    """Los de alrededor del abierto (``current``, por su ``id``) si son más de ``limit``: la lista junto a su ficha. Sin
    ninguno (``None``, el alta de uno), los primeros."""
    if len(rows) <= limit:
        return rows
    at = next((i for i, r in enumerate(rows) if current and r["id"] == current["id"]), 0)
    start = min(max(0, at - limit // 2), len(rows) - limit)
    return rows[start:start + limit]


def flash_outcome(done: str | None, errors: list[str]) -> None:
    """El resultado de una acción sobre varios elementos: lo hecho (ya traducido, o ``None``) y cada error."""
    if done:
        flash(done, "ok")
    for error in errors:
        flash(error, "error")


def date_arg(name: str, source=None):
    """Una fecha de la URL (``?name=AAAA-MM-DD``), o None si no hay o no vale."""
    from datetime import date  # noqa: PLC0415
    text = str((request.args if source is None else source).get(name, "") or "")
    try:
        return date.fromisoformat(text) if len(text) == 10 else None
    except ValueError:
        return None


def date_filter(cfg: dict) -> dict:
    """El filtro de fechas de una lista (*Recientes*, la papelera; el macro ``_date_filter.html``): ``?when=`` (hoy, 7,
    30 o ``custom`` con ``?from=``/``?to=``). Devuelve ``when``, ``range`` (``(desde, hasta)`` en UTC para la consulta:
    ``clock.date_filter``), ``args`` (para ``url_for``: lo mismo en la dirección de otra página o de otro trozo) y lo
    que pintan sus campos (``from``, ``to``, ``today``)."""
    from ..clock import DATE_FILTERS, date_filter as dates_of, local_today  # noqa: PLC0415
    when = choice("when", DATE_FILTERS, "")
    start, end = (date_arg("from"), date_arg("to")) if when == "custom" else (None, None)
    args = {"when": when or None, "from": start.isoformat() if start else None, "to": end.isoformat() if end else None}
    return {"when": when, "range": dates_of(cfg, when, start, end), "args": args, "from": args["from"] or "",
            "to": args["to"] or "", "today_date": local_today(cfg).isoformat()}


def remembered(arg: str, key: str, allowed, default: str) -> str:
    """El valor de un filtro de la URL (``?arg=``) que se recuerda en la sesión: sin él en la URL (al recargar,
    al volver desde otra sección) vale el último elegido; uno que no está en ``allowed``, el de serie."""
    value = request.args.get(arg)
    if value in allowed:
        session[key] = value
        return value
    value = session.get(key)
    return value if value in allowed else default


VIEWS = ("list", "panel", "pending")       # «pending»: solo Grupos (Sin dar de alta)


def use_view(key: str, view: str) -> None:
    """Usuarios, grupos y roles tienen dos vistas, Lista y Paneles (Grupos, una tercera: Sin dar de alta): anota la
    que se está viendo (``key`` en la sesión: ``users_view``…) para volver a ella con :func:`last_view`."""
    session[key] = view


def last_view(key: str) -> str:
    """La última vista anotada con :func:`use_view` (una de :data:`VIEWS`); ``list`` si no hay ninguna."""
    view = session.get(key)
    return view if view in VIEWS else "list"
