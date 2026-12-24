"""Entrar con usuario y contraseña: se prueba cada método con contraseña (local, PAM, LDAP…) en el orden de
``security.login_order``; la cuenta, su rol y su nombre según lo que diga el método (``Identity``).
"""
from __future__ import annotations

from sqlite3 import Connection

from ... import providers
from ...i18n import _
from ...providers import AuthMethod
from ...providers.local import burn_time
from .. import audit, mfa, people
from .. import groups as group_core
from ..audit.details import detail_of
from . import blocks, login_state
from .common import AccountError
from .manage import check_folder
from .roles import _group_rows, password_role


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
    user = blocks.lift_if_due(conn, user)
    if not user["enabled"]:
        # La contraseña es buena: quien la escribe es esa persona, así que se le dice por qué no entra (bloqueada: hasta
        # cuándo y por qué)
        raise AccountError(blocks.message(user) if blocks.is_blocked(user) else _("Your account is disabled."), "disabled")
    role = password_role(cfg, used, identity, user)[0]
    if role != user["role"]:
        audit.log(conn, "role_changed", username=user["username"],
                  detail=detail_of(from_=user["role"], to=role, method=used.key))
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
    login_state.remember_seen(conn, cfg, used.key, user["username"], identity)
    return people.get_by_id(conn, user["id"])


def test_password(conn: Connection, cfg: dict, username: str, password: str, method: str = "") -> dict:
    """*Probar una cuenta* (Seguridad → Inicio de sesión): el mismo camino que :func:`authenticate_password` —el
    método de la cuenta si existe; si no, en su orden, los encendidos que crean cuentas al entrar— o, con ``method``,
    solo ese (aunque esté apagado: se puede probar antes de encenderlo). **Sin efectos**: no crea la cuenta, no apunta
    la entrada, no toca sus grupos ni su rol, no abre sesión.

    Devuelve ``ok`` (entraría), ``reason`` si no (el de ``AuthMethod.check_password`` o ``disabled``, ``sso_only``,
    ``method_off``, ``nobody_creates``, ``not_testable``), ``method``/``label`` (con cuál), ``steps`` (cómo lo decidió:
    ``{"method", "label", "result"}`` con ``ok``, el motivo, ``off`` o ``no_provision``), ``exists``, ``creates``,
    ``role`` y de dónde (``role_from``: ``groups`` —por ``role_group``—, ``default``, ``account``, ``method``; ver
    :func:`password_role`), ``groups``, ``mfa`` (``asks``: la
    tiene; ``enroll``: se la haría poner; ``none``: no se la pediría), ``off`` (con ``method``: vale pero está
    apagado) y ``other`` (la cuenta es de otro método)."""
    user = people.get_by_username(conn, username)
    out = {"username": username, "exists": user is not None, "ok": False, "reason": "", "method": "", "label": "",
           "steps": [], "creates": False, "role": None, "role_from": "", "role_group": "", "groups": [],
           "mfa": None, "group_rows": [], "seen": None, "uses": {},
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
        out["mfa"] = "asks"
    elif mfa.required(cfg, probe):
        out["mfa"] = "enroll"
    elif mfa.applies(probe):
        out["mfa"] = "none"
    return out
