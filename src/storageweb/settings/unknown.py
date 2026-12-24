"""Los ajustes de ``config.json`` y del entorno que StorageWeb no conoce (:func:`unknown_settings`): mal escritos, en la
sección que no es o de otra versión. No impiden arrancar, pero tampoco hacen nada, así que se dicen: al arrancar, en el
registro, y en ``config-check``. No hay una lista de nombres antiguos: se compara con los que existen."""
from __future__ import annotations

import difflib
import os

from . import items, location_types
from .defaults import DEFAULTS, LEAF_PATHS
from .env import ENV_ALIASES, ENV_OTHERS, ENV_PREFIX, env_name, setting_paths
from .fields import FIELDS

_ENTITIES = ("storage.shares", "storage.locations")


def _entity_fields(list_field: str, item: dict) -> set[str]:
    """Los campos de una carpeta compartida o de una ubicación (con las opciones de su tipo)."""
    known = {p.partition("[].")[2] for p in FIELDS if p.startswith(list_field + "[].")}
    if list_field == "storage.locations":
        schema = location_types.get(str(item.get("type", "")).strip().lower())
        if schema is None:                       # el tipo no vale: eso ya lo dice la validación
            return known | set(item)
        known |= {o.name for o in schema.options}
    return known


def _in_list(list_field: str, listed, fields_of) -> list[tuple[str, set[str]]]:
    return [(f"{list_field}[{n}].{name}", {f"{list_field}[{n}].{f}" for f in fields_of(item)})
            for n, item in enumerate(listed if isinstance(listed, list) else ()) if isinstance(item, dict)
            for name in item if name not in fields_of(item)]


def _in_tree(tree: dict, known: dict, keys: tuple = ()) -> list[tuple[str, set[str]]]:
    """``[(ruta que no existe, las que hay en su sitio)]`` de un árbol de ajustes."""
    out = []
    for key, value in tree.items():
        here = (*keys, key)
        field = ".".join(here)
        if key not in known:
            out.append((field, {".".join((*keys, k)) for k in known}))
        elif field in _ENTITIES:
            out += _in_list(field, value, lambda item, p=field: _entity_fields(p, item))
        elif field in items.lists():
            out += _in_list(field, value, lambda _item, p=field: {"uid", *items.template(p)})
        elif isinstance(value, dict) and isinstance(known[key], dict) and here not in LEAF_PATHS:
            out += _in_tree(value, known[key], here)
    return out


def _in_environ(environ) -> list[tuple[str, set[str]]]:
    """Las variables ``STORAGEWEB_*`` que no son un ajuste, un nombre corto ni las de :data:`env.ENV_OTHERS`."""
    known = {env_name(p) for p in setting_paths()} | set(ENV_ALIASES) | ENV_OTHERS
    lists = {env_name(listed) + "__": listed for listed in items.lists()}
    out = []
    for name in sorted({n.upper() for n in environ if n.upper().startswith(ENV_PREFIX)} - known):
        prefix = next((p for p in lists if name.startswith(p)), None)
        if prefix is None:
            out.append((name, known))
            continue
        ident, _sep, field = name[len(prefix):].partition("__")
        fields = items.template(lists[prefix])
        if field.lower() not in fields:
            out.append((name, {f"{prefix}{ident}__{f.upper()}" for f in fields}))
    return out


def unknown_settings(file_cfg: dict, environ=None) -> list[tuple[str, str]]:
    """``[(nombre, el que más se le parece o "")]`` de lo que no se conoce: primero lo de ``config.json``, por su ruta,
    y después las variables de entorno. Con los métodos de inicio de sesión y los tipos de ubicación ya registrados."""
    found = _in_tree(file_cfg, DEFAULTS) + _in_environ(os.environ if environ is None else environ)
    return [(name, next(iter(difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.8)), ""))
            for name, known in found]
