"""Registro automático de StorageWeb como aplicación de Entra ID.

El administrador inicia sesión con el **flujo de código de dispositivo** (abre
``microsoft.com/devicelogin`` en cualquier navegador y escribe un código) contra un cliente público
de Microsoft. Con ese token delegado se llama a Microsoft Graph para:

1. crear la aplicación (``/applications``): Redirect URI, URL de cierre de sesión de canal frontal, permisos
   ``openid profile email User.Read`` (y, si se pide, ``Group.Read.All`` y ``User.Read.All`` de aplicación),
   claims opcionales ``email`` y ``sid``, App Roles ``StorageWeb.Admin``, ``StorageWeb.User`` y
   ``StorageWeb.None`` (:data:`APP_ROLES`) y, si se pide, el claim de grupos;
2. crearle un secreto (``addPassword``);
3. crear su *service principal* y, si se pide, exigir asignación;
4. dar el consentimiento de administrador a los permisos (``oauth2PermissionGrants``);
5. asignar al administrador que la registra el rol ``StorageWeb.Admin``.

Los pasos 4 y 5 son de mejor esfuerzo: si fallan, la aplicación ya es usable y se devuelve un aviso
con el enlace al portal. Solo usa la biblioteca estándar.

Inspirado en el asistente «Register in Azure» de ServiceSentry.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import time
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone

from ... import httpclient
from ...i18n import _
from .common import ADMIN_ROLE, APP_ROLE_MAPPINGS, MS_LOGIN, NONE_ROLE, USER_ROLE
from . import oauth2
from ..base import SSOError

# Microsoft Graph Command Line Tools (el cliente de Connect-MgGraph): cliente público de
# Microsoft que admite el flujo de código de dispositivo y cualquier permiso delegado de Graph.
DEVICE_CLIENT_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"
DEVICE_AUTHORITY = f"{MS_LOGIN}/organizations/oauth2/v2.0"
DEVICE_LOGIN_URL = "https://microsoft.com/devicelogin"     # donde se escribe el código (si Microsoft no la dice)
REGISTER_SCOPES = ("https://graph.microsoft.com/Application.ReadWrite.All "
                   "https://graph.microsoft.com/DelegatedPermissionGrant.ReadWrite.All "
                   "https://graph.microsoft.com/AppRoleAssignment.ReadWrite.All")
GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"
# Permisos delegados de Graph (ids fijos, iguales en todos los tenants)
SIGN_IN_SCOPES = {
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
# Permisos de aplicación de Graph (ids fijos en todos los tenants): nombres de los grupos, estado y grupos de cada
# cuenta (revisión periódica, usuarios con más de 200 grupos, importar personas) y leer la propia aplicación (si
# exige asignación y a quién está asignada: el aviso de Personas → Importar). Solo lectura
GROUP_READ_ALL = "5b567255-7703-4780-807c-7be8301ae99b"
USER_READ_ALL = "df021288-bdef-4463-88db-98f22de89214"
APPLICATION_READ_ALL = "9a5d68dd-52b0-4cc2-bd40-abcf44ac3a30"
DIRECTORY_ROLES = {"Group.Read.All": GROUP_READ_ALL, "User.Read.All": USER_READ_ALL,
                   "Application.Read.All": APPLICATION_READ_ALL}
# Claims opcionales del id_token: el email de las cuentas de la organización (sin él solo llega el de los
# invitados) y la sesión (sid), para el cierre de sesión de canal frontal
ID_TOKEN_CLAIMS = ("email", "sid")


DESKTOP_SCOPE = "access_as_user"                          # = access_token.SCOPE (aquí, sin importar de allí)
VSCODE_CLIENT_ID = "aebc6443-996d-45c2-90f0-388ff96faa56"


def expose_desktop_api(access_token: str, app: dict) -> list[str]:
    """Que VS Code pueda pedir con la cuenta de Windows un token para StorageWeb (``desktop_sign_in`` del Entra ID):
    la aplicación expone la API ``api://<client_id>`` con el permiso ``access_as_user`` (tokens v2) y da por
    autorizada a la aplicación de VS Code, así nadie tiene que consentir nada. No toca lo que ya esté. Devuelve lo
    que ha cambiado."""
    done: list[str] = []
    client_id, path = app["appId"], f"/applications/{app['id']}"
    uri = f"api://{client_id}"
    if uri not in (app.get("identifierUris") or []):
        _graph("PATCH", path, access_token, {"identifierUris": [*(app.get("identifierUris") or []), uri]})
        done.append(_("Application ID URI set: %(uri)s", uri=uri))
    api = app.get("api") or {}
    scopes = list(api.get("oauth2PermissionScopes") or [])
    scope = next((s for s in scopes if s.get("value") == DESKTOP_SCOPE), None)
    if scope is None:
        scope = {"id": str(uuid.uuid4()), "value": DESKTOP_SCOPE, "type": "User", "isEnabled": True,
                 "adminConsentDisplayName": "Access StorageWeb", "userConsentDisplayName": "Access StorageWeb",
                 "adminConsentDescription": "Use StorageWeb as the signed-in user from a desktop application.",
                 "userConsentDescription": "Use StorageWeb as you from a desktop application."}
        _graph("PATCH", path, access_token, {"api": {"requestedAccessTokenVersion": 2,
                                                     "oauth2PermissionScopes": [*scopes, scope]}})
        done.append(_("API permission access_as_user added"))
    elif api.get("requestedAccessTokenVersion") != 2:
        _graph("PATCH", path, access_token, {"api": {"requestedAccessTokenVersion": 2}})
    pre = list(api.get("preAuthorizedApplications") or [])
    if not any(p.get("appId") == VSCODE_CLIENT_ID and scope["id"] in (p.get("delegatedPermissionIds") or [])
               for p in pre):
        pre = [p for p in pre if p.get("appId") != VSCODE_CLIENT_ID]
        pre.append({"appId": VSCODE_CLIENT_ID, "delegatedPermissionIds": [scope["id"]]})
        _graph("PATCH", path, access_token, {"api": {"preAuthorizedApplications": pre}})
        done.append(_("Visual Studio Code authorized to use the API"))
    return done


def _optional_claims(current: dict | None, groups: bool = False) -> dict | None:
    """``optionalClaims`` con los que necesita StorageWeb añadidos a los que ya hubiera; ``None`` si no falta
    ninguno."""
    claims = {k: list(v or []) for k, v in (current or {}).items() if k in ("idToken", "accessToken", "saml2Token")}
    id_token = claims.setdefault("idToken", [])
    have = {c.get("name") for c in id_token}
    wanted = [*ID_TOKEN_CLAIMS, *(["groups"] if groups else [])]
    missing = [name for name in wanted if name not in have]
    if not missing:
        return None
    id_token += [{"name": name, "essential": False} for name in missing]
    return claims
SECRET_MONTHS = 24       # sin secret_months (el de serie)
TIMEOUT = 20


def portal_url(client_id: str) -> str:
    """La aplicación en el Centro de administración de Entra (Registros de aplicaciones → la aplicación)."""
    return ("https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationMenuBlade"
            f"/~/Overview/appId/{urllib.parse.quote(client_id, safe='')}")


class RegisterError(Exception):
    pass


# --------------------------------------------------------------------------- HTTP

def _request(method: str, url: str, *, token: str | None = None, form: dict | None = None,
             body: dict | None = None, timeout: float = TIMEOUT) -> tuple[int, dict]:
    """Petición HTTP que devuelve (estado, JSON). Los errores HTTP no lanzan: devuelven su cuerpo. Todas las de
    Entra ID y Microsoft Graph pasan por aquí (y aquí, por :mod:`storageweb.httpclient`: sin redirecciones, con
    tiempo máximo); sin respuesta, :class:`RegisterError`.

    La URL se codifica aquí: las consultas de Graph llevan espacios y comillas (``$filter=appId eq '…'``), y
    Python 3.14 rechaza las URLs con espacios. Lo ya codificado (``%xx``) y los separadores se respetan."""
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        answer = httpclient.fetch(url, method=method, form=form, json=body if form is None else None,
                                  headers=headers, timeout=timeout)
    except httpclient.HTTPFailure as exc:
        raise RegisterError(_("Could not contact Microsoft: %(error)s", error=exc)) from exc
    if 300 <= answer.status < 400:
        # No se sigue (httpclient nunca sigue redirecciones) y no es una respuesta de la API: sin cuerpo, el sondeo del
        # código de dispositivo la tomaría por «sin token» y daría el flujo por acabado
        redirect = f"HTTP {answer.status} (redirect)"
        raise RegisterError(_("Could not contact Microsoft: %(error)s", error=redirect))
    if not answer.body:
        return answer.status, {}
    try:
        return answer.status, answer.json()
    except ValueError as exc:
        if answer.ok:
            raise RegisterError(_("Could not contact Microsoft: %(error)s", error="not JSON")) from exc
        return answer.status, {"error": {"message": answer.body[:300].decode("utf-8", "replace")}}


def _message(data: dict) -> str:
    err = data.get("error")
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or "")
    return str(data.get("error_description") or err or "")


def _graph(method: str, path: str, token: str, body: dict | None = None, ok=(200, 201, 204)) -> dict:
    status, data = _request(method, f"{GRAPH}{path}", token=token, body=body)
    if status not in ok:
        raise RegisterError(_message(data) or f"HTTP {status}")
    return data


def _claims(access_token: str) -> dict:
    """Claims del token (sin verificar firma: solo se usan tid y oid para llamar a Graph)."""
    try:
        return oauth2.decode_jwt_claims(access_token)
    except SSOError:
        return {}


# --------------------------------------------------------------------------- código de dispositivo

def device_start(scopes: str = REGISTER_SCOPES, client_id: str = DEVICE_CLIENT_ID,
                 authority: str = DEVICE_AUTHORITY) -> dict:
    """Pide un código. Devuelve user_code, verification_uri, device_code, expires_in, interval. De serie, para
    registrar aplicaciones; las notificaciones lo usan para conectar un buzón (``Mail.Send``)."""
    status, data = _request("POST", f"{authority}/devicecode", form={"client_id": client_id, "scope": scopes})
    if status != 200 or "device_code" not in data:
        raise RegisterError(_message(data) or _("Microsoft did not return a sign-in code."))
    return data


def device_poll(device_code: str, client_id: str = DEVICE_CLIENT_ID, authority: str = DEVICE_AUTHORITY) -> dict:
    """Un intento de canjear el código. Devuelve el cuerpo tal cual (``error`` o ``access_token``)."""
    _status, data = _request("POST", f"{authority}/token", form={
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        "client_id": client_id, "device_code": device_code})
    return data


# --------------------------------------------------------------------------- registro

def register_app(access_token: str, *, name: str, redirect_uri: str, app_roles: bool = True,
                 group_claims: bool = False, require_assignment: bool = False, group_read: bool = True,
                 logout_url: str = "", secret_months: int = SECRET_MONTHS) -> dict:
    """Crea la aplicación y devuelve tenant_id, client_id, client_secret, secret_expires y avisos."""
    claims = _claims(access_token)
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
                                    "resourceAccess": [{"id": i, "type": "Scope"} for i in SIGN_IN_SCOPES.values()]
                                    + ([{"id": i, "type": "Role"} for i in DIRECTORY_ROLES.values()]
                                       if group_read else [])}],
        "appRoles": roles,
        "optionalClaims": _optional_claims(None, groups=group_claims),
    }
    if group_claims:
        app_body["groupMembershipClaims"] = "SecurityGroup"

    app = _graph("POST", "/applications", access_token, app_body)
    object_id, client_id = app["id"], app["appId"]
    try:
        return _finish_registration(access_token, app_body, roles, tenant_id, admin_oid, object_id, client_id,
                                    name=name, app_roles=app_roles, require_assignment=require_assignment,
                                    group_read=group_read, warnings=warnings, secret_months=secret_months)
    except RegisterError as exc:
        raise _created_but_failed(client_id, exc) from exc


def _secret_end(months: int) -> datetime:
    """Cuándo caduca un secreto nuevo (su ``secret_months``; las directivas del tenant pueden pedir menos)."""
    return (datetime.now(timezone.utc) + timedelta(days=30 * int(months or SECRET_MONTHS))).replace(microsecond=0)


SP_TAGS = ["WindowsAzureActiveDirectoryIntegratedApp"]    # que se vea como aplicación empresarial integrada


def _add_secret(access_token: str, object_id: str, display_name: str, months: int) -> dict:
    """Un secreto nuevo en la aplicación (``addPassword``): ``{client_secret, secret_expires}``."""
    expires = _secret_end(months)
    secret = _graph("POST", f"/applications/{object_id}/addPassword", access_token,
                    {"passwordCredential": {"displayName": display_name, "endDateTime": expires.isoformat()}})
    return {"client_secret": secret.get("secretText", ""),
            "secret_expires": secret.get("endDateTime", expires.isoformat())}


def _find_sp(access_token: str, client_id: str) -> str:
    """El id del service principal (la aplicación empresarial) de ``client_id``, o ``""`` si no tiene."""
    sps = _graph("GET", f"/servicePrincipals?$filter=appId eq '{client_id}'&$select=id", access_token).get("value")
    return sps[0]["id"] if sps else ""


def _ensure_sp(access_token: str, client_id: str, *, lookup: bool = True) -> tuple[str, bool]:
    """El service principal (la aplicación empresarial) de ``client_id``: el que tiene o uno nuevo. ``(id, creado)``.
    Recién creada la aplicación (``lookup=False``) no se busca, y crearlo se reintenta: Graph tarda unos segundos en
    dejar."""
    if lookup:
        found = _find_sp(access_token, client_id)
        if found:
            return found, False
    for attempt in range(5):
        status, data = _request("POST", f"{GRAPH}/servicePrincipals", token=access_token,
                                body={"appId": client_id, "tags": SP_TAGS})
        if status in (200, 201):
            return data.get("id", ""), True
        if attempt == 4:
            raise RegisterError(_message(data) or f"HTTP {status}")
        time.sleep(2)
    return "", False


def _ensure_access(access_token: str, app: dict, wanted: list[tuple[str, str]]) -> bool:
    """Añade a la aplicación los permisos de Microsoft Graph de ``wanted`` (``(id, "Role" | "Scope")``) que no tenga,
    sin tocar los demás. True si añadió alguno."""
    access, graph = _graph_access(app)
    have = {(a.get("id"), a.get("type")) for a in graph["resourceAccess"]}
    missing = [w for w in wanted if w not in have]
    if missing:
        graph["resourceAccess"] += [{"id": i, "type": kind} for i, kind in missing]
        _graph("PATCH", f"/applications/{app['id']}", access_token, {"requiredResourceAccess": access})
    return bool(missing)


def _grant_delegated(access_token: str, sp_id: str, graph_sp: str, scopes) -> bool:
    """Consentimiento de administrador, para todos, a los permisos delegados ``scopes``; si ya hay uno, se le suman los
    que falten. True si cambió algo."""
    wanted = list(scopes)
    grants = _graph("GET", f"/oauth2PermissionGrants?$filter=clientId eq '{sp_id}' and resourceId eq '{graph_sp}'",
                    access_token).get("value") or []
    grant = next((g for g in grants if g.get("consentType") == "AllPrincipals"), None)
    if grant is None:
        _graph("POST", "/oauth2PermissionGrants", access_token, {
            "clientId": sp_id, "consentType": "AllPrincipals", "resourceId": graph_sp, "scope": " ".join(wanted)})
        return True
    have = (grant.get("scope") or "").split()
    if set(wanted) <= set(have):
        return False
    _graph("PATCH", f"/oauth2PermissionGrants/{grant['id']}", access_token,
           {"scope": " ".join(sorted(set(have) | set(wanted)))})
    return True


def _note(steps: list[dict] | None, message: str, ok: bool | None = True) -> None:
    """Apunta un paso de registrar o reparar como los resultados de la comprobación (``key``, ``ok``, ``message``): la
    lista que enseña el modal al terminar."""
    if steps is not None:
        steps.append({"key": f"step{len(steps)}", "ok": ok, "message": message})


def _step(warnings: list[str], what: str, action, steps: list[dict] | None = None) -> None:
    """Un arreglo de «Reparar»: si falla, queda en ``warnings`` y se sigue con los demás. Cada uno, en ``steps``."""
    try:
        action()
    except (RegisterError, KeyError, IndexError, TypeError) as exc:
        warnings.append(_("%(what)s: %(error)s", what=what, error=exc))
        _note(steps, _("%(what)s: %(error)s", what=what, error=exc), False)
        return
    _note(steps, what)


def secret_expiry(app: dict, secret: str) -> str:
    """Cuándo caduca ``secret`` entre los secretos de la aplicación (``passwordCredentials``): Graph guarda sus tres
    primeros caracteres en ``hint``. ``""`` si no es ninguno de ellos."""
    found = [c.get("endDateTime") or "" for c in app.get("passwordCredentials") or []
             if secret and c.get("hint") and secret.startswith(c["hint"])]
    return max(found) if found else ""


def _read_expiry(app: dict, secret: str, result: dict) -> None:
    """Para «Reparar»: la caducidad del secreto guardado, leída de la aplicación (si lo hicieron a mano, no se sabía)."""
    expires = secret_expiry(app, secret)
    if not expires:
        raise RegisterError(_("the saved secret is not among the secrets of the application"))
    result["secret_expires"] = expires


def _created_but_failed(client_id: str, exc: Exception) -> RegisterError:
    return RegisterError(_("The application %(client)s was created in Entra ID, but setting it up failed: %(error)s. "
                           "Delete it in the Entra admin center (App registrations) and try again.",
                           client=client_id, error=exc))


def _finish_registration(access_token: str, app_body: dict, roles: list, tenant_id: str, admin_oid: str,
                         object_id: str, client_id: str, *, name: str, app_roles: bool, require_assignment: bool,
                         group_read: bool, warnings: list[str], secret_months: int = SECRET_MONTHS) -> dict:
    """Lo que va después de crear la aplicación: secreto, API para VS Code, service principal, consentimiento y rol
    de admin."""
    steps: list[dict] = []
    _note(steps, _("Application created in Entra ID"))
    secret = _add_secret(access_token, object_id, name, secret_months)
    _note(steps, _("Client secret created"))
    try:   # la API para entrar desde VS Code con la cuenta de Windows (se activa aparte: desktop_sign_in)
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
                _graph("PATCH", f"/servicePrincipals/{sp_id}", access_token, {"appRoleAssignmentRequired": True})
                _note(steps, _("Only assigned users can sign in"))
            except RegisterError as exc:
                warnings.append(_("Could not require assignment: %(error)s", error=exc))
                _note(steps, warnings[-1], False)
        graph_sp = ""
        try:
            graph_sp = _graph_sp_id(access_token)
            _grant_delegated(access_token, sp_id, graph_sp, SIGN_IN_SCOPES)
            consented.extend(SIGN_IN_SCOPES)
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
                _graph("POST", f"/servicePrincipals/{sp_id}/appRoleAssignedTo", access_token,
                       {"principalId": admin_oid, "resourceId": sp_id, "appRoleId": admin_role})
                _note(steps, _("You were assigned the %(role)s role", role=ADMIN_ROLE))
            except RegisterError as exc:
                warnings.append(_("You could not be assigned the %(role)s role: %(error)s", role=ADMIN_ROLE, error=exc))
                _note(steps, warnings[-1], False)

    return {"tenant_id": tenant_id, "client_id": client_id, **secret, "group_read": bool(group_read),
            "object_id": object_id,
            "app_roles": bool(app_roles), "role_mappings": dict(ROLE_MAPPINGS) if app_roles else {},
            "warnings": warnings, "signin_consent": consented, "portal_url": portal_url(client_id), "steps": steps}


# --------------------------------------------------------------------------- correo de las notificaciones

# Permisos de Graph para enviar correo (ids fijos): Mail.Send de aplicación (como cualquier buzón, con el secreto) y
# delegado (como la cuenta que inicia sesión), y offline_access (seguir enviando sin volver a iniciar sesión)
MAIL_SEND_ROLE = "b633e1c5-b582-4048-a93e-9f11b44c7e96"
MAIL_SEND_SCOPE = "e383f46e-2787-4529-855e-0e479a3ffac0"
OFFLINE_ACCESS_SCOPE = "7427e0e9-2fba-42fe-b0c0-848c9e6a8182"


MAIL_SCOPES = ("Mail.Send", "offline_access")    # el consentimiento delegado de la aplicación de correo
MAIL_DELEGATED = [(MAIL_SEND_SCOPE, "Scope"), (OFFLINE_ACCESS_SCOPE, "Scope")]
MAIL_ACCESS = [(MAIL_SEND_ROLE, "Role"), *MAIL_DELEGATED]


def mail_access(delegated_only: bool) -> list[tuple[str, str]]:
    """Los permisos de Graph de la aplicación del correo: con ``delegated_only``, solo los de iniciar sesión con una
    cuenta (envía solo como ella: sin ``Mail.Send`` de aplicación, que puede enviar como cualquier buzón)."""
    return MAIL_DELEGATED if delegated_only else MAIL_ACCESS


def register_mail_app(access_token: str, *, name: str, delegated_only: bool = False,
                      secret_months: int = SECRET_MONTHS) -> dict:
    """Crea la aplicación con la que StorageWeb envía las notificaciones por Microsoft Graph: ``Mail.Send`` de
    aplicación con consentimiento de administrador y un secreto (enviar como un buzón), y ``Mail.Send`` +
    ``offline_access`` delegados con flujos de cliente público (iniciar sesión con la cuenta que envía). Con
    ``delegated_only``, solo lo segundo y sin secreto: envía solo como la cuenta que inicie sesión. Es una aplicación
    aparte de la del inicio de sesión: ``Mail.Send`` de aplicación puede enviar como cualquier buzón (se limita a uno
    en Exchange, ver la guía). Devuelve tenant_id, client_id, avisos y, si lo crea, client_secret y secret_expires."""
    tenant_id = _claims(access_token).get("tid", "")
    if not tenant_id:
        raise RegisterError(_("Could not determine the tenant of the account that signed in."))
    app = _graph("POST", "/applications", access_token, {
        "displayName": name, "signInAudience": "AzureADMyOrg",
        "isFallbackPublicClient": True,         # el código de dispositivo de «Iniciar sesión con la cuenta»
        "requiredResourceAccess": [{"resourceAppId": GRAPH_APP_ID, "resourceAccess": [
            {"id": i, "type": kind} for i, kind in mail_access(delegated_only)]}]})
    object_id, client_id = app["id"], app["appId"]
    steps: list[dict] = []
    _note(steps, _("Application «%(name)s» created in Entra ID", name=name))
    secret: dict = {}
    if not delegated_only:          # iniciar sesión con la cuenta es de cliente público: no lleva secreto
        try:
            secret = _add_secret(access_token, object_id, name, secret_months)
        except RegisterError as exc:
            raise _created_but_failed(client_id, exc) from exc
        _note(steps, _("Client secret created"))
    warnings: list[str] = []
    try:
        sp_id, _created = _ensure_sp(access_token, client_id, lookup=False)
        _note(steps, _("Enterprise application created"))
        graph_sp = _graph_sp_id(access_token)
        if not delegated_only:
            _grant_role(access_token, sp_id, graph_sp, MAIL_SEND_ROLE)
            _note(steps, _("Application permission %(perm)s granted", perm="Mail.Send"))
        _grant_delegated(access_token, sp_id, graph_sp, MAIL_SCOPES)
        _note(steps, _("Admin consent granted to send as the signed-in account"))
    except (RegisterError, KeyError, IndexError) as exc:
        warnings.append(_("Admin consent could not be granted (%(error)s): grant it in the portal, "
                          "API permissions → Grant admin consent.", error=exc))
        _note(steps, warnings[-1], False)
    return {"tenant_id": tenant_id, "client_id": client_id, **secret, "warnings": warnings,
            "portal_url": portal_url(client_id), "steps": steps}


def repair_mail_app(access_token: str, client_id: str, *, new_secret: bool = False, delegated_only: bool = False,
                    current_secret: str = "", secret_months: int = SECRET_MONTHS) -> dict:
    """Revisa la aplicación de correo de las notificaciones y arregla lo que falte, sin tocar lo que está bien (con los
    mismos pasos que :func:`repair_app`): los permisos de Graph (``Mail.Send`` de aplicación y delegado,
    ``offline_access``), los flujos de cliente público, la aplicación empresarial, el consentimiento de administrador
    y, con ``new_secret``, un secreto nuevo. Con ``delegated_only`` (la que solo inicia sesión con una cuenta), ni
    ``Mail.Send`` de aplicación ni secreto. Devuelve ``{"fixed": [...], "warnings": [...], "client_secret"?,
    "secret_expires"?}``."""
    app = _application(access_token, client_id, "requiredResourceAccess,isFallbackPublicClient,passwordCredentials")
    fixed: list[str] = []
    warnings: list[str] = []
    steps: list[dict] = []
    result: dict = {"fixed": fixed, "warnings": warnings, "steps": steps}

    def permissions() -> None:
        if _ensure_access(access_token, app, mail_access(delegated_only)):
            fixed.append(_("Missing Microsoft Graph permissions added to the application"))
    _step(warnings, _("Permissions"), permissions, steps)

    def public_client() -> None:
        if not app.get("isFallbackPublicClient"):
            _graph("PATCH", f"/applications/{app['id']}", access_token, {"isFallbackPublicClient": True})
            fixed.append(_("Public client flows allowed (to sign in with the account)"))
    _step(warnings, _("Public client flows"), public_client, steps)

    def consent() -> None:
        sp_id, created = _ensure_sp(access_token, client_id)
        if created:
            fixed.append(_("Enterprise application (service principal) created"))
        graph_sp = _graph_sp_id(access_token)
        if not delegated_only and _grant_role(access_token, sp_id, graph_sp, MAIL_SEND_ROLE):
            fixed.append(_("Application permission %(perm)s granted", perm="Mail.Send"))
        if _grant_delegated(access_token, sp_id, graph_sp, MAIL_SCOPES):
            fixed.append(_("Admin consent granted to send as the signed-in account"))
    _step(warnings, _("Admin consent"), consent, steps)

    if new_secret and not delegated_only:
        def secret() -> None:
            result.update(rotate_secret(access_token, client_id, secret_months=secret_months))
            fixed.append(_("New client secret created"))
        _step(warnings, _("Client secret"), secret, steps)
    elif current_secret and not delegated_only:
        _step(warnings, _("Expiry of the client secret"), lambda: _read_expiry(app, current_secret, result), steps)
    return result


# --------------------------------------------------------------------------- aplicaciones existentes

def _graph_sp_id(access_token: str) -> str:
    return _graph("GET", f"/servicePrincipals?$filter=appId eq '{GRAPH_APP_ID}'&$select=id",
                  access_token)["value"][0]["id"]


def _grant_role(access_token: str, sp_id: str, resource_sp: str, role_id: str) -> bool:
    """Concede un permiso de aplicación (consentimiento de administrador). Si ya estaba, no es error.
    Devuelve True si lo ha concedido ahora."""
    status, data = _request("POST", f"{GRAPH}/servicePrincipals/{sp_id}/appRoleAssignments", token=access_token,
                            body={"principalId": sp_id, "resourceId": resource_sp, "appRoleId": role_id})
    if status in (200, 201):
        return True
    if "already exists" in _message(data).lower():
        return False
    raise RegisterError(_message(data) or f"HTTP {status}")


def _application(access_token: str, client_id: str,
                 fields: str = "requiredResourceAccess,web,optionalClaims,appRoles,passwordCredentials") -> dict:
    found = _graph("GET", f"/applications?$filter=appId eq '{client_id}'&$select=id,appId,displayName,{fields}",
                   access_token).get("value") or []
    if not found:
        raise RegisterError(_("The application %(client)s does not exist in the tenant of the account that "
                              "signed in.", client=client_id))
    return found[0]


def rotate_secret(access_token: str, client_id: str, *, secret_months: int = SECRET_MONTHS) -> dict:
    """Crea un secreto nuevo en la aplicación existente. El anterior sigue valiendo hasta que caduque."""
    app = _application(access_token, client_id)
    name = f"{app.get('displayName') or 'StorageWeb'} {datetime.now(timezone.utc):%Y-%m-%d}"
    return _add_secret(access_token, app["id"], name, secret_months)


def repair_app(access_token: str, client_id: str, *, redirect_uri: str = "", new_secret: bool = False,
               group_read: bool = True, logout_url: str = "", current_secret: str = "",
               secret_months: int = SECRET_MONTHS) -> dict:
    """Revisa la aplicación existente y arregla lo que falte, sin tocar lo que ya está bien:

    - la Redirect URI de StorageWeb, si no está, y la URL de cierre de sesión de canal frontal (``logout_url``);
    - los App Roles de StorageWeb (:data:`APP_ROLES`) que falten, sin tocar los que ya tiene;
    - los claims opcionales del id_token (``email`` y ``sid``);
    - los permisos de Graph (inicio de sesión y, con ``group_read``, ``Group.Read.All`` y ``User.Read.All``);
    - la aplicación empresarial (service principal), si no existe;
    - el consentimiento de administrador de los permisos de inicio de sesión y de los de aplicación;
    - con ``new_secret``, un secreto nuevo (el anterior sigue valiendo hasta que caduque).

    Cada arreglo es independiente: si uno falla, se apunta en ``warnings`` y se sigue con los demás.
    Devuelve ``{"fixed": [...], "warnings": [...], "role_mappings": {...}, "client_secret"?, "secret_expires"?}``:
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
            _graph("PATCH", f"/applications/{app['id']}", access_token, {"web": {"redirectUris": uris + [redirect_uri]}})
            fixed.append(_("Redirect URI added: %(uri)s", uri=redirect_uri))
    step(_("Redirect URI"), redirect)

    def logout() -> None:
        if logout_url and (app.get("web") or {}).get("logoutUrl") != logout_url:
            _graph("PATCH", f"/applications/{app['id']}", access_token, {"web": {"logoutUrl": logout_url}})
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
            _graph("PATCH", f"/applications/{app['id']}", access_token,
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
        wanted = _optional_claims(current, groups=has_groups)
        if wanted is not None:
            _graph("PATCH", f"/applications/{app['id']}", access_token, {"optionalClaims": wanted})
            fixed.append(_("Optional claims added to the ID token (email, sid)"))
    step(_("Optional claims"), optional_claims)

    def permissions() -> None:
        wanted = [(i, "Scope") for i in SIGN_IN_SCOPES.values()] + (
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
            if _grant_delegated(access_token, sp["id"], graph_sp["id"], SIGN_IN_SCOPES):
                fixed.append(_("Admin consent granted for signing in"))
            result["signin_consent"] = list(SIGN_IN_SCOPES)  # ya estaba o se acaba de dar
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


def _graph_access(app: dict) -> tuple[list, dict]:
    """``(requiredResourceAccess, la entrada de Microsoft Graph)`` de una aplicación; la de Graph se añade (vacía) a
    la lista si no estaba, para sumarle permisos y enviar la lista entera."""
    access = app.get("requiredResourceAccess") or []
    graph = next((r for r in access if r.get("resourceAppId") == GRAPH_APP_ID), None)
    if graph is None:
        graph = {"resourceAppId": GRAPH_APP_ID, "resourceAccess": []}
        access.append(graph)
    return access, graph


def grant_group_read(access_token: str, client_id: str) -> None:
    """Añade los permisos de aplicación de lectura del directorio (``Group.Read.All`` y ``User.Read.All``) a una
    aplicación existente y les da el consentimiento."""
    app = _application(access_token, client_id)
    _ensure_access(access_token, app, [(i, "Role") for i in DIRECTORY_ROLES.values()])
    sp_id, _created = _ensure_sp(access_token, client_id)
    graph_sp = _graph_sp_id(access_token)
    for role_id in DIRECTORY_ROLES.values():
        _grant_role(access_token, sp_id, graph_sp, role_id)


# --------------------------------------------------------------------------- aplicación SAML

# La plantilla «no de la galería» (Aplicaciones empresariales → Nueva aplicación → Crear la suya propia → «Integrar
# cualquier otra aplicación»): crea la aplicación y su aplicación empresarial juntas, lista para el SSO SAML. Su id es
# el mismo en todos los tenants (Microsoft: «Configure SAML-based single sign-on using Microsoft Graph»)
NON_GALLERY_TEMPLATE = "8adf8e6e-67b2-4cf2-a259-e3dc5476c621"
SAML_CERT_MONTHS = 36             # lo más que deja addTokenSigningCertificate (tres años), y lo de serie
REPLICATION_TRIES, REPLICATION_WAIT = 8, 3       # lo recién creado tarda unos segundos en verse en Graph


def saml_metadata_url(tenant_id: str, client_id: str) -> str:
    """Los metadatos SAML de una aplicación de Entra ID (su «App Federation Metadata Url»): el emisor, la dirección de
    entrada y el certificado activo de esa aplicación."""
    tenant, app = urllib.parse.quote(tenant_id, safe=""), urllib.parse.quote(client_id, safe="")
    return f"{MS_LOGIN}/{tenant}/federationmetadata/2007-06/federationmetadata.xml?appid={app}"


def _graph_settled(method: str, path: str, token: str, body: dict | None = None) -> dict:
    """:func:`_graph` reintentando mientras Graph aún no ve lo recién creado (404, o «does not exist»)."""
    for attempt in range(REPLICATION_TRIES):
        status, data = _request(method, f"{GRAPH}{path}", token=token, body=body)
        if status in (200, 201, 204):
            return data
        message = _message(data)
        if attempt == REPLICATION_TRIES - 1 or not (status == 404 or "does not exist" in message.lower()):
            raise RegisterError(message or f"HTTP {status}")
        time.sleep(REPLICATION_WAIT)
    return {}


def cert_months(months) -> int:
    """Los meses de un certificado nuevo, entre 1 y :data:`SAML_CERT_MONTHS`."""
    try:
        return max(1, min(SAML_CERT_MONTHS, int(months or SAML_CERT_MONTHS)))
    except (TypeError, ValueError):
        return SAML_CERT_MONTHS


def _new_signing_certificate(access_token: str, sp_id: str, name: str, months: int = SAML_CERT_MONTHS) -> dict:
    """Un certificado de firma SAML nuevo en la aplicación empresarial, que pasa a ser el activo, de ``months`` meses
    (como mucho, tres años: un día menos, para no pasarse). ``{expires, thumbprint}``: cuándo caduca (ISO 8601) y su
    huella SHA-1 (hexadecimal, minúsculas: la del que está en uso)."""
    months = cert_months(months)
    days = 30 * months if months < SAML_CERT_MONTHS else 365 * 3 - 1
    end = (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0)
    cert = _graph_settled("POST", f"/servicePrincipals/{sp_id}/addTokenSigningCertificate", access_token,
                          {"displayName": f"CN={name}"[:256], "endDateTime": end.isoformat()})
    thumbprint = cert.get("thumbprint") or next(iter(_key_thumbprints(cert)), "")
    if not thumbprint:
        raise RegisterError(_("Entra ID did not return the thumbprint of the new certificate."))
    _graph_settled("PATCH", f"/servicePrincipals/{sp_id}", access_token,
                   {"preferredTokenSigningKeyThumbprint": thumbprint})
    return {"expires": cert.get("endDateTime") or end.isoformat(), "thumbprint": thumbprint.lower()}


def register_saml_app(access_token: str, *, name: str, entity_id: str, acs_url: str, app_roles: bool = True,
                      group_claims: bool = False, require_assignment: bool = False,
                      cert_months: int = SAML_CERT_MONTHS) -> dict:
    """Crea la aplicación SAML de un proveedor SAML de StorageWeb, como la guía de Microsoft para Graph:

    1. la aplicación y su aplicación empresarial, desde la plantilla «no de la galería» (:data:`NON_GALLERY_TEMPLATE`);
    2. el inicio de sesión único en modo SAML y, si se pide, solo para quien esté asignado;
    3. en la aplicación: su identificador (``entity_id``, el Entity ID de StorageWeb), su dirección de vuelta
       (``acs_url``), los App Roles de StorageWeb (llegan en el atributo de rol) y, si se pide, los grupos;
    4. un certificado de firma (``cert_months``; como mucho, tres años), el activo;
    5. el rol ``StorageWeb.Admin`` para quien la registra.

    Devuelve ``tenant_id``, ``client_id``, ``metadata_url`` (sus metadatos, que lee quien llama), ``cert_expires``,
    ``role_mappings``, ``warnings``, ``steps`` y ``portal_url``. Si algo falla después de crearla,
    :class:`RegisterError` dice cuál es para borrarla."""
    claims = _claims(access_token)
    tenant_id, admin_oid = claims.get("tid", ""), claims.get("oid", "")
    if not tenant_id:
        raise RegisterError(_("Could not determine the tenant of the account that signed in."))
    created = _graph("POST", f"/applicationTemplates/{NON_GALLERY_TEMPLATE}/instantiate", access_token,
                     {"displayName": name})
    app, sp = created.get("application") or {}, created.get("servicePrincipal") or {}
    object_id, client_id = app.get("objectId") or app.get("id") or "", app.get("appId") or ""
    sp_id = sp.get("objectId") or sp.get("id") or ""
    if not (object_id and client_id and sp_id):
        raise RegisterError(_("Entra ID did not return the new application."))
    try:
        return _finish_saml(access_token, tenant_id, admin_oid, object_id, client_id, sp_id, name=name,
                            entity_id=entity_id, acs_url=acs_url, app_roles=app_roles, group_claims=group_claims,
                            require_assignment=require_assignment, months=cert_months)
    except RegisterError as exc:
        raise _created_but_failed(client_id, exc) from exc


def _finish_saml(access_token: str, tenant_id: str, admin_oid: str, object_id: str, client_id: str, sp_id: str, *,
                 name: str, entity_id: str, acs_url: str, app_roles: bool, group_claims: bool,
                 require_assignment: bool, months: int = SAML_CERT_MONTHS) -> dict:
    steps: list[dict] = []
    warnings: list[str] = []
    _note(steps, _("Application created in Entra ID"))
    _graph_settled("PATCH", f"/servicePrincipals/{sp_id}", access_token,
                   {"preferredSingleSignOnMode": "saml", "appRoleAssignmentRequired": bool(require_assignment)})
    _note(steps, _("Single sign-on with SAML") + (" · " + _("Only assigned users can sign in")
                                                   if require_assignment else ""))
    # Los App Roles que trae la plantilla (User, msiam_access) se quedan: se añaden los de StorageWeb
    current = _graph_settled("GET", f"/applications/{object_id}?$select=appRoles", access_token).get("appRoles") or []
    have = {(r.get("value") or "").lower() for r in current}
    roles = [_app_role(value, label, role, name) for value, label, role in APP_ROLES
             if value.lower() not in have] if app_roles else []
    body = {"identifierUris": [entity_id], "web": {"redirectUris": [acs_url]}, "appRoles": [*current, *roles]}
    if group_claims:
        body["groupMembershipClaims"] = "SecurityGroup"
    _graph_settled("PATCH", f"/applications/{object_id}", access_token, body)
    _note(steps, _("Its identifier (Entity ID) and return address (ACS)"))
    if roles:
        _note(steps, _("App Roles %(roles)s", roles=", ".join(r["value"] for r in roles)))
    if group_claims:
        _note(steps, _("The user's groups are sent"))
    cert = _new_signing_certificate(access_token, sp_id, name, months)
    cert_expires = cert["expires"]
    _note(steps, _("Signing certificate created"))
    try:   # la API para entrar desde VS Code con la cuenta de Windows (se activa aparte: desktop_sign_in)
        expose_desktop_api(access_token, {"id": object_id, "appId": client_id, "identifierUris": [entity_id]})
        _note(steps, _("Sign in from VS Code with the Windows account"))
    except RegisterError as exc:
        warnings.append(_("Sign-in from VS Code with the Windows account could not be prepared: %(error)s", error=exc))
        _note(steps, warnings[-1], False)
    admin_role = next((r["id"] for r in roles if r["value"] == ADMIN_ROLE), "")
    if admin_role and admin_oid:
        try:
            _graph_settled("POST", f"/servicePrincipals/{sp_id}/appRoleAssignedTo", access_token,
                           {"principalId": admin_oid, "resourceId": sp_id, "appRoleId": admin_role})
            _note(steps, _("You were assigned the %(role)s role", role=ADMIN_ROLE))
        except RegisterError as exc:
            warnings.append(_("You could not be assigned the %(role)s role: %(error)s", role=ADMIN_ROLE, error=exc))
            _note(steps, warnings[-1], False)
    return {"tenant_id": tenant_id, "client_id": client_id, "object_id": object_id, "sp_id": sp_id,
            "metadata_url": saml_metadata_url(tenant_id, client_id), "cert_expires": cert_expires,
            "cert_thumbprint": cert["thumbprint"],
            "role_mappings": dict(ROLE_MAPPINGS) if app_roles else {}, "warnings": warnings, "steps": steps,
            "portal_url": portal_url(client_id)}


def renew_saml_certificate(access_token: str, client_id: str, *, months: int = SAML_CERT_MONTHS) -> dict:
    """Un certificado de firma nuevo en la aplicación SAML ``client_id``, el activo desde ya (el anterior deja de
    usarse: StorageWeb tiene que releer los metadatos enseguida, y lo hace quien llama). ``{cert_expires,
    cert_thumbprint, metadata_url, tenant_id}``."""
    tenant_id = _claims(access_token).get("tid", "")
    app = _application(access_token, client_id, fields="appRoles")
    sp_id = _find_sp(access_token, client_id)
    if not sp_id:
        raise RegisterError(_("The application %(client)s has no enterprise application.", client=client_id))
    name = f"{app.get('displayName') or 'StorageWeb'} {datetime.now(timezone.utc):%Y-%m-%d}"
    cert = _new_signing_certificate(access_token, sp_id, name, months)
    return {"cert_expires": cert["expires"], "cert_thumbprint": cert["thumbprint"], "tenant_id": tenant_id,
            "metadata_url": saml_metadata_url(tenant_id, client_id)}


CERT_SOON_DAYS = 30      # un certificado que caduca antes, se renueva al reparar


def _key_thumbprints(key: dict) -> set[str]:
    """Las huellas SHA-1 (hexadecimal, minúsculas) de un ``keyCredential`` de Graph. Su ``customKeyIdentifier`` es
    binario (Edm.Binary): llega en base64 (los bytes de la huella), no en el hexadecimal de
    ``preferredTokenSigningKeyThumbprint``; por si acaso, también en hexadecimal; y, si trae el certificado (``key``),
    la de él."""
    found = set()
    ident = str(key.get("customKeyIdentifier") or "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{40}", ident):
        found.add(ident.lower())
    elif ident:
        try:
            found.add(base64.b64decode(ident, validate=True).hex())
        except (binascii.Error, ValueError):
            pass
    if key.get("key"):
        try:
            found.add(hashlib.sha1(base64.b64decode(str(key["key"]), validate=True)).hexdigest())  # noqa: S324 (huella X.509)
        except (binascii.Error, ValueError):
            pass
    return found


def _signing_ok(sp: dict) -> bool:
    """Si la aplicación empresarial tiene un certificado de firma activo que no caduca en :data:`CERT_SOON_DAYS`."""
    active = (sp.get("preferredTokenSigningKeyThumbprint") or "").strip().lower()
    if not active:
        return False
    soon = datetime.now(timezone.utc) + timedelta(days=CERT_SOON_DAYS)
    for key in sp.get("keyCredentials") or []:
        if (key.get("usage") or "").lower() not in ("sign", "verify"):
            continue
        end = key.get("endDateTime") or ""
        try:
            ends = datetime.fromisoformat(end.replace("Z", "+00:00"))
        except ValueError:
            continue
        if active in _key_thumbprints(key) and ends > soon:
            return True
    return False


def repair_saml_app(access_token: str, client_id: str, *, entity_id: str, acs_url: str, app_roles: bool = True,
                    cert_months: int = SAML_CERT_MONTHS) -> dict:
    """Revisa la aplicación SAML ``client_id`` y pone lo que le falte, sin tocar lo que ya está bien: el inicio de
    sesión único en modo SAML, el identificador (``entity_id``) y la dirección de vuelta (``acs_url``) de StorageWeb
    (se añaden a los que tenga), los App Roles de StorageWeb y un certificado de firma activo y que no caduque pronto.
    ``{fixed, warnings, steps, tenant_id, metadata_url, cert_thumbprint}`` (la huella del certificado en uso, nuevo o
    el de antes; vacía si no se supo)."""
    tenant_id = _claims(access_token).get("tid", "")
    app = _application(access_token, client_id, fields="identifierUris,web,appRoles,api")
    sp_id = _find_sp(access_token, client_id)
    if not sp_id:
        raise RegisterError(_("The application %(client)s has no enterprise application.", client=client_id))
    fixed: list[str] = []
    warnings: list[str] = []
    steps: list[dict] = []
    sp = _graph("GET", f"/servicePrincipals/{sp_id}?$select=id,preferredSingleSignOnMode,"
                       "preferredTokenSigningKeyThumbprint,keyCredentials", access_token)

    def sso_mode():
        if (sp.get("preferredSingleSignOnMode") or "") != "saml":
            _graph("PATCH", f"/servicePrincipals/{sp_id}", access_token, {"preferredSingleSignOnMode": "saml"})
            fixed.append(_("single sign-on with SAML"))

    def identifier():
        uris = list(app.get("identifierUris") or [])
        if entity_id not in uris:
            _graph("PATCH", f"/applications/{app['id']}", access_token, {"identifierUris": uris + [entity_id]})
            app["identifierUris"] = uris + [entity_id]        # la API de VS Code se añade después, sin quitarlo
            fixed.append(_("its identifier (Entity ID)"))

    def reply():
        uris = list((app.get("web") or {}).get("redirectUris") or [])
        if acs_url not in uris:
            _graph("PATCH", f"/applications/{app['id']}", access_token, {"web": {"redirectUris": uris + [acs_url]}})
            fixed.append(_("its return address (ACS)"))

    def roles():
        current = list(app.get("appRoles") or [])
        have = {(r.get("value") or "").lower() for r in current}
        name = app.get("displayName") or "StorageWeb"
        missing = [_app_role(value, label, role, name) for value, label, role in APP_ROLES if value.lower() not in have]
        if missing:
            _graph("PATCH", f"/applications/{app['id']}", access_token, {"appRoles": current + missing})
            fixed.append(_("App Roles %(roles)s", roles=", ".join(r["value"] for r in missing)))

    in_use = {"thumbprint": (sp.get("preferredTokenSigningKeyThumbprint") or "").strip().lower()}

    def certificate():
        if not _signing_ok(sp):
            name = f"{app.get('displayName') or 'StorageWeb'} {datetime.now(timezone.utc):%Y-%m-%d}"
            in_use["thumbprint"] = _new_signing_certificate(access_token, sp_id, name, cert_months)["thumbprint"]
            fixed.append(_("a new signing certificate"))

    _step(warnings, _("Single sign-on with SAML"), sso_mode, steps)
    _step(warnings, _("Its identifier (Entity ID)"), identifier, steps)
    _step(warnings, _("Its return address (ACS)"), reply, steps)
    if app_roles:
        _step(warnings, _("App Roles of StorageWeb"), roles, steps)
    _step(warnings, _("Signing certificate"), certificate, steps)
    _step(warnings, _("Sign in from VS Code with the Windows account"),
          lambda: fixed.extend(expose_desktop_api(access_token, app)), steps)
    return {"fixed": fixed, "warnings": warnings, "steps": steps, "tenant_id": tenant_id,
            "metadata_url": saml_metadata_url(tenant_id, client_id), "cert_thumbprint": in_use["thumbprint"]}
