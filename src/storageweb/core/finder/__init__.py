"""Buscar archivos (la página *Buscar*): por el nombre, la extensión, el tipo, el tamaño, la fecha, la carpeta y el
contenido, también en la papelera, en el momento y sin índice.

- :mod:`.query`: la consulta escrita (``ext:pdf tamaño:>1MB "una frase"``…), que también escriben las fichas y las
  condiciones de la página.
- :mod:`.content`: el texto de dentro de un archivo (texto, Office, OpenDocument y PDF con ``pypdf``).
- :mod:`.engine`: recorrer las carpetas y la papelera.
- :mod:`.index`: el índice en la base de datos (``finder.engine = "index"``) y su tarea.
- :mod:`.duplicates`: los duplicados (la misma huella en varios sitios), las copias de un archivo y su historia.
- :mod:`.integrity`: Integridad desde el índice (lo cambiado fuera de StorageWeb, la tarea «Verificar la integridad»).
- :mod:`.history`: el historial de búsquedas de cada persona.
- :mod:`.runs`: las búsquedas en segundo plano de la página (resultados según aparecen, Detener).
"""
from __future__ import annotations

from . import content, duplicates, engine, history, index, integrity, runs
from .engine import Result, content_allowed, resolve_places, search, trash_items
from .query import KIND_LABELS, KIND_EXTENSIONS, FIELD_LABELS, Query, Term, join, parse, token

__all__ = ["KIND_LABELS", "KIND_EXTENSIONS", "FIELD_LABELS", "Query", "Result", "Term", "content", "content_allowed",
           "duplicates", "engine",
           "history", "index", "integrity", "join", "parse", "resolve_places", "runs", "search", "token", "trash_items"]
