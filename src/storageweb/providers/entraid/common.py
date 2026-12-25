"""Lo común de Microsoft Entra ID: endpoints a partir del tenant y cierre de sesión."""
from __future__ import annotations

import urllib.parse

from ..base import SSOProvider

# El inicio de sesión de la extensión de VS Code con la cuenta de Windows (ADR 0016)
DESKTOP_SCOPE = "access_as_user"                           # el permiso que expone la aplicación de StorageWeb
VSCODE_CLIENT_ID = "aebc6443-996d-45c2-90f0-388ff96faa56"  # la aplicación de VS Code (autorizada en su API)

MS_LOGIN = "https://login.microsoftonline.com"
MULTI_TENANT = {"common", "organizations", "consumers"}

# Los App Roles que crean el registro y «Reparar la aplicación» (register.APP_ROLES), uno por rol de serie, y su mapeo,
# que es también el de serie del role_mappings de un Entra ID (lo que deja «Restablecer»)
ADMIN_ROLE, USER_ROLE, NONE_ROLE = "StorageWeb.Admin", "StorageWeb.User", "StorageWeb.None"
APP_ROLE_MAPPINGS = {ADMIN_ROLE: "admin", USER_ROLE: "user", NONE_ROLE: "none"}


def endpoints(section: dict) -> dict:
    """Endpoints OAuth2 de Entra ID calculados a partir del tenant (o los configurados)."""
    tenant = section.get("tenant_id", "")
    return {
        "authorize": section.get("authorize_url") or f"{MS_LOGIN}/{tenant}/oauth2/v2.0/authorize",
        "token": section.get("token_url") or f"{MS_LOGIN}/{tenant}/oauth2/v2.0/token",
        "issuer": section.get("issuer") or f"{MS_LOGIN}/{tenant}/v2.0",
        "logout": section.get("logout_url") or f"{MS_LOGIN}/{tenant}/oauth2/v2.0/logout",
    }


class EntraIDProvider(SSOProvider):
    """Base de los proveedores SSO de Entra ID (``oauth2`` y ``msal``)."""

    def logout_url(self, post_logout_redirect_uri: str) -> str:
        query = urllib.parse.urlencode({"post_logout_redirect_uri": post_logout_redirect_uri})
        return f"{endpoints(self.cfg)['logout']}?{query}"


GRAPH_DEFAULT_SCOPE = "https://graph.microsoft.com/.default"


def custom_endpoints(section: dict) -> bool:
    """Si se usan direcciones propias (otro proveedor OIDC) en vez de las de Microsoft: entonces no hay Graph."""
    return any(section.get(k) for k in ("authorize_url", "token_url", "issuer"))


def app_token_request(section: dict, timeout: float) -> dict:
    """La respuesta de Microsoft al pedir un token de la aplicación (``client_credentials``) para Graph."""
    from . import oauth2  # noqa: PLC0415 (oauth2 importa este módulo)
    return oauth2._http_post(endpoints(section)["token"], {  # noqa: SLF001
        "grant_type": "client_credentials", "client_id": section.get("client_id", ""),
        "client_secret": section["client_secret"], "scope": GRAPH_DEFAULT_SCOPE}, timeout)

