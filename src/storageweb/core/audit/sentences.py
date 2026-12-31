"""Lo que dice cada suceso de la auditoría, en una frase («ana subió Proyectos/informe.pdf»): la única tabla de la web. La
usan el Resumen, *Seguridad → Auditoría*, Bloqueos, Estado de la seguridad, la ficha de una persona y la de una carpeta.
Una acción nueva tiene que tener la suya (``tests/unit/test_audit_sentences.py``): un código no se enseña a nadie.

*Mi actividad* tiene las suyas, en segunda persona (``core/activity``)."""
from __future__ import annotations

from datetime import timedelta

from ...clock import parse_iso
from ...i18n import _, _l, ngettext
from .. import maintenance
from .details import parent_target, split_target, value_of

# Lo que hizo alguien, para leerlo después de su nombre; ``%(target)s`` es sobre qué. Con dos, la segunda es para cuando
# no hay sobre qué, o es lo suyo («cerró una de sus sesiones»). En el orden de docs/referencia/auditoria.md
SENTENCES = {
    "login": _l("signed in"),
    "login_failed": _l("failed sign-in as %(target)s"),
    "login_blocked": _l("sign-in blocked for %(target)s"),
    "login_throttled": _l("sign-in slowed down for %(target)s"),
    "mfa_enrolled": _l("turned on two-step verification"),
    "mfa_enroll_started": _l("started to set up two-step verification"),
    "mfa_failed": _l("gave a code or passkey that is not valid"),
    "mfa_recovery_used": _l("used a recovery code"),
    "mfa_recovery_regenerated": _l("made new recovery codes"),
    "mfa_disabled": _l("turned off two-step verification"),
    "passkey_added": _l("added the passkey «%(target)s»"),
    "passkey_renamed": _l("renamed a passkey to «%(target)s»"),
    "passkey_removed": _l("removed the passkey «%(target)s»"),
    "mfa_reset_by_admin": _l("removed the two-step verification of %(target)s"),
    "login_denied": (_l("the sign-in of %(target)s was refused"), _l("a sign-in was refused")),
    "logout": _l("signed out"),
    "login_cancelled": _l("cancelled the second step of signing in"),
    "csrf_rejected": _l("sent a form that was refused (%(target)s)"),
    "access_denied": _l("tried to enter %(target)s without permission"),
    "user_provisioned": _l("got an account the first time they signed in"),
    "user_linked": _l("linked their account to the one of their organization"),
    "user_imported": _l("imported the user %(target)s from the directory"),
    "role_changed": (_l("changed the role of %(target)s"), _l("changed role")),
    "role_kept": (_l("left %(target)s as administrator: no other one is left"),
                  _l("is still an administrator: no other one is left")),
    "user_renamed": _l("changed user name"),
    "user_rename_failed": _l("could not change user name"),
    "directory_synced": _l("updated the accounts from the directory"),
    "user_created": _l("created the user %(target)s"),
    "user_updated": _l("changed the user %(target)s"),
    "user_deleted": _l("deleted the user %(target)s"),
    "user_disabled": _l("disabled the user %(target)s"),
    "user_enabled": (_l("enabled the user %(target)s"), _l("has the account enabled again")),
    "group_created": _l("created the group %(target)s"),
    "group_enabled": _l("enabled the group %(target)s"),
    "group_disabled": _l("disabled the group %(target)s"),
    "group_updated": _l("changed the group %(target)s"),
    "group_role_changed": _l("changed the role of the group %(target)s"),
    "role_created": _l("created the role %(target)s"),
    "role_updated": _l("changed the role %(target)s"),
    "role_deleted": _l("deleted the role %(target)s"),
    "group_deleted": _l("deleted the group %(target)s"),
    "group_member_added": _l("added someone to the group %(target)s"),
    "group_member_removed": _l("removed someone from the group %(target)s"),
    "group_access_updated": _l("changed which groups enter shared folders"),
    "share_created": _l("created the shared folder %(target)s"),
    "share_updated": _l("changed the shared folder %(target)s"),
    "share_deleted": _l("deleted the shared folder %(target)s"),
    "location_created": _l("created the storage location %(target)s"),
    "location_updated": _l("changed the storage location %(target)s"),
    "location_tested": (_l("tested the storage location %(target)s"), _l("tested a storage location")),
    "location_deleted": _l("deleted the storage location %(target)s"),
    "location_paused": _l("put the storage location %(target)s in maintenance"),
    "location_set_read_only": _l("made the storage location %(target)s read only"),
    "location_browsed": _l("looked at the folders of the storage location %(target)s"),
    "location_folder_deleted": _l("deleted the folder %(target)s for good"),
    "credential_created": _l("created the credential %(target)s"),
    "credential_updated": _l("changed the credential %(target)s"),
    "credential_deleted": _l("deleted the credential %(target)s"),
    "credential_linked": _l("used the credential %(target)s in one more place"),
    "credential_tested": (_l("tested the credential %(target)s"), _l("tested a credential")),
    "disk_browsed": _l("looked at the folder %(target)s of the server"),
    "location_enabled": _l("put the storage location %(target)s back in service"),
    "profile_updated": _l("changed their profile"),
    "preferences_updated": _l("changed their preferences"),
    "telegram_connected": _l("linked their Telegram"),
    "telegram_disconnected": _l("unlinked their Telegram"),
    "alert_snoozed": _l("snoozed an alert of the Overview"),
    "alert_woken": _l("showed again a snoozed alert"),
    "password_changed": _l("changed their password"),
    "password_reset_by_admin": _l("set a new password for %(target)s"),
    "password_change_failed": _l("failed to change their password"),
    "settings_updated": _l("changed the settings"),
    "provider_created": _l("added the sign-in provider %(target)s"),
    "provider_deleted": _l("deleted the sign-in provider %(target)s"),
    "ldap_tested": _l("tested the connection with an LDAP directory"),
    "saml_metadata_read": _l("updated the metadata of a SAML provider"),
    "entraid_app_registered": _l("registered the application in Entra ID"),
    "entraid_cert_rotated": _l("renewed the certificate of the application of Entra ID"),
    "login_diagnostics_cleared": _l("deleted what a provider sent at the last sign-in"),
    "entraid_app_repaired": _l("repaired the application of Entra ID"),
    "entraid_app_failed": _l("could not change the application of Entra ID"),
    "entraid_secret_rotated": _l("renewed the secret of the application of Entra ID"),
    "entraid_groups_granted": _l("let the application of Entra ID read the groups"),
    "entraid_tested": _l("tested the connection with Entra ID"),
    "entraid_flow_started": _l("started a sign-in with Microsoft for the application"),
    "entraid_flow_cancelled": _l("cancelled the sign-in with Microsoft for the application"),
    "session_closed": (_l("closed a session of %(target)s"), _l("closed one of their sessions")),
    "sessions_closed": (_l("closed the sessions of %(target)s"), _l("closed several of their sessions")),
    "api_token_created": _l("created an API token"),
    "app_authorized": _l("connected the application %(target)s to their account"),
    "api_token_rotated": _l("renewed the API token %(target)s"),
    "api_token_revoked": _l("revoked the API token of %(target)s"),
    "api_token_expired": _l("an API token of %(target)s expired"),
    "api_token_offered": _l("prepared an API token for %(target)s to pick up"),
    "api_token_offer_withdrawn": (_l("withdrew an API token %(target)s had to pick up"), _l("did not want an API token prepared for them")),
    "api_token_expiry_changed": _l("changed when an API token of %(target)s expires"),
    "api_token_disabled": _l("disabled an API token of %(target)s"),
    "api_token_enabled": _l("enabled an API token of %(target)s again"),
    "webdav_tested": _l("tested WebDAV"),
    "login_tested": (_l("tested the sign-in of %(target)s"), _l("tested a sign-in")),
    "ip_banned": _l("blocked the IP %(target)s"),
    "ip_unbanned": _l("unblocked the IP %(target)s"),
    "login_throttle_removed": _l("removed the slowdown of %(target)s"),
    "account_blocked": _l("blocked the account %(target)s"),
    "account_unblocked": _l("unblocked the account %(target)s"),
    "service_closed": _l("closed «%(target)s» for everyone"),
    "service_opened": _l("opened «%(target)s» again"),
    "ip_ban_updated": _l("changed how long %(target)s is blocked"),
    "ip_ban_reviewed": _l("reviewed the block of %(target)s (it stays blocked)"),
    "ip_allowed": _l("added %(target)s to the allow list"),
    "ip_allow_removed": _l("removed %(target)s from the allow list"),
    "common_passwords_updated": _l("updated the list of common passwords"),
    "common_passwords_reset": _l("went back to the default list of common passwords"),
    "audit_cleaned": _l("deleted old entries of the audit log"),
    "audit_exported": _l("downloaded the audit log"),
    "ip_rules_exported": _l("downloaded a list of addresses"),
    "accounts_exported": _l("downloaded the list of held accounts"),
    "trash_exported": _l("downloaded what is in the trash, by folder"),
    "uploads_exported": _l("downloaded the list of unfinished uploads"),
    "backups_exported": _l("downloaded the list of backups"),
    "duplicates_exported": _l("downloaded the list of duplicates"),
    "vscode_extension_downloaded": _l("downloaded the VS Code extension"),
    "vscode_policies_downloaded": _l("downloaded the policy templates of the VS Code extension"),
    "activity_exported": _l("downloaded their activity"),
    "db_vacuumed": _l("compacted the database"),
    "database_copied": _l("brought the database here from another place"),
    "finder_index_cleared": _l("emptied the search index"),
    "duplicates_resolved": _l("kept one copy of duplicated files"),
    "maintenance_ran": _l("ran the maintenance task %(target)s"),
    "maintenance_scheduled": _l("scheduled task %(target)s done"),
    "maintenance_failed": _l("the maintenance task %(target)s failed"),
    "backup_created": _l("made a backup"),
    "backup_downloaded": _l("downloaded the backup %(target)s"),
    "backup_deleted": _l("deleted the backup %(target)s"),
    "backup_protected": _l("protected the backup %(target)s"),
    "backup_unprotected": _l("stopped protecting the backup %(target)s"),
    "backup_info_rebuilt": _l("rebuilt the metadata of the backup %(target)s"),
    "backup_uploaded": _l("uploaded the backup %(target)s"),
    "backup_restored": _l("restored a backup"),
    "encryption_key_rotated": _l("changed the encryption key"),
    "backup_failed": _l("an automatic backup failed"),
    "audit_forward_tested": _l("sent a test event to the SIEM"),
    "notification_tested": _l("tested the notifications"),
    "mail_account_connected": (_l("connected the account %(target)s to send email"),
        _l("connected an account to send email")),
    "mail_account_disconnected": (_l("disconnected the account %(target)s that sent email"),
        _l("disconnected the account that sent email")),
    "mail_app_unregistered": _l("stopped using the application that sent email"),
    "backup_sent_offsite": _l("sent the backup %(target)s to the remote location"),
    "backup_offsite_failed": _l("could not send the backup %(target)s to the remote location"),
    "backup_fetched": _l("brought the backup %(target)s from the remote location"),
    "branding_logo_updated": _l("changed the logo"),
    "branding_logo_removed": _l("removed the logo"),
    "branding_login_image_updated": _l("changed the image of the sign-in page"),
    "branding_login_image_removed": _l("removed the image of the sign-in page"),
    "branding_link_image_updated": _l("changed the photo of the share link page"),
    "branding_link_image_removed": _l("removed the photo of the share link page"),
    "settings_field_reset": _l("put a setting back to its default"),
    "metrics_token_created": _l("created the token of the metrics"),
    "metrics_token_revoked": _l("revoked the token of the metrics"),
    "browse_layout_reset": _l("reset the file browser of %(target)s"),
    "browse_layout_updated": _l("changed the file browser of %(target)s"),
    "settings_reset": _l("discarded the settings saved on the web"),
    "system_report_downloaded": _l("downloaded the system report"),
    "vulnerabilities_checked": _l("checked the installed libraries for vulnerabilities"),
    "upload": _l("uploaded %(target)s"),
    "download": _l("downloaded %(target)s"),
    "link_created": _l("shared %(target)s with a link"),
    "link_revoked": _l("revoked the link to %(target)s"),
    "link_updated": _l("changed the link to %(target)s"),
    "link_downloaded": _l("downloaded %(target)s with a link"),
    "link_uploaded": _l("uploaded %(target)s with a link"),
    "link_password_failed": _l("typed a wrong password in the link to %(target)s"),
    "link_cleaned": _l("deleted old links and their history"),
    "link_activity_exported": _l("downloaded the history of the link to %(target)s"),
    "edit": _l("edited %(target)s"),
    "lock_released": _l("released %(target)s, which was in use"),
    "mkdir": _l("created the folder %(target)s"),
    "rename": _l("renamed %(target)s"),
    "move": _l("moved %(target)s"),
    "copy": _l("copied into %(target)s"),
    "delete": _l("deleted %(target)s"),
    "trash_restored": _l("restored %(target)s from the trash"),
    "trash_purged": _l("deleted %(target)s from the trash for good"),
    "trash_emptied": _l("emptied the trash"),
    "trash_cleaned": _l("deleted the oldest of the trash for good"),
    "integrity_changed": _l("%(target)s changed outside StorageWeb"),
    "integrity_mismatch": _l("%(target)s no longer matches its fingerprint"),
    "integrity_mass_changed": _l("possible mass change in %(target)s"),
    "integrity_blocked": _l("%(target)s was put in quarantine"),
    "integrity_refused": _l("an attempt on %(target)s was refused (in quarantine)"),
    "integrity_accepted": _l("said that %(target)s is correct"),
    "integrity_restored": _l("%(target)s is as it was before the change"),
    "integrity_gone": _l("%(target)s, which was to review, is no longer there"),
    "integrity_quarantined": _l("put the folder %(target)s in quarantine"),
    "integrity_downloaded": _l("downloaded %(target)s, which is in quarantine"),
    "integrity_set_read_only": _l("made the folder %(target)s read only"),
    "trash_missing": _l("%(target)s was no longer in the trash"),
    "trash_adopted": _l("%(target)s was in the trash without being listed"),
    "folder_listed": (_l("opened the folder %(target)s"), _l("opened their personal folder")),
    "search": (_l("searched in %(target)s"), _l("searched for files")),
    "favorite_added": _l("added %(target)s to favorites"),
    "favorite_removed": _l("removed %(target)s from favorites"),
    "favorite_added_by_admin": _l("added a favorite for %(target)s"),
    "favorite_removed_by_admin": _l("removed a favorite of %(target)s"),
    "recent_removed": _l("removed %(target)s from Recent"),
    "recent_cleared": _l("cleared Recent"),
    "favorites_cleared_by_admin": _l("removed all the favorites of %(target)s"),
    "upload_started": (_l("started to upload %(target)s"), _l("started an upload")),
    "upload_failed": (_l("could not upload %(target)s"), _l("could not upload a file")),
    "upload_discarded": _l("discarded the unfinished upload of %(target)s"),
    "download_cut": (_l("could not finish downloading %(target)s: it was cut"),
        _l("could not finish a download: it was cut")),
    "quota_exceeded": (_l("could not save %(target)s: the quota is full"),
        _l("could not save a file: the quota is full")),
}
# Sobre todo el mundo (el objetivo es ``*``)
EVERYONE = {"sessions_closed": _l("closed everyone's sessions"), "browse_layout_reset": _l("reset everyone's file browser")}
# Lo que cambia la frase según una clave del detalle: ``(acción, clave, valor)``
BY_DETAIL = {
    ("download", "mode", "view"): _l("opened %(target)s"),
    ("api_token_created", "flow", "offer"): _l("picked up an API token prepared for them"),
    ("api_token_created", "flow", "service"): _l("created an API token for a service account"),
    ("sessions_closed", "kind", "selected"): _l("closed several sessions"),
    ("sessions_closed", "kind", "idle"): _l("closed the sessions nobody was using"),
}
# Lo que se guarda con el nombre que se probó al entrar (no con quien lo hizo): ese nombre es su objeto
WITH_TRIED_NAME = ("login_failed", "login_blocked", "login_throttled", "login_denied")
# Lo que puede hacer quien no ha iniciado sesión (casi siempre, con un enlace para compartir): «Alguien»
BY_VISITORS = ("link_downloaded", "link_uploaded", "link_password_failed", "download_cut", "upload_failed",
               "quota_exceeded", "csrf_rejected")


def _target_text(action: str, target: str | None) -> str:
    """``home:/Proyectos/a.pdf`` → ``Proyectos/a.pdf``; ``contabilidad:/2027`` → ``contabilidad/2027``. De un proveedor,
    un servicio o un rol de serie, su nombre en vez de su clave."""
    if not target:
        return ""
    if action.startswith("provider_"):
        from ..accounts import source_labels  # noqa: PLC0415 (accounts usa la auditoría)
        return source_labels()[target]
    if action.startswith("service_"):
        from ..blocking.services import SERVICE_LABELS  # noqa: PLC0415 (blocking usa la auditoría)
        return str(SERVICE_LABELS.get(target, target))
    if action.startswith("role_"):
        from ..permissions import ROLE_LABELS  # noqa: PLC0415
        return str(ROLE_LABELS.get(target, target))
    address, rel = split_target(target)
    if not address:
        return target
    if address == "*":                                     # una búsqueda en todas las carpetas
        return rel
    return rel if address == "home" else f"{address}/{rel}".rstrip("/")


def _split(template: str, about: str) -> list[tuple[str, bool]]:
    """La frase en trozos ``(texto, si es el objeto)``: cada una lo nombra una vez como mucho."""
    before, mark, after = template.partition("%(target)s")
    return [(text, is_target) for text, is_target in ((before, False), (about if mark else "", True), (after, False)) if text]


def _template(action: str, detail: str | None, target: str | None, about: str, own: bool) -> str:
    """La frase sin rellenar, o ``""`` si la acción no es de StorageWeb (una fila de otra versión)."""
    for (known, key, value), text in BY_DETAIL.items():
        if known == action and value_of(detail, key) == value:
            return str(text)
    if target == "*" and action in EVERYONE:
        return str(EVERYONE[action])
    found = SENTENCES.get(action, "")
    if isinstance(found, tuple):
        found = found[1] if own or not about else found[0]
    return str(found)


def sentence(row, who=None, target: str | None = None) -> dict:
    """Un suceso de la auditoría en palabras: quién (``who``: su ``people.Person``, con su nombre de ahora; si no se da,
    el nombre guardado), qué (``text``, la frase; ``parts``, lo mismo en trozos ``(texto, si es el objeto)``) y lo grave
    que es. ``target``: cómo decir sobre qué, si no es como se guardó (en la ficha de una carpeta, sin la carpeta)."""
    action = row["action"]
    about = _target_text(action, row["target"]) if target is None else target
    if not about and (name := value_of(row["detail"], "task")):     # las tareas de mantenimiento: su nombre va en el detalle
        found = maintenance.find_task(name)
        about = f"«{found.label}»" if found is not None and found.label else name
    own = bool(row["username"]) and row["target"] == row["username"]
    if not about and action in WITH_TRIED_NAME and row["username"]:
        # El nombre que se probó no es de nadie que lo hiciera: va en la frase, sin quién
        about, who, own = row["username"], None, False
    elif row["username"] is None and action in BY_VISITORS:
        who = str(_l("Someone"))
    elif row["username"] in (None, "system"):              # lo del propio servicio: sin quién
        who = None
    elif who is None:
        who = row["username"]
    template = _template(action, row["detail"], row["target"], about, own)
    parts = _split(template, about)
    if parts and not who and not parts[0][1]:              # sin nadie delante, empieza la frase (el nombre de un archivo, tal cual)
        parts[0] = (parts[0][0][:1].upper() + parts[0][0][1:], False)
    return {"who": who, "text": "".join(text for text, _is_target in parts).strip(), "parts": parts, "action": action, "target": about,
            "at": row["at"], "level": row["level"] or "info"}


RUN_GAP_MINUTES = 15          # lo mismo, seguido con menos de esto entre medias, es una línea
# Varias seguidas en una frase, para leerla después del nombre de quien lo hizo (con ngettext literal, para que se extraiga)
RUNS = {
    "upload": lambda n: ngettext("uploaded %(num)s file", "uploaded %(num)s files", n),
    "copy": lambda n: ngettext("copied %(num)s file", "copied %(num)s files", n),
    "download": lambda n: ngettext("downloaded %(num)s file", "downloaded %(num)s files", n),
    "delete": lambda n: ngettext("deleted %(num)s item", "deleted %(num)s items", n),
    "rename": lambda n: ngettext("renamed %(num)s item", "renamed %(num)s items", n),
    "move": lambda n: ngettext("moved %(num)s item", "moved %(num)s items", n),
    "mkdir": lambda n: ngettext("created %(num)s folder", "created %(num)s folders", n),
    "edit": lambda n: ngettext("edited %(num)s file", "edited %(num)s files", n),
}


def joined(rows, limit: int) -> list[dict]:
    """Los sucesos de ``rows`` (lo más reciente primero) con lo repetido junto, como mucho ``limit``: ``{row, count,
    folder}``. Se juntan lo mismo de la misma persona en la misma carpeta (:data:`RUNS`; ``folder``, cuál) y las entradas
    fallidas con el mismo nombre desde la misma dirección, aunque haya otras cosas en medio, si entre una y otra pasan menos
    de :data:`RUN_GAP_MINUTES` minutos. Con tokens distintos no se juntan."""
    out: list[dict] = []
    open_runs: dict[tuple, dict] = {}
    gap = timedelta(minutes=RUN_GAP_MINUTES)
    for row in rows:
        action, token = row["action"], value_of(row["detail"], "token")
        key = None
        if action in RUNS and split_target(row["target"])[0]:
            key = (action, row["user_uid"], row["username"], token, parent_target(row["target"]))
        elif action == "login_failed":
            key = (action, row["username"], row["target"], row["ip"])
        run = open_runs.get(key) if key else None
        if run is not None and parse_iso(run["first_at"]) - parse_iso(row["at"]) <= gap:
            run["count"] += 1
            run["first_at"] = row["at"]
            continue
        if len(out) == limit:          # ya están todas las líneas: lo que queda solo puede sumarse a ellas
            continue
        run = {"row": row, "count": 1, "first_at": row["at"], "folder": parent_target(row["target"]) if key and action in RUNS else ""}
        out.append(run)
        if key:
            open_runs[key] = run
    return out


def run_sentence(run: dict, who=None) -> dict:
    """La frase de un grupo de :func:`joined`: la de :func:`sentence` si es uno solo; si no, cuántos («subió 14 archivos en
    Obras»). Lleva además ``count`` y ``token`` (con qué token de API se hizo; ``""``, sin token)."""
    row, count = run["row"], run["count"]
    said = sentence(row, who)
    token = value_of(row["detail"], "token")
    if count > 1 and row["action"] in RUNS:
        folder = _target_text(row["action"], run["folder"])
        what = RUNS[row["action"]](count)
        said["text"] = _("%(what)s in %(folder)s", what=what, folder=folder) if folder else what
    elif count > 1:
        said["text"] += " · " + ngettext("%(num)s time", "%(num)s times", count)
    return {**said, "count": count, "token": "" if row["action"].startswith("api_token_") else token}


def action_label(action: str) -> str:
    """Una acción sin decir quién ni sobre qué («Subió …»): donde se cuentan las de un tipo. Su código, si no se conoce."""
    found = SENTENCES.get(action)
    if found is None:
        return action
    text = str(found[1] if isinstance(found, tuple) else found).replace("%(target)s", "…")
    return text[:1].upper() + text[1:]
