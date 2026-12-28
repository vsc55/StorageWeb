"""Las funciones que se encienden y se apagan enteras, para la vista *Funciones* del Resumen: qué es cada una, el ajuste
que la enciende, qué deja de ir al apagarla y de cuál depende. Los métodos de inicio de sesión no están aquí: salen de
``providers`` (web/views/admin/features.py).

Solo funciones: un ajuste que cambia cómo va una (exigir contraseña en los enlaces, los tipos de archivo del visor…) se
queda en su página.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..i18n import _l
from ..settings.layers import get_path


@dataclass(frozen=True)
class Feature:
    """Una función: su ajuste (``path``, también su clave), la zona de la administración en la que sale, su nombre, su
    icono, qué da (``hint``) y qué pasa al apagarla (``off_text``: lo que se pregunta). ``needs``: la función sin la
    que no hace nada. ``values``: los valores de su ajuste (apagada, encendida)."""
    path: str
    zone: str
    label: object
    icon: str
    hint: object
    off_text: object
    needs: str = ""
    values: tuple = (False, True)

    def is_on(self, cfg: dict) -> bool:
        return get_path(cfg, self.path) == self.values[1]


FEATURES: tuple[Feature, ...] = (
    Feature("security.passkeys_enabled", "people", _l("Passkeys"), "fingerprint",
            _l("Signing in with the fingerprint, the face or a security key."),
            _l("Nobody can use a passkey, not even as the second step. The registered ones are kept.")),
    Feature("links.enabled", "access", _l("Share links"), "link",
            _l("Links to share files with people without an account."),
            _l("No link works, not even the ones already created, until they are turned on again.")),
    Feature("links.drop_boxes_enabled", "access", _l("Drop boxes"), "upload",
            _l("Links for someone outside to upload files to a folder."),
            _l("No new drop boxes can be created. The existing ones keep receiving files."), needs="links.enabled"),
    Feature("storage.home_enabled", "access", _l("Personal folders"), "home",
            _l("Each person has their own folder, besides the shared ones."),
            _l("Nobody sees their personal folder and the links to its files do not work. No file is deleted.")),
    Feature("quotas.enforce", "access", _l("Blocking what does not fit in the quota"), "gauge",
            _l("What exceeds the quota of a folder is refused."),
            _l("Quotas only warn: any folder can go over its own.")),
    Feature("security.ip_ban_enabled", "security", _l("Automatic blocking of addresses"), "ban",
            _l("Blocks by itself whoever tries many passwords."),
            _l("No address is blocked by itself. The ones blocked by hand stay blocked.")),
    Feature("integrity.watch_outside_enabled", "security", _l("Watching changes from outside"), "eye",
            _l("Warns when a file changes outside StorageWeb."),
            _l("What changes outside StorageWeb is no longer noticed."), needs="finder.engine"),
    Feature("integrity.verify_enabled", "security", _l("Integrity check"), "shield",
            _l("Checks that each file is still what it was."),
            _l("Files are no longer checked against their fingerprint."), needs="finder.engine"),
    Feature("security.api_tokens_enabled", "security", _l("API tokens"), "key",
            _l("People can create tokens for their programs."),
            _l("Programs, network drives and VS Code that sign in with a token stop working.")),
    Feature("security.admin_tokens_enabled", "security", _l("Administration API"), "settings",
            _l("Tokens that can manage StorageWeb."),
            _l("Tokens with the administration scope stop working."), needs="security.api_tokens_enabled"),
    Feature("security.api_explorer_enabled", "security", _l("API explorer"), "code",
            _l("The page to read and try the API."),
            _l("The page of the API explorer is no longer available. The API keeps working.")),
    Feature("security.webdav_enabled", "security", _l("WebDAV"), "nas",
            _l("Folders as a network drive."),
            _l("Network drives and VS Code synchronization stop working.")),
    Feature("security.app_connect_enabled", "security", _l("Connecting applications from the browser"), "vscode",
            _l("VS Code gets its token by confirming in the browser."),
            _l("VS Code can no longer be connected from the browser. What is already connected keeps working."),
            needs="security.api_tokens_enabled"),
    Feature("audit.own_activity_enabled", "security", _l("Everyone sees their activity"), "audit",
            _l("My profile shows each person what their account did."),
            _l("People no longer see their own activity. The audit log keeps recording it.")),
    Feature("finder.engine", "system", _l("Search index"), "search",
            _l("Searches in an index: much faster, and Integrity and duplicates need it."),
            _l("Searching walks the folders again, slower. Duplicates and Integrity stop working."),
            values=("live", "index")),
    Feature("trash.enabled", "system", _l("Trash"), "delete",
            _l("What is deleted can be restored."),
            _l("Deleting is forever. What is already in the trash stays until it expires.")),
    Feature("preview.enabled", "system", _l("File preview"), "doc",
            _l("Files open in the browser without downloading them."),
            _l("Every file is downloaded instead of opening.")),
    Feature("preview.thumbnails", "system", _l("Thumbnails"), "image",
            _l("Images show a small preview in the file browser."),
            _l("The file browser shows only the icon of the images."), needs="preview.enabled"),
    Feature("metrics.enabled", "system", _l("Metrics for Prometheus"), "trend",
            _l("Publishes in /metrics how the server is."),
            _l("/metrics answers 404: Prometheus stops receiving data.")),
    Feature("notifications.email.enabled", "system", _l("Notifications by email"), "mail",
            _l("Alerts for the administrators, by email."),
            _l("No notification is sent by email, not even the personal ones.")),
    Feature("notifications.teams.enabled", "system", _l("Notifications to Microsoft Teams"), "microsoft",
            _l("Alerts for the administrators, in a channel."),
            _l("No notification is sent to Teams.")),
    Feature("notifications.telegram.enabled", "system", _l("Notifications to Telegram"), "send",
            _l("Alerts for the administrators, with a bot."),
            _l("No notification is sent to Telegram, not even the personal ones.")),
    Feature("notifications.webhook.enabled", "system", _l("Notifications to a webhook"), "route",
            _l("Alerts for another program."),
            _l("No notification is sent to the webhook.")),
    Feature("notifications.personal_enabled", "system", _l("Personal notifications"), "bell",
            _l("Each person is told about their own things."),
            _l("Nobody receives notifications about their own things.")),
)
BY_PATH = {f.path: f for f in FEATURES}
