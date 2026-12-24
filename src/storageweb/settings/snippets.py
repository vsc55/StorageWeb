"""Cómo fijar un ajuste fuera de la web (la ⓘ de cada campo, ``web/views/settings/field_info.py``): el trozo de
``config.json``, la línea de la variable de entorno y el de Docker Compose, con un valor ya puesto. Sin Flask.

Las reglas son las del cargador: en el entorno ``STORAGEWEB_`` + la ruta en mayúsculas con ``__`` entre niveles
(``env.env_name``, más los nombres cortos de ``ENV_ALIASES``); las listas y los objetos en JSON; los booleanos,
``true``/``false``.
"""
from __future__ import annotations

import json
import re

from .env import ENV_ALIASES, env_name
from .layers import set_path

_SHELL_SAFE = re.compile(r"[A-Za-z0-9_./:@%+,=-]+")


def nested(field: str, value) -> dict:
    """``{"preview": {"max_mb": 2}}`` de ``preview.max_mb`` = 2; el campo de un proveedor de una lista, ese proveedor
    con su uid y solo ese campo (se combina con los demás: settings/items.py)."""
    from .fields import item_path  # noqa: PLC0415
    found = item_path(field) if field.startswith("auth.") else None
    if found:
        family, key, name = found
        return {"auth": {family: {"providers": [{"uid": key, name: value}]}}}
    out: dict = {}
    set_path(out, field, value)
    return out


def config_json(field: str, value) -> str:
    """El trozo de config.json, con su anidado."""
    return json.dumps(nested(field, value), indent=2, ensure_ascii=False)


def env_value(value) -> str:
    """El valor como texto de una variable de entorno."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return str(value)


def aliases(field: str) -> list[str]:
    """Los nombres cortos (Docker) que también valen para ese ajuste."""
    return [name for name, target in ENV_ALIASES.items() if target == field]


def env_line(field: str, value) -> str:
    """``STORAGEWEB_PREVIEW__MAX_MB=2``, con comillas de shell si hacen falta."""
    text = env_value(value)
    quoted = text if _SHELL_SAFE.fullmatch(text) else "'" + text.replace("'", "'\\''") + "'"
    return f"{env_name(field)}={quoted}"


def compose(field: str, value) -> str:
    """El trozo de ``compose.yaml`` (con el nombre corto si lo tiene): un valor de ``environment`` siempre es texto,
    entre comillas simples de YAML, y cada ``$`` doblado (Compose interpola ``$VAR`` también entre comillas)."""
    name = (aliases(field) or [env_name(field)])[0]
    text = env_value(value).replace("'", "''").replace("$", "$$")
    return f"services:\n  storageweb:\n    environment:\n      {name}: '{text}'"


def kind(value) -> str:
    """Qué tipo de valor es: ``bool``, ``number``, ``text``, ``list`` u ``object``."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return "text"
