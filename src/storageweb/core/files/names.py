"""Filtrar un listado por nombre, sin tildes ni mayúsculas (las carpetas grandes: el filtro del servidor). Buscar de
verdad, por todo, es otra cosa: la página Buscar y la API, ``core/finder``.
"""
from __future__ import annotations

from ...text import fold


def filter_by_name(entries: list[dict], query: str) -> list[dict]:
    """Las entradas de un listado cuyo nombre contiene todas las palabras de ``query`` (como :func:`search`, sin
    distinguir mayúsculas ni tildes); el filtro del explorador en una carpeta que no se muestra entera."""
    words = [fold(w) for w in query.split() if w.strip()]
    if not words:
        return entries
    return [e for e in entries if all(w in fold(e["name"]) for w in words)]
