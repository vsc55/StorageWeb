"""Los uid de las cuentas y los grupos (y de quien firma sin ser una cuenta): UUID, y un rango reservado para lo que
viene de serie, con uid fijos y conocidos.

- Los que se generan son UUID v4 (:func:`new`): el primer dígito de su tercer bloque es siempre ``4``.
- Los reservados empiezan por ``00000000-0000-`` y llevan un ``1`` (cuentas) o un ``5`` (grupos) en ese dígito, así
  que un uid generado no puede caer nunca en el rango; lo que llega de fuera (config.json, la API) sí se comprueba
  (:func:`is_reserved`): un uid del rango que no sea uno de los de serie es un error.

  =================================== ==========================================================
  ``00000000-0000-5000-8000-000000000001`` el grupo de serie *Administradores* (``admins``)
  ``00000000-0000-1000-8000-000000000001`` StorageWeb solo (``system``: tareas, el directorio…)
  ``00000000-0000-1000-8000-000000000002`` la línea de órdenes (``cli``)
  =================================== ==========================================================
"""
from __future__ import annotations

import re
import uuid

GROUP_ADMINS = "00000000-0000-5000-8000-000000000001"
ACTOR_SYSTEM = "00000000-0000-1000-8000-000000000001"
ACTOR_CLI = "00000000-0000-1000-8000-000000000002"
ACTORS = {"system": ACTOR_SYSTEM, "cli": ACTOR_CLI}      # quien firma sin ser una cuenta -> su uid fijo
BUILTIN = frozenset({GROUP_ADMINS, *ACTORS.values()})

_RESERVED = re.compile(r"^00000000-0000-[15]000-8000-[0-9a-f]{12}$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def is_uuid(value: str | None) -> bool:
    """Si ``value`` tiene la forma de un UUID en minúsculas (los uid de StorageWeb, los Object ID y tenants de Entra
    ID): quien lo recibe de fuera lo pasa antes a minúsculas."""
    return bool(value) and bool(_UUID.match(str(value)))


def new() -> str:
    """Un uid nuevo (UUID v4: nunca del rango reservado)."""
    return str(uuid.uuid4())


def is_reserved(value: str | None) -> bool:
    """Si ``value`` es del rango reservado (sea o no uno de los de serie)."""
    return bool(value) and bool(_RESERVED.match(str(value).lower()))


def unknown_reserved(value: str | None) -> bool:
    """Si ``value`` es del rango reservado pero no es ninguno de los de serie: lo que llega de fuera así es un error."""
    return is_reserved(value) and str(value).lower() not in BUILTIN
