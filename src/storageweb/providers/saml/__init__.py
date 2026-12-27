"""SAML 2.0: varios proveedores a la vez (AD FS, Entra ID, Okta, Google Workspace, Keycloak, authentik…), cada uno una
forma de entrar. ``method`` (la familia y su configuración), ``metadata`` (los del proveedor y los de StorageWeb) y
``protocol`` (la petición y la respuesta, con su firma: el extra ``[saml]``)."""
from __future__ import annotations
from . import metadata, method, protocol  # noqa: F401
