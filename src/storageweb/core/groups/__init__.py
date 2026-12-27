"""Grupos: alta y edición, pertenencias manuales y sincronizadas, y acceso a carpetas compartidas.

Modelo:

* Un grupo se nombra por su ``uid`` (lo que guardan las carpetas compartidas, las cuotas por grupo, la lista
  efectiva de cada persona y config.json; ADR 0023), tiene un ``label`` visible que se puede cambiar y un origen:
  ``local`` (miembros a mano) o un método de inicio de sesión que trae grupos (``AuthMethod.external_groups``:
  Entra ID con Object ID o App Role, PAM con el grupo del sistema…). Uno que aún no está dado de alta se nombra por
  su identificador externo (``detected``).
* Las pertenencias son ``manual`` (las pone un admin) o ``sync`` (llegan al iniciar sesión). Al
  sincronizar solo se reemplazan las ``sync``.
* El grupo de serie (``builtin``, uid fijo ``uids.GROUP_ADMINS``) no se borra; de él solo se cambian el nombre
  visible y la descripción: sus miembros son los usuarios con rol admin. Añadir o quitar a alguien cambia su rol; el control de acceso lo añade en tiempo de
  ejecución (``storage.available_roots``) para que nunca se desincronice del rol.
* ``users.effective_groups`` es la lista efectiva: ``users.external_groups`` (lo que dice el proveedor, para
  que sigan funcionando las carpetas que referencian Object IDs) más los uid de sus grupos.

Es **la única puerta** a los datos de los grupos (tabla ``groups`` y ``user_groups``): nada fuera de ``db/`` y de este
paquete importa ``db/repositories/groups`` (lo vigila ``tests/unit/test_data_doors.py``). Y también a los grupos de los
directorios de los proveedores (Entra ID…): buscarlos, sus nombres y detalles, y los roles de la aplicación que mandan
junto a ellos (:func:`directories` y siguientes), así la web y la CLI no hablan con un proveedor por su cuenta.

Un módulo por tema; este, solo reexporta lo que se usa desde fuera (``group_core.find``…):

* ``common.py``       — lo de cualquier grupo: su nombre, su descripción, los orígenes, leerlos, los errores
* ``membership.py``   — los miembros: la lista efectiva de cada persona, sincronizar, añadir y quitar, el último admin
* ``manage.py``       — crear, cambiar, clonar, desactivar y eliminar grupos; buscarlos por uid o nombre
* ``unregistered.py`` — los grupos que llegan de un proveedor y no están dados de alta
* ``access.py``       — su acceso a las carpetas compartidas (la matriz)
* ``directory.py``    — los directorios de grupos de los proveedores: buscar, nombres, detalles, roles
"""
from __future__ import annotations
from .common import (  # noqa: F401
    _clean,
    ACCESS_LEVELS,
    BUILTIN_DESCRIPTION,
    BUILTIN_LABEL,
    description,
    external_sources,
    get_by_external,
    get_by_id,
    get_by_uid,
    group_source_labels,
    group_sources,
    GroupError,
    label,
    list_all,
    LOCAL,
    refs,
    split,
)
from .membership import (  # noqa: F401
    add_member,
    is_last_admin,
    LAST_ADMIN,
    members,
    members_of,
    memberships,
    memberships_of,
    NOT_FOR_SERVICE,
    NOT_YOURSELF,
    refresh_user,
    remove_member,
    sync_external,
    sync_user,
)
from .manage import (  # noqa: F401
    _validate,
    clone_group,
    create_group,
    delete_group,
    find,
    names_of,
    set_enabled,
    set_manual_groups,
    set_role,
    update_builtin,
    update_group,
)
from .unregistered import (  # noqa: F401
    detected,
    refresh_details,
    register_external,
)
from .access import (  # noqa: F401
    apply_access,
    is_member_by_role,
    open_to_everyone,
    share_level,
    shares_of,
)
from .directory import (  # noqa: F401
    directories,
    directory_details,
    directory_lookup,
    directory_names,
    has_directories,
    provider_roles,
    search_directories,
    split_detected,
)
