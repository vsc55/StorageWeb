"""Los métodos de inicio de sesión desde las cuentas: cuáles hay (``providers.methods()``), de qué método es cada
cuenta (``users.source``) y cómo se llama, si guarda la contraseña, si el proveedor rellena el perfil; y el aviso del
Resumen de un método mal configurado. Una cuenta de servicio (``people.SERVICE``) no es de ningún método: no inicia sesión.
"""
from __future__ import annotations

from ...db.types import DatabaseError
from ... import providers
from ...providers import AuthMethod
from ..alerts import alert, source
from ...i18n import _, _l, ngettext
from .. import people

SERVICE_LABEL = _l("Service account")


def methods() -> list[AuthMethod]:
    return providers.methods()


def method(source: str) -> AuthMethod | None:
    return providers.get(source)


def sources() -> list[str]:
    """De qué puede ser una cuenta: de un método o de servicio."""
    return [*(m.key for m in providers.methods()), people.SERVICE]


class Labels(dict):
    """Nombres por clave que, para una clave que ya no está (un proveedor OAuth2 / OIDC quitado de config.json con
    cuentas suyas), dan la propia clave en vez de nada."""

    def __missing__(self, key):
        return key


def source_labels() -> dict[str, str]:
    return Labels({**{m.key: str(m.label) for m in providers.methods()}, people.SERVICE: str(SERVICE_LABEL)})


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
    """Avisos de cada método (p. ej. el secreto de Entra ID que caduca, aunque esté desactivado) y, de los que no
    dicen nada, lo que pone su pestaña en rojo o naranja: encendido y no disponible aquí o su ``status`` (un proveedor
    que no contesta, sin metadatos: aviso; LDAP sin cifrar: informativo con punto). Y, como la banda, que no haya
    ningún método de inicio de sesión encendido."""
    auth = ctx.cfg.get("auth") or {}
    out = []
    any_on = False
    for m in providers.methods():
        if isinstance(m, providers.Upcoming) or not (m.family or m.key in auth):
            continue
        section = m.section(ctx.cfg)
        # Los de una carpeta, si su apartado está; los de una familia (Entra ID de la lista), con su elemento
        said = [alert(n.tone, n.key, n.title, n.detail, "auth", n.action, n.anchor) for n in m.notices(section)]
        out += said
        on = bool(section.get("enabled"))
        why_not = m.unavailable()
        any_on = any_on or (on and not why_not)
        if said or not on:
            continue
        name = section.get("label") or m.label
        if why_not:
            out.append(alert("warn", f"auth_unavailable:{m.key}", _("%(name)s is enabled but cannot work here", name=name),
                             str(why_not), "auth", _("See it")))
            continue
        found = m.status(section)
        if found and found[0] in ("warn", "bad"):
            out.append(alert("warn" if found[0] == "bad" else "info", f"auth_state:{m.key}", str(name), str(found[1]),
                             "auth", _("See it"), mark=found[0] == "warn"))
    if auth and not any_on:
        out.append(alert("info", "auth_none", _("No sign-in method is enabled"),
                         _("Nobody can sign in with a password or a provider."), "auth", _("See them"), mark=True))
    out += _owed_alert(ctx)
    return out


def _owed_alert(ctx) -> list[dict]:
    """Cuentas a las que la política exige la verificación en dos pasos y aún no la tienen (la pestaña *Dos pasos*)."""
    from .. import mfa  # noqa: PLC0415
    sec = ctx.cfg.get("security") or {}
    if sec.get("mfa_required", "off") == "off" or not ctx.cfg.get("database"):
        return []
    try:
        with ctx.database() as conn:
            have = mfa.enrolled_ids(conn)
            owed = sum(1 for u in people.list_all(conn, enabled=True)
                       if u["id"] not in have and mfa.required(ctx.cfg, u))
    except DatabaseError:
        return []
    if not owed:
        return []
    return [alert("info", "mfa_owed", ngettext("%(num)s account still owes two-step verification",
                                               "%(num)s accounts still owe two-step verification", owed),
                  _("They will be asked to set it up the next time they sign in."), "auth", _("See them"), mark=True)]
