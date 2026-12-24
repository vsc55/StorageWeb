"""Qué es un campo de configuración (:class:`Field`): su documentación, su nombre en la web, su página, sus palabras
de búsqueda y cómo se escribe en su formulario.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Field:
    doc: str
    label: object = None
    page: str = ""
    words: str = ""
    form: object = None  # valor → texto del formulario, si no basta con el general (form_value)
    managed: bool = False  # lo escribe StorageWeb, no la persona: en la web, solo lectura (sin «cambiado» ni Restablecer)
    tip: object = None     # cómo se ve y se usa en su página (solo en la ⓘ: la referencia habla de config.json)
    place: tuple = ()         # dónde se edita, si no es la página sin más: (endpoint, {argumentos}) (el disco del servidor)
