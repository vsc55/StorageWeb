"""Lo de cualquier grupo: cómo se llama (``label``, el de serie traducido) y su descripción, los orígenes de los
grupos (local o un método que trae grupos), leerlos (``get_by_uid``…), cómo se guardan sus referencias y el error
que ve la persona.
"""
from __future__ import annotations

from ... import providers, uids
from ...db.repositories import groups as repo
from ...i18n import _l
from ...settings.errors import UserError
from ...text import clean_names, csv_names


LOCAL = "local"  # grupos con miembros puestos a mano


def external_sources() -> list[str]:
    """Métodos de inicio de sesión que traen grupos (sus grupos se sincronizan en cada inicio de sesión)."""
    return [m.key for m in providers.methods() if m.external_groups]


def group_sources() -> list[str]:
    return [LOCAL, *external_sources()]


def group_source_labels() -> dict[str, str]:
    from ..accounts import Labels  # noqa: PLC0415 (accounts importa groups)
    return Labels({LOCAL: str(_l("Local")), **{m.key: str(m.label) for m in providers.methods() if m.external_groups}})


ACCESS_LEVELS = ("none", "read", "write")


ADMINS_GROUP = uids.GROUP_ADMINS         # el uid fijo del grupo de serie (uids.py)


class GroupError(UserError):
    pass


def label(group) -> str:
    """Nombre visible; el del grupo de serie, si no se ha cambiado, traducido (:data:`BUILTIN_LABEL`)."""
    return (group["label"] or str(BUILTIN_LABEL)) if group["builtin"] else group["label"]


def description(group) -> str:
    """Descripción; la del grupo de serie, si no se ha cambiado, traducida (:data:`BUILTIN_DESCRIPTION`)."""
    return (group["description"] or str(BUILTIN_DESCRIPTION)) if group["builtin"] else group["description"]


# Lo de serie del grupo admins, en el idioma de cada uno (migración 024: vacío en la base = esto)
BUILTIN_LABEL = _l("Administrators")


BUILTIN_DESCRIPTION = _l("Users with the administrator role. Adding or removing members changes their role.")


def refs(rows) -> set[str]:
    """Cómo se puede nombrar a estos grupos en una lista de grupos (la de una carpeta compartida, los del proveedor
    de una persona): su uid y, si lo tienen, su identificador externo."""
    return {g["uid"] for g in rows} | {g["external_id"] for g in rows if g["external_id"]}


split = csv_names


_clean = clean_names


get_by_id = repo.get_by_id                  # por su id (la clave de dentro)


get_by_uid = repo.get_by_uid                # por su uid (el de las direcciones y la API)


get_by_external = repo.get_by_external      # por su proveedor y su id en él (Entra ID: Object ID)


list_all = repo.list_all                    # todos, con sus miembros, búsqueda y filtros
