"""El flujo de código de dispositivo: el administrador entra en Microsoft desde cualquier navegador escribiendo un
código, con un cliente público de Microsoft.
"""
from __future__ import annotations

from ....i18n import _
from ..common import MS_LOGIN
from . import http
from .http import RegisterError, _message


# Microsoft Graph Command Line Tools (el cliente de Connect-MgGraph): cliente público de
# Microsoft que admite el flujo de código de dispositivo y cualquier permiso delegado de Graph.
DEVICE_CLIENT_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"


DEVICE_AUTHORITY = f"{MS_LOGIN}/organizations/oauth2/v2.0"


DEVICE_LOGIN_URL = "https://microsoft.com/devicelogin"     # donde se escribe el código (si Microsoft no la dice)


REGISTER_SCOPES = ("https://graph.microsoft.com/Application.ReadWrite.All "
                   "https://graph.microsoft.com/DelegatedPermissionGrant.ReadWrite.All "
                   "https://graph.microsoft.com/AppRoleAssignment.ReadWrite.All")


def device_start(scopes: str = REGISTER_SCOPES, client_id: str = DEVICE_CLIENT_ID,
                 authority: str = DEVICE_AUTHORITY) -> dict:
    """Pide un código. Devuelve user_code, verification_uri, device_code, expires_in, interval. De serie, para
    registrar aplicaciones; las notificaciones lo usan para conectar un buzón (``Mail.Send``)."""
    status, data = http._request("POST", f"{authority}/devicecode", form={"client_id": client_id, "scope": scopes})
    if status != 200 or "device_code" not in data:
        raise RegisterError(_message(data) or _("Microsoft did not return a sign-in code."))
    return data


def device_poll(device_code: str, client_id: str = DEVICE_CLIENT_ID, authority: str = DEVICE_AUTHORITY) -> dict:
    """Un intento de canjear el código. Devuelve el cuerpo tal cual (``error`` o ``access_token``)."""
    _status, data = http._request("POST", f"{authority}/token", form={
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        "client_id": client_id, "device_code": device_code})
    return data
