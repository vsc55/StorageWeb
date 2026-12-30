"""Crear, cambiar, clonar, desactivar y eliminar grupos (el de serie, solo su nombre y descripción), su rol, y
buscarlos por uid o nombre (``find``, ``names_of``); poner los grupos a mano de una persona (creando los que
falten: ``set_manual_groups``).
"""
from __future__ import annotations

from typing import Iterable

from ...db.connection import write_lock
from ...db.repositories import catalog
from ...db.types import Connection
from ...db.repositories import groups as repo
from ...i18n import _
from .. import people
from .common import LOCAL, GroupError, external_sources, group_source_labels, group_sources, label
from .membership import members_of, refresh_users, sync_user, sync_users


def _resync(conn: Connection, user_ids: Iterable[int], source: str | None) -> None:
    """Vuelve a calcular lo de esas personas y, si ``source`` es un proveedor, lo de todas las suyas."""
    ids, everyone = set(user_ids), source in external_sources()
    if ids or everyone:
        sync_users(conn, [user for user in people.list_all(conn)
                          if user["id"] in ids or (everyone and user["source"] == source)])


def _validate(conn: Connection, *, label: str, source: str, external_id: str | None,
              group_id: int | None = None) -> str | None:
    """Comprueba los datos de un grupo y devuelve su identificador externo ya limpio (``None`` en los locales).
    ``GroupError``, con el campo, si falta algo o ese identificador ya es de otro. ``group_id``: el que se está
    cambiando."""
    if not label:
        raise GroupError(_("The display name is required."), "label")
    if source not in group_sources():
        raise GroupError(_("Invalid source: %(source)s", source=source), "source")
    external_id = (external_id or "").strip().lower() or None
    if source != LOCAL and not external_id:
        raise GroupError(_("Groups from %(source)s need the identifier of the external group.",
                           source=group_source_labels()[source]), "external_id")
    if source == LOCAL:
        external_id = None
    if external_id:
        other = repo.get_by_external(conn, source, external_id)
        if other is not None and other["id"] != group_id:
            raise GroupError(_("The group «%(name)s» is already linked to that identifier.", name=other["label"]),
                             "external_id")
    return external_id


def create_group(conn: Connection, *, label: str = "", description: str = "", source: str = LOCAL,
                 external_id: str | None = None) -> int:
    """Da de alta un grupo: su uid lo da StorageWeb (nuevo cada vez: uno nuevo nunca hereda nada de uno borrado)."""
    label = (label or "").strip()[:200]
    external_id = _validate(conn, label=label, source=source, external_id=external_id)
    group_id = repo.create(conn, label=label, description=(description or "").strip(), source=source,
                           external_id=external_id)
    _resync(conn, [], source)
    return group_id


def update_builtin(conn: Connection, group, *, label: str, description: str) -> None:
    """Del grupo de serie solo se cambian el nombre visible y la descripción (vacíos: los de serie, traducidos); su
    uid, el rol que da y que no se puede borrar son fijos."""
    repo.update(conn, group["id"], label=(label or "").strip()[:200], description=(description or "").strip()[:500])


def update_group(conn: Connection, group, *, label: str, description: str, source: str,
                 external_id: str | None) -> None:
    """Cambia los datos de un grupo. Si pasa a ser de otro origen o de otro grupo externo, pierde las personas que
    trajo el proveedor y se vuelven a calcular; las puestas a mano siguen. ``GroupError`` si es el de serie o no
    vale."""
    if group["builtin"]:
        raise GroupError(_("This group comes with StorageWeb and cannot be changed."))
    label = (label or "").strip()
    external_id = _validate(conn, label=label, source=source, external_id=external_id, group_id=group["id"])
    before = repo.member_ids(conn, group["id"])
    repo.update(conn, group["id"], label=label, description=(description or "").strip(), source=source,
                external_id=external_id)
    if source != group["source"] or external_id != group["external_id"]:
        # Las pertenencias sincronizadas del origen anterior ya no valen
        repo.drop_sync_members(conn, group["id"])
        _resync(conn, before, source)


def set_role(conn: Connection, group, role: str | None, username: str | None = None) -> bool:
    """El rol que da el grupo a sus miembros (sumado al suyo; ``None`` = ninguno). Nunca Administrador: un grupo
    local no debe poder hacer administrador a quien se añada a él (eso lo da el rol de la persona o el mapeo de roles
    de Entra ID). Devuelve si ha cambiado."""
    from .. import roles as role_core  # noqa: PLC0415 (roles importa permissions, que importa de aquí)
    from ...settings import store  # noqa: PLC0415
    role = (role or "").strip() or None
    if group["builtin"]:
        raise GroupError(_("This group comes with StorageWeb and cannot be changed."))
    if role == "admin":
        raise GroupError(_("A group cannot make its members administrators: give that role to each person."), "role")
    if role is not None and not role_core.exists(conn, role):
        raise GroupError(_("Invalid role: %(role)s", role=role), "role")
    if (group["role"] if "role" in group.keys() else None) == role:
        return False
    repo.update(conn, group["id"], role=role)
    store.roles_changed(conn, username)
    return True


def set_enabled(conn: Connection, group, enabled: bool) -> bool:
    """Activa o desactiva un grupo. Desactivado se conserva entero (miembros, rol, cuota y acceso a carpetas) pero no
    da nada a nadie hasta que se active. Devuelve si ha cambiado."""
    if group["builtin"]:
        raise GroupError(_("This group comes with StorageWeb and cannot be changed."))
    if bool(group["enabled"]) == bool(enabled):
        return False
    with write_lock(conn):       # las dos cosas o ninguna: un corte entre medias dejaría a la gente con lo que daba
        repo.set_enabled(conn, group["id"], enabled)
        # Todas las cuentas, no solo sus miembros: quien lo trae del proveedor puede no tener la pertenencia guardada
        refresh_users(conn, people.list_all(conn))
    return True


def clone_group(conn: Connection, original, *, label: str, description: str = "", with_members: bool = True) -> int:
    """Un grupo local nuevo a partir de otro (también de uno de un proveedor o del de serie): sus miembros pasan a ser
    manuales (los del de serie, quienes tienen el rol Administrador; la copia no da ese rol). El rol, la cuota y el
    acceso a carpetas los copia quien llama (son ajustes)."""
    group_id = create_group(conn, label=label, description=description, source=LOCAL)
    if with_members:
        members = members_of(conn, original)
        for member in members:
            repo.add_member(conn, member["id"], group_id, "manual")
        refresh_users(conn, members)
    return group_id


def delete_group(conn: Connection, group) -> None:
    """Elimina un grupo con todo lo que dependía de él (sus miembros y su acceso a las carpetas guardadas desde la
    web) y rehace lo de quienes estaban. ``GroupError`` si es el de serie."""
    if group["builtin"]:
        raise GroupError(_("This group comes with StorageWeb and cannot be deleted."))
    affected = set(repo.member_ids(conn, group["id"]))
    repo.delete(conn, group["id"])            # también su acceso a las carpetas guardadas desde la web
    catalog.bump_all(conn, None)              # los ajustes en memoria se recalculan (las carpetas cambiaron)
    conn.commit()
    refresh_users(conn, [user for user in people.list_all(conn) if user["id"] in affected])


def names_of(conn: Connection, refs: Iterable[str]) -> list[str]:
    """Cómo enseñar una lista de grupos tal como se guarda (uid, o el identificador externo de uno del proveedor): el
    nombre visible de los dados de alta y el identificador de los demás, en el mismo orden."""
    known: dict[str, str] = {}
    for row in repo.list_all(conn):
        known[row["uid"]] = label(row)
        if row["external_id"]:
            known.setdefault(row["external_id"].lower(), label(row))
    return [known.get(str(ref).lower(), ref) for ref in refs]


def find(conn: Connection, ref: str):
    """El grupo que se escribe en una lista (la CLI, el alta de una persona): por su uid o por su nombre visible."""
    ref = (ref or "").strip()
    return repo.get_by_uid(conn, ref.lower()) or (repo.get_by_label(conn, ref) if ref else None)


def set_manual_groups(conn: Connection, user_id: int, names: Iterable[str], create_missing: bool = True) -> None:
    """Deja como pertenencias manuales exactamente ``names`` (uid o nombres visibles; crea como grupos locales los
    que falten)."""
    wanted = []
    for name in [n.strip() for n in names if n and n.strip()]:
        group = find(conn, name)
        if group is not None and group["builtin"]:
            raise GroupError(_("The group %(name)s is given by the administrator role; change the role instead.",
                               name=repr(name)))
        if group is None:
            if not create_missing:
                raise GroupError(_("The group %(name)s does not exist.", name=repr(name)))
            group = repo.get_by_id(conn, create_group(conn, label=name))
        wanted.append(group["id"])
    for row in repo.memberships(conn, user_id):
        if row["origin"] == "manual" and row["id"] not in wanted and not row["builtin"]:
            repo.remove_member(conn, user_id, row["id"])
    for group_id in wanted:
        repo.add_member(conn, user_id, group_id, "manual")
    sync_user(conn, people.get_by_id(conn, user_id))
