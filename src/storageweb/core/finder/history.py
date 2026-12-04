"""El historial de búsquedas de cada persona: las últimas :data:`MAX` (sin repetir), con la consulta, si valía con un
filtro (``match``), si miraba dentro (``inside``) y cuándo. Se guarda en su cuenta (``users.ui``, clave
``search_history``: :func:`storageweb.core.people.ui`), así la sigue en cualquier navegador y nadie más lo ve."""
from __future__ import annotations

from ...clock import now_iso
from .. import people
from .query import Query

KEY = "search_history"
MAX = 20


def _clean(raw) -> list[dict]:
    out = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and isinstance(item.get("q"), str) and item["q"].strip():
            out.append({"q": item["q"].strip(), "match": "any" if item.get("match") == "any" else "all",
                        "inside": bool(item.get("inside")), "at": str(item.get("at") or "")})
    return out[:MAX]


def entries(user) -> list[dict]:
    """Lo guardado, de lo más reciente a lo más antiguo; lo que no tiene la forma que toca se ignora."""
    return _clean(people.ui(user, KEY))


def _same(a: dict, b: dict) -> bool:
    return (a["q"], a["match"], a["inside"]) == (b["q"], b["match"], b["inside"])


def note(conn, user, query: Query) -> list[dict]:
    """Apunta la búsqueda (arriba del todo; si ya estaba, sube) y devuelve el historial que queda."""
    if query.empty or not query.text:
        return entries(user)
    item = {"q": query.text, "match": query.match, "inside": query.inside, "at": now_iso()}
    return _clean(people.update_ui(conn, user, KEY,
                                   lambda now: [item, *(e for e in _clean(now) if not _same(e, item))][:MAX]))


def forget(conn, user, q: str, match: str = "all", inside: bool = False) -> bool:
    """Quita una búsqueda del historial; ``False`` si no estaba."""
    target = {"q": q.strip(), "match": "any" if match == "any" else "all", "inside": bool(inside)}
    found = []

    def change(now):
        before = _clean(now)
        kept = [e for e in before if not _same(e, target)]
        found.append(len(kept) != len(before))
        return kept or None

    people.update_ui(conn, user, KEY, change)
    return found[0]


def clear(conn, user) -> None:
    people.set_ui(conn, user, KEY, None)
