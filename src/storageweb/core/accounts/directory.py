"""El directorio de cada método de inicio de sesión: importar personas antes de que entren
(*Personas → Usuarios → Importar*) y revisar las cuentas contra él (tarea ``directory_sync``, programada en
*Sistema → Mantenimiento → Programación* como las demás).

Lo propio de cada directorio (buscar, leer una persona, si sigue activa) está en su proveedor
(:class:`providers.AuthMethod`: ``can_import``, ``get_person``, ``can_sync``, ``lookup_user``); aquí, las cuentas.
"""
from __future__ import annotations

import logging

from ...db.types import Connection
from ... import providers
from .. import audit
from .. import sessions
from ...i18n import N_, _, _l
from .. import groups as group_core
from .. import maintenance, uploads
from .. import people as people_core
from ..audit.details import detail_of
from . import AccountError, check_folder, refresh_group_details, resolve_role
from .roles import apply_role
from ..permissions import ADMIN, default_role

_log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- direcciones de correo

MAX_ADDRESSES = 10      # de cada sitio (las cuentas de StorageWeb y cada directorio)


def addresses(conn: Connection, cfg: dict, text: str, limit: int = MAX_ADDRESSES) -> list[dict]:
    """Direcciones de correo para elegir escribiendo (el remitente y los destinatarios de las notificaciones): las de
    las cuentas activas de StorageWeb y las de las personas de los directorios de los que se puede importar (Entra
    ID…) cuyo nombre, usuario o correo coincide con ``text``. Sin repetir (la primera gana: la cuenta), cada una
    ``{email, label, source}``. Un directorio que no contesta se salta."""
    text = (text or "").strip()
    if len(text) < 2:
        return []
    found: list[dict] = []
    seen: set[str] = set()

    def add(email: str, label: str, source: str) -> None:
        email = (email or "").strip()
        if "@" not in email or email.casefold() in seen:
            return
        seen.add(email.casefold())
        found.append({"email": email, "label": label or "", "source": source})

    for row in people_core.list_all(conn, text, enabled=True)[:limit]:
        add(row["email"], people_core.shown_name(row), _("StorageWeb account"))
    for method in import_methods(cfg):
        try:
            people = method.search_people(method.section(cfg), text, limit) or []
        except Exception:  # noqa: BLE001 — un directorio caído no deja sin las demás
            _log.warning("Could not search the directory of %s", method.key, exc_info=True)
            continue
        for person in people:
            if person.enabled:
                add(person.email, people_core.shown_name(person), str(method.label))
    return found


# --------------------------------------------------------------------------- importar

def import_methods(cfg: dict) -> list:
    """Los métodos de los que se pueden importar personas ahora (``AuthMethod.can_import``): Personas → Importar."""
    return [m for m in providers.methods() if m.enabled(cfg) and m.can_import(m.section(cfg))]


def import_account(conn: Connection, cfg: dict, method: str, external_id: str) -> tuple[dict, str, str]:
    """Da de alta (o enlaza) a una persona del directorio de ``method`` antes de que entre: la misma cuenta que le daría
    su primer inicio de sesión (nombre, identificador externo, rol según ``role_mappings`` y sus grupos, si se
    saben). Devuelve ``(cuenta, "created" | "linked", aviso)`` o lanza :class:`AccountError`; ``aviso`` es por qué
    no podría entrar aún (``DirectoryPerson.warning``: p. ej. sin asignar a la aplicación), o ``""``.

    La persona se vuelve a leer del directorio por su identificador: nunca se crea con lo que mande el navegador."""
    m = providers.get(method)
    if m is None or m not in import_methods(cfg):
        raise AccountError(_("People cannot be imported from that sign-in method now."), "not_importable")
    section = m.section(cfg)
    person = m.get_person(section, external_id)
    if person is None:
        raise AccountError(_("That person was not found in the directory (or it could not be read)."), "not_found")
    if people_core.get_by_external(conn, method, person.external_id) is not None:
        raise AccountError(_("«%(name)s» is already imported.", name=person.username), "exists")
    allowed = {x.lower() for x in section.get("allowed_groups") or []}
    if allowed and person.groups is not None and not allowed & set(person.groups):
        raise AccountError(_("«%(name)s» is not in the groups allowed to sign in (%(method)s), so they could not "
                             "enter.", name=person.username, method=m.label), "not_allowed")
    existing = people_core.get_by_username(conn, person.username)
    if existing is not None:
        if existing["source"] == method and not existing["external_id"]:
            # Dada de alta antes a mano (sin identificador): se enlaza, como haría su primer inicio de sesión
            people_core.update(conn, existing["id"], external_id=person.external_id)
            return people_core.get_by_id(conn, existing["id"]), "linked", person.warning
        raise AccountError(_("There is already an account called «%(name)s».", name=person.username), "conflict")
    check_folder(conn, person.username, code="conflict")
    groups = person.groups or []
    uid = people_core.create(conn, username=person.username, source=method, external_id=person.external_id,
                       role=resolve_role(section, groups, fallback=default_role(cfg)), display_name=person.display_name or None,
                       email=person.email or None, enabled=person.enabled)
    if m.external_groups and person.groups is not None:
        group_core.sync_external(conn, uid, method, person.groups)
    return people_core.get_by_id(conn, uid), "created", person.warning


# --------------------------------------------------------------------------- revisión contra el directorio

def _can_sync(cfg: dict) -> bool:
    """Si algún método de inicio de sesión puede revisar ahora sus cuentas (activado y con acceso a su directorio)."""
    if not cfg.get("auth"):
        return False
    return any(m.can_sync(m.section(cfg)) for m in providers.methods())


def _disable_by_directory(conn: Connection, user, method: str, reason: str) -> None:
    people_core.update(conn, user["id"], enabled=False, disabled_reason=people_core.DIRECTORY)
    closed = sessions.delete_for_user(conn, user["id"])
    uploads.discard_for_user(conn, user["id"])
    _log.warning("Account %s disabled: %s in %s", user["username"], reason, method)
    if user["role"] == ADMIN and people_core.count_admins(conn) == 0:
        # Al último administrador también: quien ya no puede entrar por su directorio no sigue dentro
        _log.error("No active administrator is left: create one with storageweb-admin user-create NAME --role admin")
    audit.log(conn, "user_disabled", user["username"], username="system",
              detail=detail_of(source=method, reason=reason, sessions_closed=closed))


def sync_directory(conn: Connection, cfg: dict, only: str | None = None, run=None) -> dict:
    """Revisa contra su directorio las cuentas que pueden entrar sin pasar por el proveedor (sesión abierta,
    tokens de API, unidad de red, extensión de VS Code) y las que desactivó el directorio:

    * borrada, desactivada o fuera de los grupos permitidos → se desactiva (``disabled_reason = directory``) y se
      cierran sus sesiones; sus tokens dejan de valer mientras tanto;
    * desactivada por el directorio y otra vez válida → se reactiva;
    * grupos y rol, como en un inicio de sesión (:func:`apply_role`; sin tocar los App Roles, que solo llegan en el
      token);
    * nombre y descripción de los grupos dados de alta.

    Si el directorio no responde, no se toca nada. Devuelve un resumen por método. ``run`` (``maintenance.Run``)
    cuenta las cuentas revisadas.
    """
    summary = {}
    for m in providers.methods():
        if not cfg.get("auth") or (only and m.key != only):
            continue
        section = m.section(cfg)        # (el de un proveedor de la lista, su elemento: Entra ID)
        if not m.can_sync(section):
            continue
        done = {"checked": 0, "disabled": 0, "enabled": 0, "updated": 0, "unknown": 0, "groups": 0}
        candidates = people_core.directory_candidates(conn, m.key)
        if run is not None:
            run.total += len(candidates)
        for user in candidates:
            if run is not None:
                run.step(user["username"])
            found = m.lookup_user(section, user)
            done["checked"] += 1
            if found is None:
                done["unknown"] += 1
                continue
            reason = ("deleted" if not found.exists else "disabled" if not found.enabled
                   else "not_allowed" if not found.allowed else "")
            if reason:
                if user["enabled"]:
                    _disable_by_directory(conn, user, m.key, reason)
                    done["disabled"] += 1
                continue
            if not user["enabled"]:
                people_core.update(conn, user["id"], enabled=True, disabled_reason=None)
                audit.log(conn, "user_enabled", user["username"], username="system",
                          detail=detail_of(source=m.key, reason="directory"))
                done["enabled"] += 1
            if found.groups is None:
                continue
            before = group_core.split(user["external_groups"])
            role = resolve_role(section, found.groups, user["role"], fallback=default_role(cfg))
            moved = set(found.groups) != before
            if moved:
                group_core.sync_external(conn, user["id"], m.key, found.groups)
            if apply_role(conn, user, role, m.key, by_directory=True, note=moved) or moved:
                done["updated"] += 1
        done["groups"] = len(refresh_group_details(conn, cfg, m.key, None))
        summary[m.key] = done
        if done["disabled"] or done["enabled"] or done["updated"] or done["groups"]:
            audit.log(conn, "directory_synced", None, username="system", detail=detail_of(method=m.key, **done))
    return summary


@maintenance.task("directory_sync", minutes=60, needs=_can_sync, page="auth", order=15, icon="users",
                  topic="access", details_page="users", audit_links={"disabled": "user_disabled", "enabled": "user_enabled",
                                                "updated": "role_changed"},
                  label=_l("Check the accounts"),
                  hint=_l("Disables the accounts deleted or disabled where they sign in, enables them again when they come back, and updates their groups and role."))
def _sync_directory(conn: Connection, cfg: dict, run) -> None:
    summary = sync_directory(conn, cfg, run=run)
    total = {k: sum(done[k] for done in summary.values())
             for k in ("checked", "disabled", "enabled", "updated", "unknown", "groups")}
    run.figure("checked", total["checked"], N_("Accounts checked"))
    run.figure("disabled", total["disabled"], N_("Disabled"), "fixed")
    run.figure("enabled", total["enabled"], N_("Enabled again"), "fixed")
    run.figure("updated", total["updated"], N_("Groups or role updated"), "fixed")
    run.figure("groups", total["groups"], N_("Groups updated"), "fixed")
    run.figure("unknown", total["unknown"], N_("Could not be read in the directory"), "bad")
