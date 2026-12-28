"""Configuración de los métodos de inicio de sesión (``auth.<método>``): la declara cada proveedor.

Cada método (``providers/<método>/``) registra aquí su :class:`AuthConfig`: valores por defecto,
descripción de cada campo (referencia generada, etiquetas de la web, buscador), secretos, diccionarios
que cuentan como un solo valor y su validación. :func:`register` lo incorpora a ``DEFAULTS["auth"]``,
a ``fields.FIELDS`` y a las listas de secretos; el cargador valida ``auth`` llamando a cada uno.

Así ``settings`` no sabe qué métodos hay ni depende de ``providers`` (capas: settings es la base).

Una **familia** de métodos (``items``: OAuth2 / OIDC) no es un método sino una lista de ellos, cada elemento con sus
ajustes (``auth.oidc.providers``): no tiene ``enabled`` propio, cuenta como encendida si lo está alguno de sus
elementos y ``item_secrets`` son los secretos de cada uno (cifrados al guardar, tapados al enseñarlos).
"""
from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass

from ..i18n import _l
from . import defaults
from .fields import FIELDS, Field


@dataclass(frozen=True)
class AuthConfig:
    """La configuración que declara un método de inicio de sesión. Con ``items``, el método es una familia: una lista
    de proveedores (LDAP, OpenID Connect, SAML), y ``enabled`` va en cada uno. ``ValueError`` si no es una familia y
    le falta ``enabled`` entre los predeterminados."""

    key: str                                   # auth.<key>; también users.source
    defaults: dict                             # valores por defecto (siempre con "enabled")
    fields: dict[str, Field]                   # ruta relativa ("tenant_id") → descripción
    validate: Callable[[dict, dict], None] = lambda section, cfg: None  # normaliza en el sitio o ConfigError
    secrets: tuple[str, ...] = ()              # rutas relativas que nunca se muestran
    leaf: tuple[str, ...] = ()                 # diccionarios que se guardan enteros (role_mappings)
    order: int = 50
    items: str = ""                            # una familia: la lista de sus métodos (``providers``)
    item_secrets: tuple[str, ...] = ()         # … y los secretos de cada elemento (``client_secret``)
    item_template: dict | None = None          # … y sus campos con su valor de serie (el tipo: settings/items.py)
    item_docs: dict[str, Field] | None = None  # … y qué es cada uno (su ⓘ en la web; los comunes: COMMON_ITEM_DOCS)

    def __post_init__(self):
        if "enabled" not in self.defaults and not self.items:
            raise ValueError(f"auth.{self.key}: the defaults need 'enabled'")

    def any_enabled(self, section: dict) -> bool:
        """Si está encendido (una familia: alguno de sus elementos)."""
        if self.items:
            return any(isinstance(i, dict) and i.get("enabled") for i in section.get(self.items) or [])
        return bool(section.get("enabled"))


_CONFIGS: dict[str, AuthConfig] = {}
_ITEM_FIELDS: dict[str, dict] = {}          # familia → los campos de sus elementos (los de cada clase, juntos)
_ITEM_DOCS: dict[str, dict[str, Field]] = {}  # familia → qué es cada campo de sus elementos

# Lo que es cada campo común de un proveedor de una lista (OIDC, Entra ID, SAML): su ⓘ en la web. Los propios, cada
# familia (``AuthConfig.item_docs``) y cada clase suya (``add_item_fields``)
COMMON_ITEM_DOCS: dict[str, Field] = {
    "uid": Field(doc=("Su identificador: un UUID, que crea la web al darlo de alta (en config.json o el entorno se "
                      "escribe uno) y no cambia nunca. Va en su clave (`oidc-<uid>`, `saml-<uid>`), en sus direcciones "
                      "(la de vuelta, el Entity ID de SAML), en el origen de sus cuentas y sus grupos y en las variables "
                      "de entorno de sus campos (con los guiones como `_`). Qué es lo dice su plantilla (`preset`); "
                      "cómo se llama, su nombre (`label`)."), label=_l("Identifier"), page="auth"),
    "label": Field(doc="Su nombre: el de su pestaña, el del origen de sus cuentas y el de su botón de entrada (si no "
                       "se le pone otro texto).", label=_l("Name"), page="auth"),
    "preset": Field(doc=("La plantilla con la que se dio de alta (`entraid`, `google`, `keycloak`, `adfs`, "
                         "`generic`…): dice qué es y qué se pone de serie. Un proveedor que solo se fija en el entorno "
                         "o en config.json la necesita para saber qué es."), label=_l("Template"), page="auth"),
    "enabled": Field(doc="Si se puede entrar con él: su botón sale en la página de inicio de sesión.", label=_l("Enabled"),
                     page="auth"),
    "button_label": Field(doc="El texto de su botón en la página de inicio de sesión. Vacío: «Iniciar sesión con <nombre>».",
                          label=_l("Button text"), page="auth"),
    "strip_domain": Field(doc="Quitar el dominio del nombre de usuario: `juan@contoso.com` → `juan`.",
                          label=_l("Remove the domain from the user name (juan@contoso.com → juan)"), page="auth"),
    "allowed_groups": Field(doc=("Los grupos (o App Roles) cuyos miembros pueden entrar, como los manda el "
                                 "proveedor. Vacía: cualquier cuenta. En la web, la columna *Puede entrar* de la tabla "
                                 "de grupos y roles."), label=_l("Groups that can sign in"), page="auth"),
    "auto_provision": Field(doc=("Crear la cuenta en su primer inicio de sesión. Apagado: solo entran las cuentas "
                                 "dadas de alta antes por un administrador."),
                            label=_l("Create the user automatically on first sign-in"), page="auth"),
    "default_role": Field(doc=("El rol de quien no está en ninguna fila con rol (la clave de un rol). Vacío: el "
                               "general de StorageWeb (*Acceso → Roles*)."),
                          label=_l("Role of whoever is in no row with a role"), page="auth"),
    "role_mappings": Field(doc=("Qué rol da cada grupo (o App Role): `{grupo: rol}`. Con varios, gana administrador, "
                                "luego un rol propio, luego usuario."), label=_l("Group → role"), page="auth"),
    "sync_role_on_login": Field(doc=("Recalcular el rol en cada inicio de sesión según el mapeo. Apagado: se decide "
                                     "al crear la cuenta y después se queda el que se ponga a mano."),
                                label=_l("Recalculate the role on every sign-in according to the mapping"),
                                page="auth"),
    "auto_login": Field(doc=("Entrar directamente con este proveedor, sin la página de inicio de sesión. `/login?show_page=1` la "
                             "sigue enseñando, para entrar de otra forma si el proveedor falla."),
                        label=_l("Sign in directly with this provider (skip the sign-in page)"), page="auth"),
    "diagnostics": Field(doc=("Guardar lo que manda el proveedor en cada inicio de sesión (sus claims o sus "
                              "atributos, del último que entró: su pestaña *Diagnóstico*), para ver de cuál sale cada "
                              "cosa. Apagado de serie: no se guarda nada de nadie; *Borrar lo guardado* lo quita."),
                         label=_l("Keep what it sends on each sign-in"), page="auth"),
    "desktop_login": Field(doc=("Entrar desde VS Code con la cuenta de Windows (equipos unidos a Entra ID), sin "
                                  "navegador: un token de la API de su aplicación (`api://<aplicación>/access_as_user`), "
                                  "que expone el registro automático y *Reparar la aplicación*. Solo Entra ID."),
                             label=_l("Sign in from VS Code with the Windows account"), page="auth"),
}


def add_item_fields(key: str, fields: dict, docs: dict[str, Field] | None = None) -> None:
    """Campos de más de los elementos de la familia ``key`` (una clase suya, como Entra ID en la de OIDC: su tenant,
    su secreto…): los que no tenga ya, con su valor de serie y, si se da, qué es cada uno (``docs``)."""
    found = _ITEM_FIELDS.setdefault(key, {})
    for name, value in fields.items():
        found.setdefault(name, copy.deepcopy(value))
    known = _ITEM_DOCS.setdefault(key, {})
    for name, info in (docs or {}).items():
        known.setdefault(name, info)


def item_fields(key: str) -> dict:
    """Los campos de un elemento de la familia ``key`` con su valor de serie (de todas sus clases)."""
    return _ITEM_FIELDS.get(key, {})


def item_doc(key: str, name: str) -> Field | None:
    """Qué es el campo ``name`` de un elemento de la familia ``key`` (el suyo o el común), o ``None``."""
    return _ITEM_DOCS.get(key, {}).get(name) or (COMMON_ITEM_DOCS.get(name) if key in _ITEM_FIELDS else None)


def register(config: AuthConfig) -> None:
    """Añade un método: sus valores predeterminados, sus campos y sus secretos pasan a los del programa (``DEFAULTS``,
    ``FIELDS``, ``SECRET_FIELDS``…) y ``auth`` queda en el orden de los métodos.

    Registrar el mismo objeto otra vez no hace nada; otro con la misma clave, ``ValueError``."""
    current = _CONFIGS.get(config.key)
    if current is config:
        return
    if current is not None:
        raise ValueError(f"Sign-in method {config.key!r} registered twice")
    _CONFIGS[config.key] = config
    ordered = sorted(_CONFIGS.values(), key=lambda c: (c.order, c.key))
    auth = defaults.DEFAULTS.setdefault("auth", {})
    rebuilt = {c.key: auth.get(c.key, copy.deepcopy(c.defaults)) for c in ordered}
    auth.clear()
    auth.update(rebuilt)
    for rel, info in config.fields.items():
        FIELDS[f"auth.{config.key}.{rel}"] = info
    for rel in config.secrets:
        defaults.SECRET_FIELDS.append(("auth", config.key, *rel.split(".")))
        defaults.SECRET_PATHS.add(f"auth.{config.key}.{rel}")
    for rel in config.leaf:
        defaults.LEAF_PATHS.append(("auth", config.key, *rel.split(".")))
    if config.item_template:
        add_item_fields(config.key, config.item_template, config.item_docs)


def configs() -> list[AuthConfig]:
    return sorted(_CONFIGS.values(), key=lambda c: (c.order, c.key))


def get(key: str) -> AuthConfig | None:
    return _CONFIGS.get(key)
