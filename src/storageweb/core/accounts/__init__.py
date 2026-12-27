"""Cuentas de usuario: entrar (con contraseña o con un proveedor), su rol y sus grupos, y la gestión del
administrador. Lo propio de cada método de inicio de sesión (comprobar la contraseña, validar la vuelta del SSO,
qué grupos trae…) está en su proveedor (``providers/<método>/``, :class:`providers.AuthMethod`); aquí, lo común.
Un módulo por tema; este, solo reexporta lo que se usa desde fuera (``accounts.login_sso``…):

* ``common.py``         — ``AccountError``
* ``auth_methods.py`` — los métodos de inicio de sesión: cuáles hay, sus nombres, si guardan contraseña; su aviso
* ``roles.py``          — el rol y los grupos según lo que manda el método al entrar
* ``password.py``       — entrar con usuario y contraseña (local, PAM, LDAP…)
* ``sso.py``            — entrar con un proveedor (OIDC, Entra ID, SAML): la cuenta, su rol, sus grupos, renombrarla
* ``manage.py``         — crear, cambiar, eliminar cuentas (el administrador, la CLI): las reglas y el último admin
* ``blocks.py``         — bloquear una cuenta un tiempo (Seguridad → Bloqueos) y activarla sola a su hora
* ``directory.py``      — importar del directorio de un proveedor y revisar las cuentas contra él
* ``page.py``           — lo que enseña la página de la administración
* ``login_state.py``   — lo que mandó cada proveedor en el último inicio de sesión

Todas las funciones reciben la conexión SQLite como primer argumento.
"""
from __future__ import annotations
from .common import (  # noqa: F401
    _log,
    AccountError,
)
from .auth_methods import (  # noqa: F401
    default_source,
    Labels,
    method,
    methods,
    profile_from_provider,
    source_labels,
    sources,
    stores_password,
)
from .roles import (  # noqa: F401
    _group_rows,
    password_role,
    resolve_role,
)
from .password import (  # noqa: F401
    authenticate_password,
    test_password,
)
from .sso import (  # noqa: F401
    complete_sso,
    login_detail,
    login_sso,
    refresh_group_details,
    rename_account,
    test_sso,
)
from .blocks import (  # noqa: F401
    block,
    is_blocked,
    unblock,
)
from .blocks import detail as block_detail  # noqa: F401
from .manage import (  # noqa: F401
    _guard_last_admin,
    check_folder,
    check_home_path,
    create_account,
    create_service_account,
    delete_account,
    folder_owner,
    UNSET,
    set_enabled,
    set_password,
    set_role,
    update_account,
)
