"""El registro entero (:data:`FIELDS`: los de cada zona juntos; los métodos de inicio de sesión añaden los suyos al
registrarse, ``settings/auth_methods.py``) y lo que se pregunta de un campo: su nombre, su página, si es secreto o
lo escribe StorageWeb, cómo se enseña y se escribe en su formulario.
"""
from __future__ import annotations

import json

from ...i18n import _
from ..defaults import PERMISSIONS, SECRET_PATHS
from . import access, security, startup, system
from .model import Field


FIELDS: dict[str, Field] = {**startup.FIELDS, **access.FIELDS, **security.FIELDS, **system.FIELDS}
# Los permisos del rol «user» se llaman como el permiso
for _perm in PERMISSIONS:
    _path = f"permissions.user.{_perm}"
    FIELDS[_path] = Field(doc=FIELDS[_path].doc, page="permissions", words="permiso rol usuario permission role")


def item_path(path: str) -> tuple[str, str, str] | None:
    """``(familia, uid, campo)`` de la ruta de un campo de un elemento de una lista por uid
    (``auth.oidc.providers.<uid>.<campo>``, ``security.credentials.<uid>.<campo>``; settings/items.py), o ``None``."""
    from .. import items  # noqa: PLC0415 (items → auth_methods → fields)
    for listed in items.lists():
        if path.startswith(listed + "."):
            key, _sep, name = path[len(listed) + 1:].partition(".")
            if key and name and "." not in name:
                return items.family(listed), key, name
    return None


def _in_list(path: str) -> bool:
    return path.startswith(("auth.", "security.credentials."))


def field(path: str) -> Field | None:
    if path in FIELDS:
        return FIELDS[path]
    if path.startswith("storage.shares"):
        return FIELDS["storage.shares"]
    found = item_path(path) if _in_list(path) else None
    if found:
        from ..auth_methods import item_doc  # noqa: PLC0415
        return item_doc(found[0], found[2])
    return None


def is_managed(path: str) -> bool:
    """El valor lo guarda StorageWeb (p. ej. la caducidad de un secreto, leída de Entra ID): la web lo enseña pero no
    lo marca como cambiado, no lo cuenta en la página ni deja restablecerlo."""
    info = field(path)
    return bool(info and info.managed)


def is_change(path: str, default) -> bool:
    """Si un valor distinto del de serie se enseña como un cambio («modificado», Restablecer y el contador de su
    página). No lo que guarda StorageWeb (``managed``), ni lo escrito en un campo cuyo valor de serie es vacío (un
    texto o una lista): Restablecer solo lo borraría, y eso se hace en el propio campo. Tampoco un secreto (vacío de
    serie): configurado no es un cambio; tiene su propio *Borrar* (:func:`is_secret`), porque en blanco quiere decir
    «conservar». Un diccionario vacío de serie (la matriz de avisos, la programación) no es «sin valor»: cada clave
    tiene el suyo."""
    if is_managed(path) or path in SECRET_PATHS:
        return False
    return default not in ("", None, [])


def is_secret(path: str) -> bool:
    """Un secreto (se guarda cifrado y nunca vuelve a la página): en vez de Restablecer, *Borrar*. También el de un
    proveedor de una lista (su ``item_secrets``: ``auth.oidc.providers.<uid>.client_secret``)."""
    if path in SECRET_PATHS:
        return True
    found = item_path(path) if _in_list(path) else None
    if found:
        from .. import items  # noqa: PLC0415
        listed = path[:path.index("." + found[1] + ".")]
        return found[2] in items.secrets(listed)
    return False


def label(path: str) -> str:
    """Etiqueta del campo en la web; si no tiene, su ruta."""
    if path.startswith("permissions.user."):
        from ...core.permissions import PERMISSION_LABELS  # noqa: PLC0415 (core depende de settings)
        return str(PERMISSION_LABELS.get(path.rsplit(".", 1)[1], path))
    info = field(path)
    return str(info.label) if info and info.label else path


def page_of(path: str) -> str:
    """Página de la administración donde se edita el campo (``system`` si no se edita en la web)."""
    info = field(path)
    return info.page if info and info.page else "system"


def display(path: str, value, limit: int = 120) -> str:
    """Un valor de configuración en texto para mostrarlo (los secretos, ocultos)."""
    if is_secret(path):
        return "********" if value else _("empty")
    if isinstance(value, bool):
        return _("on") if value else _("off")
    if value in ("", [], {}, None):
        return _("empty")
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        # Carpetas, ubicaciones…: por su nombre (una ubicación, por su etiqueta: su uid no dice nada); nunca su
        # contenido (puede llevar secretos)
        return ", ".join(str(item.get("name") or item.get("label") or "?") for item in value)[:limit]
    if isinstance(value, list):
        return ", ".join(map(str, value))[:limit]
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)[:limit]
    return str(value)[:limit]


def form_value(path: str, value):
    """Un valor tal como lo muestra el formulario de su página (para que *Restablecer* lo ponga sin guardar)."""
    info = FIELDS.get(path)
    if info is not None and info.form is not None:
        return info.form(value)
    if isinstance(value, list):
        return ", ".join(map(str, value))
    if path == "network.public_url":
        return str(value or "").removeprefix("https://")
    return value
