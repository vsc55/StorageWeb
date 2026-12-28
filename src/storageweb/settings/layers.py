"""Combinar las capas de configuración campo a campo y recorrer sus campos por ruta.

Una «ruta» es el nombre de un campo con puntos (``auth.pam.service``). Las listas y los
diccionarios de ``LEAF_PATHS`` (``role_mappings``) cuentan como un único campo.
"""
from __future__ import annotations

import copy

from .defaults import LEAF_PATHS, RUNTIME_SECTIONS


def deep_merge(base: dict, override: dict) -> dict:
    """``base`` con lo de ``override`` encima, en una copia: los diccionarios se mezclan por dentro; lo demás, también
    las listas, se sustituye entero."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def merge_overrides(base: dict, override: dict, keys: tuple = ()) -> dict:
    """Combina ajustes web sobre ``base`` campo a campo (salvo los ``LEAF_PATHS``)."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        here = keys + (key,)
        if isinstance(value, dict) and isinstance(out.get(key), dict) and here not in LEAF_PATHS:
            out[key] = merge_overrides(out[key], value, here)
        else:
            out[key] = copy.deepcopy(value)
    return out


def diff_overrides(base: dict, new: dict, keys: tuple = ()) -> dict:
    """Lo mínimo que hay que guardar para que ``new`` resulte de combinarlo sobre ``base``."""
    out = {}
    for key, value in new.items():
        here = keys + (key,)
        old = base.get(key) if isinstance(base, dict) else None
        if isinstance(value, dict) and isinstance(old, dict) and here not in LEAF_PATHS:
            sub = diff_overrides(old, value, here)
            if sub:
                out[key] = sub
        elif value != old:
            out[key] = copy.deepcopy(value)
    return out


CONFIG_ORIGINS = ("file", "env")    # elementos (carpetas, ubicaciones) de config.json o del entorno: no se editan


# La clave de cada elemento de las entidades de ``storage``: su uid (un UUID, también en config.json: nunca un nombre
# escrito a mano). El ``address`` de una carpeta compartida es solo su dirección (/f/<address>/): se puede cambiar (ADR 0024)
ENTITY_ID = {"shares": "uid", "locations": "uid"}

# Dónde están en los ajustes las que tienen su propia tabla (``settings/store.apply_entities``): no son ajustes
ENTITY_PATHS = ("storage.shares", "storage.locations", "quotas.group_quotas")


def entity_id(entity: str, item: dict) -> str:
    """La clave de ``item`` en la entidad ``entity`` (``shares``, ``locations``)."""
    return str(item.get(ENTITY_ID[entity], "")).strip()


def without_origin(item: dict) -> dict:
    """El elemento sin su ``origin`` (de dónde viene no es parte de él: para guardarlo o compararlo)."""
    return {k: v for k, v in item.items() if k != "origin"}


def flatten(tree: dict, keys: tuple = ()) -> dict:
    """``{"auth.pam.service": valor, "storage.shares": [...]}`` a partir del árbol de ajustes."""
    out = {}
    for key, value in tree.items():
        here = keys + (key,)
        if isinstance(value, dict) and here not in LEAF_PATHS:
            out.update(flatten(value, here))  # un diccionario vacío no aporta ningún campo
        else:
            out[".".join(here)] = value
    return out


def leaf_paths(tree: dict) -> set[str]:
    """Rutas ("auth.pam.service") de los valores de un árbol de ajustes."""
    return set(flatten(tree))


def drop_path(tree: dict, field: str) -> dict:
    """Copia de ``tree`` sin la ruta indicada (y sin los diccionarios que queden vacíos)."""
    out = copy.deepcopy(tree)
    keys = field.split(".")
    stack = [out]
    for key in keys[:-1]:
        node = stack[-1].get(key)
        if not isinstance(node, dict):
            return out
        stack.append(node)
    stack[-1].pop(keys[-1], None)
    for i in range(len(keys) - 2, -1, -1):
        if not stack[i + 1]:
            stack[i].pop(keys[i], None)
    return out


def get_path(tree: dict, field: str):
    """Valor de un campo por su ruta (``auth.pam.service``), o ``None`` si no existe."""
    value = tree
    for key in field.split("."):
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def set_path(tree: dict, field: str, value) -> None:
    """Pone un campo por su ruta (``auth.pam.service``), creando lo que falte."""
    _set(tree, tuple(field.split(".")), value)


def _get(d: dict, keys: tuple):
    for key in keys:
        d = d.get(key, {}) if isinstance(d, dict) else {}
    return d


def _set(d: dict, keys: tuple, value) -> None:
    for key in keys[:-1]:
        d = d.setdefault(key, {})
    d[keys[-1]] = value


def runtime_part(tree: dict) -> dict:
    """Solo las secciones editables desde la web de un árbol de ajustes (sin validar)."""
    return {k: copy.deepcopy(v) for k, v in tree.items() if k in RUNTIME_SECTIONS}


def runtime_view(cfg: dict) -> dict:
    """Extrae las secciones editables desde la web."""
    return {k: copy.deepcopy(cfg[k]) for k in RUNTIME_SECTIONS}
