"""Proveedores: todo lo de hablar con un servicio de fuera, una carpeta por servicio. Si un servicio cambia (una
dirección, un formato, un error), se arregla en su carpeta y en ningún sitio más. Hablan con internet solo por
:mod:`storageweb.httpclient` (``tests/unit/test_network_boundary.py`` lo vigila); el correo SMTP, que no es HTTP,
por ``smtplib`` en su carpeta.

**Métodos de inicio de sesión**, uno por carpeta, que se descubren solos:

* ``local/`` — contraseñas de usuarios locales (SQLite)
* ``pam/``   — usuarios del sistema operativo
* ``entraid/`` — Microsoft Entra ID (la plantilla «entraid» de ``oidc/``: uno por tenant): SSO (``oauth2`` propio, por
  defecto, y ``msal``), comprobación,
  directorio de grupos y registro de la aplicación
* ``oidc/``, ``saml/`` — familias de proveedores SSO (varios a la vez, cada uno ``oidc-<uid>``/``saml-<uid>``)
* ``ldap/`` — familia de directorios LDAP y Active Directory (usuario y contraseña; ``ldap-<uid>``)

**Fuentes de datos y servicios** (no son métodos de inicio de sesión: funciones que nunca lanzan, ``{"ok", …}``):

* ``osv/``      — OSV.dev: vulnerabilidades conocidas, su gravedad (CVSS) y sus alias (CVE)
* ``pypi/``     — PyPI: la versión más nueva instalable de un paquete de Python y la página de cada versión
* ``npm/``      — npm: la versión más nueva de un paquete de JavaScript y la página de cada versión
* ``hibp/``     — Have I Been Pwned: si una contraseña aparece en filtraciones (k-anonimato)
* ``wordlists/`` — descargar listas de palabras por HTTPS (la de contraseñas comunes; de serie, SecLists)

**Canales de las notificaciones** (los usa ``core/notifications/channels.py``; lanzan su error con el motivo):

* ``smtp/``     — correo por un servidor SMTP (el de Microsoft 365 es ``entraid/mail.py``)
* ``msteams/``  — Microsoft Teams: una tarjeta adaptativa a un flujo de *Workflows*
* ``telegram/`` — la API de Telegram (el bot de las notificaciones, el enlace para vincular el de una persona)
* ``webhook/``  — un POST de JSON propio, firmado con HMAC si hay secreto

Cada carpeta define una subclase de :class:`AuthMethod` (``base.py``) con su configuración.
:func:`discover` importa el paquete y registra cada una (también su configuración en
``settings.auth_methods``). Añadir un método es añadir su carpeta: ver *Desarrollo → Extender*.

Una **familia** (``oidc/``: OAuth2 / OpenID Connect) es una subclase sin ``key`` cuya configuración tiene ``items``:
sus métodos son los elementos de esa lista de los ajustes (Google, Keycloak…), cada uno con su clave. :func:`sync` los
crea desde los ajustes efectivos (``web/background.apply_process_settings`` en cada petición, la CLI al cargar) y desde
entonces son métodos como los demás (:func:`methods`, :func:`get`).
"""
from __future__ import annotations

from .. import registry

from ..settings import auth_methods
from .base import (AuthDenied, AuthMethod, DirectoryPerson, DirectoryUser, GroupDirectory, Identity, LoginButton, Notice,
                   SSOError, SSOProvider, Upcoming, USERNAME_RE)

_METHODS: dict[str, AuthMethod] = {}
_FAMILIES: dict[str, type[AuthMethod]] = {}     # auth.<clave> → la clase de sus métodos
_DYNAMIC: dict[str, AuthMethod] = {}            # los de las familias, desde los últimos ajustes (sync)
_SYNCED: dict[str, str] = {}                    # clave → la firma de su elemento (para no rehacerlo si no cambió)

# Los que llegarán (docs/proyecto/hoja-de-ruta.md): «Próximamente» hasta que haya una carpeta con su clave (o una
# familia: LDAP ya está, providers/ldap). Ninguno ahora
UPCOMING: tuple[Upcoming, ...] = ()


def register(cls: type[AuthMethod]) -> AuthMethod:
    """Da de alta un método de inicio de sesión: crea su único objeto y declara sus ajustes.
    Repetir la misma clase no hace nada; otra con su clave, ``RuntimeError``."""
    current = _METHODS.get(cls.key)
    if current is not None:
        if type(current) is not cls:
            raise RuntimeError(f"Sign-in method {cls.key!r} defined twice: {type(current)} and {cls}")
        return current
    method = cls()
    _METHODS[cls.key] = method
    auth_methods.register(cls.config)
    return method


def _subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _subclasses(sub)


def discover() -> list[AuthMethod]:
    """Importa los proveedores y registra cada método (subclase de AuthMethod con ``key`` y ``config``)."""
    registry.import_submodules(__name__)
    for cls in _subclasses(AuthMethod):  # solo las de este paquete (las de fuera, con register())
        if cls.config is None or not cls.__module__.startswith(f"{__name__}."):
            continue
        if cls.key:
            register(cls)
        elif cls.config.items:
            register_family(cls)
    return methods()


def register_family(cls: type[AuthMethod]) -> None:
    """Una familia de métodos (``config.items``): su configuración, y sus métodos cuando :func:`sync` lea la lista.
    La clase sabe hacerlos: ``cls.from_item(elemento)`` → el método, con su ``key``."""
    if _FAMILIES.get(cls.config.key, cls) is not cls:
        raise RuntimeError(f"Sign-in family {cls.config.key!r} defined twice")
    _FAMILIES[cls.config.key] = cls
    auth_methods.register(cls.config)


def families() -> list[type[AuthMethod]]:
    return [_FAMILIES[k] for k in sorted(_FAMILIES)]


def sync(cfg: dict) -> None:
    """Los métodos de las familias, desde los ajustes efectivos ``cfg``: uno por elemento de cada lista (el que no
    cambió se conserva). Barato si nada cambió. Lo llama quien tiene los ajustes del proceso: la web antes de cada
    petición y la CLI al cargarlos."""
    global _DYNAMIC
    import json  # noqa: PLC0415
    found: dict[str, AuthMethod] = {}
    signs: dict[str, str] = {}
    for key, cls in _FAMILIES.items():
        for item in ((cfg.get("auth") or {}).get(key) or {}).get(cls.config.items) or []:
            if not isinstance(item, dict):
                continue
            sign = json.dumps(item, sort_keys=True, default=str)
            method = cls.from_item(item)
            if not method.key or method.key in _METHODS or method.key in found:
                continue
            old = _DYNAMIC.get(method.key)
            found[method.key] = old if old is not None and _SYNCED.get(method.key) == sign else method
            signs[method.key] = sign
    if found.keys() != _DYNAMIC.keys() or any(found[k] is not _DYNAMIC[k] for k in found):
        _DYNAMIC = found
    _SYNCED.clear()
    _SYNCED.update(signs)


def origins() -> list[str]:
    """Los orígenes de fuera que usan los métodos de inicio de sesión (``AuthMethod.origins``), sin repetir: los que
    la CSP de la web permite."""
    return sorted({o for m in (*_METHODS.values(), *_DYNAMIC.values()) for o in m.origins})


def methods() -> list[AuthMethod]:
    """Los métodos: los de una carpeta y los de las familias (los de los últimos ajustes, :func:`sync`)."""
    return sorted((*_METHODS.values(), *_DYNAMIC.values()), key=lambda m: (m.order, m.key))


def in_order(methods: list, order: list[str]) -> list:
    """``methods`` en el orden elegido (``security.login_order``: claves); los que no están, detrás, en el suyo de
    serie (``order`` de cada uno). Vale para métodos y para los que llegarán (cualquier cosa con ``key``)."""
    where = {key: i for i, key in enumerate(order or [])}
    return sorted(methods, key=lambda m: (where.get(m.key, len(where)), getattr(m, "order", 99)))


def testable() -> list[AuthMethod]:
    """Los métodos con los que se puede probar una cuenta (``AuthMethod.can_test``), en su orden de serie."""
    return [m for m in methods() if m.can_test()]


def upcoming() -> list[Upcoming]:
    """Los métodos que llegarán y aún no están (los de :data:`UPCOMING` sin un método registrado con su clave)."""
    return [u for u in UPCOMING if u.key not in _METHODS and u.key not in _FAMILIES]


def get(key: str) -> AuthMethod | None:
    return _METHODS.get(key) or _DYNAMIC.get(key)


discover()

__all__ = ["AuthDenied", "AuthMethod", "DirectoryPerson", "DirectoryUser", "GroupDirectory", "Identity", "LoginButton", "Notice", "SSOError",
           "SSOProvider", "USERNAME_RE", "discover", "families", "get", "methods", "register", "register_family", "sync"]
