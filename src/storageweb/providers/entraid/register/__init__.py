"""Registro automático de StorageWeb como aplicación de Entra ID (por Microsoft Graph, con el token delegado de un
administrador que entra con el código de dispositivo). Un módulo por pieza: ``http`` (las peticiones a Microsoft, la
única puerta: los tests sustituyen ``http._request``/``http._graph``), ``device`` (el código de dispositivo),
``steps`` (los pasos comunes: el service principal, los permisos, los secretos, el informe de pasos), ``login_app``
(la aplicación de inicio de sesión OpenID Connect y la API de VS Code), ``mail_app`` (la del correo) y ``saml_app``
(la SAML y su certificado). Este ``__init__`` solo reexporta lo que se usa fuera.
"""
from __future__ import annotations
from .http import (  # noqa: F401
    _graph,
    _message,
    _request,
    GRAPH,
    GRAPH_APP_ID,
    portal_url,
    RegisterError,
    TIMEOUT,
)
from .device import (  # noqa: F401
    DEVICE_AUTHORITY,
    DEVICE_CLIENT_ID,
    DEVICE_LOGIN_URL,
    device_poll,
    device_start,
    REGISTER_SCOPES,
)
from .steps import (  # noqa: F401
    _graph_sp_id,
    _note,
    _step,
    APPLICATION_READ_ALL,
    DIRECTORY_ROLES,
    GROUP_READ_ALL,
    rotate_secret,
    secret_expiry,
    SECRET_MONTHS,
    SP_TAGS,
    USER_READ_ALL,
)
from .login_app import (  # noqa: F401
    APP_ROLES,
    DESKTOP_SCOPE,
    expose_desktop_api,
    grant_group_read,
    ID_TOKEN_CLAIMS,
    register_app,
    repair_app,
    role_description,
    ROLE_MAPPINGS,
    LOGIN_SCOPES,
    VSCODE_CLIENT_ID,
)
from .mail_app import (  # noqa: F401
    MAIL_ACCESS,
    mail_access,
    MAIL_DELEGATED,
    MAIL_SCOPES,
    MAIL_SEND_ROLE,
    MAIL_SEND_SCOPE,
    OFFLINE_ACCESS_SCOPE,
    register_mail_app,
    repair_mail_app,
)
from .saml_app import (  # noqa: F401
    _signing_ok,
    cert_months,
    CERT_RENEW_DAYS,
    NON_GALLERY_TEMPLATE,
    register_saml_app,
    rotate_saml_certificate,
    repair_saml_app,
    REPLICATION_TRIES,
    REPLICATION_WAIT_SECONDS,
    SAML_CERT_MONTHS,
    saml_metadata_url,
)
