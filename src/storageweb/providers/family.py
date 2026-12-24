"""Lo común de las familias de proveedores (OAuth2 / OIDC, SAML, LDAP, y Entra ID dentro de OIDC): varios a la vez en
una lista (``auth.<familia>.providers``), cada uno con su uid (su clave, ``<familia>-<uid>``) y su plantilla.

* :class:`ListMethod`: el método de cada elemento de la lista (``from_list_item``, ``blank_item``, ``uid()``, sus ajustes).
* :func:`check_items`: validar la lista (uid, nombre, plantilla, quién entra y con qué rol) y lo propio de la familia.
* :func:`find_item`: el elemento de una clave.
* Lo que manda el proveedor: :func:`username_from` (el nombre de usuario) y :func:`groups_allowed` (si puede entrar).
"""
from __future__ import annotations

from .. import uids
from ..i18n import _
from ..settings import checks
from ..settings.defaults import ROLES
from ..settings.errors import ConfigError
from .base import AuthMethod


def username_from(section: dict, value) -> str:
    """El nombre de usuario de lo que manda el proveedor: sin espacios alrededor, en minúsculas y, con
    ``strip_domain``, sin lo que va tras la «@». Quien entra lo comprueba después con :data:`USERNAME_RE`."""
    raw = str(value or "").strip().lower()
    return raw.split("@")[0] if section.get("strip_domain") else raw


def groups_allowed(section: dict, groups) -> bool:
    """Si con esos grupos se puede entrar: sin grupos permitidos (``allowed_groups``), siempre; si no, estando en
    alguno (sin distinguir mayúsculas)."""
    allowed = {str(g).lower() for g in section.get("allowed_groups") or []}
    return not allowed or bool(allowed & {str(g).lower() for g in groups or []})


def find_item(cfg: dict, family: str, key: str) -> dict | None:
    """El elemento de ``auth.<family>.providers`` del método de inicio de sesión ``key`` (``<family>-<uid>``), o ``None``."""
    prefix = f"{family}-"
    if not key.startswith(prefix):
        return None
    wanted = key[len(prefix):]
    return next((i for i in ((cfg.get("auth") or {}).get(family) or {}).get("providers") or []
                 if isinstance(i, dict) and str(i.get("uid") or "").lower() == wanted), None)


def check_items(section: dict, field: str, *, build, presets, each: str, twice, check=None,
                lower: bool = False) -> None:
    """Lo común de comprobar la lista de una familia (``section["providers"]``, en ``field``): que sea una lista de
    objetos, cada uno con un uid que sea un UUID y que no se repita, su nombre (60 como mucho; vacío = su uid), su
    plantilla (de ``presets``; desconocida = ``generic``) y quién entra y con qué rol (``allowed_groups``,
    ``default_role``, ``role_mappings``; ``lower``: grupos y claves en minúsculas, como los manda su proveedor).

    ``build(raw)`` hace el elemento completo (sus campos de serie y los dados), ``check(item, base)`` comprueba lo
    propio de la familia (``base`` = la ruta del elemento) después de lo común; ``each`` es el error de un elemento que
    no es un objeto y ``twice(uid)`` el de un uid repetido (sus textos los pone cada familia)."""
    items = section.get("providers")
    if not isinstance(items, list):
        raise ConfigError(_("%(field)s must be a list", field=field), field)
    seen: set[str] = set()
    out = []
    for n, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise ConfigError(each, field)
        item = build(raw)
        item["uid"] = str(item["uid"] or "").strip().lower()
        if not uids.is_uuid(item["uid"]):
            raise ConfigError(_("Provider %(num)s: its uid must be a UUID (the web creates one when adding it; in "
                                "config.json or the environment, write one)", num=n + 1), field)
        if item["uid"] in seen:
            raise ConfigError(twice(item["uid"]), field)
        seen.add(item["uid"])
        base = f"{field}.{item['uid']}"
        item["label"] = str(item["label"] or "").strip()[:60] or item["uid"]
        item["preset"] = item["preset"] if item["preset"] in presets else "generic"
        item["allowed_groups"] = checks.str_list(item["allowed_groups"], f"{base}.allowed_groups", lower=lower)
        if item["default_role"] and not checks.is_role_key(item["default_role"]):
            checks.one_of(item["default_role"], ROLES, f"{base}.default_role")
        mappings = checks.role_mappings(item["role_mappings"], f"{base}.role_mappings")
        item["role_mappings"] = {str(k).lower(): v for k, v in mappings.items()} if lower else mappings
        if check is not None:
            check(item, base)
        out.append(item)
    section["providers"] = out


class ListMethod(AuthMethod):
    """Un método de inicio de sesión que es un elemento de la lista de su familia (``auth.<family>.providers``): su clave es
    ``<family>-<uid>`` y sus ajustes, los de ese elemento (:func:`find_item`). Cada familia dice cómo es uno vacío
    (:meth:`blank_item`: lo que da :meth:`section` si ya no está en la lista) y completa :meth:`from_list_item`."""

    @classmethod
    def from_list_item(cls, item: dict, presets=None) -> ListMethod:
        """Lo común de hacer el método de un elemento: su clave, su nombre y, con ``presets`` (el módulo de las
        plantillas de la familia), su plantilla y su logotipo."""
        method = cls()
        uid = str(item.get("uid") or "").lower()
        method.key = f"{cls.family}-{uid}" if uid else ""
        method.label = str(item.get("label") or item.get("uid") or "")
        if presets is not None:
            method.preset = presets.get(str(item.get("preset") or ""))
            method.icon = method.preset.icon
        return method

    def blank_item(self) -> dict:
        raise NotImplementedError

    def uid(self) -> str:
        return self.key[len(self.family) + 1:]

    def section(self, cfg: dict) -> dict:
        return self.stored(cfg)

    def stored(self, cfg: dict) -> dict:
        """Su elemento tal cual se guarda (lo que enseña y vuelve a guardar su pestaña). :meth:`section` puede añadirle
        lo que haga falta para usarlo (LDAP: la cuenta de servicio de su credencial guardada)."""
        found = find_item(cfg, self.family, self.key)
        return found if found is not None else self.blank_item()

    def enabled(self, cfg: dict) -> bool:
        return bool(self.section(cfg).get("enabled"))
