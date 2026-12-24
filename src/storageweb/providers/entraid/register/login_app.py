"""La aplicación de inicio de sesión (OpenID Connect): registrarla, repararla, sus App Roles, sus claims, leer los
grupos y la API que usa VS Code para entrar con la cuenta de Windows.
"""
from __future__ import annotations

import uuid

from ....i18n import _
from ..common import ADMIN_ROLE, APP_ROLE_MAPPINGS, NONE_ROLE, USER_ROLE
from ..oauth2 import unverified_claims
from . import http
from .http import GRAPH_APP_ID, RegisterError, portal_url
from .steps import (DIRECTORY_ROLES, SECRET_MONTHS, _add_secret, _application, _created_but_failed, _ensure_access,
    _ensure_sp, _grant_delegated, _grant_role, _graph_sp_id, _note, _read_expiry, _step, rotate_secret)


# Permisos delegados de Graph (ids fijos, iguales en todos los tenants)
LOGIN_SCOPES = {
    "openid": "37f7f235-527c-4136-accd-4a02d197296e",
    "profile": "14dad69e-099b-42c9-810b-d002981feec1",
    "email": "64a6cdd6-aab1-4aaf-94b8-3cc8405e90d0",
    "User.Read": "e1fe6dd8-ba31-4d61-89e7-88639da4683d",
}


# Los App Roles de la aplicación: (valor, nombre en Entra, rol de StorageWeb). Asignando uno a una persona (o a un
# grupo) en la aplicación empresarial se decide su rol al entrar (su role_mappings)
APP_ROLES = ((ADMIN_ROLE, "StorageWeb Admin", "admin"), (USER_ROLE, "StorageWeb User", "user"),
             (NONE_ROLE, "StorageWeb No permissions", "none"))


ROLE_MAPPINGS = APP_ROLE_MAPPINGS      # como se llaman en Entra (se compara sin mayúsculas)


assert ROLE_MAPPINGS == {value: role for value, _label, role in APP_ROLES}


def role_description(role: str, app_name: str) -> str:
    """Lo que da un App Role de StorageWeb, para su descripción en Entra ID (en el idioma de quien registra)."""
    if role == "admin":
        return _("Administrator of %(name)s: everything, including the administration (people, access, security "
                 "and system).", name=app_name)
    if role == "user":
        return _("User of %(name)s: their own files and the shared folders they are given, with the permissions "
                 "of the User role.", name=app_name)
    return _("No permissions in %(name)s: can sign in, but sees no files until given a role or a shared folder.",
             name=app_name)


def _app_role(value: str, label: str, role: str, app_name: str) -> dict:
    """Un App Role nuevo (para personas) de la aplicación."""
    return {"allowedMemberTypes": ["User"], "displayName": label, "value": value,
            "description": role_description(role, app_name), "id": str(uuid.uuid4()), "isEnabled": True}


# Claims opcionales del id_token: el email de las cuentas de la organización (sin él solo llega el de los
# invitados) y la sesión (sid), para el cierre de sesión de canal frontal
ID_TOKEN_CLAIMS = ("email", "sid")


DESKTOP_SCOPE = "access_as_user"                          # = access_token.SCOPE (aquí, sin importar de allí)


VSCODE_CLIENT_ID = "aebc6443-996d-45c2-90f0-388ff96faa56"


def expose_desktop_api(access_token: str, entraid_app: dict) -> list[str]:
    """Que VS Code pueda pedir con la cuenta de Windows un token para StorageWeb (``desktop_login`` del Entra ID):
    la aplicación expone la API ``api://<client_id>`` con el permiso ``access_as_user`` (tokens v2) y da por
    autorizada a la aplicación de VS Code, así nadie tiene que consentir nada. No toca lo que ya esté. Devuelve lo
    que ha cambiado."""
    done: list[str] = []
    client_id, path = entraid_app["appId"], f"/applications/{entraid_app['id']}"
    uri = f"api://{client_id}"
    if uri not in (entraid_app.get("identifierUris") or []):
        http._graph("PATCH", path, access_token, {"identifierUris": [*(entraid_app.get("identifierUris") or []), uri]})
        done.append(_("Application ID URI set: %(uri)s", uri=uri))
    api = entraid_app.get("api") or {}
    scopes = list(api.get("oauth2PermissionScopes") or [])
    scope = next((s for s in scopes if s.get("value") == DESKTOP_SCOPE), None)
    if scope is None:
        scope = {"id": str(uuid.uuid4()), "value": DESKTOP_SCOPE, "type": "User", "isEnabled": True,
                 "adminConsentDisplayName": "Access StorageWeb", "userConsentDisplayName": "Access StorageWeb",
                 "adminConsentDescription": "Use StorageWeb as the signed-in user from a desktop application.",
                 "userConsentDescription": "Use StorageWeb as you from a desktop application."}
        http._graph("PATCH", path, access_token, {"api": {"requestedAccessTokenVersion": 2,
                                                     "oauth2PermissionScopes": [*scopes, scope]}})
        done.append(_("API permission access_as_user added"))
    elif api.get("requestedAccessTokenVersion") != 2:
        http._graph("PATCH", path, access_token, {"api": {"requestedAccessTokenVersion": 2}})
    pre = list(api.get("preAuthorizedApplications") or [])
    if not any(p.get("appId") == VSCODE_CLIENT_ID and scope["id"] in (p.get("delegatedPermissionIds") or [])
               for p in pre):
        pre = [p for p in pre if p.get("appId") != VSCODE_CLIENT_ID]
        pre.append({"appId": VSCODE_CLIENT_ID, "delegatedPermissionIds": [scope["id"]]})
        http._graph("PATCH", path, access_token, {"api": {"preAuthorizedApplications": pre}})
        done.append(_("Visual Studio Code authorized to use the API"))
    return done


def _optional_claims(current: dict | None, with_groups: bool = False) -> dict | None:
    """``optionalClaims`` con los que necesita StorageWeb añadidos a los que ya hubiera; ``None`` si no falta
    ninguno."""
    claims = {k: list(v or []) for k, v in (current or {}).items() if k in ("idToken", "accessToken", "saml2Token")}
    id_token = claims.setdefault("idToken", [])
    have = {c.get("name") for c in id_token}
    wanted = [*ID_TOKEN_CLAIMS, *(["groups"] if with_groups else [])]
    missing = [name for name in wanted if name not in have]
    if not missing:
        return None
    id_token += [{"name": name, "essential": False} for name in missing]
    return claims


def register_app(access_token: str, *, name: str, redirect_uri: str, app_roles: bool = True,
                 group_claims: bool = False, require_assignment: bool = False, group_read: bool = True,
                 logout_url: str = "", secret_months: int = SECRET_MONTHS) -> dict:
    """Crea la aplicación y devuelve tenant_id, client_id, client_secret, secret_expires_at y avisos."""
    claims = unverified_claims(access_token)
    tenant_id, admin_oid = claims.get("tid", ""), claims.get("oid", "")
    if not tenant_id:
        raise RegisterError(_("Could not determine the tenant of the account that signed in."))
    warnings: list[str] = []

    roles = [_app_role(value, label, role, name) for value, label, role in APP_ROLES] if app_roles else []
    app_body = {
        "displayName": name,
        "signInAudience": "AzureADMyOrg",
        "web": {"redirectUris": [redirect_uri], **({"logoutUrl": logout_url} if logout_url else {}),
                "implicitGrantSettings": {"enableIdTokenIssuance": False, "enableAccessTokenIssuance": False}},
        "requiredResourceAccess": [{"resourceAppId": GRAPH_APP_ID,
                                    "resourceAccess": [{"id": i, "type": "Scope"} for i in LOGIN_SCOPES.values()]
                                    + ([{"id": i, "type": "Role"} for i in DIRECTORY_ROLES.values()]
                                       if group_read else [])}],
        "appRoles": roles,
        "optionalClaims": _optional_claims(None, with_groups=group_claims),
    }
    if group_claims:
        app_body["groupMembershipClaims"] = "SecurityGroup"

    app = http._graph("POST", "/applications", access_token, app_body)
    object_id, client_id = app["id"], app["appId"]
    try:
        return _finish_registration(access_token, app_body, roles, tenant_id, admin_oid, object_id, client_id,
                                    name=name, app_roles=app_roles, require_assignment=require_assignment,
                                    group_read=group_read, warnings=warnings, secret_months=secret_months)
    except RegisterError as exc:
        raise _created_but_failed(client_id, exc) from exc


def _finish_registration(access_token: str, app_body: dict, roles: list, tenant_id: str, admin_oid: str,
                         object_id: str, client_id: str, *, name: str, app_roles: bool, require_assignment: bool,
                         group_read: bool, warnings: list[str], secret_months: int = SECRET_MONTHS) -> dict:
    """Lo que va después de crear la aplicación: secreto, API para VS Code, service principal, consentimiento y rol
    de admin."""
    steps: list[dict] = []
    _note(steps, _("Application created in Entra ID"))
    secret = _add_secret(access_token, object_id, name, secret_months)
    _note(steps, _("Client secret created"))
    try:   # la API para entrar desde VS Code con la cuenta de Windows (se activa aparte: desktop_login)
        expose_desktop_api(access_token, {"id": object_id, "appId": client_id})
        _note(steps, _("Sign in from VS Code with the Windows account"))
    except RegisterError as exc:
        warnings.append(_("Sign-in from VS Code with the Windows account could not be prepared: %(error)s", error=exc))
        _note(steps, warnings[-1], False)

    sp_id = ""
    try:
        sp_id, _created = _ensure_sp(access_token, client_id, lookup=False)
        _note(steps, _("Enterprise application created"))
    except RegisterError as exc:
        warnings.append(_("The service principal could not be created: %(error)s", error=exc))
        _note(steps, warnings[-1], False)

    consented: list[str] = []  # permisos de inicio de sesión con consentimiento de administrador
    if sp_id:
        if require_assignment:
            try:
                http._graph("PATCH", f"/servicePrincipals/{sp_id}", access_token, {"appRoleAssignmentRequired": True})
                _note(steps, _("Only assigned users can sign in"))
            except RegisterError as exc:
                warnings.append(_("Could not require assignment: %(error)s", error=exc))
                _note(steps, warnings[-1], False)
        graph_sp = ""
        try:
            graph_sp = _graph_sp_id(access_token)
            _grant_delegated(access_token, sp_id, graph_sp, LOGIN_SCOPES)
            consented.extend(LOGIN_SCOPES)
            _note(steps, _("Admin consent granted for signing in"))
        except (RegisterError, KeyError, IndexError) as exc:
            warnings.append(_("Admin consent could not be granted (%(error)s): grant it in the portal, "
                              "API permissions → Grant admin consent.", error=exc))
            _note(steps, warnings[-1], False)
        if group_read and graph_sp:
            for perm, role_id in DIRECTORY_ROLES.items():
                try:
                    _grant_role(access_token, sp_id, graph_sp, role_id)
                    _note(steps, _("Application permission %(perm)s granted", perm=perm))
                except RegisterError as exc:
                    warnings.append(_("%(perm)s could not be granted: %(error)s", perm=perm, error=exc))
                    _note(steps, warnings[-1], False)
        if app_roles and admin_oid:
            admin_role = next(r["id"] for r in roles if r["value"] == ADMIN_ROLE)
            try:
                http._graph("POST", f"/servicePrincipals/{sp_id}/appRoleAssignedTo", access_token,
                       {"principalId": admin_oid, "resourceId": sp_id, "appRoleId": admin_role})
                _note(steps, _("You were assigned the %(role)s role", role=ADMIN_ROLE))
            except RegisterError as exc:
                warnings.append(_("You could not be assigned the %(role)s role: %(error)s", role=ADMIN_ROLE, error=exc))
                _note(steps, warnings[-1], False)

    return {"tenant_id": tenant_id, "client_id": client_id, **secret, "group_read": bool(group_read),
            "object_id": object_id,
            "app_roles": bool(app_roles), "role_mappings": dict(ROLE_MAPPINGS) if app_roles else {},
            "warnings": warnings, "login_consent": consented, "portal_url": portal_url(client_id), "steps": steps}


def repair_app(access_token: str, client_id: str, *, redirect_uri: str = "", new_secret: bool = False,
               group_read: bool = True, logout_url: str = "", current_secret: str = "",
               secret_months: int = SECRET_MONTHS) -> dict:
    """Revisa la aplicación existente y arregla lo que falte, sin tocar lo que ya está bien:

    - la dirección de vuelta de StorageWeb, si no está, y la URL de cierre de sesión de canal frontal (``logout_url``);
    - los App Roles de StorageWeb (:data:`APP_ROLES`) que falten, sin tocar los que ya tiene;
    - los claims opcionales del id_token (``email`` y ``sid``);
    - los permisos de Graph (inicio de sesión y, con ``group_read``, ``Group.Read.All`` y ``User.Read.All``);
    - la aplicación empresarial (service principal), si no existe;
    - el consentimiento de administrador de los permisos de inicio de sesión y de los de aplicación;
    - con ``new_secret``, un secreto nuevo (el anterior sigue valiendo hasta que caduque).

    Cada arreglo es independiente: si uno falla, se apunta en ``warnings`` y se sigue con los demás.
    Devuelve ``{"fixed": [...], "warnings": [...], "role_mappings": {...}, "client_secret"?, "secret_expires_at"?}``:
    ``role_mappings``, la asociación de los App Roles de StorageWeb que tiene ahora la aplicación con su rol.
    """
    app = _application(access_token, client_id)
    fixed: list[str] = []
    warnings: list[str] = []
    steps: list[dict] = []
    result: dict = {"fixed": fixed, "warnings": warnings, "steps": steps}

    def step(what: str, action) -> None:
        _step(warnings, what, action, steps)

    def redirect() -> None:
        web = app.get("web") or {}
        uris = list(web.get("redirectUris") or [])
        if redirect_uri and redirect_uri not in uris:
            http._graph("PATCH", f"/applications/{app['id']}", access_token, {"web": {"redirectUris": uris + [redirect_uri]}})
            fixed.append(_("Return address added: %(uri)s", uri=redirect_uri))
    step(_("Return address"), redirect)

    def logout() -> None:
        if logout_url and (app.get("web") or {}).get("logoutUrl") != logout_url:
            http._graph("PATCH", f"/applications/{app['id']}", access_token, {"web": {"logoutUrl": logout_url}})
            fixed.append(_("Front-channel logout URL set: %(uri)s", uri=logout_url))
    step(_("Front-channel logout URL"), logout)

    result["role_mappings"] = {}

    def app_roles() -> None:
        current = [dict(r) for r in app.get("appRoles") or []]
        have = {str(r.get("value") or "").lower() for r in current}
        missing = [(value, label, role) for value, label, role in APP_ROLES if value.lower() not in have]
        name = app.get("displayName") or "StorageWeb"
        # Los de StorageWeb creados con la descripción de antes (solo repetía el nombre: «StorageWeb Admin de …»): la
        # de ahora, que dice qué da cada uno. Una descripción escrita a mano no se toca
        ours = {value.lower(): (label, role) for value, label, role in APP_ROLES}
        described = []
        for r in current:
            label, role = ours.get(str(r.get("value") or "").lower(), (None, None))
            if label and str(r.get("description") or "").startswith(str(r.get("displayName") or label)):
                r["description"] = role_description(role, name)
                described.append(r["value"])
        if missing or described:
            http._graph("PATCH", f"/applications/{app['id']}", access_token,
                   {"appRoles": current + [_app_role(value, label, role, name) for value, label, role in missing]})
        if missing:
            fixed.append(_("App roles added: %(list)s", list=", ".join(value for value, _label, _role in missing)))
        if described:
            fixed.append(_("App roles described: %(list)s", list=", ".join(described)))
        result["role_mappings"] = dict(ROLE_MAPPINGS)      # ya estaban o se acaban de crear
    step(_("App roles"), app_roles)

    def optional_claims() -> None:
        current = app.get("optionalClaims") or {}
        has_groups = any(c.get("name") == "groups" for c in current.get("idToken") or [])
        wanted = _optional_claims(current, with_groups=has_groups)
        if wanted is not None:
            http._graph("PATCH", f"/applications/{app['id']}", access_token, {"optionalClaims": wanted})
            fixed.append(_("Optional claims added to the ID token (email, sid)"))
    step(_("Optional claims"), optional_claims)

    def permissions() -> None:
        wanted = [(i, "Scope") for i in LOGIN_SCOPES.values()] + (
            [(i, "Role") for i in DIRECTORY_ROLES.values()] if group_read else [])
        if _ensure_access(access_token, app, wanted):
            fixed.append(_("Missing Microsoft Graph permissions added to the application"))
    step(_("Permissions"), permissions)

    sp = {"id": ""}

    def service_principal() -> None:
        sp["id"], created = _ensure_sp(access_token, client_id)
        if created:
            fixed.append(_("Enterprise application (service principal) created"))
    step(_("Enterprise application"), service_principal)

    if sp["id"]:
        graph_sp = {"id": ""}

        def consent() -> None:
            graph_sp["id"] = _graph_sp_id(access_token)
            if _grant_delegated(access_token, sp["id"], graph_sp["id"], LOGIN_SCOPES):
                fixed.append(_("Admin consent granted for signing in"))
            result["login_consent"] = list(LOGIN_SCOPES)  # ya estaba o se acaba de dar
        step(_("Admin consent"), consent)

        if group_read and graph_sp["id"]:
            for perm, role_id in DIRECTORY_ROLES.items():
                def grant(perm=perm, role_id=role_id) -> None:
                    if _grant_role(access_token, sp["id"], graph_sp["id"], role_id):
                        fixed.append(_("Application permission %(perm)s granted", perm=perm))
                step(perm, grant)

    def desktop_api() -> None:
        # Con lo que ya expone (api, identifierUris): sin ello parecería que falta todo, y sustituir la lista de
        # permisos borraría el que ya está activo, que Entra ID no deja («disabled first»)
        fixed.extend(expose_desktop_api(access_token, _application(access_token, client_id, "api,identifierUris")))
    step(_("Sign in from VS Code with the Windows account"), desktop_api)

    if new_secret:
        def secret() -> None:
            result.update(rotate_secret(access_token, client_id, secret_months=secret_months))
            fixed.append(_("New client secret created"))
        step(_("Client secret"), secret)
    elif current_secret:
        step(_("Expiry of the client secret"), lambda: _read_expiry(app, current_secret, result))
    return result


def grant_group_read(access_token: str, client_id: str) -> None:
    """Añade los permisos de aplicación de lectura del directorio (``Group.Read.All`` y ``User.Read.All``) a una
    aplicación existente y les da el consentimiento."""
    app = _application(access_token, client_id)
    _ensure_access(access_token, app, [(i, "Role") for i in DIRECTORY_ROLES.values()])
    sp_id, _created = _ensure_sp(access_token, client_id)
    graph_sp = _graph_sp_id(access_token)
    for role_id in DIRECTORY_ROLES.values():
        _grant_role(access_token, sp_id, graph_sp, role_id)
