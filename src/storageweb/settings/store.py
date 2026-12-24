"""Ajustes web guardados por campo: una fila por perfil y campo (tabla ``settings_values``).

Un **campo** es lo mismo que en ``fields.py`` y en los bloqueos: cada valor de una hoja del árbol de ajustes,
salvo las listas (``storage.shares``) y los diccionarios de ``LEAF_PATHS`` (``role_mappings``), que son un único
campo, como cuando se fijan en config.json. Se guarda solo la diferencia mínima con los predeterminados.

Un **perfil** (``settings_profile`` en config.json, ``default`` si no) es un juego de ajustes completo: varias
instancias pueden compartir base de datos con perfiles distintos, como si cada una tuviera su config.json.

Escribir un documento (:func:`put_doc`) solo toca las filas que cambian: cada campo conserva quién y cuándo lo
cambió, y dos guardados de cosas distintas no se pisan.
"""
from __future__ import annotations

import json
from sqlite3 import Connection

from ..db.repositories import catalog
from ..db.repositories import roles as roles_repo
from ..db.repositories import settings as state_repo
from ..db.repositories import settings_values as repo
from .layers import _set, entity_id, flatten, without_origin

DEFAULT_PROFILE = "default"
_MISSING = object()


# --------------------------------------------------------------------------- árbol ↔ campos

def unflatten(flat: dict) -> dict:
    tree: dict = {}
    for field in sorted(flat):
        _set(tree, tuple(field.split(".")), flat[field])
    return tree


def _has_secret(value) -> bool:
    return "enc:v1:" in json.dumps(value, ensure_ascii=False)


# --------------------------------------------------------------------------- lectura y escritura

def read_doc(conn: Connection, profile: str = DEFAULT_PROFILE) -> dict:
    """Los ajustes guardados del perfil como árbol (los secretos, tal cual: cifrados)."""
    return unflatten(repo.values(conn, profile))


def put_doc(conn: Connection, profile: str, doc: dict, username: str | None, *, commit: bool = True) -> int:
    """Deja el perfil con exactamente los campos de ``doc``: escribe los que cambian, borra los que faltan y no
    toca los demás (conservan quién y cuándo los cambió). Devuelve cuántos campos han cambiado."""
    current = repo.values(conn, profile)
    wanted = flatten(doc)
    changed = 0
    for field, value in wanted.items():
        if current.get(field, _MISSING) != value:
            repo.upsert(conn, profile, field, value, is_secret=_has_secret(value), username=username)
            changed += 1
    for field in current.keys() - wanted.keys():
        repo.delete(conn, profile, field)
        changed += 1
    if changed:
        repo.bump(conn, profile, username)
    if commit:
        conn.commit()
    return changed


def revision(conn: Connection, profile: str = DEFAULT_PROFILE) -> int:
    return repo.revision(conn, profile)


def info(conn: Connection, profile: str = DEFAULT_PROFILE):
    return repo.info(conn, profile)


def changes(conn: Connection, profile: str = DEFAULT_PROFILE) -> dict[str, dict]:
    """Quién (su nombre de entonces y su cuenta) y cuándo cambió cada campo guardado: ``{campo: {"updated_by", "updated_by_id",
    "updated_at"}}``."""
    return {row["field"]: {"updated_by": row["updated_by"], "updated_by_id": row["updated_by_id"], "updated_at": row["updated_at"]}
            for row in repo.rows(conn, profile)}


def profiles(conn: Connection) -> list:
    return repo.profiles(conn)


def profile_names(conn: Connection) -> list[str]:
    return [row["name"] for row in repo.profiles(conn)]


# --------------------------------------------------------------------------- roles propios

# Tampoco son ajustes (tabla ``roles`` y ``groups.role``), pero los permisos se calculan con los ajustes efectivos
# (``core.permissions.permissions_for``): van en ellos como ``roles`` y ``group_roles``, y cambiarlos sube esta
# revisión, que ``RuntimeSettings.current`` mira junto a la de los ajustes
ROLES_STATE = "state:roles"


def read_roles(conn: Connection) -> dict:
    """``{"roles": {clave: {"label", "permissions"}}, "group_roles": {uid del grupo: clave}}``."""
    return {"roles": {r["key"]: {"label": r["label"], "permissions": r["permissions"]} for r in roles_repo.list_all(conn)},
            "group_roles": roles_repo.group_roles(conn)}


def revisions(conn: Connection, profile: str = DEFAULT_PROFILE) -> tuple[int, ...]:
    """Las revisiones de las que dependen los ajustes efectivos (los del perfil, los roles, los modos de las ubicaciones
    y los servicios cerrados), en una sola consulta: ``RuntimeSettings.current`` las mira en cada petición."""
    return repo.revisions(conn, profile, (ROLES_STATE, LOCATION_MODES, SERVICE_CLOSURES))


def roles_revision(conn: Connection) -> int:
    return state_repo.revision(conn, ROLES_STATE)


def roles_changed(conn: Connection, username: str | None = None) -> None:
    """Tras cambiar un rol o el rol de un grupo: los ajustes efectivos se vuelven a leer."""
    state_repo.put(conn, ROLES_STATE, {}, username)


# --------------------------------------------------------------------------- estado de las ubicaciones

# Solo lectura o en mantenimiento (core/locations/modes): no es configuración sino cómo está ahora cada una, así que
# vale también para las de config.json o del entorno. Va en los ajustes efectivos (``cfg["location_modes"]``)
LOCATION_MODES = "state:location_modes"


def read_location_modes(conn: Connection) -> dict:
    return state_repo.get(conn, LOCATION_MODES) or {}


def location_modes_revision(conn: Connection) -> int:
    return state_repo.revision(conn, LOCATION_MODES)


def put_location_modes(conn: Connection, modes: dict, username: str | None = None) -> None:
    state_repo.put(conn, LOCATION_MODES, modes, username)


# --------------------------------------------------------------------------- servicios cerrados

# WebDAV, la API o los enlaces para compartir cerrados para todos un tiempo (core/ipban/services): como los modos de las
# ubicaciones, va en los ajustes efectivos (``cfg["service_closures"]``), así cada petición lo sabe sin consultarlo
SERVICE_CLOSURES = "state:service_closures"


def read_service_closures(conn: Connection) -> dict:
    return state_repo.get(conn, SERVICE_CLOSURES) or {}


def service_closures_revision(conn: Connection) -> int:
    return state_repo.revision(conn, SERVICE_CLOSURES)


def put_service_closures(conn: Connection, closures: dict, username: str | None = None) -> None:
    state_repo.put(conn, SERVICE_CLOSURES, closures, username)


# --------------------------------------------------------------------------- carpetas, ubicaciones y cuotas de grupo

# No son ajustes sino entidades con su propia tabla (``db.repositories.catalog``). Las de
# config.json o del entorno no se guardan: se leen de allí y se ven de solo lectura junto a estas.
ENTITY_PATHS = ("storage.shares", "storage.locations", "storage.group_quotas")
_SHARES, _LOCATIONS, _QUOTAS = "shares", "locations", "group_quotas"


def field_stamp(conn: Connection, profile: str, field: str):
    """Quién y cuándo se guardó por última vez un campo desde la web (``updated_at``, ``updated_by``,
    ``updated_by_id``); ``None`` si no está guardado (de serie, config.json o entorno)."""
    return repo.stamp(conn, profile, field)


def entity_stamps(conn: Connection, profile: str, entity: str, uid: str):
    """Quién y cuándo de una carpeta compartida (``entity`` = ``shares``) o una ubicación (``locations``), por su uid,
    guardada desde la web; ``None`` si no está en la base (config.json, entorno)."""
    return catalog.stamps(conn, profile, entity, uid)


def read_entities(conn: Connection, profile: str = DEFAULT_PROFILE) -> dict:
    """``{"shares": [...], "locations": [...], "group_quotas": {...}}`` guardadas desde la web (los secretos de
    las ubicaciones, tal cual: cifrados)."""
    return {_SHARES: catalog.list_shares(conn, profile), _LOCATIONS: catalog.list_locations(conn, profile),
            _QUOTAS: catalog.group_quotas(conn)}


_plain = without_origin


def apply_entities(conn: Connection, profile: str, current: dict, wanted: dict, username: str | None,
                   encode=None) -> bool:
    """Deja las entidades del perfil como ``wanted`` escribiendo solo lo que cambia (por su clave, el uid de cada una:
    ``layers.entity_id``; renombrar una carpeta es cambiarla, no borrarla y crear otra). Sin ``commit``.
    ``encode(clave, elemento)`` prepara lo que se escribe (p. ej. cifrar los secretos de una ubicación); se compara
    sin él. Devuelve si ha cambiado algo. :class:`ConfigError` si una cuota es de un grupo que no existe."""
    from ..i18n import _  # noqa: PLC0415
    from .errors import ConfigError  # noqa: PLC0415
    changed = False
    for key, save, move, delete in ((_SHARES, catalog.save_share, catalog.move_share, catalog.delete_share),
                                    (_LOCATIONS, catalog.save_location, catalog.move_location,
                                     catalog.delete_location)):
        if key not in wanted:
            continue
        before = {entity_id(key, item): (i, _plain(item)) for i, item in enumerate(current.get(key, []))}
        after = {entity_id(key, item): (i, _plain(item)) for i, item in enumerate(wanted[key])}
        for name in before.keys() - after.keys():
            delete(conn, profile, name)
            changed = True
        for name, (position, item) in after.items():
            if name not in before or before[name][1] != item:
                save(conn, profile, encode(key, item) if encode else item, position, username)
                changed = True
            elif before[name][0] != position:
                move(conn, profile, name, position)
                changed = True
    if _QUOTAS in wanted:
        before, after = current.get(_QUOTAS, {}), wanted[_QUOTAS]
        for name in before.keys() | after.keys():
            if before.get(name) != after.get(name):
                if not catalog.set_group_quota(conn, name, after.get(name)):
                    raise ConfigError(_("The group %(name)s does not exist.", name=repr(name)), "storage.group_quotas")
                changed = True
        if before != after:
            catalog.bump_all(conn, username)
    if changed:
        repo.bump(conn, profile, username)
    return changed


__all__ = ["DEFAULT_PROFILE", "ENTITY_PATHS", "apply_entities", "changes", "flatten", "info", "profile_names",
           "profiles", "put_doc", "read_doc", "read_entities", "revision", "unflatten"]
