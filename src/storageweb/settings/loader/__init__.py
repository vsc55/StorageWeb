"""Lectura, combinación y validación de la configuración.

Capas, de menor a mayor prioridad (cada una gana campo a campo sobre las anteriores):

    DEFAULTS  <  ajustes web (SQLite, solo RUNTIME_SECTIONS)  <  config.json  <  variables de entorno

Un campo fijado en config.json o en el entorno queda **bloqueado**: la web lo muestra pero no lo
puede cambiar. Combinar capas: ``layers.py``; variables de entorno: ``env.py``.

Un módulo por tema; este, solo reexporta lo que se usa desde fuera (``loader.load_config``, ``loader.normalize``…):

* ``reading.py``        — leer config.json y las capas (también descifradas), cargar la configuración
* ``combine.py``        — :func:`normalize`: combinar las capas (las entidades y las listas de proveedores aparte) y
  validar cada sección, en orden
* ``values.py``         — los validadores de un valor (rutas, enteros, listas, redes, direcciones, horarios…)
* ``secret_keys.py``    — la clave de los secretos y tapar los secretos
* ``check_startup.py``  — el arranque (servidor, sesión, carpeta de datos, base de datos)
* ``check_storage.py``  — las carpetas, las ubicaciones y la búsqueda
* ``check_access.py``   — los permisos, la papelera y los enlaces
* ``check_security.py`` — la seguridad, los métodos de inicio de sesión, la red, la auditoría, la integridad y las
  vulnerabilidades
* ``check_system.py``   — el mantenimiento, las notificaciones, el visor, las métricas, la marca y lo general
"""
from __future__ import annotations
from .reading import (  # noqa: F401
    decrypted_layers,
    default_config_path,
    load_config,
    read_config_file,
)
from .combine import (  # noqa: F401
    ENTITY_KEYS,
    normalize,
)
from .values import (  # noqa: F401
    _log,
    _resolve,
    _schedule,
    _tables,
    _url,
    PAGE_SIZE_LIMITS,
    PAGE_SIZE_OPTIONS,
    SCHEDULE_MAX_MINUTES,
    SCHEDULE_MIN_MINUTES,
)
from .secret_keys import (  # noqa: F401
    ensure_secret_key,
    mask_secrets,
    SECRET_KEY_MIN,
    secretbox_like,
)
from . import check_startup  # noqa: F401
from .check_storage import (  # noqa: F401
    _browse,
    _locations,
    _storage,
    LOCATION_DESCRIPTION_MAX,
    LOCATION_SEARCH,
    SEARCH_ENGINES,
    SHARE_ADDRESS_RE,
    STORAGE_RANGES,
)
from .check_access import (  # noqa: F401
    _permissions,
    _sharing,
    _trash,
)
from .check_security import (  # noqa: F401
    _advisories,
    _audit,
    _integrity,
    _network,
    _security,
    password_settings,
)
from .check_system import (  # noqa: F401
    _general,
    _maintenance,
    _notifications,
    _preview,
    EMAIL_RE,
    EVENT_KEY_RE,
    GUID_OR_DOMAIN_RE,
    PREVIEW_MAX_MB,
    PROFILE_RE,
    TELEGRAM_CHAT_RE,
    TELEGRAM_TOKEN_RE,
)
