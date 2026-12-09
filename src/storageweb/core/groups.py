"""Grupos: alta y edición, pertenencias manuales y sincronizadas, y acceso a carpetas compartidas.

Modelo:

* Un grupo se nombra por su ``uid`` (lo que guardan las carpetas compartidas, las cuotas por grupo, la lista
  efectiva de cada persona y config.json; ADR 0023), tiene un ``label`` visible que se puede cambiar y un origen:
  ``local`` (miembros a mano) o un método de inicio de sesión que trae grupos (``AuthMethod.external_groups``:
  Entra ID con Object ID o App Role, PAM con el grupo del sistema…). Uno que aún no está dado de alta se nombra por
  su identificador externo (``detected``).
* Las pertenencias son ``manual`` (las pone un admin) o ``sync`` (llegan al iniciar sesión). Al
  sincronizar solo se reemplazan las ``sync``.
* El grupo de serie (``builtin``, uid fijo :data:`ADMINS_GROUP`) no se borra; de él solo se cambian el nombre
  visible y la descripción: sus miembros son los usuarios con rol admin. Añadir o quitar a alguien cambia su rol; el control de acceso lo añade en tiempo de
  ejecución (``storage.available_roots``) para que nunca se desincronice del rol.
* ``users.groups`` es la lista efectiva: ``users.external_groups`` (lo que dice el proveedor, para
  que sigan funcionando las carpetas que referencian Object IDs) más los uid de sus grupos.

Es **la única puerta** a los datos de los grupos (tabla ``groups`` y ``user_groups``): nada fuera de ``db/`` y de este
módulo importa ``db/repositories/groups`` (lo vigila ``tests/unit/test_data_doors.py``). Y también a los grupos de los
directorios de los proveedores (Entra ID…): buscarlos, sus nombres y detalles, y los roles de la aplicación que mandan
junto a ellos (:func:`directories` y siguientes), así la web y la CLI no hablan con un proveedor por su cuenta.
"""
from __future__ import annotations

import copy
from sqlite3 import Connection
from typing import Iterable

from .. import providers
from ..db.connection import write_lock
from ..db.repositories import catalog
from ..db.repositories import groups as repo
from .. import uids
from . import people
from ..i18n import _, _l
from .permissions import ADMIN, USER
from ..settings.errors import UserError
from ..text import clean_names, csv_names

LOCAL = "local"  # grupos con miembros puestos a mano


def external_sources() -> list[str]:
    """Métodos de inicio de sesión que traen grupos (sus grupos se sincronizan en cada inicio de sesión)."""
    return [m.key for m in providers.methods() if m.external_groups]


def group_sources() -> list[str]:
    return [LOCAL, *external_sources()]


def group_source_labels() -> dict[str, str]:
    from .accounts import Labels  # noqa: PLC0415 (accounts importa groups)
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
LAST_ADMIN = _l("At least one active administrator must remain.")


def is_last_admin(conn: Connection, user) -> bool:
    """Si ``user`` es el único administrador activo (quitarle el rol o desactivarlo dejaría el servidor sin)."""
    return bool(user["enabled"]) and people.count_admins(conn, exclude_id=user["id"]) == 0


def _guard_admin_removal(conn: Connection, user, actor) -> None:
    if actor is not None and user["id"] == actor["id"]:
        raise GroupError(str(NOT_YOURSELF))
    if is_last_admin(conn, user):
        raise GroupError(str(LAST_ADMIN))


def refs(rows) -> set[str]:
    """Cómo se puede nombrar a estos grupos en una lista de grupos (la de una carpeta compartida, los del proveedor
    de una persona): su uid y, si lo tienen, su identificador externo."""
    return {g["uid"] for g in rows} | {g["external_id"] for g in rows if g["external_id"]}


split = csv_names
_clean = clean_names


# --------------------------------------------------------------------------- lista efectiva

def refresh_user(conn: Connection, user_id: int) -> None:
    """Recalcula ``users.groups`` = grupos del proveedor + uid de sus grupos, sin los desactivados."""
    user = people.get_by_id(conn, user_id)
    if user is None:
        return
    effective = (split(user["external_groups"]) | repo.member_uids(conn, user_id)) - repo.disabled_refs(conn)
    people.update(conn, user_id, groups=sorted(effective))


def sync_user(conn: Connection, user) -> None:
    """Ajusta las pertenencias ``sync`` según ``external_groups`` y recalcula la lista efectiva."""
    if user["source"] in external_sources():
        external = split(user["external_groups"])
        ids = [g["id"] for g in repo.list_all(conn, source=user["source"])
               if g["external_id"] and g["external_id"] in external]
        repo.replace_sync(conn, user["id"], user["source"], ids)
    refresh_user(conn, user["id"])


def sync_external(conn: Connection, user_id: int, source: str, external: Iterable[str]) -> None:
    """Guarda los grupos que da el proveedor al iniciar sesión y sincroniza las pertenencias."""
    people.update(conn, user_id, external_groups=_clean(external))
    user = people.get_by_id(conn, user_id)
    if user["source"] == source:
        sync_user(conn, user)


def _resync(conn: Connection, user_ids: Iterable[int], source: str | None) -> None:
    ids = set(user_ids)
    if source in external_sources():
        ids |= {u["id"] for u in people.list_all(conn) if u["source"] == source}
    for uid in sorted(ids):
        user = people.get_by_id(conn, uid)
        if user is not None:
            sync_user(conn, user)


# --------------------------------------------------------------------------- gestión

def _validate(conn: Connection, *, label: str, source: str, external_id: str | None,
              group_id: int | None = None) -> str | None:
    if not label:
        raise GroupError(_("The display name is required."))
    if source not in group_sources():
        raise GroupError(_("Invalid source: %(source)s", source=source))
    external_id = (external_id or "").strip().lower() or None
    if source != LOCAL and not external_id:
        raise GroupError(_("Groups from %(source)s need the identifier of the external group.",
                           source=group_source_labels()[source]))
    if source == LOCAL:
        external_id = None
    if external_id:
        other = repo.get_by_external(conn, source, external_id)
        if other is not None and other["id"] != group_id:
            raise GroupError(_("The group «%(name)s» is already linked to that identifier.", name=other["label"]))
    return external_id


def create_group(conn: Connection, *, label: str = "", description: str = "", source: str = LOCAL,
                 external_id: str | None = None) -> int:
    """Da de alta un grupo: su uid lo da StorageWeb (nuevo cada vez: uno nuevo nunca hereda nada de uno borrado)."""
    label = (label or "").strip()[:200]
    external_id = _validate(conn, label=label, source=source, external_id=external_id)
    gid = repo.create(conn, label=label, description=(description or "").strip(), source=source,
                      external_id=external_id)
    _resync(conn, [], source)
    return gid


def update_builtin(conn: Connection, group, *, label: str, description: str) -> None:
    """Del grupo de serie solo se cambian el nombre visible y la descripción (vacíos: los de serie, traducidos); su
    uid, el rol que da y que no se puede borrar son fijos."""
    repo.update(conn, group["id"], label=(label or "").strip()[:200], description=(description or "").strip()[:500])


def update_group(conn: Connection, group, *, label: str, description: str, source: str,
                 external_id: str | None) -> None:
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
    from . import roles as role_core  # noqa: PLC0415 (roles importa permissions, que importa de aquí)
    from ..settings import store  # noqa: PLC0415
    role = (role or "").strip() or None
    if group["builtin"]:
        raise GroupError(_("This group comes with StorageWeb and cannot be changed."))
    if role == "admin":
        raise GroupError(_("A group cannot make its members administrators: give that role to each person."))
    if role is not None and not role_core.exists(conn, role):
        raise GroupError(_("Invalid role: %(role)s", role=role))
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
    repo.update(conn, group["id"], enabled=1 if enabled else 0)
    # Sus miembros y quien lo traiga del proveedor (también sin pertenencia guardada)
    for user in people.list_all(conn):
        refresh_user(conn, user["id"])
    return True


def clone_group(conn: Connection, original, *, label: str, description: str = "", members: bool = True) -> int:
    """Un grupo local nuevo a partir de otro (también de uno de un proveedor o del de serie): sus miembros pasan a ser
    manuales (los del de serie, quienes tienen el rol Administrador; la copia no da ese rol). El rol, la cuota y el
    acceso a carpetas los copia quien llama (son ajustes)."""
    gid = create_group(conn, label=label, description=description, source=LOCAL)
    if members:
        for member in members_of(conn, original):
            repo.add_member(conn, member["id"], gid, "manual")
            refresh_user(conn, member["id"])
    return gid


def delete_group(conn: Connection, group) -> None:
    if group["builtin"]:
        raise GroupError(_("This group comes with StorageWeb and cannot be deleted."))
    affected = repo.member_ids(conn, group["id"])
    repo.delete(conn, group["id"])            # también su acceso a las carpetas guardadas desde la web
    catalog.bump_all(conn, None)              # los ajustes en memoria se recalculan (las carpetas cambiaron)
    conn.commit()
    for uid in affected:
        refresh_user(conn, uid)


def add_member(conn: Connection, group, user) -> None:
    if group["builtin"]:
        people.update(conn, user["id"], role=ADMIN)
        return
    repo.add_member(conn, user["id"], group["id"], "manual")
    refresh_user(conn, user["id"])


def remove_member(conn: Connection, group, user, actor=None) -> None:
    if group["builtin"]:
        if user["role"] == ADMIN:
            with write_lock(conn):     # comprobar que queda otro administrador y quitárselo, sin nadie entre medias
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
    for gid in wanted:
        repo.add_member(conn, user_id, gid, "manual")
    sync_user(conn, people.get_by_id(conn, user_id))


# --------------------------------------------------------------------------- grupos sin dar de alta

def detected(conn: Connection, shares: list[dict]) -> list[dict]:
    """Grupos que llegan del proveedor o que usan las carpetas pero no están dados de alta."""
    registered = repo.list_all(conn)
    names = {g["uid"] for g in registered}
    externals = {(g["source"], g["external_id"]) for g in registered if g["external_id"]}
    known_ids = {g["external_id"] for g in registered if g["external_id"]}
    external = external_sources()
    found: dict[str, dict] = {}
    for user in people.list_all(conn):
        if user["source"] not in external:
            continue
        for ext in split(user["external_groups"]):
            if (user["source"], ext) in externals or ext in names:
                continue
            item = found.setdefault(ext, {"id": ext, "source": user["source"], "users": 0, "shares": []})
            item["users"] += 1
    for share in shares:
        for ref in share["groups"]:
            if ref in names or ref in known_ids:
                continue
            item = found.setdefault(ref, {"id": ref, "source": None, "users": 0, "shares": []})
            item["shares"].append(share["label"])
    return sorted(found.values(), key=lambda d: (-d["users"], d["id"]))


def refresh_details(conn: Connection, source: str, details: dict[str, dict]) -> list[str]:
    """Pone a los grupos ya dados de alta de ``source`` el nombre y la descripción de su directorio (``details``:
    ``{id externo: {"name", "description"}}``). Devuelve los identificadores de los que han cambiado."""
    changed = []
    for group in repo.list_all(conn, source=source):
        info = details.get(group["external_id"] or "")
        if not info or group["builtin"]:
            continue
        label = (info.get("name") or "").strip()[:200] or group["label"]
        description = (info.get("description") or "").strip()[:500]
        if (label, description) != (group["label"], group["description"] or ""):
            repo.update(conn, group["id"], label=label, description=description)
            changed.append(group["uid"])
    return changed


def register_external(conn: Connection, *, source: str, external_id: str, info: dict | None = None) -> int:
    """Da de alta un grupo que llega del proveedor con lo que diga su directorio (``info``: ``name`` y
    ``description``); sin directorio, con el identificador externo como nombre. Si ya estaba dado de alta, le
    actualiza esos datos y devuelve su id."""
    info = info or {}
    existing = repo.get_by_external(conn, source, external_id.lower())
    if existing is not None:
        refresh_details(conn, source, {existing["external_id"]: info} if info else {})
        return existing["id"]
    label = (info.get("name") or "").strip() or external_id
    return create_group(conn, label=label[:200], description=(info.get("description") or "")[:500], source=source,
                        external_id=external_id)


# --------------------------------------------------------------------------- carpetas compartidas

def is_member_by_role(user) -> bool:
    return user["role"] == ADMIN


def _refs(group) -> set[str]:
    refs = {group["uid"]}
    if group["external_id"]:
        refs.add(group["external_id"])
    return refs


def share_level(group, share: dict) -> str:
    """Acceso que da el grupo a la carpeta: ``none``, ``read`` o ``write``."""
    refs = _refs(group)
    matched = refs.intersection(share["groups"])
    if not matched:
        return "none"
    if share["read_only"] or matched <= set(share.get("read_only_groups", [])):
        return "read"
    return "write"


def shares_of(group, shares: list[dict]) -> list[dict]:
    result = []
    for share in shares:
        level = share_level(group, share)
        if level != "none":
            result.append({**share, "level": level})
    return result


def open_to_everyone(share: dict) -> bool:
    return "*" in share["users"]


def apply_access(shares: list[dict], group, share_name: str, level: str) -> list[dict]:
    """Copia de ``shares`` con el acceso del grupo a la carpeta cambiado."""
    if level not in ACCESS_LEVELS:
        raise GroupError(_("Invalid access level: %(level)s", level=level))
    refs = _refs(group)
    result = copy.deepcopy(shares)
    for share in result:
        if share["name"] != share_name:
            continue
        current = [g for g in share["groups"] if g not in refs]
        read_only = [g for g in share.get("read_only_groups", []) if g not in refs]
        if level != "none":
            current.append(group["uid"])
            if level == "read" and not share["read_only"]:
                read_only.append(group["uid"])
        share["groups"] = current
        share["read_only_groups"] = read_only
    return result



# --------------------------------------------------------------------------- leer grupos (la fila entera o None)

get_by_id = repo.get_by_id                  # por su id (la clave de dentro)
get_by_uid = repo.get_by_uid                # por su uid (el de las direcciones y la API)
get_by_external = repo.get_by_external      # por su proveedor y su id en él (Entra ID: Object ID)
list_all = repo.list_all                    # todos, con sus miembros, búsqueda y filtros


# --------------------------------------------------------------------------- los directorios de los proveedores

def directories(cfg: dict, only: str | None = None):
    """(método, directorio) de los métodos de inicio de sesión que tienen directorio de grupos (Entra ID…)."""
    for method in providers.methods():
        if only and method.key != only:
            continue
        found = method.directory(method.section(cfg))
        if found is not None:
            yield method, found


def directory_lookup(cfg: dict, ids, only: str | None = None) -> dict[str, tuple[str, str]]:
    """``{id: (método, nombre)}`` de los grupos externos que el directorio de su proveedor sabe nombrar."""
    ids = list(ids)
    found: dict[str, tuple[str, str]] = {}
    for method, directory in directories(cfg, only):
        for ref, name in directory.names_for([i for i in ids if i not in found]).items():
            found[ref] = (method.key, name)
    return found


def has_directories(cfg: dict) -> bool:
    """Si algún proveedor tiene directorio de grupos en el que buscar (Entra ID configurado…)."""
    return any(True for _ in directories(cfg))


def search_directories(cfg: dict, text: str) -> tuple[list[dict], bool]:
    """Los grupos de los directorios de los proveedores (Entra ID…) que coinciden con ``text``: ``(grupos, se pudo
    leer)``; cada uno con ``id``, ``name`` y ``method`` (la etiqueta del proveedor). Para «Quién entra»."""
    found, readable = [], True
    for method, directory in directories(cfg):
        got = directory.search(text)
        if got is None:
            readable = False
            continue
        found += [{**g, "method": str(method.label)} for g in got]
    return found, readable


def directory_details(cfg: dict, ids, only: str | None = None) -> dict[str, dict]:
    """``{id: {"name", "description"}}`` de los grupos externos que conoce el directorio de su proveedor."""
    ids = list(ids)
    found: dict[str, dict] = {}
    for _method, directory in directories(cfg, only):
        found.update({ref: info for ref, info in directory.details([i for i in ids if i not in found]).items()
                      if ref not in found})
    return found


def directory_names(cfg: dict, ids, only: str | None = None) -> dict[str, str]:
    """Nombres legibles de grupos externos (Object IDs de Entra ID…); vacío si no se pueden leer."""
    return {ref: name for ref, (_key, name) in directory_lookup(cfg, ids, only).items()}


def provider_roles(cfg: dict, refs, source: str) -> tuple[list[str], list[dict]]:
    """Separa, de lo que el proveedor ``source`` manda junto a los grupos (``refs``, sin dar de alta), los roles de la
    aplicación (Entra ID: App Roles): ``(grupos, roles)``, cada rol ``{"value", "name", "role"}`` (su nombre si se puede
    leer; ``role``: el rol de StorageWeb que da por el mapeo de roles del método, o "")."""
    refs = list(refs)
    for method, directory in directories(cfg, source):
        values = [r for r in refs if directory.is_role(r)]
        if not values:
            return refs, []
        known = {str(r["value"]).lower(): r["name"] for r in directory.roles() or []}
        mappings = {str(k).strip().lower(): v for k, v in (method.section(cfg).get("role_mappings") or {}).items()}
        return ([r for r in refs if r not in values],
                [{"value": v, "name": known.get(v.lower(), ""), "role": mappings.get(v.lower(), "")} for v in values])
    return refs, []


def split_detected(cfg: dict, detected: list[dict]) -> tuple[list[dict], list[dict]]:
    """Los grupos detectados (:func:`detected`) en dos: los grupos y los roles de la aplicación que su proveedor manda
    junto a ellos (:func:`provider_roles`: con ``name`` y ``role``), en el mismo orden."""
    roles: dict[str, dict] = {}
    for source in {d["source"] for d in detected if d["source"]}:
        _plain, found = provider_roles(cfg, [d["id"] for d in detected if d["source"] == source], source)
        roles.update({r["value"]: r for r in found})
    return ([d for d in detected if d["id"] not in roles],
            [{**d, "name": roles[d["id"]]["name"], "role": roles[d["id"]]["role"]}
             for d in detected if d["id"] in roles])
