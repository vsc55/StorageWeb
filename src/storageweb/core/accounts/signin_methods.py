"""Los métodos de inicio de sesión desde las cuentas: cuáles hay (``providers.methods()``), de qué método es cada
cuenta (``users.source``) y cómo se llama, si guarda la contraseña, si el proveedor rellena el perfil; y el aviso del
Resumen de un método mal configurado.
"""
from __future__ import annotations

from ... import providers
from ...providers import AuthMethod
from ..alerts import alert, source


def methods() -> list[AuthMethod]:
    return providers.methods()


def method(source: str) -> AuthMethod | None:
    return providers.get(source)


def sources() -> list[str]:
    return [m.key for m in providers.methods()]


class Labels(dict):
    """Nombres por clave que, para una clave que ya no está (un proveedor OAuth2 / OIDC quitado de config.json con
    cuentas suyas), dan la propia clave en vez de nada."""

    def __missing__(self, key):
        return key


def source_labels() -> dict[str, str]:
    return Labels({m.key: str(m.label) for m in providers.methods()})


def stores_password(source: str) -> bool:
    """Si las cuentas de ese origen tienen la contraseña en StorageWeb (se puede cambiar aquí)."""
    m = providers.get(source)
    return bool(m and m.stores_password)


def profile_from_provider(source: str) -> bool:
    """Si el nombre y el email de las cuentas de ese origen los pone el proveedor (Entra ID): no se editan aquí."""
    m = providers.get(source)
    return bool(m and m.profile_from_provider)


def default_source() -> str:
    """Origen propuesto al dar de alta a mano: el primero que guarda la contraseña aquí."""
    return next((m.key for m in providers.methods() if m.stores_password), sources()[0])


@source("auth", order=10)
def _auth_alerts(ctx):
    """Avisos de cada método (p. ej. el secreto de Entra ID que caduca, aunque esté desactivado)."""
    auth = ctx.cfg.get("auth") or {}
    # Los de una carpeta, si su apartado está; los de una familia (Entra ID de la lista), con su elemento
    return [alert(n.level, n.key, n.title, n.detail, "auth", n.action, n.anchor)
            for m in providers.methods() if m.family or m.key in auth for n in m.notices(m.section(ctx.cfg))]
