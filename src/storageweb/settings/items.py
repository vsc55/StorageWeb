"""Las listas de proveedores de las familias de métodos (``auth.oidc.providers``, ``auth.saml.providers``): se combinan
**elemento a elemento por su ``uid`` y campo a campo**, no como un único valor.

Cada proveedor lleva un ``uid`` (un UUID, como las ubicaciones: la web le da uno al azar al añadirlo; su clave es
``oidc-<uid>`` o ``saml-<uid>``). Cada capa (los ajustes web, config.json, el entorno) da proveedores, completos o
solo algunos campos, cada uno con su ``uid``; de menos a más, web < config.json < entorno: un campo de una capa
sustituye al de las anteriores en el proveedor con ese ``uid`` (uno que no estaba, se añade al final). Así, en Docker::

    STORAGEWEB_AUTH__OIDC__PROVIDERS__3F6A1C2E_8B4D_4E7A_9C1F_5D2B8E6A0C41__CLIENT_SECRET=…
    (los guiones del uid, «_»: las variables no los admiten; un uid nunca lleva «_»)

fija solo ese campo de ese proveedor; lo demás se sigue editando en la web. Lo fijado (``locks``) queda bloqueado
campo a campo: ``auth.oidc.providers.<uid>.client_secret`` (``RuntimeSettings.lock_of``; un proveedor con algún
campo fijado no se puede quitar desde la web) y no se guarda con los ajustes web (un secreto del entorno nunca acaba
en la base de datos).

La plantilla de los campos de cada lista (``auth_methods.item_fields``: sus valores de serie, para saber el tipo de
una variable de entorno) la registra cada familia; así esta capa no depende de ``providers``."""
from __future__ import annotations

import copy

from . import credentials
from .auth_methods import add_item_fields, configs, get as auth_config, item_fields

# Las credenciales guardadas (settings/credentials.py) son otra lista por uid: sus campos y qué es cada uno, junto a
# los de las familias de métodos (su «familia» es el segundo trozo de su ruta: security.credentials → credentials)
add_item_fields(credentials.FAMILY, credentials.TEMPLATE, credentials.DOCS)


def lists() -> list[str]:
    """Las rutas de las listas por uid: las de proveedores (``auth.oidc.providers``…) y las credenciales."""
    return [*(f"auth.{c.key}.{c.items}" for c in configs() if c.items), credentials.PATH]


def family(field: str) -> str:
    """La clave de la lista ``field`` (``oidc``, ``saml``, ``credentials``): su segundo trozo."""
    return field.split(".")[1]


def template(field: str) -> dict:
    """Los campos de un elemento de la lista ``field`` con su valor de serie (su tipo)."""
    return item_fields(family(field))


def secrets(field: str) -> tuple[str, ...]:
    """Los campos secretos de los elementos de la lista ``field`` (cifrados al guardar, tapados al enseñarlos)."""
    if field == credentials.PATH:
        return credentials.SECRETS
    conf = auth_config(family(field))
    return tuple(conf.item_secrets) if conf else ()


def required_key(field: str) -> str:
    """El campo sin el que no se sabe qué es un elemento que solo llega de config.json o del entorno: su plantilla
    (``preset``) en los proveedores, su tipo (``kind``) en las credenciales."""
    return "kind" if field == credentials.PATH else "preset"


def item_id(item) -> str:
    return str((item or {}).get("uid") or "").strip().lower() if isinstance(item, dict) else ""


def _get(tree: dict | None, field: str):
    node = tree
    for key in field.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def split(tree: dict | None) -> tuple[dict | None, dict[str, list]]:
    """``tree`` sin las listas de proveedores (copia) y esas listas aparte: ``{ruta: [proveedores]}`` (solo las que
    trae)."""
    if not tree:
        return tree, {}
    out = copy.deepcopy(tree)
    found: dict[str, list] = {}
    for list_field in lists():
        *parents, leaf = list_field.split(".")
        node = out
        for key in parents:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, dict) and leaf in node:
            value = node.pop(leaf)
            found[list_field] = value if isinstance(value, list) else value
    return out, found


def combine(*layers: list | None) -> list:
    """Los proveedores de varias capas (de menos a más), campo a campo por su ``uid``. Un elemento sin ``uid`` (o que no
    es un objeto) pasa tal cual: lo rechaza la validación de su familia."""
    out: list = []
    index: dict[str, dict] = {}
    for layer in layers:
        if layer is None:
            continue
        if not isinstance(layer, list):          # la validación dirá que no es una lista
            return layer
        for item in layer:
            key = item_id(item)
            if not key:
                out.append(copy.deepcopy(item))
                continue
            if key in index:
                index[key].update(copy.deepcopy({k: v for k, v in item.items() if k != "uid"}))
            else:
                index[key] = copy.deepcopy(item)
                out.append(index[key])
    return out


def locks(file_cfg: dict | None, env_cfg: dict | None) -> dict[str, str]:
    """Los campos de proveedores fijados en config.json o el entorno: ``{"auth.oidc.providers.<uid>.<campo>": "file"
    | "env"}`` (el entorno gana). El ``uid`` no cuenta: solo dice cuál es."""
    found: dict[str, str] = {}
    for origin, tree in (("file", file_cfg), ("env", env_cfg)):
        for list_field in lists():
            value = _get(tree, list_field)
            if not isinstance(value, list):
                if value is not None:
                    found[list_field] = origin       # algo que no es una lista: la lista entera, fijada (y no valdrá)
                continue
            for item in value:
                key = item_id(item)
                if key:
                    found.update({f"{list_field}.{key}.{name}": origin for name in item if name != "uid"})
    return found


def get(tree: dict | None, field: str):
    """El valor de ``field`` en ``tree``, también dentro de un proveedor (``auth.oidc.providers.<uid>.<campo>``)."""
    for list_field in lists():
        if field.startswith(list_field + "."):
            key, _sep, name = field[len(list_field) + 1:].partition(".")
            item = next((i for i in _get(tree, list_field) or [] if item_id(i) == key), None)
            return (item or {}).get(name) if name else item
    return _get(tree, field)


def strip_locked(tree: dict, locked: dict[str, str]) -> dict:
    """``tree`` (lo que se guarda desde la web) sin los campos de proveedores fijados fuera: esos los pone su capa."""
    out = copy.deepcopy(tree)
    for list_field in lists():
        value = _get(out, list_field)
        if not isinstance(value, list):
            continue
        for item in value:
            key = item_id(item)
            for name in [f for f in list(item) if f != "uid"] if key else []:
                if f"{list_field}.{key}.{name}" in locked:
                    item.pop(name)
    return out


def env_items(environ: dict, prefix_of, convert) -> dict[str, list]:
    """Los campos de proveedores de las variables de entorno ``<prefijo de la lista>__<UID>__<CAMPO>``: ``{ruta:
    [proveedores con solo esos campos]}``. ``prefix_of(ruta)``: el nombre de la variable de la lista;
    ``convert(valor de serie, nombre, texto, ruta del campo)``: el valor con su tipo."""
    out: dict[str, list] = {}
    for list_field in lists():
        prefix = prefix_of(list_field) + "__"
        fields = template(list_field)
        items: dict[str, dict] = {}
        for var, raw in environ.items():
            upper = var.upper()
            if not upper.startswith(prefix):
                continue
            ident, sep, name = upper[len(prefix):].partition("__")
            if not (ident and sep and name) or "__" in name:
                continue
            key, name = ident.lower().replace("_", "-"), name.lower()
            field = f"{list_field}.{key}.{name}"
            value = convert(fields[name], upper, raw, field) if name in fields else raw
            items.setdefault(key, {"uid": key})[name] = value
        if items:
            out[list_field] = list(items.values())
    return out
