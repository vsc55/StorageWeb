"""Los tipos de aviso: qué se puede notificar, de qué acciones de la auditoría sale cada uno y cómo se titula.

Hay dos públicos:

- **administración** (``personal=False``): van a los canales (correo a los destinatarios, Teams, webhook) que el
  administrador marca en la matriz de *Sistema → Notificaciones* (``notifications.events``, solo lo que cambia;
  ``default`` dice si de serie va a todos los canales o a ninguno);
- **personales** (``personal=True``): a cada persona, por correo (a su dirección) o por Telegram (si lo vinculó);
  cada una elige en *Mi perfil → Notificaciones* (``users.notification_choices``), aviso por aviso y canal por canal, entre los que
  ofrece el administrador (``notifications.personal_not_offered``, los que no). ``topic`` los agrupa en esa página.

Casi todos salen de una acción de la auditoría (``actions``, ver ``docs/referencia/auditoria.md``); los avisos del
Resumen, el enlace que caduca y la cuota los mandan sus tareas.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...i18n import N_, _l

CHANNEL_LABELS = {"email": _l("Email"), "teams": "Microsoft Teams", "telegram": "Telegram", "webhook": _l("Webhook")}
CHANNEL_ICONS = {"email": "mail", "teams": "users", "telegram": "send", "webhook": "link"}     # su icono (_icons.html)
GROUPS = {"security": _l("Security"), "accounts": _l("Accounts"), "system": _l("System"),
          "overview": _l("Alerts of the Overview"), "personal": _l("Personal")}
# Los temas de los avisos personales (sus cards en Mi perfil → Notificaciones), en orden
TOPICS = {"links": _l("Your links"), "account": _l("Your account"), "space": _l("Your space")}
# Los mismos, dichos por el administrador (Sistema → Notificaciones → Personales)
THEIR_TOPICS = {"links": _l("Their links"), "account": _l("Their account"), "space": _l("Their space")}


@dataclass(frozen=True)
class Event:
    """Un tipo de aviso. ``actions``: las acciones de la auditoría que lo provocan; ``group``: el apartado donde se
    elige."""

    key: str
    label: object
    hint: object
    group: str
    actions: tuple[str, ...] = ()
    default: bool = True        # de serie: a todos los canales (administración) o lo quiere cada persona (personal)
    page: str = ""              # dónde se resuelve: una página de web/nav.py o «profile:<apartado>»
    personal: bool = False
    topic: str = ""             # los personales: su tema (TOPICS)
    # Los personales, dichos por el administrador (Sistema → Notificaciones → Personales): «sus enlaces», no «tus»
    their_label: object = None
    their_hint: object = None

    @property
    def admin_label(self):
        return self.their_label or self.label

    @property
    def admin_hint(self):
        return self.their_hint or self.hint


EVENTS: tuple[Event, ...] = (
    # --- seguridad
    Event("ip_banned", _l("IP address blocked"), _l("An address was blocked, by hand or after too many offenses."),
          "security", ("ip_banned",), page="blocking"),
    Event("integrity_mass_changed", _l("Possible ransomware: mass change of files"),
          _l("Many files of a folder changed, appeared or disappeared outside StorageWeb in a few minutes."),
          "security", ("integrity_mass_changed",), page="integrity"),
    Event("integrity_mismatch", _l("A file no longer matches its fingerprint"),
          _l("Same size and date, different content: a fault of the disk or a manipulation."),
          "security", ("integrity_mismatch",), page="integrity"),
    Event("integrity_changed", _l("File changed outside StorageWeb"),
          _l("A file changed on the storage without going through StorageWeb (it stays blocked until released)."),
          "security", ("integrity_changed",), default=False, page="integrity"),
    Event("login_blocked", _l("Sign-in blocked"),
          _l("An account or an address cannot sign in for a while after too many failed attempts."),
          "security", ("login_blocked",), page="blocking"),
    Event("admin_login", _l("An administrator signed in"), _l("Each sign-in of an account with the admin role."),
          "security", ("login",), default=False, page="sessions"),
    Event("credentials_reset", _l("Password or two-step verification reset"),
          _l("An administrator reset the password or the two-step verification of an account."),
          "security", ("password_reset_by_admin", "mfa_reset_by_admin"), default=False, page="users"),
    # --- cuentas
    Event("user_created", _l("New account"), _l("Created by hand, imported or on its first sign-in."),
          "accounts", ("user_created", "user_imported", "user_provisioned"), default=False, page="users"),
    Event("user_disabled", _l("Account disabled"), _l("By an administrator or because its provider no longer lets "
                                                       "it in."), "accounts", ("user_disabled",), page="users"),
    Event("user_deleted", _l("Account deleted"), "", "accounts", ("user_deleted",), page="users"),
    # --- sistema
    Event("backup_failed", _l("Backup failed"),
          _l("An automatic backup was not made, or it could not be sent outside the server."),
          "system", ("backup_failed", "backup_offsite_failed"), page="backups"),
    Event("maintenance_failed", _l("Maintenance task failed"), "", "system", ("maintenance_failed",),
          page="maintenance"),
    Event("backup_restored", _l("Backup restored"), "", "system", ("backup_restored",), page="backups"),
    Event("critical_change", _l("Changes that cannot be undone"),
          _l("Web settings discarded, the encryption key rotated or the audit log cleaned."),
          "system", ("settings_reset", "encryption_key_rotated", "audit_cleaned"), page="system"),
    Event("trash_missing", _l("Items missing from the trash"),
          _l("The trash check found deleted items whose files are gone."), "system", ("trash_missing",),
          default=False, page="trash"),
    # --- avisos del Resumen (los manda la tarea notify_alerts)
    Event("alert", _l("New alert in the Overview"),
          _l("Something needs attention: a secret about to expire, a missing shared folder, old backups, "
             "vulnerabilities… Also a reminder while it is still pending."), "overview", page="overview"),
    Event("alert_resolved", _l("Alert resolved"), _l("An alert of the Overview is gone."), "overview",
          default=False, page="overview"),
    # --- personales (a cada persona, por correo o Telegram)
    Event("link_uploaded", _l("Files received in a drop box"), _l("Someone uploaded files with one of your links."),
          "personal", ("link_uploaded",), page="profile:links", personal=True, topic="links",
          their_hint=_l("Someone uploaded files with one of their links.")),
    Event("link_downloaded", _l("Downloads of your links"), _l("Each time someone downloads with one of your links."),
          "personal", ("link_downloaded",), default=False, page="profile:links", personal=True, topic="links",
          their_label=_l("Downloads of their links"),
          their_hint=_l("Each time someone downloads with one of their links.")),
    Event("link_expiring", _l("A link is about to expire"), _l("Two days before one of your links stops working."),
          "personal", page="profile:links", personal=True, topic="links",
          their_hint=_l("Two days before one of their links stops working.")),
    Event("new_login", _l("Sign-in from a new address"),
          _l("Someone signed in to your account from an address not seen in the last months."),
          "personal", ("login",), page="profile:security", personal=True, topic="account",
          their_hint=_l("Someone signed in to their account from an address not seen in the last months.")),
    Event("account_security", _l("Changes to the security of your account"),
          _l("Password, two-step verification, passkeys, new API tokens and blocked sign-ins."),
          "personal", ("password_changed", "password_reset_by_admin", "mfa_enrolled", "mfa_disabled", "passkey_added",
                       "passkey_removed", "mfa_reset_by_admin", "api_token_created", "api_token_offered", "login_blocked"),
          page="profile:security", personal=True, topic="account",
          their_label=_l("Changes to the security of their account")),
    Event("quota_near", _l("Personal folder almost full"),
          _l("Your personal folder reached the warning level of its quota."), "personal", page="profile:space",
          personal=True, topic="space",
          their_hint=_l("Their personal folder reached the warning level of its quota.")),
)

BY_KEY: dict[str, Event] = {e.key: e for e in EVENTS}
ADMIN: tuple[Event, ...] = tuple(e for e in EVENTS if not e.personal)
PERSONAL: tuple[Event, ...] = tuple(e for e in EVENTS if e.personal)

# Acción de la auditoría → los tipos de aviso que la escuchan (una acción, como «login», puede servir a varios)
BY_ACTION: dict[str, tuple[Event, ...]] = {}
for _event in EVENTS:
    for _action in _event.actions:
        BY_ACTION[_action] = (*BY_ACTION.get(_action, ()), _event)

# Título de cada acción (administración): %(target)s, %(user)s, %(ip)s
ADMIN_TITLES = {
    "ip_banned": N_("IP address %(target)s blocked"),
    "integrity_mass_changed": N_("Possible ransomware: mass change in %(target)s"),
    "integrity_mismatch": N_("%(target)s no longer matches its fingerprint"),
    "integrity_changed": N_("%(target)s changed outside StorageWeb"),
    "login_blocked": N_("Sign-in blocked after too many failed attempts"),
    "login": N_("Administrator %(user)s signed in"),
    "password_reset_by_admin": N_("Password of %(target)s reset by an administrator"),
    "mfa_reset_by_admin": N_("Two-step verification of %(target)s reset by an administrator"),
    "user_created": N_("New account %(target)s"),
    "user_imported": N_("Account %(target)s imported"),
    "user_provisioned": N_("New account %(user)s on its first sign-in"),
    "user_disabled": N_("Account %(target)s disabled"),
    "user_deleted": N_("Account %(target)s deleted"),
    "backup_failed": N_("The automatic backup failed"),
    "backup_offsite_failed": N_("A backup could not be sent outside the server"),
    "maintenance_failed": N_("A maintenance task failed"),
    "backup_restored": N_("A backup was restored"),
    "settings_reset": N_("The web settings were discarded"),
    "encryption_key_rotated": N_("The encryption key was rotated"),
    "audit_cleaned": N_("Audit log entries were deleted"),
    "trash_missing": N_("An item of the trash is missing: %(target)s"),
}

# Título de cada acción en un aviso personal (a quien le pasa)
PERSONAL_TITLES = {
    "link_uploaded": N_("Someone uploaded a file with your link"),
    "link_downloaded": N_("Someone downloaded with your link"),
    "login": N_("New sign-in to your account from %(ip)s"),
    "password_changed": N_("Your password was changed"),
    "password_reset_by_admin": N_("An administrator reset your password"),
    "mfa_enrolled": N_("Two-step verification was turned on in your account"),
    "mfa_disabled": N_("Two-step verification was turned off in your account"),
    "passkey_added": N_("A passkey was added to your account"),
    "passkey_removed": N_("A passkey was removed from your account"),
    "mfa_reset_by_admin": N_("An administrator reset your two-step verification"),
    "api_token_created": N_("A new API token was created in your account: %(target)s"),
    "api_token_offered": N_("An API token is waiting for you to pick it up"),
    "login_blocked": N_("Sign-in to your account was blocked after too many failed attempts"),
}

# Lo que se añade debajo del título de un aviso personal
PERSONAL_ADVICE = {
    "login": N_("If it was not you, change your password and close your other sessions in My profile → Security."),
    "password_changed": N_("If it was not you, contact the administrator."),
    "mfa_disabled": N_("If it was not you, contact the administrator."),
    "passkey_added": N_("If it was not you, remove it in My profile → Security and contact the administrator."),
    "api_token_created": N_("If it was not you, revoke it in My profile → API tokens."),
    "api_token_offered": N_("An administrator prepared it for you. Pick it up in My profile → API tokens: its secret is shown only once, to you."),
    "login_blocked": N_("If it was not you, someone may be trying to guess your password."),
}
