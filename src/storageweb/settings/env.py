"""Ajustes fijados por variables de entorno: ``STORAGEWEB_`` + la ruta en mayúsculas con ``__`` entre niveles.

``STORAGEWEB_AUTH__PAM__SERVICE``; las listas y los objetos van en JSON. Se mantienen los nombres
cortos de Docker (``ENV_ALIASES``).
"""
from __future__ import annotations

import json
import os
import re

from ..i18n import _
from .defaults import DEFAULTS
from .errors import ConfigError
from .layers import _set, get_path, leaf_paths

ENV_PREFIX = "STORAGEWEB_"
# Nombres cortos de siempre (Docker) para algunos campos


ENV_ALIASES = {
    "STORAGEWEB_PUBLIC_URL": "network.public_url",
    "STORAGEWEB_PORT": "server.port",
    "STORAGEWEB_BEHIND_PROXY": "server.behind_proxy",
    "STORAGEWEB_PROXY_HOPS": "network.proxy_hops",
    "STORAGEWEB_MAX_REQUEST_MB": "server.max_request_mb",
    "STORAGEWEB_COOKIE_SECURE": "session.cookie_secure",
}
# Las demás ``STORAGEWEB_*`` que existen y no son un ajuste: dónde está config.json, el idioma de la CLI, la clave de los
# secretos y las de los guiones de instalación, Docker, Compose y las pruebas (:mod:`.unknown` avisa del resto)
ENV_OTHERS = frozenset({
    "STORAGEWEB_CONFIG", "STORAGEWEB_LANG", "STORAGEWEB_ENCRYPTION_KEY", "STORAGEWEB_ADMIN_USER", "STORAGEWEB_ADMIN_PASSWORD",
    "STORAGEWEB_ADMIN_PASSWORD_FILE", "STORAGEWEB_BIN", "STORAGEWEB_USER", "STORAGEWEB_GROUP", "STORAGEWEB_LOG",
    "STORAGEWEB_OPTS", "STORAGEWEB_DOMAIN", "STORAGEWEB_METRICS_TOKEN", "STORAGEWEB_NODE", "STORAGEWEB_BROWSER",
    "STORAGEWEB_REQUIRE_BROWSER", "STORAGEWEB_TEST_DATABASE", "STORAGEWEB_TEST_POSTGRESQL", "STORAGEWEB_TEST_MYSQL",
    "STORAGEWEB_TEST_MARIADB"})
_TRUE, _FALSE = ("1", "true", "yes", "on"), ("0", "false", "no", "off", "")
_UNSET = object()


def env_name(field: str) -> str:
    """Variable de entorno de un campo: ``auth.pam.service`` → ``STORAGEWEB_AUTH__PAM__SERVICE``; el de un proveedor
    de una lista, con su uid (los guiones, «_»: las variables no los llevan):
    ``auth.oidc.providers.3f6a1c2e-8b4d-4e7a-9c1f-5d2b8e6a0c41.tenant_id`` →
    ``STORAGEWEB_AUTH__OIDC__PROVIDERS__3F6A1C2E_8B4D_4E7A_9C1F_5D2B8E6A0C41__TENANT_ID``."""
    return ENV_PREFIX + field.upper().replace(".", "__").replace("-", "_")


def setting_paths() -> list[str]:
    """Rutas de todos los campos configurables (las listas y los ``LEAF_PATHS`` son un único campo)."""
    return sorted(leaf_paths(DEFAULTS))


def _env_value(field: str, name: str, raw: str, default=_UNSET):
    """El texto de una variable de entorno con el tipo de ese ajuste, que se deduce de ``default`` (sin él, el valor
    predeterminado de ``field``). Una lista puede ir en JSON o separada por comas o espacios; un objeto, solo en JSON.
    ``ConfigError`` si no encaja. ``name``: la variable, para el mensaje."""
    if default is _UNSET:
        default = get_path(DEFAULTS, field)
    text = raw.strip()
    if isinstance(default, bool):
        if text.lower() not in _TRUE + _FALSE:
            raise ConfigError(_("%(name)s must be true or false", name=name), field)
        return text.lower() in _TRUE
    if isinstance(default, int):
        try:
            return int(text)
        except ValueError as exc:
            raise ConfigError(_("%(name)s must be a whole number", name=name), field) from exc
    if isinstance(default, (list, dict)):
        if text.startswith(("[", "{")):
            try:
                return json.loads(text)
            except json.JSONDecodeError as exc:
                raise ConfigError(_("%(name)s is not valid JSON: %(error)s", name=name, error=exc), field) from exc
        if isinstance(default, list):
            return [x for x in re.split(r"[,\s]+", text) if x]
        raise ConfigError(_("%(name)s must be a JSON object", name=name), field)
    return raw


def env_config(environ=None) -> dict:
    """Ajustes fijados por variables de entorno, como árbol (``{"auth": {"pam": {...}}}``).

    Solo cuentan las variables de campos conocidos; las demás ``STORAGEWEB_*`` (``STORAGEWEB_CONFIG``,
    ``STORAGEWEB_LANG``, las del admin de Docker…) se ignoran (y :func:`.unknown.unknown_settings` avisa de
    las que no existen).
    """
    environ = os.environ if environ is None else environ
    known = {env_name(p): p for p in setting_paths()}
    known.update(ENV_ALIASES)
    out: dict = {}
    for name, raw in environ.items():
        field = known.get(name.upper())
        if field:
            _set(out, tuple(field.split(".")), _env_value(field, name.upper(), raw))
    # Los campos de cada proveedor de una lista, por su id (settings/items.py): sobre la lista entera, si la hay
    from . import items  # noqa: PLC0415 (auth_methods registra antes las familias)
    for list_field, found in items.env_items(environ, env_name,
                                       lambda default, name, raw, field: _env_value(field, name, raw, default)).items():
        keys = tuple(list_field.split("."))
        _set(out, keys, items.combine(get_path(out, list_field) if _has(out, keys) else None, found))
    return out


def _has(tree: dict, keys: tuple) -> bool:
    node = tree
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return False
        node = node[key]
    return True
