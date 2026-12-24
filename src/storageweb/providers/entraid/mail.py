"""Correo por Microsoft 365 con Microsoft Graph (``sendMail``): lo de hablar con Microsoft. Guardar la cuenta
conectada y adaptarlo a las notificaciones es de ``core/notifications/m365``.

* :func:`send` — envía como un buzón (token de aplicación con ``Mail.Send`` de aplicación) o como la cuenta
  conectada (``/me/sendMail``, ``Mail.Send`` delegado).
* :func:`app_token` — el token de la aplicación (el mismo, con su caché, que el del directorio del inicio de sesión).
* :func:`refresh` — renueva el token de la cuenta conectada con su *refresh token* (Microsoft puede dar otro).
* :func:`device_client` — con qué cliente y autoridad inicia sesión la cuenta (código de dispositivo).
* :func:`app_checks` — la comprobación de la aplicación sin enviar nada (con las piezas de la prueba de Entra ID).

Las peticiones son las de Entra ID (``register.http._request``, sobre :mod:`storageweb.httpclient`); un fallo es
:class:`MailError`, con el motivo."""
from __future__ import annotations

import urllib.parse

from ...i18n import _
from ..base import SSOError
from . import common, directory, oauth2, register
from .check import _app_roles, _result, applying_result, metadata_result, secret_result

# Lo que pide la cuenta que envía: enviar como ella y seguir haciéndolo sin volver a iniciar sesión
USER_SCOPES = "https://graph.microsoft.com/Mail.Send offline_access openid profile"
MAIL_SEND = "Mail.Send"
TIMEOUT = 20.0


class MailError(Exception):
    """Microsoft no lo hizo (sin red, Microsoft caído, sin permiso…): el texto es el motivo."""


def _call(method: str, url: str, **kwargs) -> tuple[int, dict]:
    try:
        return register.http._request(method, url, timeout=TIMEOUT, **kwargs)  # noqa: SLF001 (las peticiones de Entra ID)
    except register.RegisterError as exc:
        raise MailError(str(exc)) from exc


def device_client(user_client_id: str = "", user_tenant: str = "") -> tuple[str, str]:
    """El cliente y la autoridad con que se inicia sesión con la cuenta: la aplicación propia del modo cuenta (si la
    hay) en su tenant; si no, el cliente público de Microsoft Graph en cualquier organización."""
    if user_client_id:
        return user_client_id, f"{common.MS_LOGIN}/{user_tenant or 'organizations'}/oauth2/v2.0"
    return register.DEVICE_CLIENT_ID, register.DEVICE_AUTHORITY


def is_public_client(client_id: str) -> bool:
    """Si se inició sesión con el cliente público de Microsoft Graph (no con una aplicación propia)."""
    return client_id == register.DEVICE_CLIENT_ID


def claims(token: str) -> dict:
    """Lo que dice un token (sin comprobar su firma: es para mostrarlo); ``{}`` si no se lee."""
    try:
        return oauth2.decode_jwt_claims(token)
    except SSOError:
        return {}


def can_send(token: str) -> bool:
    """Si el token de la cuenta deja enviar correo como ella (``Mail.Send`` delegado)."""
    return MAIL_SEND in str(claims(token).get("scp") or "").split()


def refresh(authority: str, client_id: str, refresh_token: str) -> dict:
    """Un token nuevo de la cuenta: ``{"access_token", "expires_in", "refresh_token"}`` (este, si Microsoft dio uno
    nuevo). :class:`MailError` si no lo da (hay que volver a iniciar sesión)."""
    status, data = _call("POST", f"{authority or register.DEVICE_AUTHORITY}/token", form={
        "grant_type": "refresh_token", "client_id": client_id or register.DEVICE_CLIENT_ID,
        "refresh_token": refresh_token, "scope": USER_SCOPES})
    if status != 200 or "access_token" not in data:
        raise MailError(f"Entra ID: {register._message(data) or f'HTTP {status}'} "  # noqa: SLF001
                        "(sign in with the account again)")
    return data


def app_token(entra_app: dict) -> str:
    """El token de la aplicación (``entra_app``: ``tenant_id``, ``client_id``, ``client_secret``, como los de Entra ID)."""
    try:
        return directory.app_token(entra_app)
    except register.RegisterError as exc:
        raise MailError(f"Entra ID: {exc}") from exc


def send(token: str, to: list[str], subject: str, html: str, sender: str | None = None) -> None:
    """Envía el correo: como ``sender`` (token de aplicación) o, sin él, como la cuenta del token. Con varios
    destinatarios, en copia oculta (nadie ve a los demás)."""
    people = [{"emailAddress": {"address": a}} for a in to]
    message = {"subject": subject, "body": {"contentType": "HTML", "content": html},
               ("toRecipients" if len(to) == 1 else "bccRecipients"): people}
    url = (f"{register.GRAPH}/users/{urllib.parse.quote(sender)}/sendMail" if sender
           else f"{register.GRAPH}/me/sendMail")
    status, data = _call("POST", url, token=token, body={"message": message, "saveToSentItems": False})
    if status not in (200, 202):
        raise MailError(f"Microsoft Graph: {register._message(data) or f'HTTP {status}'}")  # noqa: SLF001


def app_checks(entra_app: dict, secret_is_new: bool) -> tuple[list[dict], bool]:
    """La aplicación del correo, sin enviar nada: el tenant (sus metadatos), el secreto, que la aplicación existe,
    el permiso ``Mail.Send`` de aplicación (``fixable`` si falta: lo arregla *Reparar*) y los que sobran. Devuelve
    ``(resultados, acabado)``: con ``acabado``, lo de después (el remitente, la caducidad) no se mira."""
    results = [metadata_result(f"{common.MS_LOGIN}/{entra_app['tenant_id']}/v2.0/.well-known/openid-configuration", TIMEOUT)]
    if not results[0]["ok"]:
        return results, True
    if not entra_app.get("client_secret"):
        results.append({**_result("secret", False, _("There is no client secret.")), "fixable": True})
        return results, True
    try:
        body = common.app_token_request(entra_app, TIMEOUT)
    except SSOError as exc:
        results.append(_result("secret", None, _("The secret could not be checked: %(error)s", error=exc)))
        return results, True
    if "AADSTS700016" in str(body.get("error_description") or ""):
        results.append(_result("client", False, _("The Client ID does not exist in this tenant.")))
        return results, True
    if body.get("access_token"):
        results.append(_result("client", True, _("The application exists in the tenant.")))
    results.append(secret_result(body, secret_is_new))
    if body.get("access_token"):
        roles = _app_roles(body["access_token"])
        if MAIL_SEND in roles:
            results.append(_result("mail_send", True, _("Application permission Mail.Send granted with admin "
                                                        "consent.")))
        elif secret_is_new:
            # Recién registrada o reparada: el permiso tarda unos minutos en llegar a los tokens de Microsoft
            results.append(applying_result("mail_send", MAIL_SEND))
        else:
            results.append({**_result("mail_send", False, _("Application permission Mail.Send is not granted with "
                                                            "admin consent.")), "fixable": True})
        extra = sorted(roles - {MAIL_SEND})
        if extra:
            results.append({**_result("extra_permissions", None, _(
                "The application also has application permissions that sending email does not use: %(perms)s. "
                "Remove them in the Entra admin center if nothing else needs them (least privilege).",
                perms=", ".join(extra))), "info": True})
    return results, False
