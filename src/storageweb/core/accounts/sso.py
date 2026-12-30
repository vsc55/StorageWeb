"""Entrar con un proveedor (OpenID Connect, Entra ID, SAML): la cuenta por su origen e id externo (un nombre nuevo la
renombra), su rol (``resolve_role``: grupos y App Roles; ``apply_role``), sus grupos sincronizados y lo que se apunta;
y la entrada de prueba (``test_sso``, *Probar SSO*).
"""
from __future__ import annotations

import dataclasses

from ...db.types import Connection
from ... import providers
from ...i18n import _
from ...providers import AuthDenied, Identity, SSOError
from .. import audit, one_time, people, storage
from .. import groups as group_core
from ..audit.details import detail_of
from ..permissions import default_role
from . import blocks, login_state
from .common import AccountError, _log
from .manage import check_folder, folder_owner
from .auth_methods import profile_from_provider
from .roles import _group_rows, apply_role, resolve_role, sign_in_role


def rename_account(conn: Connection, cfg: dict, user, username: str, *, ip: str | None = None):
    """Cambia el nombre de una cuenta de un proveedor (la relación es origen + identificador externo, así que el
    nombre puede cambiar: p. ej. el UPN en Entra ID). La carpeta personal se mueve o se conserva
    (:func:`storage.home_after_rename`). Lo demás que la nombra va por su uid (los accesos de las carpetas
    compartidas, ADR 0024): no hay que tocarlo. Si el nombre nuevo ya es de otra cuenta, no se cambia."""
    old = user["username"]
    other = people.get_by_username(conn, username)
    if other is not None and other["id"] != user["id"]:
        _log.warning("Account %s cannot be renamed to %s: the name is taken", old, username)
        audit.log(conn, "user_rename_failed", username=old, ip=ip, detail=detail_of(from_=old, to=username, reason="taken"))
        return user
    if folder_owner(conn, username, user["id"]) is not None:
        _log.warning("Account %s cannot be renamed to %s: it would share another account's folder", old, username)
        audit.log(conn, "user_rename_failed", username=old, ip=ip, detail=detail_of(from_=old, to=username, reason="folder"))
        return user
    fields, home = storage.home_after_rename(user, username, cfg)
    people.rename(conn, user["id"], username)
    if fields:
        people.update(conn, user["id"], **fields)
    audit.log(conn, "user_renamed", username=username, ip=ip,
              detail=detail_of(from_=old, to=username, home=home))
    return people.get_by_id(conn, user["id"])


def login_sso(conn: Connection, cfg: dict, method: str, identity: Identity, ip: str | None = None,
              reenable: bool = True):
    """Usuario de un método SSO a partir de la identidad que devuelve su proveedor (creándolo si procede).

    La cuenta se busca por origen + identificador externo: si el proveedor trae otro nombre (UPN cambiado), se
    renombra (:func:`rename_account`). Una cuenta que desactivó el directorio se reactiva al entrar (el proveedor
    la ha dejado entrar), salvo con ``reenable=False``: una identidad que puede ser de antes de que se desactivara
    (el token de Microsoft que trae una aplicación de escritorio). Opciones comunes de los métodos SSO (en ``auth.<método>``): ``auto_provision``,
    ``default_role``, ``role_mappings`` y ``sync_role_on_login``.
    """
    section = providers.get(method).section(cfg)
    username = identity.username
    groups = identity.groups or []
    user = people.get_by_external(conn, method, identity.external_id)
    if user is None:
        existing = people.get_by_username(conn, username)
        if existing is not None and existing["source"] == method and not existing["external_id"]                 and identity.links_by_name:
            # Cuenta dada de alta previamente por un admin: se vincula en el primer login (si el proveedor responde del
            # nombre: con Entra ID multi-tenant, otra organización podría traer el mismo)
            people.update(conn, existing["id"], external_id=identity.external_id)
            user = people.get_by_id(conn, existing["id"])
            audit.log(conn, "user_linked", username=username, ip=ip, detail=detail_of(source=method))
        elif existing is not None:
            # Nunca vincular automáticamente con una cuenta de otro origen con el mismo nombre
            raise AccountError(_("An account with that name already exists. Contact the administrator."),
                               "conflict")
        elif not section.get("auto_provision", True):
            raise AccountError(_("Your account is not registered in the application. Contact the administrator."),
                               "not_provisioned")
        else:
            check_folder(conn, username, code="conflict")
            uid = people.create(conn, username=username, source=method, external_id=identity.external_id,
                               role=resolve_role(section, groups, fallback=default_role(cfg)), display_name=identity.display_name,
                               email=identity.email)
            user = people.get_by_id(conn, uid)
            audit.log(conn, "user_provisioned", username=username, ip=ip, detail=detail_of(source=method, role=user["role"]))

    if reenable and not user["enabled"] and user["disabled_reason"] == people.DIRECTORY:
        people.update(conn, user["id"], enabled=True, disabled_reason=None)
        audit.log(conn, "user_enabled", username=user["username"], ip=ip,
                  detail=detail_of(source=method, reason="login"))
        user = people.get_by_id(conn, user["id"])
    user = blocks.lift_if_due(conn, user)
    if not user["enabled"]:
        raise AccountError(blocks.message(user) if blocks.is_blocked(user) else _("Your account is disabled."), "disabled")
    if username != user["username"]:
        user = rename_account(conn, cfg, user, username, ip=ip)
    if identity.groups is None:  # no se pudieron leer: se conservan los de antes
        groups = sorted(group_core.split(user["external_groups"]))

    fields = {}
    if identity.display_name:
        fields["display_name"] = identity.display_name
    if identity.email and profile_from_provider(method):
        fields["email"] = identity.email
    role = resolve_role(section, groups, user["role"], fallback=default_role(cfg))
    apply_role(conn, user, role, method, ip=ip)
    people.touch_login(conn, user["id"], **fields)
    if identity.granted_scopes is not None:
        login_state.record_login_scopes(conn, method, identity.granted_scopes, claims=["sid"] if identity.provider_sid else [])
    # Lo que mandó (su pestaña Diagnóstico), solo si su proveedor lo guarda: apagado de serie, nada de nadie
    login_state.remember_seen(conn, cfg, method, username, identity)
    if identity.groups is not None:
        group_core.sync_external(conn, user["id"], method, groups)
        refresh_group_details(conn, cfg, method, groups)
    return people.get_by_id(conn, user["id"])


def refresh_group_details(conn: Connection, cfg: dict, method: str, refs) -> list[str]:
    """Nombre y descripción de los grupos ya dados de alta, desde el directorio del método (si tiene)."""
    m = providers.get(method)
    found = m.directory(m.section(cfg)) if m is not None else None
    if found is None or not found.configured():
        return []
    registered = {g["external_id"] for g in group_core.list_all(conn, source=method) if g["external_id"]}
    wanted = sorted(registered.intersection(refs)) if refs is not None else sorted(registered)
    if not wanted:
        return []
    try:
        details = found.details(wanted)
    except Exception:  # noqa: BLE001 (leer el directorio nunca impide entrar)
        _log.exception("Group details could not be read from %s", method)
        return []
    return group_core.refresh_details(conn, method, details)


def login_detail(method: str, identity: Identity) -> str:
    """El detalle de ``login`` de una entrada por SSO: ``method=`` y, si el proveedor dice si pidió la verificación en
    dos pasos, ``mfa=yes`` o ``mfa=no``. Lo lee *Seguridad → Inicio de sesión* (``auth_page``)."""
    return detail_of(method=method, mfa=identity.mfa)


# Las respuestas de un proveedor ya usadas (SAML: el ID de cada aserción)
USED_ANSWER = one_time.Kind("sso_answer", 600)


def _complete(conn: Connection, m, section: dict, flow: dict, args: dict):
    """La vuelta del proveedor, comprobada, que ya no se podrá repetir."""
    identity = m.complete(section, flow, args)
    once = identity.once
    if once is not None and not one_time.first_use(conn, USED_ANSWER, f"{m.key}|{once.name}", issued_ts=once.issued_ts,
                                                   until_ts=once.until_ts):
        raise SSOError("replay", "this answer was already used")
    return identity


def complete_sso(conn: Connection, cfg: dict, method: str, flow: dict, args: dict, ip: str | None = None) -> tuple:
    """Valida la vuelta del proveedor y entra: (usuario, identidad). :class:`AccountError` si no puede entrar."""
    m = providers.get(method)
    try:
        identity = _complete(conn, m, m.section(cfg), flow, args)
    except AuthDenied as exc:
        raise AccountError(exc.message, exc.code) from exc
    return login_sso(conn, cfg, method, identity, ip=ip), identity


def test_sso(conn: Connection, cfg: dict, method: str, flow: dict, args: dict) -> dict:
    """*Probar SSO* (Seguridad → Inicio de sesión): la vuelta de una entrada de prueba con el proveedor ``method``
    (empezada por un administrador; también apagado, para probarlo antes de encenderlo), comprobada como al entrar
    (:meth:`AuthMethod.complete`) y lo que haría :func:`login_sso` con esa persona, **sin efectos**: no crea ni
    vincula ni renombra la cuenta, no toca sus grupos ni su rol, no guarda lo que mandó, no abre sesión.

    Devuelve ``ok`` (entraría), ``reason`` si no (``error`` —``message``: el código del fallo: la firma, el emisor…—,
    el de :class:`AuthDenied` —``message``: su texto—, ``conflict``, ``not_provisioned``, ``disabled``),
    ``method``/``label``, ``off`` (está apagado: hoy no entraría), lo que mandó (``username``, ``display_name``,
    ``email``, ``external_id``, ``groups`` —``groups_unknown``: no se pudieron leer, se quedan los de la cuenta—,
    ``mfa`` —si el proveedor pidió la verificación en dos pasos: True/False/None—, ``seen``) y lo que haría:
    ``exists``, ``creates``, ``linked`` (una cuenta dada de alta a mano que se vincularía), ``renamed`` (su nombre de
    antes, si el proveedor trae otro), ``reenables`` (la desactivó el directorio: entrar la reactiva), ``other`` (con
    ``conflict``: de qué forma es la cuenta con ese nombre), ``role``, ``role_from`` y ``role_group`` (como
    :func:`password_role`), ``uses`` (para qué se usa cada cosa de ``seen``: :meth:`AuthMethod.seen_uses`),
    ``group_rows`` (:func:`_group_rows`) y ``changes`` (:func:`_changes`)."""
    m = providers.get(method)
    out = {"ok": False, "reason": "", "message": "", "method": method, "label": str(m.label) if m else method,
           "off": bool(m) and not m.enabled(cfg), "username": "", "display_name": "", "email": "", "external_id": "",
           "groups": [], "groups_unknown": False, "mfa": None, "seen": None, "exists": False, "creates": False,
           "linked": False, "renamed_from": "", "reenables": False, "other": "", "role": None, "role_from": "",
           "role_group": "", "uses": {}, "group_rows": [], "changes": []}
    if m is None or not m.sso:
        out.update(reason="error", message="not_sso")
        return out
    section = m.section(cfg)
    try:
        identity = _complete(conn, m, section, flow, args)
    except AuthDenied as exc:
        out.update(reason=exc.code, message=exc.message)
        return out
    except SSOError as exc:
        out.update(reason="error", message=exc.code)
        return out
    out.update(username=identity.username, display_name=identity.display_name or "", email=identity.email or "",
               external_id=identity.external_id or "", groups=list(identity.groups or []),
               groups_unknown=identity.groups is None, mfa=identity.mfa, seen=identity.seen)
    out["uses"] = m.seen_uses(section, identity.seen or {})
    out["group_rows"] = _group_rows(conn, method, section, out["groups"])     # también si no entraría
    user = people.get_by_external(conn, method, identity.external_id)
    if user is None:
        existing = people.get_by_username(conn, identity.username)
        if existing is not None and existing["source"] == method and not existing["external_id"]                 and identity.links_by_name:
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
            out["renamed_from"] = user["username"]
        if identity.groups is None:                 # no se pudieron leer: se quedan los de la cuenta
            out["groups"] = sorted(group_core.split(user["external_groups"]))
    probe = dataclasses.replace(identity, groups=out["groups"])
    out["role"], out["role_from"], out["role_group"] = sign_in_role(conn, cfg, m, probe, user)
    out["group_rows"] = _group_rows(conn, method, section, out["groups"])
    out["changes"] = _changes(method, out, identity, user)
    out["ok"] = True
    return out


def _changes(method: str, out: dict, identity: Identity, user) -> list[dict]:
    """Lo que cambiaría en la cuenta al entrar de verdad (como :func:`login_sso`): ``{what, old, new}`` con ``what``
    ``created``, ``linked``, ``renamed``, ``reenabled``, ``role``, ``email`` o ``name``."""
    found = []
    if out["creates"]:
        return [{"what": "created", "old": "", "new": identity.username}]
    if out["linked"]:
        found.append({"what": "linked", "old": "", "new": ""})
    if out["renamed_from"]:
        found.append({"what": "renamed", "old": out["renamed_from"], "new": identity.username})
    if out["reenables"]:
        found.append({"what": "reenabled", "old": "", "new": ""})
    if user is not None and out["role"] and out["role"] != user["role"]:
        found.append({"what": "role", "old": user["role"], "new": out["role"]})
    if user is not None and identity.email and profile_from_provider(method) and identity.email != (user["email"] or ""):
        found.append({"what": "email", "old": user["email"] or "", "new": identity.email})
    if user is not None and identity.display_name and identity.display_name != (user["display_name"] or ""):
        found.append({"what": "name", "old": user["display_name"] or "", "new": identity.display_name})
    return found
