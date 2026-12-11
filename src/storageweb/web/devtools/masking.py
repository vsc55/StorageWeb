"""Tapar los secretos de lo que se enseña en el panel (la sesión, el contexto de una plantilla, los ajustes): por
palabras enteras de la clave (``SECRET_WORDS``; ``key`` solo con una de ``KEY_OWNERS``), a cualquier profundidad; y
cualquier valor, en JSON (``_jsonable``: filas de SQLite, textos por traducir, con límites de niveles y elementos).
"""
from __future__ import annotations

import json
import re
import sqlite3

from .common import JSON_DEPTH, JSON_ITEMS, KEY_OWNERS, SECRET_KEYS, SECRET_WORDS


def _plain(value) -> str:
    """Un valor para leerlo: los textos traducibles (``_l``) y lo que sabe escribirse, como texto; lo demás, su repr."""
    if type(value).__str__ is not object.__str__:
        return str(value)
    if isinstance(value, sqlite3.Row):
        return json.dumps(dict(value), ensure_ascii=False, default=str)
    return repr(value)


def _secret(key: str) -> bool:
    """Si el valor de una clave se tapa: por las palabras enteras de su nombre (``a_b``, ``a-b``, ``a:b``, ``aB``)."""
    words = [w for w in re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower()) if w]
    if key.lower() in SECRET_KEYS or any(w in SECRET_WORDS for w in words):
        return True
    return "key" in words and any(w in KEY_OWNERS for w in words)


def _masked(key: str, value, depth: int = 0) -> object:
    """Un valor para el panel, con su forma (diccionarios y listas, para el árbol de debug.js) y los secretos tapados
    a cualquier nivel por el nombre de su clave. Un número, un sí/no o un nulo no es un secreto aunque lo diga el
    nombre («new_secret:entra» guarda cuándo se creó)."""
    plain = isinstance(value, (bool, int, float)) or value is None
    return "••••" if _secret(key) and not plain else _jsonable(value, depth)


def _jsonable(value, depth: int = 0):
    """Lo que se puede enseñar como JSON: los diccionarios y las listas (hasta :data:`JSON_DEPTH` niveles y
    :data:`JSON_ITEMS` elementos), las filas de SQLite como diccionarios, los textos traducibles como texto y lo
    demás como su texto o su repr."""
    if isinstance(value, sqlite3.Row):
        value = dict(value)
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, str):
        return value if len(value) <= 300 else value[:300] + "…"
    if isinstance(value, dict):
        if depth >= JSON_DEPTH:
            return f"{{… {len(value)} claves}}"
        out = {str(k): _masked(str(k), v, depth + 1) for k, v in list(value.items())[:JSON_ITEMS]}
        if len(value) > JSON_ITEMS:
            out["…"] = f"{len(value) - JSON_ITEMS} más"
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        if depth >= JSON_DEPTH:
            return f"[… {len(items)}]"
        out = [_jsonable(v, depth + 1) for v in items[:JSON_ITEMS]]
        if len(items) > JSON_ITEMS:
            out.append(f"… {len(items) - JSON_ITEMS} más")
        return out
    text = _plain(value)
    return text if len(text) <= 300 else text[:300] + "…"
