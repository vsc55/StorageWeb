"""Registro de los campos de configuración: un solo sitio por campo.

Cada :class:`Field` dice qué es el campo (``doc``, para la referencia generada), cómo se llama en la
web (``label``, el mismo texto que su formulario), en qué página de la administración se edita
(``page``, una clave de ``web/nav.py``) y con qué otras palabras se busca (``words``, buscador Ctrl+K).

Añadir o cambiar un campo de configuración: ``defaults.py`` (valor), ``loader.py`` (validación), el
módulo de su zona aquí y la plantilla de su página. Los de ``auth.<método>`` los declara su proveedor
(``providers/<método>/``; ver ``settings/auth_methods.py``).

Un módulo por zona de la administración (``startup``, ``access``, ``security``, ``system``), ``model.py`` (el
:class:`Field`) y ``lookup.py`` (el registro entero y lo que se pregunta de un campo); este, solo reexporta.
"""
from __future__ import annotations

from .lookup import (  # noqa: F401
    FIELDS,
    display,
    field,
    form_value,
    in_words,
    is_change,
    is_managed,
    is_secret,
    item_path,
    label,
    page_of,
)
from .model import Field  # noqa: F401
