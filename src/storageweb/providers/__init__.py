"""Proveedores: todo lo de hablar con un servicio de fuera, una carpeta por servicio. Si un servicio cambia (una
dirección, un formato, un error), se arregla en su carpeta y en ningún sitio más. Hablan con internet solo por
:mod:`storageweb.httpclient` (``tests/unit/test_network_boundary.py`` lo vigila); el correo SMTP, que no es HTTP,
por ``smtplib`` en su carpeta.

**Métodos de inicio de sesión**, uno por carpeta, que se descubren solos:

* ``local/`` — contraseñas de usuarios locales (SQLite)
* ``pam/``   — usuarios del sistema operativo
* ``entra/`` — Microsoft Entra ID: SSO (``oauth2`` propio, por defecto, y ``msal``), comprobación,
  directorio de grupos y registro de la aplicación

**Fuentes de datos y servicios** (no son métodos de inicio de sesión: funciones que nunca lanzan, ``{"ok", …}``):

* ``osv/``      — OSV.dev: vulnerabilidades conocidas, su gravedad (CVSS) y sus alias (CVE)
* ``pypi/``     — PyPI: la versión más nueva instalable de un paquete de Python y la página de cada versión
* ``npm/``      — npm: la versión más nueva de un paquete de JavaScript y la página de cada versión
* ``hibp/``     — Have I Been Pwned: si una contraseña aparece en filtraciones (k-anonimato)
* ``wordlists/`` — descargar listas de palabras por HTTPS (la de contraseñas comunes; de serie, SecLists)

**Canales de las notificaciones** (los usa ``core/notify/channels.py``; lanzan su error con el motivo):

* ``smtp/``     — correo por un servidor SMTP (el de Microsoft 365 es ``entra/mail.py``)
* ``msteams/``  — Microsoft Teams: una tarjeta adaptativa a un flujo de *Workflows*
* ``telegram/`` — la API de Telegram (el bot de las notificaciones, el enlace para vincular el de una persona)
* ``webhook/``  — un POST de JSON propio, firmado con HMAC si hay secreto

Cada carpeta define una subclase de :class:`AuthMethod` (``base.py``) con su configuración.
:func:`discover` importa el paquete y registra cada una (también su configuración en
``settings.auth_methods``). Añadir un método es añadir su carpeta: ver *Desarrollo → Extender*.
"""
from __future__ import annotations

from .. import registry
from ..settings import auth_methods
from .base import (AuthDenied, AuthMethod, DirectoryPerson, DirectoryUser, GroupDirectory, Identity, LoginButton, Notice,
                   SSOError, SSOProvider)

_METHODS: dict[str, AuthMethod] = {}


def register(cls: type[AuthMethod]) -> AuthMethod:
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
        if cls.key and cls.config is not None and cls.__module__.startswith(f"{__name__}."):
            register(cls)
    return methods()


def origins() -> list[str]:
    """Los orígenes de fuera que usan los métodos de inicio de sesión (``AuthMethod.origins``), sin repetir: los que
    la CSP de la web permite."""
    return sorted({o for m in _METHODS.values() for o in m.origins})


def methods() -> list[AuthMethod]:
    return sorted(_METHODS.values(), key=lambda m: (m.order, m.key))


def get(key: str) -> AuthMethod | None:
    return _METHODS.get(key)


discover()

__all__ = ["AuthDenied", "AuthMethod", "DirectoryPerson", "DirectoryUser", "GroupDirectory", "Identity", "LoginButton", "Notice", "SSOError",
           "SSOProvider", "discover", "get", "methods", "register"]
