"""Cómo se llama cada dato del detalle de un suceso (``size=1024`` → «Tamaño») en la ventana de una entrada de
*Seguridad → Auditoría*: la única tabla. Una clave que se empiece a usar en ``detail_of``, o una cifra nueva de una
tarea de mantenimiento (``Run.figure``), tiene que tener aquí su nombre y su fila en docs/referencia/auditoria.md (*Las claves
del detalle*): ``tests/unit/test_audit_detail_labels.py``.

Una clave quiere decir lo mismo en todas las acciones, así que su nombre también tiene que valer para todas."""
from __future__ import annotations

from ...i18n import _l

# En el orden de docs/referencia/auditoria.md
KEY_LABELS = {
    # Cómo se hizo
    "method": _l("Method"), "source": _l("Source"), "flow": _l("Path taken"), "stage": _l("Step"),
    "mfa": _l("Two-step verification"),
    "trigger": _l("Started by"), "by": _l("By"), "mode": _l("Mode"), "action": _l("Operation"), "kind": _l("Kind"),
    "via": _l("Way"), "token": _l("Token"),
    # Cómo fue
    "result": _l("Result"), "reason": _l("Reason"), "error": _l("Error"), "status": _l("HTTP status"),
    "http_method": _l("HTTP method"), "note": _l("Note"), "fixed": _l("What was fixed"),
    "draft": _l("Tested without saving"),
    # De qué o de quién
    "name": _l("Name"), "label": _l("Name"), "owner": _l("Owner"), "member": _l("Member"), "role": _l("Role"),
    "enabled": _l("Enabled"), "permissions": _l("Permissions"), "access": _l("Access"), "read_only": _l("Read only"),
    "external_id": _l("ID at the provider"), "tenant_id": _l("Tenant ID"), "client_id": _l("Client ID"),
    "delegated": _l("Delegated permissions"), "preset": _l("Template"), "session_ip": _l("IP of the session"),
    "services": _l("Services"), "uid": _l("Identifier"), "event_id": _l("Case number"),
    # Un token o un enlace
    "prefix": _l("Token starts with"), "replaces": _l("Replaces"), "scope": _l("Scope"), "locked": _l("Fixed expiry"),
    "link": _l("Link"), "password": _l("Password"), "max_downloads": _l("Download limit"),
    # Dónde
    "from": _l("From"), "to": _l("To"), "path": _l("Path"), "where": _l("Where"), "location": _l("Location"),
    "root_key": _l("Folder"), "home": _l("Personal folder"),
    # Cuánto
    "size": _l("Size"), "size_before": _l("Size before"), "size_after": _l("Size now"),
    "size_complete": _l("Counted whole"), "rows": _l("Rows copied"), "count": _l("How many"),
    "failed_count": _l("How many failed"), "error_count": _l("Errors"), "group_count": _l("Groups"),
    "user_count": _l("Accounts"),
    "removed_count": _l("Deleted"), "trashed_count": _l("Moved to the trash"),
    "old_count": _l("Deleted for their age"),
    "oversize_count": _l("Deleted to make room"), "link_count": _l("Revoked or expired links deleted"),
    "event_count": _l("Old history entries deleted"), "left_count": _l("Recovery codes left"),
    "repeat_count": _l("Earlier blocks"), "checked_count": _l("Libraries checked"),
    "vulnerable_count": _l("Libraries with vulnerabilities"), "advisory_count": _l("Known vulnerabilities"),
    "behind_count": _l("With a newer version"), "sessions_closed": _l("Sessions closed"),
    # Cuándo
    "days": _l("Days"), "hours": _l("Hours"), "minutes": _l("Minutes"), "wait": _l("Wait (seconds)"),
    "since": _l("Since"), "until": _l("Until"), "created_at": _l("Created"), "expires_at": _l("Expires"),
    # Ajustes y preferencias
    "section": _l("Page"), "fields": _l("Fields"), "profile": _l("Settings profile"), "theme": _l("Theme"),
    "locale": _l("Language"), "widgets": _l("Pieces of Home"), "browse": _l("Columns of the file browser"),
    "details": _l("Details panel"), "channel": _l("Channel"), "channels": _l("Channels"), "email": _l("By email"),
    "telegram": _l("By Telegram"),
    # Lo que se pidió
    "query": _l("Searched text"), "page": _l("Page number"), "fragment": _l("Part of the page"), "format": _l("Format"),
    # Copias de seguridad y huellas
    "version": _l("Version"), "schema_from": _l("Database version before"), "schema_to": _l("Database version now"),
    "safety": _l("Copy made before restoring"), "sha256_before": _l("Fingerprint before (SHA-256)"),
    "sha256_after": _l("Fingerprint now (SHA-256)"),
    # Una tarea de mantenimiento y sus cifras: todas son «cuántos», menos ``freed`` (KB)
    "task": _l("Task"), "checked": _l("Checked"), "removed": _l("Deleted"), "changed": _l("New or changed"),
    "skipped": _l("Could not be looked at"), "pending": _l("Left for the next time"), "measured": _l("Measured"),
    "missing": _l("No longer there"), "disabled": _l("Disabled"), "updated": _l("Groups or role updated"),
    "groups": _l("Groups updated"), "unknown": _l("Could not be read in the directory"),
    "lifted": _l("Accounts unblocked"),
    "closed": _l("Expired sessions closed"), "expired": _l("API tokens that expired"),
    "withdrawn": _l("API tokens nobody picked up in time"),
    "links": _l("Links"), "events": _l("Old history entries deleted"),
    "packages": _l("Libraries checked"), "vulnerable": _l("Libraries with vulnerabilities"),
    "advisories": _l("Known vulnerabilities"), "behind": _l("With a newer version"),
    "offsite_failed": _l("Copies not sent outside the server"), "problems": _l("Problems found"),
    "freed": _l("KB freed"),
    "listed": _l("Folders looked at"), "texts": _l("Files whose text was read"),
    "moved": _l("Moved or renamed, not read again"),
    "hashed": _l("Files fingerprinted"), "outside": _l("Changed outside StorageWeb"),
    "mismatch": _l("Do not match their fingerprint"),
    "places": _l("Trash folders"), "adopted": _l("Orphans brought back"), "leftover": _l("Leftovers deleted"),
    "incomplete": _l("Too big to count whole"), "near": _l("Close to their quota"), "over": _l("Over their quota"),
    "shares": _l("Shared folders measured"), "locations": _l("Storage locations"),
    "down": _l("Storage locations not answering"),
    "disks": _l("Server disks"), "failing": _l("Did not answer"),
    "new": _l("New alerts notified"), "worse": _l("Alerts that became urgent"),
    "reminders": _l("Reminders of pending alerts"),
    "resolved": _l("Alerts resolved"), "purged": _l("Old notifications deleted"),
}
