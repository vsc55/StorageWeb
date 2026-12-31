"""Los miembros de los grupos: quién está en cada uno, la lista efectiva de cada persona (``users.effective_groups``:
``refresh_user``), sincronizar lo que trae el proveedor al entrar (solo las pertenencias ``sync``), añadir y quitar
a mano y no quedarse sin administrador.
"""
from __future__ import annotations

from typing import Iterable

from ...db.connection import write_lock
from ...db.types import Connection
from ...db.repositories import groups as repo
from ...i18n import _, _l
from .. import people
from ..permissions import ADMIN, USER
from .common import GroupError, _clean, external_sources, group_source_labels, split


def members(conn: Connection, group) -> list:
    """Los miembros del grupo; los del de serie, quienes tienen el rol Administrador."""
    return repo.admins(conn) if group["builtin"] else repo.members(conn, group["id"])


members_of = members   # para clone_group, que tiene un parámetro «members»


def memberships(conn: Connection, user) -> list[dict]:
    """Grupos del usuario con el origen de cada pertenencia (``manual``, ``sync`` o ``role``)."""
    return memberships_of(conn, [user])[user["id"]]


def memberships_of(conn: Connection, users) -> dict[int, list[dict]]:
    """Lo de :func:`memberships` para varios usuarios a la vez (una lista de personas): ``{id: [grupos]}``, con dos
    consultas en total (sus pertenencias y, si hay algún administrador, el grupo de serie), nunca una por persona."""
    users = list(users)
    out: dict[int, list[dict]] = {u["id"]: [] for u in users}
    for row in repo.memberships_of(conn, out):
        out[row["user_id"]].append({k: row[k] for k in row.keys() if k != "user_id"})
    admins = repo.get_builtin(conn) if any(u["role"] == ADMIN for u in users) else None
    if admins is not None:
        for u in users:
            if u["role"] == ADMIN:
                out[u["id"]].insert(0, {**dict(admins), "origin": "role"})
    return out


NOT_YOURSELF = _l("You cannot remove the administrator role from yourself.")


NOT_FOR_SERVICE = _l("A service account cannot be an administrator.")


LAST_ADMIN = _l("At least one active administrator must remain.")


def is_last_admin(conn: Connection, user) -> bool:
    """Si ``user`` es el único administrador activo (quitarle el rol o desactivarlo dejaría el servidor sin)."""
    return bool(user["enabled"]) and people.count_admins(conn, exclude_id=user["id"]) == 0


def _guard_admin_removal(conn: Connection, user, actor) -> None:
    if actor is not None and user["id"] == actor["id"]:
        raise GroupError(str(NOT_YOURSELF))
    if is_last_admin(conn, user):
        raise GroupError(str(LAST_ADMIN))


def refresh_user(conn: Connection, user_id: int) -> None:
    """Recalcula ``users.effective_groups`` de una persona (:func:`refresh_users`)."""
    with write_lock(conn, "accounts"):
        user = people.get_by_id(conn, user_id)
        if user is not None:
            refresh_users(conn, [user])


def refresh_users(conn: Connection, users) -> None:
    """Recalcula ``users.effective_groups`` = grupos del proveedor + uid de sus grupos, sin los desactivados. Las
    consultas son las mismas para una persona que para todas, solo se escribe la que cambia y todo se confirma a la vez,
    con lo que hubiera pendiente."""
    users = list(users)
    with write_lock(conn, "accounts"):
        disabled = repo.disabled_refs(conn)
        mine: dict[int, set[str]] = {user["id"]: set() for user in users}
        for row in repo.memberships_of(conn, mine):
            if row["enabled"]:
                mine[row["user_id"]].add(row["uid"])
        changed = {}
        for user in users:
            effective = (split(user["external_groups"]) | mine[user["id"]]) - disabled
            if effective != people.groups_of(user):
                changed[user["id"]] = sorted(effective)
        people.set_effective_groups(conn, changed)
    conn.commit()


def sync_user(conn: Connection, user) -> None:
    """Ajusta las pertenencias ``sync`` según ``external_groups`` y recalcula la lista efectiva."""
    sync_users(conn, [user])


def sync_users(conn: Connection, users) -> None:
    """Lo de :func:`sync_user` para varias personas a la vez: todo o nada."""
    users = list(users)
    with write_lock(conn, "accounts"):
        for source in {user["source"] for user in users}.intersection(external_sources()):
            known = [(g["id"], g["external_id"]) for g in repo.list_all(conn, source=source) if g["external_id"]]
            for user in users:
                if user["source"] == source:
                    external = split(user["external_groups"])
                    repo.replace_sync(conn, user["id"], source, [n for n, name in known if name in external])
        refresh_users(conn, users)


def sync_external(conn: Connection, user_id: int, source: str, external: Iterable[str]) -> None:
    """Guarda los grupos que da el proveedor al iniciar sesión y sincroniza las pertenencias."""
    people.update(conn, user_id, external_groups=_clean(external))
    user = people.get_by_id(conn, user_id)
    if user["source"] == source:
        sync_user(conn, user)


def add_member(conn: Connection, group, user) -> None:
    """Mete a una persona en un grupo, a mano. Meterla en el de serie es darle el rol de administrador; una cuenta de
    servicio no puede tenerlo (``GroupError``)."""
    if group["builtin"]:
        if people.is_service(user):
            raise GroupError(str(NOT_FOR_SERVICE))
        people.update(conn, user["id"], role=ADMIN)
        return
    repo.add_member(conn, user["id"], group["id"], "manual")
    refresh_user(conn, user["id"])


def remove_member(conn: Connection, group, user, actor=None) -> None:
    """Saca a una persona de un grupo; si no estaba, nada. Sacarla del de serie es quitarle el rol de administrador,
    y no se deja si es el último ni si lo hace esa misma persona (``actor``). ``GroupError`` si está ahí por su
    proveedor: se cambia en él."""
    if group["builtin"]:
        if user["role"] == ADMIN:
            with write_lock(conn, "accounts"):     # mirar que queda otro administrador y quitárselo, sin nadie en medio
                _guard_admin_removal(conn, user, actor)
                people.update(conn, user["id"], role=USER)
        return
    membership = repo.get_membership(conn, user["id"], group["id"])
    if membership is None:
        return
    if membership["origin"] != "manual":
        raise GroupError(_("This membership comes from %(source)s and is changed there.",
                           source=group_source_labels().get(group["source"], group["source"])))
    repo.remove_member(conn, user["id"], group["id"])
    sync_user(conn, people.get_by_id(conn, user["id"]))  # si también le corresponde por el proveedor, vuelve como 'sync'
