"""Lo último que se sabe de cómo entró la gente por cada método (en ``core/state``, sin tabla propia): lo que mandó el
proveedor en el último inicio de sesión (sus atributos o claims, solo con ``diagnostics`` encendido: la pestaña *Diagnóstico*
de su proveedor, :func:`remember_seen`, :func:`last_login_attributes`) y los permisos que concedió (la comprobación
de Entra ID, :func:`record_login_scopes`, :func:`last_login_scopes`). Lo escribe ``core/accounts`` al entrar; lo
leen las páginas de *Seguridad → Inicio de sesión*."""
from __future__ import annotations

from ...db.types import Connection
from ... import providers
from ...clock import now_iso
from .. import state


def remember_seen(conn: Connection, cfg: dict, method: str, username: str, identity) -> None:
    """Lo que mandó el proveedor en esta entrada (su pestaña *Diagnóstico*), solo si su proveedor lo guarda
    (``diagnostics``: apagado de serie, nada de nadie)."""
    m = providers.get(method)
    if identity.seen is not None and m is not None and m.section(cfg).get("diagnostics"):
        state.put(conn, f"state:login_attributes:{method}", {"at": now_iso(), "username": username,
                                                              "values": identity.seen})


def login_key(method: str) -> str:
    """Dónde se guardan los permisos concedidos en el último inicio de sesión de un método SSO."""
    return f"state:login_scopes:{method}"


def last_login_scopes(conn: Connection, method: str) -> dict | None:
    """``{"at": iso, "scopes": [...], "source": "login" | "consent"}`` de lo último que se sabe de los permisos de
    inicio de sesión de ese método, o None. ``consent``: los dio StorageWeb al registrar o reparar la aplicación;
    el siguiente inicio de sesión real lo sustituye por lo que concedió de verdad el proveedor."""
    return state.get(conn, login_key(method))


def record_login_scopes(conn: Connection, method: str, scopes: list[str], source: str = "login",
                         claims: list[str] | None = None) -> None:
    """``claims``: los opcionales que traía el token (``sid``), para que la comprobación diga si faltan."""
    doc = {"at": now_iso(), "scopes": sorted(scopes), "source": source}
    if claims is not None:
        doc["claims"] = sorted(claims)
    state.put(conn, login_key(method), doc)


def forget_login_attributes(conn: Connection, method: str) -> bool:
    """Borra lo que mandó ``method`` en su último inicio de sesión (*Borrar lo guardado* de su pestaña Diagnóstico). True si
    había algo."""
    return state.delete(conn, f"state:login_attributes:{method}")


def last_login_attributes(conn: Connection, method: str) -> dict | None:
    """Lo que mandó el proveedor en el último inicio de sesión por ``method`` (``{"at", "username", "values": {nombre:
    [valores]}}``; SAML: sus atributos), para elegir de cuál sale cada cosa; ``None`` si aún no ha entrado nadie."""
    return state.get(conn, f"state:login_attributes:{method}")


def login_attributes_of(conn: Connection, methods) -> dict[str, dict]:
    """:func:`last_login_attributes` de varios métodos en una sola consulta: ``{método: lo que mandó}`` (los que no
    tienen nada, fuera). La página de inicio de sesión, con un proveedor por pestaña."""
    prefix = "state:login_attributes:"
    found = state.get_many(conn, [prefix + m for m in methods])
    return {key[len(prefix):]: value for key, value in found.items()}
