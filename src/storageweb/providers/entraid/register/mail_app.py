"""La aplicación del correo de las notificaciones (Mail.Send): registrarla y repararla.
"""
from __future__ import annotations

from ....i18n import _
from ..oauth2 import unverified_claims
from . import http
from .http import GRAPH_APP_ID, RegisterError, portal_url
from .steps import (SECRET_MONTHS, _add_secret, _application, _created_but_failed, _ensure_access, _ensure_sp,
    _grant_delegated, _grant_role, _graph_sp_id, _note, _read_expiry, _step, rotate_secret)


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
    en Exchange, ver la guía). Devuelve tenant_id, client_id, avisos y, si lo crea, client_secret y secret_expires_at."""
    tenant_id = unverified_claims(access_token).get("tid", "")
    if not tenant_id:
        raise RegisterError(_("Could not determine the tenant of the account that signed in."))
    app = http._graph("POST", "/applications", access_token, {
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
    "secret_expires_at"?}``."""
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
            http._graph("PATCH", f"/applications/{app['id']}", access_token, {"isFallbackPublicClient": True})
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
