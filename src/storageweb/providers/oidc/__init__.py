"""OAuth2 / OpenID Connect genérico: varios proveedores a la vez (Google, Keycloak, authentik, Okta, Auth0, GitLab…),
cada uno un método de inicio de sesión. ``method`` (la familia y su configuración), ``client`` (descubrimiento, claves, tokens) y
``presets`` (lo que se sabe de los conocidos)."""
from __future__ import annotations
from . import client, method, presets  # noqa: F401
