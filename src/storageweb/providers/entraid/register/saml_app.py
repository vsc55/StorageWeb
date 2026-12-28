"""La aplicación SAML: registrarla desde la plantilla «no de la galería», su certificado de firma (renovarlo) y
repararla.
"""
from __future__ import annotations

import base64
import binascii
from datetime import timedelta
import hashlib
import re
import time
import urllib.parse

from ....clock import parse_iso, utcnow
from ....i18n import _
from ..common import ADMIN_ROLE, MS_LOGIN
from ..oauth2 import unverified_claims
from . import http
from .http import GRAPH, RegisterError, _message, portal_url
from .login_app import APP_ROLES, ROLE_MAPPINGS, _app_role, expose_desktop_api
from .steps import _application, _created_but_failed, _find_sp, _note, _step


# La plantilla «no de la galería» (Aplicaciones empresariales → Nueva aplicación → Crear la suya propia → «Integrar
# cualquier otra aplicación»): crea la aplicación y su aplicación empresarial juntas, lista para el SSO SAML. Su id es
# el mismo en todos los tenants (Microsoft: «Configure SAML-based single sign-on using Microsoft Graph»)
NON_GALLERY_TEMPLATE = "8adf8e6e-67b2-4cf2-a259-e3dc5476c621"


SAML_CERT_MONTHS = 36             # lo más que deja addTokenSigningCertificate (tres años), y lo de serie


REPLICATION_TRIES, REPLICATION_WAIT_SECONDS = 8, 3       # lo recién creado tarda unos segundos en verse en Graph


def saml_metadata_url(tenant_id: str, client_id: str) -> str:
    """Los metadatos SAML de una aplicación de Entra ID (su «App Federation Metadata Url»): el emisor, la dirección de
    entrada y el certificado activo de esa aplicación."""
    tenant, app = urllib.parse.quote(tenant_id, safe=""), urllib.parse.quote(client_id, safe="")
    return f"{MS_LOGIN}/{tenant}/federationmetadata/2007-06/federationmetadata.xml?appid={app}"


def _graph_settled(method: str, path: str, token: str, body: dict | None = None) -> dict:
    """:func:`_graph` reintentando mientras Graph aún no ve lo recién creado (404, o «does not exist»)."""
    for attempt in range(REPLICATION_TRIES):
        status, data = http._request(method, f"{GRAPH}{path}", token=token, body=body)
        if status in (200, 201, 204):
            return data
        message = _message(data)
        if attempt == REPLICATION_TRIES - 1 or not (status == 404 or "does not exist" in message.lower()):
            raise RegisterError(message or f"HTTP {status}")
        time.sleep(REPLICATION_WAIT_SECONDS)
    return {}


def cert_months(months) -> int:
    """Los meses de un certificado nuevo, entre 1 y :data:`SAML_CERT_MONTHS`."""
    try:
        return max(1, min(SAML_CERT_MONTHS, int(months or SAML_CERT_MONTHS)))
    except (TypeError, ValueError):
        return SAML_CERT_MONTHS


def _new_signing_certificate(access_token: str, sp_id: str, name: str, months: int = SAML_CERT_MONTHS) -> dict:
    """Un certificado de firma SAML nuevo en la aplicación empresarial, que pasa a ser el activo, de ``months`` meses
    (como mucho, tres años: un día menos, para no pasarse). ``{expires_at, thumbprint}``: cuándo caduca (ISO 8601) y su
    huella SHA-1 (hexadecimal, minúsculas: la del que está en uso)."""
    months = cert_months(months)
    days = 30 * months if months < SAML_CERT_MONTHS else 365 * 3 - 1
    end = (utcnow() + timedelta(days=days)).replace(microsecond=0)
    cert = _graph_settled("POST", f"/servicePrincipals/{sp_id}/addTokenSigningCertificate", access_token,
                          {"displayName": f"CN={name}"[:256], "endDateTime": end.isoformat()})
    thumbprint = cert.get("thumbprint") or next(iter(_key_thumbprints(cert)), "")
    if not thumbprint:
        raise RegisterError(_("Entra ID did not return the thumbprint of the new certificate."))
    _graph_settled("PATCH", f"/servicePrincipals/{sp_id}", access_token,
                   {"preferredTokenSigningKeyThumbprint": thumbprint})
    return {"expires_at": cert.get("endDateTime") or end.isoformat(), "thumbprint": thumbprint.lower()}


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

    Devuelve ``tenant_id``, ``client_id``, ``metadata_url`` (sus metadatos, que lee quien llama), ``cert_expires_at``,
    ``role_mappings``, ``warnings``, ``steps`` y ``portal_url``. Si algo falla después de crearla,
    :class:`RegisterError` dice cuál es para borrarla."""
    claims = unverified_claims(access_token)
    tenant_id, admin_oid = claims.get("tid", ""), claims.get("oid", "")
    if not tenant_id:
        raise RegisterError(_("Could not determine the tenant of the account that signed in."))
    created = http._graph("POST", f"/applicationTemplates/{NON_GALLERY_TEMPLATE}/instantiate", access_token,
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
    """Deja lista una aplicación SAML recién creada: su identificador y su dirección, los App Roles, el certificado y
    a quien la registra, asignado como administrador. Devuelve lo que hay que guardar y los pasos dados.

    ``RegisterError`` si falla algo imprescindible. Que no se pueda preparar VS Code o asignar el rol solo queda en
    ``warnings``."""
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
    cert_expires_at = cert["expires_at"]
    _note(steps, _("Signing certificate created"))
    try:   # la API para entrar desde VS Code con la cuenta de Windows (se activa aparte: desktop_login)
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
            "metadata_url": saml_metadata_url(tenant_id, client_id), "cert_expires_at": cert_expires_at,
            "cert_thumbprint": cert["thumbprint"],
            "role_mappings": dict(ROLE_MAPPINGS) if app_roles else {}, "warnings": warnings, "steps": steps,
            "portal_url": portal_url(client_id)}


def rotate_saml_certificate(access_token: str, client_id: str, *, months: int = SAML_CERT_MONTHS) -> dict:
    """Un certificado de firma nuevo en la aplicación SAML ``client_id``, el activo desde ya (el anterior deja de
    usarse: StorageWeb tiene que releer los metadatos enseguida, y lo hace quien llama). ``{cert_expires_at,
    cert_thumbprint, metadata_url, tenant_id}``."""
    tenant_id = unverified_claims(access_token).get("tid", "")
    app = _application(access_token, client_id, fields="appRoles")
    sp_id = _find_sp(access_token, client_id)
    if not sp_id:
        raise RegisterError(_("The application %(client)s has no enterprise application.", client=client_id))
    name = f"{app.get('displayName') or 'StorageWeb'} {utcnow():%Y-%m-%d}"
    cert = _new_signing_certificate(access_token, sp_id, name, months)
    return {"cert_expires_at": cert["expires_at"], "cert_thumbprint": cert["thumbprint"], "tenant_id": tenant_id,
            "metadata_url": saml_metadata_url(tenant_id, client_id)}


CERT_RENEW_DAYS = 30      # un certificado que caduca antes, se renueva al reparar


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
    """Si la aplicación empresarial tiene un certificado de firma activo que no caduca en :data:`CERT_RENEW_DAYS`."""
    active = (sp.get("preferredTokenSigningKeyThumbprint") or "").strip().lower()
    if not active:
        return False
    soon = utcnow() + timedelta(days=CERT_RENEW_DAYS)
    for key in sp.get("keyCredentials") or []:
        if (key.get("usage") or "").lower() not in ("sign", "verify"):
            continue
        ends = parse_iso(key.get("endDateTime"))
        if ends is not None and active in _key_thumbprints(key) and ends > soon:
            return True
    return False


def repair_saml_app(access_token: str, client_id: str, *, entity_id: str, acs_url: str, app_roles: bool = True,
                    cert_months: int = SAML_CERT_MONTHS) -> dict:
    """Revisa la aplicación SAML ``client_id`` y pone lo que le falte, sin tocar lo que ya está bien: el inicio de
    sesión único en modo SAML, el identificador (``entity_id``) y la dirección de vuelta (``acs_url``) de StorageWeb
    (se añaden a los que tenga), los App Roles de StorageWeb y un certificado de firma activo y que no caduque pronto.
    ``{fixed, warnings, steps, tenant_id, metadata_url, cert_thumbprint}`` (la huella del certificado en uso, nuevo o
    el de antes; vacía si no se supo)."""
    tenant_id = unverified_claims(access_token).get("tid", "")
    app = _application(access_token, client_id, fields="identifierUris,web,appRoles,api")
    sp_id = _find_sp(access_token, client_id)
    if not sp_id:
        raise RegisterError(_("The application %(client)s has no enterprise application.", client=client_id))
    fixed: list[str] = []
    warnings: list[str] = []
    steps: list[dict] = []
    sp = http._graph("GET", f"/servicePrincipals/{sp_id}?$select=id,preferredSingleSignOnMode,"
                       "preferredTokenSigningKeyThumbprint,keyCredentials", access_token)

    def sso_mode():
        if (sp.get("preferredSingleSignOnMode") or "") != "saml":
            http._graph("PATCH", f"/servicePrincipals/{sp_id}", access_token, {"preferredSingleSignOnMode": "saml"})
            fixed.append(_("single sign-on with SAML"))

    def identifier():
        uris = list(app.get("identifierUris") or [])
        if entity_id not in uris:
            http._graph("PATCH", f"/applications/{app['id']}", access_token, {"identifierUris": uris + [entity_id]})
            app["identifierUris"] = uris + [entity_id]        # la API de VS Code se añade después, sin quitarlo
            fixed.append(_("its identifier (Entity ID)"))

    def reply():
        uris = list((app.get("web") or {}).get("redirectUris") or [])
        if acs_url not in uris:
            http._graph("PATCH", f"/applications/{app['id']}", access_token, {"web": {"redirectUris": uris + [acs_url]}})
            fixed.append(_("its return address (ACS)"))

    def roles():
        current = list(app.get("appRoles") or [])
        have = {(r.get("value") or "").lower() for r in current}
        name = app.get("displayName") or "StorageWeb"
        missing = [_app_role(value, label, role, name) for value, label, role in APP_ROLES if value.lower() not in have]
        if missing:
            http._graph("PATCH", f"/applications/{app['id']}", access_token, {"appRoles": current + missing})
            fixed.append(_("App Roles %(roles)s", roles=", ".join(r["value"] for r in missing)))

    in_use = {"thumbprint": (sp.get("preferredTokenSigningKeyThumbprint") or "").strip().lower()}

    def certificate():
        if not _signing_ok(sp):
            name = f"{app.get('displayName') or 'StorageWeb'} {utcnow():%Y-%m-%d}"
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
