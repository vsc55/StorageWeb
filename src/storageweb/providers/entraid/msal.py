"""Proveedor SSO basado en MSAL (librería oficial de Microsoft).

MSAL realiza descubrimiento de la autoridad por red al crear la aplicación, por lo que
requiere conexión con login.microsoftonline.com también al iniciar el login. La biblioteca
es el extra opcional ``[msal]``: sin él, «No disponible aquí».

MSAL comprueba ``state``, ``nonce`` y PKCE, y deja lo demás del id_token a la aplicación (desde su
versión 1.38): lo hace :func:`.oauth2.validate_claims`, lo mismo que con ``oauth2``.
"""
from __future__ import annotations

import importlib.util

from ..base import BASE_SCOPES, SSOError
from .common import MS_LOGIN, EntraIDProvider
from .oauth2 import GRANTED_KEY, validate_claims


def available() -> bool:
    """Si la biblioteca está instalada. Sin importarla: lo pregunta la página de Inicio de sesión al pintarse."""
    return importlib.util.find_spec("msal") is not None


def _msal_app(section: dict):
    import msal  # noqa: PLC0415 (tarda en cargar: solo si se usa)

    return msal.ConfidentialClientApplication(
        section["client_id"],
        authority=f"{MS_LOGIN}/{section['tenant_id']}",
        client_credential=section["client_secret"],
    )


class MSALProvider(EntraIDProvider):
    """El inicio de sesión con la biblioteca de Microsoft (``sso_library`` = ``msal``). Lo que devuelve MSAL se
    comprueba otra vez aquí (``validate_claims``): desde su versión 1.38 no mira para quién es el token ni si ha
    caducado."""

    name = "msal"

    def begin(self, redirect_uri: str) -> tuple[str, dict]:
        # MSAL añade openid/profile/offline_access por su cuenta y no admite que se pasen
        scopes = [s for s in self.cfg.get("scopes", []) if s not in BASE_SCOPES + ["offline_access"]]
        flow = _msal_app(self.cfg).initiate_auth_code_flow(scopes=scopes, redirect_uri=redirect_uri,
                                                           prompt="select_account")
        return flow["auth_uri"], {"sso_library": self.name, "msal": flow}

    def complete(self, flow: dict, args: dict) -> dict:
        try:
            result = _msal_app(self.cfg).acquire_token_by_auth_code_flow(flow["msal"], args)
        except ValueError as exc:
            raise SSOError("invalid_state", str(exc)) from exc
        if "error" in result:
            raise SSOError(str(result["error"]), str(result.get("error_description", "")))
        claims = result.get("id_token_claims")
        if not claims:
            raise SSOError("missing_id_token", "MSAL no devolvió id_token_claims")
        validate_claims(claims, self.cfg)
        return {**claims, GRANTED_KEY: result.get("scope")}
