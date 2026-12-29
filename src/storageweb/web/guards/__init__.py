"""Protecciones HTTP: quién pide, su sesión, CSRF, control de acceso y cabeceras de seguridad. Un módulo por tema;
este, solo reexporta lo que usan las vistas, la API y ``web/__init__`` (``guards.audit_event``…):

* ``common.py``       — la IP de quien pide y cortar con un motivo (``deny``, ``X-StorageWeb-Reason``)
* ``current_user.py`` — quién pide: la cookie de sesión, un token (``Bearer``) o la unidad de red (``Basic``)
* ``login_session.py``— abrir y cerrar la sesión (su fila en ``sessions``)
* ``csrf.py``         — el token CSRF de los formularios y de ``X-CSRF-Token``
* ``locale.py``       — el idioma de la petición
* ``access.py``       — los decoradores (``login_required``, ``admin_required``), volver al login, ``next`` seguro
* ``file_access.py``  — la carpeta, la ruta, el elemento y los permisos de una petición de archivos; Integridad; el
  corte de las descargas largas
* ``gates.py``        — antes de todo: las IP bloqueadas y el modo mantenimiento (restaurar)
* ``headers.py``      — las cabeceras de seguridad (CSP…) de cada respuesta
* ``auditing.py``     — apuntar en la auditoría lo que hace quien pide
"""
from __future__ import annotations
from .common import (  # noqa: F401
    client_ip,
    deny,
    REASON_HEADER,
    request_via,
    wants_json,
)
from .current_user import (  # noqa: F401
    _DAV_CACHE,
    _load_dav_user,
    _load_token_user,
    _session_over,
    admin_token_network_ok,
    CONNECT_ENDPOINTS,
    DAV_BLUEPRINT,
    DAV_CACHE_SECONDS,
    load_current_user,
    METRICS_ENDPOINT,
    network_ok,
    PASSIVE_ENDPOINTS,
    SSO_POST_ENDPOINTS,
    TOKEN_BLUEPRINTS,
)
from .login_session import (  # noqa: F401
    clear_session,
    end_session,
    start_session,
    TOUCH_SECONDS,
)
from .csrf import (  # noqa: F401
    check_csrf,
    csrf_ok,
    csrf_token,
)
from .locale import (  # noqa: F401
    reset_request_locale,
    select_locale,
)
from .access import (  # noqa: F401
    admin_required,
    login_required,
    needs_login,
    require_api_tokens,
    require_write,
    safe_next,
    to_login,
    user_or_404,
)
from .file_access import (  # noqa: F401
    _attempt,
    missing_reason,
    rel_or_404,
    release_locks,
    require_available,
    require_dir,
    require_perms,
    require_preconditions,
    require_transfer_perms,
    require_unblocked,
    root_by_key_or_404,
    root_or_404,
    root_perms,
    stat_or_fail,
    transfer_guard,
    TransferGuard,
)
from .gates import (  # noqa: F401
    ip_gate,
    maintenance_gate,
    request_service,
    service_gate,
)
from .headers import (  # noqa: F401
    FRAMED_BY_PROVIDER,
    NO_FLASH_HASH,
    NO_FLASH_STYLE,
    set_security_headers,
)
from .auditing import (  # noqa: F401
    audit_event,
    audit_path,
    with_via,
)
