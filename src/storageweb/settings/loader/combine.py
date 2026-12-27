"""Combinar las capas (DEFAULTS < web < config.json < entorno) y validar cada sección, en orden (:func:`normalize`). Las
carpetas compartidas, las ubicaciones y las cuotas de grupo son entidades (no se combinan campo a campo); las listas de
proveedores, proveedor a proveedor por su uid (``settings/items.py``).
"""
from __future__ import annotations

import copy
from pathlib import Path

from ...i18n import _
from .. import items
from ..defaults import DEFAULTS, RUNTIME_SECTIONS
from ..errors import ConfigError
from ..layers import CONFIG_ORIGINS, ENTITY_PATHS, _set, entity_id, merge_overrides
from .check_access import _permissions, _links, _trash
from .check_security import _vulnerabilities, _audit, _auth, _credential_refs, _credentials, _integrity, _network, _security, _vscode
from .check_startup import _startup
from .check_storage import _folder_listing, _quotas, _finder, _storage, _uploads
from .check_system import _branding, _general, _maintenance, _metrics, _preview
from .values import _log


def _apply_overrides(cfg: dict, overrides: dict) -> dict:
    """Aplica los ajustes web (solo las secciones editables) campo a campo."""
    for section in RUNTIME_SECTIONS:
        if section not in overrides:
            continue
        value = overrides[section]
        if isinstance(DEFAULTS.get(section), dict):
            if not isinstance(value, dict):
                raise ConfigError(_("Setting %(section)s must be an object", section=section))
            cfg[section] = merge_overrides(cfg[section], value, (section,))
        else:
            cfg[section] = value
    return cfg


def _split_entities(overrides: dict | None) -> tuple[dict | None, dict]:
    """Las carpetas, ubicaciones y cuotas de grupo que llegan con los ajustes web son las de la web (las de
    config.json o el entorno que vengan mezcladas, con su ``origin``, se descartan: salen de su fichero)."""
    if not overrides:
        return overrides, {}
    overrides, web = copy.deepcopy(overrides), {}
    for section, key in (field.split(".") for field in ENTITY_PATHS):  # entidades, no ajustes: tienen su tabla
        if isinstance(overrides.get(section), dict) and key in overrides[section]:
            web[key] = overrides[section].pop(key)
    for key in ("shares", "locations"):
        if key in web:
            if not isinstance(web[key], list):
                raise ConfigError(_("storage.%(key)s must be a list", key=key), f"storage.{key}")
            web[key] = [item for item in web[key]
                        if not (isinstance(item, dict) and item.get("origin") in CONFIG_ORIGINS)]
    return overrides, web


def _combine_entities(cfg: dict, file_cfg: dict, env_cfg: dict | None, web: dict) -> None:
    """Las de config.json o del entorno (de solo lectura, con su ``origin``) y después las de la web; si una clave
    (su uid) está en las dos, manda la de config.json. Una carpeta compartida de la web con el nombre (la dirección) de
    una de config.json también se queda fuera: dos no pueden tener la misma dirección."""
    storage = cfg["storage"]
    for key in ("shares", "locations"):
        origin = "env" if (env_cfg or {}).get("storage", {}).get(key) is not None else "file"
        items = storage.get(key) or []
        if not isinstance(items, list):
            raise ConfigError(_("storage.%(key)s must be a list", key=key), f"storage.{key}")
        config_items = [{**item, "origin": origin} if isinstance(item, dict) else item for item in items]
        names = {entity_id(key, i).lower() for i in config_items if isinstance(i, dict)}
        addresses = {str(i.get("address", "")).strip().lower() for i in config_items
                     if key == "shares" and isinstance(i, dict)}
        web_items = [{**item, "origin": "web"} for item in web.get(key, []) if isinstance(item, dict)
                     and entity_id(key, item).lower() not in names
                     and not (key == "shares" and str(item.get("address", "")).strip().lower() in addresses)]
        storage[key] = config_items + web_items
    config_quotas = cfg["quotas"].get("group_quotas") or {}
    if not isinstance(config_quotas, dict):
        raise ConfigError(_("quotas.group_quotas must be an object {group: MB}"), "quotas.group_quotas")
    web_quotas = web.get("group_quotas") or {}
    if not isinstance(web_quotas, dict):
        raise ConfigError(_("quotas.group_quotas must be an object {group: MB}"), "quotas.group_quotas")
    cfg["quotas"]["group_quotas"] = {**web_quotas, **config_quotas}


def _without_incomplete(list_field: str, found: list) -> list:
    """Sin la capa web (el arranque, la CLI, el respaldo si los ajustes web no valen): un proveedor de config.json o
    del entorno **sin su plantilla** (``preset``) no se sabe qué es, porque se completa con la web (en el entorno, por
    ejemplo, solo su secreto). Se deja aparte, con un aviso en el registro, en vez de impedir arrancar; uno que la
    dice se valida como siempre. Con la web (la configuración que se usa), todos."""
    kept = []
    for item in found:
        if isinstance(item, dict) and item.get("uid") and not item.get(items.required_key(list_field)):
            _log.warning("%s.%s: no %s; completed from the web settings", list_field, item["uid"],
                         items.required_key(list_field))
            continue
        kept.append(item)
    return kept


def normalize(file_cfg: dict, config_path: Path, overrides: dict | None = None, env_cfg: dict | None = None) -> dict:
    """Combina DEFAULTS < ajustes web < config.json < entorno, resuelve rutas y valida.

    Las carpetas compartidas, ubicaciones y cuotas de grupo no se combinan campo a campo: son entidades. Las de
    config.json o del entorno (``origin`` = ``file``/``env``, de solo lectura) van primero y las de la web
    (``origin`` = ``web``, en ``overrides``) después."""
    overrides, web_entities = _split_entities(overrides)
    # Las listas de proveedores (auth.oidc.providers…) no se sustituyen enteras: proveedor a proveedor por su uid y
    # campo a campo (settings/items.py)
    overrides, web_items = items.split(overrides)
    file_rest, file_items = items.split(file_cfg)
    env_rest, env_items = items.split(env_cfg)
    cfg = copy.deepcopy(DEFAULTS)
    if overrides:
        cfg = _apply_overrides(cfg, overrides)
    cfg = merge_overrides(cfg, file_rest)
    if env_rest:
        cfg = merge_overrides(cfg, env_rest)
    for list_field in items.lists():
        if list_field in web_items or list_field in file_items or list_field in env_items:
            combined = items.combine(web_items.get(list_field), file_items.get(list_field), env_items.get(list_field))
            if overrides is None and isinstance(combined, list):
                combined = _without_incomplete(list_field, combined)
            _set(cfg, tuple(list_field.split(".")), combined)
    _combine_entities(cfg, file_cfg, env_cfg, web_entities)
    base_dir = config_path.resolve().parent
    cfg["_config_path"] = str(config_path)

    _startup(cfg, base_dir)
    _credentials(cfg)            # antes que las ubicaciones: las nombran por su uid
    _storage(cfg, base_dir)
    _quotas(cfg)
    _uploads(cfg)
    _finder(cfg)
    _permissions(cfg)
    _auth(cfg)
    _network(cfg)
    _security(cfg)
    _vscode(cfg)
    _maintenance(cfg)
    _audit(cfg, base_dir, config_path)
    _vulnerabilities(cfg)
    _integrity(cfg)
    _trash(cfg)
    _links(cfg)
    _preview(cfg)
    _metrics(cfg)
    _branding(cfg)
    _general(cfg)
    _folder_listing(cfg)
    _credential_refs(cfg)
    return cfg
