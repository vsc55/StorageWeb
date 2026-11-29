"""El directorio de cada método de inicio de sesión (Microsoft Entra ID): importar personas antes de que entren
(*Personas → Usuarios → Importar*) y revisar las cuentas contra él (tarea ``directory_sync``).

Lo propio de cada directorio (buscar, leer una persona, si sigue activa) está en su proveedor
(:class:`providers.AuthMethod`: ``can_import``, ``get_person``, ``sync_minutes``, ``lookup_user``); aquí, las cuentas.
"""
from __future__ import annotations

import logging
from sqlite3 import Connection

from .. import providers
from ..db.repositories import audit, sessions, users
from ..i18n import _
from . import groups as group_core
from . import maintenance, uploads
from .accounts import AccountError, refresh_group_details, resolve_role
from .permissions import default_role

_log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- importar

def import_methods(cfg: dict) -> list:
    """Los métodos de los que se pueden importar personas ahora (``AuthMethod.can_import``): Personas → Importar."""
    return [m for m in providers.methods() if m.enabled(cfg) and m.can_import(m.section(cfg))]


def import_account(conn: Connection, cfg: dict, key: str, external_id: str) -> tuple[dict, str, str]:
    """Da de alta (o enlaza) a una persona del directorio de ``key`` antes de que entre: la misma cuenta que le daría
    su primer inicio de sesión (nombre, identificador externo, rol según ``role_mappings`` y sus grupos, si se
    saben). Devuelve ``(cuenta, "created" | "linked", aviso)`` o lanza :class:`AccountError`; ``aviso`` es por qué
    no podría entrar aún (``DirectoryPerson.warning``: p. ej. sin asignar a la aplicación), o ``""``.

    La persona se vuelve a leer del directorio por su identificador: nunca se crea con lo que mande el navegador."""
    method = providers.get(key)
    if method is None or method not in import_methods(cfg):
        raise AccountError(_("People cannot be imported from that sign-in method now."), "not_importable")
    section = method.section(cfg)
    person = method.get_person(section, external_id)
    if person is None:
        raise AccountError(_("That person was not found in the directory (or it could not be read)."), "not_found")
    if users.get_by_external(conn, key, person.external_id) is not None:
        raise AccountError(_("«%(name)s» is already imported.", name=person.username), "exists")
    allowed = {x.lower() for x in section.get("allowed_groups") or []}
    if allowed and person.groups is not None and not allowed & set(person.groups):
        raise AccountError(_("«%(name)s» is not in the groups allowed to sign in (%(method)s), so they could not "
                             "enter.", name=person.username, method=method.label), "not_allowed")
    existing = users.get_by_username(conn, person.username)
    if existing is not None:
        if existing["source"] == key and not existing["external_id"]:
            # Dada de alta antes a mano (sin identificador): se enlaza, como haría su primer inicio de sesión
            users.update(conn, existing["id"], external_id=person.external_id)
            return users.get_by_id(conn, existing["id"]), "linked", person.warning
        raise AccountError(_("There is already an account called «%(name)s».", name=person.username), "conflict")
    groups = person.groups or []
    uid = users.create(conn, username=person.username, source=key, external_id=person.external_id,
                       role=resolve_role(section, groups, fallback=default_role(cfg)), display_name=person.display_name or None,
                       email=person.email or None, enabled=person.enabled)
    if method.external_groups and person.groups is not None:
        group_core.sync_external(conn, uid, key, person.groups)
    return users.get_by_id(conn, uid), "created", person.warning


# --------------------------------------------------------------------------- revisión contra el directorio

def _sync_hours(cfg: dict) -> float:
    minutes = [m.sync_minutes(cfg["auth"][m.key]) for m in providers.methods() if m.key in cfg.get("auth", {})]
    minutes = [x for x in minutes if x > 0]
    return min(minutes) / 60 if minutes else 0


def _disable_by_directory(conn: Connection, user, key: str, why: str) -> None:
    users.update(conn, user["id"], enabled=False, disabled_reason=users.DIRECTORY)
    closed = sessions.delete_for_user(conn, user["id"])
    uploads.discard_for_user(conn, user["id"])
    _log.warning("Account %s disabled: %s in %s", user["username"], why, key)
    audit.log(conn, "user_disabled", user["username"], username="system", detail=f"{key}:{why}; sessions={closed}")


def sync_directory(conn: Connection, cfg: dict, only: str | None = None) -> dict:
    """Revisa contra su directorio las cuentas que pueden entrar sin pasar por el proveedor (sesión abierta,
    tokens de API, unidad de red, extensión de VS Code) y las que desactivó el directorio:

    * borrada, desactivada o fuera de los grupos permitidos → se desactiva (``disabled_reason = directory``) y se
      cierran sus sesiones; sus tokens dejan de valer mientras tanto;
    * desactivada por el directorio y otra vez válida → se reactiva;
    * grupos y rol, como en un inicio de sesión (sin tocar los App Roles, que solo llegan en el token);
    * nombre y descripción de los grupos dados de alta.

    Si el directorio no responde, no se toca nada. Devuelve un resumen por método.
    """
    summary = {}
    for m in providers.methods():
        section = cfg.get("auth", {}).get(m.key)
        if section is None or (only and m.key != only) or not m.sync_minutes(section):
            continue
        done = {"checked": 0, "disabled": 0, "enabled": 0, "updated": 0, "unknown": 0, "groups": 0}
        for user in users.directory_candidates(conn, m.key):
            found = m.lookup_user(section, user)
            done["checked"] += 1
            if found is None:
                done["unknown"] += 1
                continue
            why = ("deleted" if not found.exists else "disabled" if not found.enabled
                   else "not_allowed" if not found.allowed else "")
            if why:
                if user["enabled"]:
                    _disable_by_directory(conn, user, m.key, why)
                    done["disabled"] += 1
                continue
            if not user["enabled"]:
                users.update(conn, user["id"], enabled=True, disabled_reason=None)
                audit.log(conn, "user_enabled", user["username"], username="system", detail=f"{m.key}:directory")
                done["enabled"] += 1
            if found.groups is None:
                continue
            before = group_core.split(user["external_groups"])
            role = resolve_role(section, found.groups, user["role"], fallback=default_role(cfg))
            if set(found.groups) != before or role != user["role"]:
                group_core.sync_external(conn, user["id"], m.key, found.groups)
                if role != user["role"]:
                    users.update(conn, user["id"], role=role)
                    audit.log(conn, "role_changed", user["username"], username="system",
                              detail=f"{user['role']}->{role} ({m.key}:directory)")
                done["updated"] += 1
        done["groups"] = len(refresh_group_details(conn, cfg, m.key, None))
        summary[m.key] = done
        if done["disabled"] or done["enabled"] or done["updated"] or done["groups"]:
            audit.log(conn, "directory_synced", None, username="system",
                      detail=f"{m.key}: " + ", ".join(f"{k}={v}" for k, v in done.items()))
    return summary


@maintenance.task("directory_sync", every=_sync_hours, order=15)
def _sync_directory(conn: Connection, cfg: dict) -> None:
    sync_directory(conn, cfg)
