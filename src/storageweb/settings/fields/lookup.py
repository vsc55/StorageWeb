"""El registro entero (:data:`FIELDS`: los de cada zona juntos; los métodos de inicio de sesión añaden los suyos al
registrarse, ``settings/auth_methods.py``) y lo que se pregunta de un campo: su nombre, su página, si es secreto o
lo escribe StorageWeb, cómo se enseña y se escribe en su formulario.
"""
from __future__ import annotations

import json
import re

from ...i18n import _
from ..defaults import PERMISSIONS, SECRET_PATHS
from . import access, security, startup, system
from .model import Field


FIELDS: dict[str, Field] = {**startup.FIELDS, **access.FIELDS, **security.FIELDS, **system.FIELDS}
# Los permisos del rol «user» se llaman como el permiso
for _perm in PERMISSIONS:
    _path = f"permissions.user.{_perm}"
    FIELDS[_path] = Field(doc=FIELDS[_path].doc, page="roles", words="permiso rol usuario permission role")


def item_path(field: str) -> tuple[str, str, str] | None:
    """``(familia, uid, campo)`` de la ruta de un campo de un elemento de una lista por uid
    (``auth.oidc.providers.<uid>.<campo>``, ``security.credentials.<uid>.<campo>``; settings/items.py), o ``None``."""
    from .. import items  # noqa: PLC0415 (items → auth_methods → fields)
    for listed in items.lists():
        if field.startswith(listed + "."):
            key, _sep, name = field[len(listed) + 1:].partition(".")
            if key and name and "." not in name:
                return items.family(listed), key, name
    return None


def _in_list(field: str) -> bool:
    return field.startswith(("auth.", "security.credentials."))


def field(field: str) -> Field | None:
    """Qué es un ajuste, por su ruta: el suyo o, para lo que va dentro de una lista (una carpeta compartida, un campo
    de un proveedor), el de esa lista. ``None`` si no se conoce."""
    if field in FIELDS:
        return FIELDS[field]
    if field.startswith("storage.shares"):
        return FIELDS["storage.shares"]
    found = item_path(field) if _in_list(field) else None
    if found:
        from ..auth_methods import item_doc  # noqa: PLC0415
        return item_doc(found[0], found[2])
    return None


# El mismo, para las funciones de aquí que llaman ``field`` a la ruta
_info_of = field


def is_managed(field: str) -> bool:
    """El valor lo guarda StorageWeb (p. ej. la caducidad de un secreto, leída de Entra ID): la web lo enseña pero no
    lo marca como cambiado, no lo cuenta en la página ni deja restablecerlo."""
    info = _info_of(field)
    return bool(info and info.managed)


def is_change(field: str, default) -> bool:
    """Si un valor distinto del de serie se enseña como un cambio («modificado», Restablecer y el contador de su
    página). No lo que guarda StorageWeb (``managed``), ni lo escrito en un campo cuyo valor de serie es vacío (un
    texto o una lista): Restablecer solo lo borraría, y eso se hace en el propio campo. Tampoco un secreto (vacío de
    serie): configurado no es un cambio; tiene su propio *Borrar* (:func:`is_secret`), porque en blanco quiere decir
    «conservar». Un diccionario vacío de serie (la matriz de avisos, la programación) no es «sin valor»: cada clave
    tiene el suyo."""
    if is_managed(field) or field in SECRET_PATHS:
        return False
    return default not in ("", None, [])


def is_secret(field: str) -> bool:
    """Un secreto (se guarda cifrado y nunca vuelve a la página): en vez de Restablecer, *Borrar*. También el de un
    proveedor de una lista (su ``item_secrets``: ``auth.oidc.providers.<uid>.client_secret``)."""
    if field in SECRET_PATHS:
        return True
    found = item_path(field) if _in_list(field) else None
    if found:
        from .. import items  # noqa: PLC0415
        listed = field[:field.index("." + found[1] + ".")]
        return found[2] in items.secrets(listed)
    return False


def label(field: str) -> str:
    """Etiqueta del campo en la web; si no tiene, su ruta."""
    if field.startswith("permissions.user."):
        from ...core.permissions import PERMISSION_LABELS  # noqa: PLC0415 (core depende de settings)
        return str(PERMISSION_LABELS.get(field.rsplit(".", 1)[1], field))
    info = _info_of(field)
    return str(info.label) if info and info.label else field


# Una ruta de ajuste dentro de un texto: ``network.public_url``, ``auth.oidc.providers.<uid>.issuer``
_PATH_RE = re.compile(r"(?<![\w./\\-])[a-z][a-z0-9_]*(?:\.[a-z0-9_-]+)+(?![\w./\\-]*[\w/\\])")


def in_words(text: str) -> str:
    """``text`` con las rutas de los ajustes por su nombre visible («network.public_url tiene que…» → «Dirección
    pública» tiene que…»): el mensaje de un error de la configuración, para quien está en su página. Lo que no es un
    ajuste (``config.json``, un servidor) se queda como está."""
    def named(found) -> str:
        path = found.group(0)
        shown = label(path)
        return path if shown == path else f"«{shown}»"
    return _PATH_RE.sub(named, str(text))


def page_of(field: str) -> str:
    """Página de la administración donde se edita el campo (``system`` si no se edita en la web)."""
    info = _info_of(field)
    return info.page if info and info.page else "about"


def display(field: str, value, limit: int = 120) -> str:
    """Un valor de configuración en texto para mostrarlo (los secretos, ocultos)."""
    if is_secret(field):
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


def form_value(field: str, value):
    """Un valor tal como lo muestra el formulario de su página (para que *Restablecer* lo ponga sin guardar)."""
    info = FIELDS.get(field)
    if info is not None and info.form is not None:
        return info.form(value)
    if isinstance(value, list):
        return ", ".join(map(str, value))
    if field == "network.public_url":
        return str(value or "").removeprefix("https://")
    return value
