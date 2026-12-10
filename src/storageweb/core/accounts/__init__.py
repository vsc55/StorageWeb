"""Cuentas de usuario: autenticación, alta automática por SSO, roles y gestión por el admin (importar del
directorio y revisar las cuentas contra él, en ``core/accounts/directory.py``).

Lo propio de cada método de inicio de sesión (comprobar la contraseña, validar la vuelta del SSO,
qué grupos trae…) está en su proveedor (``providers/<método>/``, :class:`providers.AuthMethod`);
aquí solo lo común: cuentas, roles, grupos sincronizados y las reglas del administrador.

Todas las funciones reciben la conexión SQLite como primer argumento.
"""
from __future__ import annotations

import dataclasses
import logging
import re
from collections.abc import Callable
from sqlite3 import Connection

from ... import providers
from ...db.connection import write_lock
from .. import audit
from .. import mfa
from .. import sessions
from .. import people
from . import signin_state
from ...i18n import _
from ...providers import AuthDenied, AuthMethod, Identity, SSOError
from ...providers.local import burn_time, hash_password
from ...settings import server_paths
from ...settings.defaults import ROLES
from .. import groups as group_core
from .. import roles as role_core
from .. import storage
from .. import uploads
from ..alerts import alert, source
from ..permissions import ADMIN, NONE, USER, default_role
from ..security import safe_username_for_path
from ...settings.errors import UserError

_log = logging.getLogger(__name__)

# Sin punto al final: la carpeta personal (``security.safe_username_for_path``) se lo quita, y «ana.» acabaría en la
# carpeta de «ana» (además, Windows no deja crear una carpeta así)
USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._@+-]{0,126}[A-Za-z0-9_@+-])?$")


class AccountError(UserError):
    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------- métodos de inicio de sesión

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


# --------------------------------------------------------------------------- login con contraseña

def authenticate_password(conn: Connection, cfg: dict, username: str, password: str):
    """Comprueba usuario y contraseña con el método de la cuenta o, si no existe, con los que dan de alta. ``None``
    si no valen; :class:`AccountError` (código ``disabled``) si valen pero la cuenta está desactivada."""
    user = people.get_by_username(conn, username)
    identity, used = None, None
    if user is not None:
        used = providers.get(user["source"])
        if used is not None and used.password and used.enabled(cfg):
            identity = used.verify(used.section(cfg), user, username, password)
        else:
            burn_time(password)  # p. ej. una cuenta de SSO: solo entra por su proveedor
    else:
        for candidate in providers.methods():
            if candidate.password and candidate.provisions and candidate.enabled(cfg):
                identity = candidate.verify(candidate.section(cfg), None, username, password)
                if identity is not None:
                    used = candidate
                    break
        if identity is None:
            burn_time(password)
    if identity is None:
        return None
    if user is None:
        # El nombre de la cuenta es el que da el método (un directorio: el de la persona, aunque se escribiera su UPN)
        name = identity.username or username
        existing = people.get_by_username(conn, name) if name != username else None
        if existing is not None and existing["source"] == used.key and (
                not existing["external_id"] or existing["external_id"] == identity.external_id):
            user = existing
        elif existing is not None:
            raise AccountError(_("An account with that name already exists. Contact the administrator."), "conflict")
        else:
            check_folder(conn, name, code="conflict")
            user = people.get_by_id(conn, people.create(conn, username=name, source=used.key,
                                                      external_id=identity.external_id,
                                                      role=password_role(cfg, used, identity, None)[0],
                                                      home_path=identity.home, display_name=identity.display_name,
                                                      email=identity.email))
    if not user["enabled"]:
        # La contraseña es buena: quien la escribe es esa persona, así que se le dice por qué no entra
        raise AccountError(_("Your account is disabled."), "disabled")
    role = password_role(cfg, used, identity, user)[0]
    if role != user["role"]:
        audit.log(conn, "role_changed", username=user["username"], detail=f"{user['role']}->{role} ({used.key})")
    fields = {"role": role} if role != user["role"] else {}
    if identity.external_id and not user["external_id"]:
        fields["external_id"] = identity.external_id         # una cuenta hecha a mano: se une a su persona
    if used.profile_from_provider:                           # su nombre y su correo los pone el directorio
        if identity.display_name and identity.display_name != user["display_name"]:
            fields["display_name"] = identity.display_name
        if identity.email and identity.email != user["email"]:
            fields["email"] = identity.email
    people.touch_login(conn, user["id"], **fields)
    if used.external_groups:
        group_core.sync_external(conn, user["id"], used.key, identity.groups)
    signin_state.remember_seen(conn, cfg, used.key, user["username"], identity)
    return people.get_by_id(conn, user["id"])


def password_role(cfg: dict, method: AuthMethod, identity: Identity, user) -> tuple[str, str, str]:
    """El rol con el que entra alguien con contraseña: ``(rol, de dónde, grupo)``. De dónde: ``method`` (lo dice el
    método), ``groups`` (su grupo ``grupo`` en ``role_mappings`` del método: PAM, como Entra ID), ``default`` (el de las
    cuentas nuevas o el ``default_role`` del método) o ``account`` (el que ya tenía: sin mapeo, o sin
    ``sync_role_on_login``)."""
    if identity.role:
        return identity.role, "method", ""
    section = method.section(cfg)
    if "role_mappings" not in section:
        return (user["role"], "account", "") if user is not None else (default_role(cfg), "default", "")
    groups = identity.groups or []
    role = resolve_role(section, groups, user["role"] if user is not None else None, fallback=default_role(cfg))
    mappings = {str(k).strip().lower(): v for k, v in (section.get("role_mappings") or {}).items()}
    source = next((g for g in groups if mappings.get(str(g).lower()) == role), "")
    if source:
        return role, "groups", source
    if user is not None and role == user["role"] and not (section.get("sync_role_on_login", True) and mappings):
        return role, "account", ""
    return role, "default", ""


def try_password(conn: Connection, cfg: dict, username: str, password: str, method: str = "") -> dict:
    """*Probar una cuenta* (Seguridad → Inicio de sesión): el mismo camino que :func:`authenticate_password` —el
    método de la cuenta si existe; si no, en su orden, los encendidos que crean cuentas al entrar— o, con ``method``,
    solo ese (aunque esté apagado: se puede probar antes de encenderlo). **Sin efectos**: no crea la cuenta, no apunta
    la entrada, no toca sus grupos ni su rol, no abre sesión.

    Devuelve ``ok`` (entraría), ``reason`` si no (el de ``AuthMethod.check_password`` o ``disabled``, ``sso_only``,
    ``method_off``, ``nobody_creates``, ``not_testable``), ``method``/``label`` (con cuál), ``steps`` (cómo lo decidió:
    ``{"method", "label", "result"}`` con ``ok``, el motivo, ``off`` o ``no_provision``), ``exists``, ``creates``,
    ``role`` y de dónde (``role_from``: ``groups`` —por ``role_group``—, ``default``, ``account``, ``method``; ver
    :func:`password_role`), ``groups``, ``two_step`` (``asks``: la
    tiene; ``enrol``: se la haría poner; ``none``: no se la pediría), ``off`` (con ``method``: vale pero está
    apagado) y ``other`` (la cuenta es de otro método)."""
    user = people.get_by_username(conn, username)
    out = {"username": username, "exists": user is not None, "ok": False, "reason": "", "method": "", "label": "",
           "steps": [], "creates": False, "role": None, "role_from": "", "role_group": "", "groups": [],
           "two_step": None, "group_rows": [], "seen": None, "uses": {},
           "off": False, "other": ""}

    def step(m: AuthMethod, result: str) -> None:
        out["steps"].append({"method": m.key, "label": str(m.label), "result": result})

    def attempt(m: AuthMethod):
        found = m.check_password(m.section(cfg), user if user is not None and user["source"] == m.key else None,
                                 username, password)
        step(m, "ok" if found.ok else found.reason)
        out["groups"] = found.groups
        return found

    found, used = None, None
    if method:
        used = providers.get(method)
        if used is None or not used.can_test():
            out["reason"] = "not_testable"
            return out
        if user is not None and user["source"] != used.key:
            other = providers.get(user["source"])
            out["other"] = str(other.label) if other else user["source"]
        found = attempt(used)
        out["off"] = found.ok and not used.enabled(cfg)
    elif user is not None:
        used = providers.get(user["source"])
        out["label"] = str(used.label) if used else user["source"]
        if used is None or not used.password:
            out["reason"] = "sso_only"
            return out
        if not used.enabled(cfg):
            step(used, "off")
            out["reason"] = "method_off"
            return out
        found = attempt(used)
    else:
        for candidate in providers.methods():
            if not candidate.password:
                continue
            if not candidate.enabled(cfg) or candidate.unavailable():
                step(candidate, "off")
            elif not candidate.provisions:
                step(candidate, "no_provision")
            else:
                found, used = attempt(candidate), candidate
                if found.ok:
                    break
        if found is None:
            out["reason"] = "nobody_creates"
            return out
    out["method"], out["label"] = used.key, str(used.label)
    if not found.ok:
        out["reason"] = found.reason
        return out
    # Lo que mandó (un directorio: sus atributos) y para qué se usa cada cosa: su pestaña en el resultado
    if found.identity.seen is not None:
        out["seen"] = found.identity.seen
        out["uses"] = used.seen_uses(used.section(cfg), found.identity.seen)
    # La cuenta es la del nombre que da el método (un directorio: el de la persona, aunque se escribiera su UPN)
    if user is None and found.identity.username and found.identity.username != username:
        user = people.get_by_username(conn, found.identity.username)
        out["exists"] = user is not None
    owner = user if user is not None and user["source"] == used.key else None
    out["role"], out["role_from"], out["role_group"] = password_role(cfg, used, found.identity, owner)
    out["group_rows"] = _group_rows(conn, used.key, used.section(cfg), out["groups"])
    if user is None:
        out["creates"] = used.provisions
    else:
        if not user["enabled"]:
            out["reason"] = "disabled"            # la contraseña vale, pero no entraría
            return out
    out["ok"] = True
    # La verificación en dos pasos, como la pediría la entrada (mfa.required mira el método y el rol)
    probe = {"source": used.key, "role": out["role"]}
    owner = user is not None and user["source"] == used.key
    if owner and mfa.status(conn, user)["enrolled"]:
        out["two_step"] = "asks"
    elif mfa.required(cfg, probe):
        out["two_step"] = "enrol"
    elif mfa.applies(probe):
        out["two_step"] = "none"
    return out


# --------------------------------------------------------------------------- SSO

def resolve_role(section: dict, groups: list[str] | set[str], current_role: str | None = None,
                 fallback: str = USER) -> str:
    """Rol para un usuario SSO según ``role_mappings`` de su método.

    * Usuario nuevo: rol mapeado (admin gana a user) o ``default_role``.
    * Usuario existente: si ``sync_role_on_login`` y hay mapeos, se recalcula; si no, se mantiene.
    """
    mappings = section.get("role_mappings") or {}
    # Sin mirar mayúsculas: el mapeo se guarda como se escribió («StorageWeb.User») y el proveedor puede traerlo de otra
    # forma (Entra ID manda los grupos y App Roles en minúsculas: identity_from_claims)
    by_name = {str(key).strip().lower(): role for key, role in mappings.items()}
    # El del método (Entra ID: «Rol de los usuarios nuevos»); vacío, el de las cuentas nuevas de StorageWeb
    default = section.get("default_role") or fallback
    matched = {by_name[g] for g in (str(g).strip().lower() for g in groups) if g in by_name}
    # Administrador gana; si no, un rol propio (el primero por nombre, para que no dependa del orden de los grupos);
    # si no, Usuario; y Sin permisos solo si es lo único que trae. Los permisos de los demás llegan igual si esos
    # grupos de StorageWeb tienen rol (groups.role)
    custom = sorted(r for r in matched if r not in (ADMIN, USER, NONE))
    mapped = next((r for r in (ADMIN, *custom, USER, NONE) if r in matched), None)
    if current_role is None:
        return mapped or default
    if section.get("sync_role_on_login", True) and mappings:
        return mapped or default
    return current_role


Renamed = Callable[[str, str], None]  # (nombre anterior, nombre nuevo): lo que fuera de core depende del nombre


def rename_account(conn: Connection, cfg: dict, user, username: str, *, ip: str | None = None,
                   on_rename: Renamed | None = None):
    """Cambia el nombre de una cuenta de un proveedor (la relación es origen + identificador externo, así que el
    nombre puede cambiar: p. ej. el UPN en Entra ID). La carpeta personal se mueve o se conserva
    (:func:`storage.home_after_rename`); ``on_rename`` actualiza lo demás que use el nombre (carpetas
    compartidas). Si el nombre nuevo ya es de otra cuenta, no se cambia."""
    old = user["username"]
    other = people.get_by_username(conn, username)
    if other is not None and other["id"] != user["id"]:
        _log.warning("Account %s cannot be renamed to %s: the name is taken", old, username)
        audit.log(conn, "user_rename_failed", username=old, ip=ip, detail=f"{old} -> {username}: taken")
        return user
    if folder_owner(conn, username, user["id"]) is not None:
        _log.warning("Account %s cannot be renamed to %s: it would share another account's folder", old, username)
        audit.log(conn, "user_rename_failed", username=old, ip=ip, detail=f"{old} -> {username}: folder")
        return user
    fields, home = storage.home_after_rename(user, username, cfg)
    people.rename(conn, user["id"], username)
    if fields:
        people.update(conn, user["id"], **fields)
    audit.log(conn, "user_renamed", username=username, ip=ip,
              detail=f"{old} -> {username}" + (f"; home {home}" if home else ""))
    if on_rename is not None:
        on_rename(old, username)
    return people.get_by_id(conn, user["id"])


def login_sso(conn: Connection, cfg: dict, key: str, identity: Identity, ip: str | None = None,
              on_rename: Renamed | None = None, reenable: bool = True):
    """Usuario de un método SSO a partir de la identidad que devuelve su proveedor (creándolo si procede).

    La cuenta se busca por origen + identificador externo: si el proveedor trae otro nombre (UPN cambiado), se
    renombra (:func:`rename_account`). Una cuenta que desactivó el directorio se reactiva al entrar (el proveedor
    la ha dejado entrar), salvo con ``reenable=False``: una identidad que puede ser de antes de que se desactivara
    (el token de Microsoft que trae una aplicación de escritorio). Opciones comunes de los métodos SSO (en ``auth.<método>``): ``auto_provision``,
    ``default_role``, ``role_mappings`` y ``sync_role_on_login``.
    """
    section = providers.get(key).section(cfg)
    username = identity.username
    groups = identity.groups or []
    user = people.get_by_external(conn, key, identity.external_id)
    if user is None:
        existing = people.get_by_username(conn, username)
        if existing is not None and existing["source"] == key and not existing["external_id"]                 and identity.links_by_name:
            # Cuenta dada de alta previamente por un admin: se vincula en el primer login (si el proveedor responde del
            # nombre: con Entra ID multi-tenant, otra organización podría traer el mismo)
            people.update(conn, existing["id"], external_id=identity.external_id)
            user = people.get_by_id(conn, existing["id"])
            audit.log(conn, "user_linked", username=username, ip=ip, detail=key)
        elif existing is not None:
            # Nunca vincular automáticamente con una cuenta de otro origen con el mismo nombre
            raise AccountError(_("An account with that name already exists. Contact the administrator."),
                               "conflict")
        elif not section.get("auto_provision", True):
            raise AccountError(_("Your account is not registered in the application. Contact the administrator."),
                               "not_provisioned")
        else:
            check_folder(conn, username, code="conflict")
            uid = people.create(conn, username=username, source=key, external_id=identity.external_id,
                               role=resolve_role(section, groups, fallback=default_role(cfg)), display_name=identity.display_name,
                               email=identity.email)
            user = people.get_by_id(conn, uid)
            audit.log(conn, "user_provisioned", username=username, ip=ip, detail=f"{key}:{user['role']}")

    if reenable and not user["enabled"] and user["disabled_reason"] == people.DIRECTORY:
        people.update(conn, user["id"], enabled=True, disabled_reason=None)
        audit.log(conn, "user_enabled", username=user["username"], ip=ip, detail=f"{key}:signin")
        user = people.get_by_id(conn, user["id"])
    if not user["enabled"]:
        raise AccountError(_("Your account is disabled."), "disabled")
    if username != user["username"]:
        user = rename_account(conn, cfg, user, username, ip=ip, on_rename=on_rename)
    if identity.groups is None:  # no se pudieron leer: se conservan los de antes
        groups = sorted(group_core.split(user["external_groups"]))

    fields = {}
    if identity.display_name:
        fields["display_name"] = identity.display_name
    if identity.email and profile_from_provider(key):
        fields["email"] = identity.email
    role = resolve_role(section, groups, user["role"], fallback=default_role(cfg))
    if role != user["role"]:
        fields["role"] = role
        audit.log(conn, "role_changed", username=username, ip=ip, detail=f"{user['role']}->{role} ({key})")
    people.touch_login(conn, user["id"], **fields)
    if identity.granted_scopes is not None:
        signin_state.record_signin_scopes(conn, key, identity.granted_scopes, claims=["sid"] if identity.session_id else [])
    # Lo que mandó (su pestaña Diagnóstico), solo si su proveedor lo guarda: apagado de serie, nada de nadie
    signin_state.remember_seen(conn, cfg, key, username, identity)
    if identity.groups is not None:
        group_core.sync_external(conn, user["id"], key, groups)
        refresh_group_details(conn, cfg, key, groups)
    return people.get_by_id(conn, user["id"])


def refresh_group_details(conn: Connection, cfg: dict, key: str, refs) -> list[str]:
    """Nombre y descripción de los grupos ya dados de alta, desde el directorio del método (si tiene)."""
    m = providers.get(key)
    found = m.directory(m.section(cfg)) if m is not None else None
    if found is None or not found.configured():
        return []
    registered = {g["external_id"] for g in group_core.repo.list_all(conn, source=key) if g["external_id"]}
    wanted = sorted(registered.intersection(refs)) if refs is not None else sorted(registered)
    if not wanted:
        return []
    try:
        details = found.details(wanted)
    except Exception:  # noqa: BLE001 (leer el directorio nunca impide entrar)
        _log.exception("Group details could not be read from %s", key)
        return []
    return group_core.refresh_details(conn, key, details)


def login_detail(method: str, identity: Identity) -> str:
    """El detalle de ``login`` de una entrada por SSO: el método y, si el proveedor dice si pidió la verificación en
    dos pasos, ``+mfa`` o ``+no-mfa`` (``oidc-contoso+mfa``). Lo lee *Seguridad → Inicio de sesión* (``auth_page``)."""
    return method + {True: "+mfa", False: "+no-mfa"}.get(identity.two_step, "")


def complete_sso(conn: Connection, cfg: dict, key: str, flow: dict, args: dict, ip: str | None = None,
                 on_rename: Renamed | None = None) -> tuple:
    """Valida la vuelta del proveedor y entra: (usuario, identidad). :class:`AccountError` si no puede entrar."""
    m = providers.get(key)
    try:
        identity = m.complete(m.section(cfg), flow, args)
    except AuthDenied as exc:
        raise AccountError(exc.message, exc.code) from exc
    return login_sso(conn, cfg, key, identity, ip=ip, on_rename=on_rename), identity


def try_sso(conn: Connection, cfg: dict, key: str, flow: dict, args: dict) -> dict:
    """*Probar SSO* (Seguridad → Inicio de sesión): la vuelta de una entrada de prueba con el proveedor ``key``
    (empezada por un administrador; también apagado, para probarlo antes de encenderlo), comprobada como al entrar
    (:meth:`AuthMethod.complete`) y lo que haría :func:`login_sso` con esa persona, **sin efectos**: no crea ni
    vincula ni renombra la cuenta, no toca sus grupos ni su rol, no guarda lo que mandó, no abre sesión.

    Devuelve ``ok`` (entraría), ``reason`` si no (``error`` —``message``: el código del fallo: la firma, el emisor…—,
    el de :class:`AuthDenied` —``message``: su texto—, ``conflict``, ``not_provisioned``, ``disabled``),
    ``method``/``label``, ``off`` (está apagado: hoy no entraría), lo que mandó (``username``, ``display_name``,
    ``email``, ``external_id``, ``groups`` —``groups_unknown``: no se pudieron leer, se quedan los de la cuenta—,
    ``two_step`` —si el proveedor pidió la verificación en dos pasos: True/False/None—, ``seen``) y lo que haría:
    ``exists``, ``creates``, ``linked`` (una cuenta dada de alta a mano que se vincularía), ``renamed`` (su nombre de
    antes, si el proveedor trae otro), ``reenables`` (la desactivó el directorio: entrar la reactiva), ``other`` (con
    ``conflict``: de qué forma es la cuenta con ese nombre), ``role``, ``role_from`` y ``role_group`` (como
    :func:`password_role`), ``uses`` (para qué se usa cada cosa de ``seen``: :meth:`AuthMethod.seen_uses`),
    ``group_rows`` (:func:`_group_rows`) y ``changes`` (:func:`_changes`)."""
    m = providers.get(key)
    out = {"ok": False, "reason": "", "message": "", "method": key, "label": str(m.label) if m else key,
           "off": bool(m) and not m.enabled(cfg), "username": "", "display_name": "", "email": "", "external_id": "",
           "groups": [], "groups_unknown": False, "two_step": None, "seen": None, "exists": False, "creates": False,
           "linked": False, "renamed": "", "reenables": False, "other": "", "role": None, "role_from": "",
           "role_group": "", "uses": {}, "group_rows": [], "changes": []}
    if m is None or not m.sso:
        out.update(reason="error", message="not_sso")
        return out
    section = m.section(cfg)
    try:
        identity = m.complete(section, flow, args)
    except AuthDenied as exc:
        out.update(reason=exc.code, message=exc.message)
        return out
    except SSOError as exc:
        out.update(reason="error", message=exc.code)
        return out
    out.update(username=identity.username, display_name=identity.display_name or "", email=identity.email or "",
               external_id=identity.external_id or "", groups=list(identity.groups or []),
               groups_unknown=identity.groups is None, two_step=identity.two_step, seen=identity.seen)
    out["uses"] = m.seen_uses(section, identity.seen or {})
    out["group_rows"] = _group_rows(conn, key, section, out["groups"])     # también si no entraría
    user = people.get_by_external(conn, key, identity.external_id)
    if user is None:
        existing = people.get_by_username(conn, identity.username)
        if existing is not None and existing["source"] == key and not existing["external_id"]                 and identity.links_by_name:
            user, out["linked"] = existing, True
        elif existing is not None:
            other = providers.get(existing["source"])
            out.update(reason="conflict", exists=True, other=str(other.label) if other else existing["source"])
            return out
        elif not section.get("auto_provision", True):
            out["reason"] = "not_provisioned"
            return out
        else:
            try:
                check_folder(conn, identity.username, code="conflict")
            except AccountError as exc:
                out.update(reason="conflict", message=exc.message)
                return out
            out["creates"] = True
    if user is not None:
        out["exists"] = True
        if not user["enabled"]:
            if user["disabled_reason"] != people.DIRECTORY:
                out["reason"] = "disabled"
                return out
            out["reenables"] = True
        if identity.username != user["username"]:
            out["renamed"] = user["username"]
        if identity.groups is None:                 # no se pudieron leer: se quedan los de la cuenta
            out["groups"] = sorted(group_core.split(user["external_groups"]))
    probe = dataclasses.replace(identity, groups=out["groups"])
    out["role"], out["role_from"], out["role_group"] = password_role(cfg, m, probe, user)
    out["group_rows"] = _group_rows(conn, key, section, out["groups"])
    out["changes"] = _changes(key, out, identity, user)
    out["ok"] = True
    return out


def _group_rows(conn: Connection, key: str, section: dict, groups: list[str]) -> list[dict]:
    """Los grupos que trajo el proveedor, para *Probar SSO*: ``{ref, label}`` (su nombre si está dado de alta en
    StorageWeb, si no vacío), ``role`` (el que le da ``role_mappings``) y ``allowed`` (está en ``allowed_groups``)."""
    labels = {str(g["external_id"]).lower(): g["label"] for g in group_core.repo.list_all(conn, source=key)
              if g["external_id"]}
    roles = {str(k).strip().lower(): v for k, v in (section.get("role_mappings") or {}).items()}
    allowed = {str(g).strip().lower() for g in section.get("allowed_groups") or []}
    rows = [{"ref": g, "label": labels.get(str(g).lower(), ""), "role": roles.get(str(g).lower(), ""),
             "allowed": str(g).lower() in allowed} for g in groups]
    # Primero los que dan algo (un rol, la entrada) o están dados de alta; luego los demás
    return sorted(rows, key=lambda r: (not (r["role"] or r["allowed"]), not r["label"], str(r["ref"]).lower()))


def _changes(key: str, out: dict, identity: Identity, user) -> list[dict]:
    """Lo que cambiaría en la cuenta al entrar de verdad (como :func:`login_sso`): ``{what, old, new}`` con ``what``
    ``created``, ``linked``, ``renamed``, ``reenabled``, ``role``, ``email`` o ``name``."""
    found = []
    if out["creates"]:
        return [{"what": "created", "old": "", "new": identity.username}]
    if out["linked"]:
        found.append({"what": "linked", "old": "", "new": ""})
    if out["renamed"]:
        found.append({"what": "renamed", "old": out["renamed"], "new": identity.username})
    if out["reenables"]:
        found.append({"what": "reenabled", "old": "", "new": ""})
    if user is not None and out["role"] and out["role"] != user["role"]:
        found.append({"what": "role", "old": user["role"], "new": out["role"]})
    if user is not None and identity.email and profile_from_provider(key) and identity.email != (user["email"] or ""):
        found.append({"what": "email", "old": user["email"] or "", "new": identity.email})
    if user is not None and identity.display_name and identity.display_name != (user["display_name"] or ""):
        found.append({"what": "name", "old": user["display_name"] or "", "new": identity.display_name})
    return found


# --------------------------------------------------------------------------- gestión (admin)

def _check_role(conn: Connection, role: str) -> None:
    """Uno de serie (admin, user) o uno propio que exista (core/roles.py)."""
    if role not in ROLES and not role_core.exists(conn, str(role or "")):
        raise AccountError(_("Invalid role: %(role)s", role=role))


def _guard_last_admin(conn: Connection, user, new_role: str, new_enabled: bool) -> None:
    losing_admin = user["role"] == ADMIN and (new_role != ADMIN or not new_enabled)
    if losing_admin and group_core.is_last_admin(conn, user):
        raise AccountError(str(group_core.LAST_ADMIN))


def _hash(password: str | None, username: str, rules: dict | None) -> str:
    """El hash de la contraseña nueva, que tiene que cumplir las reglas (``local.rules``); si no, :class:`AccountError`
    con el motivo."""
    try:
        return hash_password(password or "", username=username, **(rules or {}))
    except ValueError as exc:
        raise AccountError(str(exc)) from exc


def create_account(conn: Connection, *, username: str, source: str, role: str = USER, password: str | None = None,
                   display_name: str | None = None, email: str | None = None,
                   groups: list[str] | None = None, home_path: str | None = None,
                   enabled: bool = True, password_rules: dict | None = None, cfg: dict | None = None) -> int:
    """Da de alta una cuenta. ``password_rules``: las de los ajustes (``local.rules(cfg)``); sin ellas, las de serie.
    ``cfg`` (los ajustes efectivos): la carpeta personal propia tiene que estar en las carpetas permitidas."""
    username = (username or "").strip()
    m = providers.get(source)
    if m is None:
        raise AccountError(_("Invalid source: %(source)s", source=source))
    if m.lowercase_usernames:
        username = username.lower()
    if not USERNAME_RE.match(username):
        raise AccountError(_("Invalid user name (letters, digits and . _ @ + -, not ending in a dot)."))
    _check_role(conn, role)
    check_home_path(cfg, home_path)
    if people.get_by_username(conn, username) is not None:
        raise AccountError(_("A user with that name already exists."))
    check_folder(conn, username)
    password_hash = None
    if m.stores_password:
        password_hash = _hash(password, username, password_rules)
    uid = people.create(conn, username=username, source=source, role=role, password_hash=password_hash,
                       display_name=display_name or None, email=email or None,
                       home_path=home_path or None, enabled=enabled)
    if groups:
        _set_groups(conn, uid, groups)
    return uid


def _set_groups(conn: Connection, user_id: int, groups: list[str]) -> None:
    try:
        group_core.set_manual_groups(conn, user_id, groups)
    except group_core.GroupError as exc:
        raise AccountError(exc.message) from exc


def folder_owner(conn: Connection, username: str, exclude_id: int | None = None):
    """La cuenta (otra que ``exclude_id``) cuya carpeta personal de la plantilla (``{username}`` saneado) sería la
    misma que la de ``username``, o ``None``. Al sanear se cambia lo que no vale en un nombre de carpeta por ``_`` y
    se quitan los puntos de los extremos, así que dos nombres distintos pueden dar la misma («a+b» y «a_b»): esa
    cuenta vería y cambiaría los archivos de la otra. Se mira con todas, también con las que tienen ruta propia (se
    la pueden quitar)."""
    try:
        mine = safe_username_for_path(username)
    except ValueError:
        return None
    for row in people.names(conn):
        if row["id"] == exclude_id:
            continue
        try:
            if safe_username_for_path(row["username"]) == mine:
                return row
        except ValueError:
            continue
    return None


def check_folder(conn: Connection, username: str, exclude_id: int | None = None, code: str = "error") -> None:
    """:class:`AccountError` si ``username`` compartiría la carpeta personal de otra cuenta (:func:`folder_owner`)."""
    other = folder_owner(conn, username, exclude_id)
    if other is not None:
        raise AccountError(_("The user name «%(name)s» would have the same personal folder as «%(other)s».",
                             name=username, other=other["username"]), code)


KEEP = object()  # parámetro que no se cambia


def check_home_path(cfg: dict | None, home_path: str | None) -> None:
    """Una carpeta personal propia en el disco del servidor (sin ``storage.home_location``) tiene que estar dentro
    de ``storage.allowed_folders``, si hay; una ruta de red, siempre dentro de una de ellas. Sin ``cfg``, nada."""
    if not cfg or not home_path or cfg["storage"].get("home_location"):
        return
    allowed = cfg["storage"].get("allowed_folders") or []
    if not server_paths.permitted(home_path, allowed) and server_paths.network_path(home_path):
        raise AccountError(_("The personal folder %(path)s is a network path: it is only accepted inside an allowed "
                             "server folder (System → Server folders).", path=home_path))
    if not server_paths.permitted(home_path, allowed):
        raise AccountError(_("The personal folder %(path)s is outside the allowed server folders: %(allowed)s.",
                             path=home_path, allowed=", ".join(allowed)))


def update_account(conn: Connection, user, actor, *, role: str, enabled: bool, display_name: str | None,
                   email: str | None, home_path: str | None, groups: list[str] | None = None,
                   quota_mb=KEEP, cfg: dict | None = None) -> None:
    """Edita la cuenta. ``groups`` (si se pasa) son sus grupos manuales; los sincronizados no cambian. El nombre y
    el email de las cuentas cuyo proveedor los pone (Entra ID) no se tocan."""
    _check_role(conn, role)
    if user["id"] == actor["id"]:
        if role != ADMIN:
            raise AccountError(str(group_core.NOT_YOURSELF))
        if not enabled:
            raise AccountError(_("You cannot disable your own account."))
    if (home_path or None) != user["home_path"]:
        check_home_path(cfg, home_path)     # la que ya tenía no se vuelve a mirar: se puede editar lo demás
    fields = {"role": role, "enabled": enabled, "home_path": home_path or None}
    if bool(enabled) != bool(user["enabled"]):
        fields["disabled_reason"] = None  # lo decide un admin: el directorio ya no la reactiva sola
    if not profile_from_provider(user["source"]):
        fields.update(display_name=display_name or None, email=email or None)
    if quota_mb is not KEEP:  # None = la de por defecto; 0 = sin cuota
        if quota_mb is not None and (not isinstance(quota_mb, int) or quota_mb < 0):
            raise AccountError(_("The quota must be a whole number of MB (0 = no quota; empty = the default one)."))
        fields["quota_mb"] = quota_mb
    with write_lock(conn):          # comprobar que queda otro administrador y guardar, sin nadie entre medias
        _guard_last_admin(conn, user, role, enabled)
        people.update(conn, user["id"], **fields)
    if groups is not None:
        _set_groups(conn, user["id"], groups)
    if not enabled:
        sessions.delete_for_user(conn, user["id"])  # fuera las sesiones abiertas


def set_password(conn: Connection, user, actor, password: str, *, password_rules: dict | None = None) -> int:
    """Pone una contraseña nueva a OTRA cuenta que la guarda aquí (un administrador a otra persona) y cierra todas sus
    sesiones abiertas. Devuelve cuántas cerró.

    Las reglas están aquí y no en la página: el botón desactivado de la lista es solo una pista, y una petición
    hecha a mano llega igual. La propia se cambia en Mi perfil, que pide la actual (si no, una sesión olvidada
    abierta bastaría para quedarse con la cuenta)."""
    if actor is not None and user["id"] == actor["id"]:
        raise AccountError(_("Change your own password in My profile, with the current one."))
    m = providers.get(user["source"])
    if m is None or not m.stores_password:
        raise AccountError(_("Only local users have a password that can be changed."))
    people.update(conn, user["id"], password_hash=_hash(password, user["username"], password_rules))
    return sessions.delete_for_user(conn, user["id"])


def set_role(conn: Connection, user, actor, role: str) -> None:
    """Cambia solo el rol (acciones en bloque, edición rápida y la CLI). ``actor=None`` es la CLI: la vía de
    rescate, sin las comprobaciones de la propia cuenta ni la del último administrador (igual en las siguientes)."""
    _check_role(conn, role)
    if actor is not None:
        if user["id"] == actor["id"] and role != ADMIN:
            raise AccountError(str(group_core.NOT_YOURSELF))
        with write_lock(conn):
            _guard_last_admin(conn, user, role, bool(user["enabled"]))
            people.update(conn, user["id"], role=role)
        return
    people.update(conn, user["id"], role=role)


def set_enabled(conn: Connection, user, actor, enabled: bool) -> None:
    """Activa o desactiva una cuenta de cualquier origen.

    Desactivar bloquea el acceso aunque la identidad siga siendo válida en Entra ID o en el
    sistema, y cierra la sesión abierta en su siguiente petición. Para bloquear a un usuario de
    SSO hay que desactivarlo: si se elimina y ``auto_provision`` está activo, se crea de nuevo.
    """
    if actor is not None:
        if user["id"] == actor["id"] and not enabled:
            raise AccountError(_("You cannot disable your own account."))
    with write_lock(conn):
        if actor is not None:
            _guard_last_admin(conn, user, user["role"], enabled)
        people.update(conn, user["id"], enabled=enabled, disabled_reason=None)
    if not enabled:
        sessions.delete_for_user(conn, user["id"])
        uploads.discard_for_user(conn, user["id"])   # sus subidas a medias: ya no puede seguirlas


def delete_account(conn: Connection, user, actor) -> None:
    if actor is not None:
        if user["id"] == actor["id"]:
            raise AccountError(_("You cannot delete your own account."))
        with write_lock(conn):
            # Desactivada a la vez que se comprueba: desde ya no cuenta como administradora (la eliminación de
            # abajo hace antes otras escrituras)
            _guard_last_admin(conn, user, USER, False)
            people.update(conn, user["id"], enabled=False)
    uploads.discard_for_user(conn, user["id"])
    people.delete(conn, user["id"])
