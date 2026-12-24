"""Implementaciones del SSO de Entra ID: ``oauth2`` (propia, por defecto) y ``msal`` (de Microsoft)."""
from __future__ import annotations

from ..base import SSOError, SSOProvider
from .msal import MsalProvider
from .oauth2 import OAuth2Provider

SSO_LIBRARIES: dict[str, type[SSOProvider]] = {
    OAuth2Provider.name: OAuth2Provider,
    MsalProvider.name: MsalProvider,
}


def get_sso_library(section: dict, name: str | None = None) -> SSOProvider:
    cls = SSO_LIBRARIES.get(name or section["sso_library"])
    if cls is None:
        raise SSOError("unknown_provider", f"Proveedor SSO desconocido: {name or section['sso_library']}")
    return cls(section)
