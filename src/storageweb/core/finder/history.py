"""El historial de búsquedas de cada persona: las últimas :data:`MAX_SEARCHES` (sin repetir) más las fijadas, con la consulta,
si valía con un filtro (``match``), si miraba dentro (``search_content``), cuándo (``at``), cuántas veces se ha hecho (``count``),
cuántos resultados dio la última vez (``result_count``; ``has_more``: había más de los que se enseñan) y si está fijada
(``pinned``). Se guarda en su cuenta (``users.ui_prefs``, clave ``search_history``: :func:`storageweb.core.people.ui_pref`), así
la sigue en cualquier navegador y nadie más lo ve.

Las fijadas no cuentan para el límite ni se van al borrar el historial (solo quitándolas una a una)."""
from __future__ import annotations

from datetime import datetime

from ...clock import now_iso, utcnow
from .. import people
from .query import Query

SEARCHES_KEY = "search_history"
MAX_SEARCHES = 20                  # las no fijadas, de serie (finder.max_history)
MAX_PINNED = 20           # las fijadas
REPEAT_SECONDS = 300      # volver a la misma búsqueda (recargar, atrás) en este rato no cuenta otra vez


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _clean(raw, limit: int | None = None) -> list[dict]:
    """Lo guardado con la forma que toca: las fijadas (:data:`MAX_PINNED` como mucho) y las demás (``limit`` como
    mucho; sin él, las que haya: solo al apuntar una nueva se recorta, con ``finder.max_history``)."""
    out, loose, pinned = [], 0, 0
    for item in raw if isinstance(raw, list) else []:
        if not (isinstance(item, dict) and isinstance(item.get("q"), str) and item["q"].strip()):
            continue
        entry = {"q": item["q"].strip(), "match": "any" if item.get("match") == "any" else "all",
                 "search_content": bool(item.get("search_content")), "at": str(item.get("at") or ""),
                 "count": max(1, _int(item.get("count")) or 1), "result_count": _int(item.get("result_count")),
                 "has_more": bool(item.get("has_more")), "pinned": bool(item.get("pinned"))}
        if entry["pinned"]:
            if pinned >= MAX_PINNED:
                continue
            pinned += 1
        else:
            if limit is not None and loose >= limit:
                continue
            loose += 1
        out.append(entry)
    return out


def entries(user) -> list[dict]:
    """Lo guardado, de lo más reciente a lo más antiguo (fijadas y no); lo que no tiene la forma que toca se ignora."""
    return _clean(people.ui_pref(user, SEARCHES_KEY))


def _key(item: dict) -> tuple:
    return (item["q"], item["match"], item["search_content"])


def _key_of(q: str, match: str, search_content: bool) -> tuple:
    return (q.strip(), "any" if match == "any" else "all", bool(search_content))


def _recent(at: str) -> bool:
    try:
        return (utcnow() - datetime.fromisoformat(at)).total_seconds() < REPEAT_SECONDS
    except (TypeError, ValueError):
        return False


def note(conn, user, parsed: Query, limit: int = MAX_SEARCHES) -> list[dict]:
    """Apunta la búsqueda (arriba del todo; si ya estaba, sube y cuenta una vez más, guardando si estaba fijada y lo
    que encontró) y devuelve el historial que queda. La misma búsqueda que ya está arriba, hecha hace menos de
    :data:`REPEAT_SECONDS` (recargar la página, volver atrás), no cuenta otra vez."""
    if parsed.empty or not parsed.text:
        return entries(user)
    key = (parsed.text, parsed.match, parsed.search_content)

    def change(now):
        items = _clean(now)
        old = next((e for e in items if _key(e) == key), None)
        if old is not None and items[0] is old and _recent(old["at"]):
            return items
        item = {**(old or {"result_count": None, "has_more": False, "pinned": False, "count": 0}),
                "q": parsed.text, "match": parsed.match, "search_content": parsed.search_content, "at": now_iso()}
        item["count"] += 1
        return _clean([item, *(e for e in items if _key(e) != key)], limit)

    return _clean(people.update_ui(conn, user, SEARCHES_KEY, change))


def found(conn, user, parsed: Query, count: int, has_more: bool = False) -> None:
    """Lo que encontró la búsqueda al terminar (``has_more``: había más de los que se enseñan), si sigue en el historial."""
    key = (parsed.text, parsed.match, parsed.search_content)

    def change(now):
        items = _clean(now)
        for e in items:
            if _key(e) == key:
                e["result_count"], e["has_more"] = max(0, int(count)), bool(has_more)
        return items or None

    people.update_ui(conn, user, SEARCHES_KEY, change)


def _change_one(conn, user, item: tuple, fn) -> bool:
    found_it = []

    def change(now):
        before = _clean(now)
        after = [x for x in (fn(e) if _key(e) == item else e for e in before) if x is not None]
        found_it.append(any(_key(e) == item for e in before))
        return after or None

    people.update_ui(conn, user, SEARCHES_KEY, change)
    return found_it[0]


def remove(conn, user, q: str, match: str = "all", search_content: bool = False) -> bool:
    """Quita una búsqueda del historial (también si está fijada); ``False`` si no estaba."""
    return _change_one(conn, user, _key_of(q, match, search_content), lambda _e: None)


def pin(conn, user, q: str, match: str = "all", search_content: bool = False, pinned: bool = True) -> bool:
    """Fija (o suelta) una búsqueda del historial; ``False`` si no estaba. Al soltarla vuelve a contar para el límite:
    si ya hay :data:`MAX_SEARCHES` más nuevas, se va."""
    return _change_one(conn, user, _key_of(q, match, search_content), lambda e: {**e, "pinned": bool(pinned)})


def clear(conn, user) -> None:
    """Borra el historial menos las fijadas."""
    people.update_ui(conn, user, SEARCHES_KEY, lambda now: [e for e in _clean(now) if e["pinned"]] or None)
