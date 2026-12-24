"""*Sistema → Mantenimiento → Base de datos → Cuánto se guarda*: en un solo sitio, cuánto conserva la base de datos de
cada cosa que se borra sola (la auditoría, los enlaces y su historial, las notificaciones, la integridad, el buscador,
las miniaturas, las vulnerabilidades y lo que apuntan las tareas). Cada ajuste sigue en su sección (``notifications.
history_keep_days``, ``integrity.activity_keep_days``…), pero se edita aquí (``Field.page`` = ``maintenance``); las páginas de
cada tema enlazan a su campo (``kept_in_db`` de admin/settings/_macros.html).

``GROUPS``: cada grupo con su nombre, el corto (la lista), qué guarda (debajo del nombre en la ficha), su icono y sus
campos: ruta del ajuste, nombre en el formulario, etiqueta, una línea de
ayuda, mínimo y máximo. :func:`parse` lee los que llegan (el formulario de la tarjeta, su propio ``form_start``)."""
from __future__ import annotations

from flask import request

from ....i18n import _l
from .common import form_int

GROUPS = (
    (_l("Audit log"), _l("Audit"), _l("What each person and the system do"), "audit", (
        ("maintenance.audit_keep_days", "audit_keep_days", _l("Keep the audit log (days)"),
         _l("0 = forever. Older entries are removed once a day."), 0, None),
    )),
    (_l("Share links"), _l("Links"), _l("The links that were made and what happened with them"), "link", (
        ("sharing.links_keep_days", "sharing_links_keep_days", _l("Keep removed or expired links (days)"),
         _l("They stay in the list (filters Removed and Expired) this long. 0 = they are never deleted."), 0, 3650),
        ("sharing.history_keep_days", "sharing_history_keep_days", _l("Keep the history of the links (days)"),
         _l("Visits, downloads, uploads and refusals with their IP and browser. 0 = forever. Never less than the "
            "one above."), 0, 3650),
    )),
    (_l("Notifications"), _l("Notifications"), _l("What was sent, by every channel"), "bell", (
        ("notifications.history_keep_days", "notify_history_keep_days", _l("Notification history (days)"),
         _l("What was sent, in the History tab; older is deleted. 0 = never."), 0, 36500),
    )),
    (_l("Monitoring"), _l("Metrics"), _l("Who read the metrics for Prometheus, hour by hour"), "trend", (
        ("metrics.reads_keep_days", "metrics_reads_keep_days", _l("Metrics reads kept (days)"),
         _l("When, from where and how each read of /metrics came in (the Now tab of Monitoring). 0 = forever."),
         0, 3650),
    )),
    (_l("Integrity"), _l("Integrity"), _l("What changed outside StorageWeb, counted, and its cases"), "fingerprint", (
        ("integrity.activity_keep_days", "integrity_activity_keep_days", _l("Counted activity (days)"),
         _l("What the Watch tab shows; older is deleted. 0 = never."), 0, 36500),
        ("integrity.closed_keep_days", "integrity_closed_keep_days", _l("Accepted cases (days)"),
         _l("The open ones are never deleted. 0 = never."), 0, 36500),
    )),
    (_l("Finder"), _l("Finder"), _l("The searches of each person and what the index recognises"), "search", (
        ("storage.search_max_history", "search_max_history", _l("Searches remembered per person"),
         _l("The history of each person (Search → History), without the pinned ones. From 1 to 500."), 1, 500),
        ("storage.search_moves_keep_days", "search_moves_keep_days", _l("Moves remembered (days)"),
         _l("The history of a moved or renamed file. 0 = forever."), 0, 36500),
        ("storage.search_gone_keep_hours", "search_gone_keep_hours", _l("What disappeared, kept (hours)"),
         _l("If it shows up elsewhere in this time, it is a move or a rename and keeps its history. From 1 to 720."),
         1, 720),
    )),
    (_l("Recent"), _l("Recent"), _l("What each person opened, downloaded, uploaded or edited"), "clock", (
        ("storage.recent_keep_days", "recent_keep_days", _l("Recent files kept (days)"),
         _l("Older entries leave everyone's Recent once a day; the files are not touched. 0 = forever."), 0, 36500),
    )),
    (_l("Files"), _l("Uploads"), _l("Large uploads left halfway"), "upload", (
        ("storage.upload_keep_unused_hours", "upload_keep_unused_hours", _l("Discard unfinished uploads after (hours)"),
         _l("A large upload that stops can be resumed until then; after that its part is deleted (on the disk, not in "
            "the database). From 1 to 720."), 1, 720),
    )),
    (_l("File preview"), _l("Preview"), _l("The thumbnails of the images"), "image", (
        ("preview.thumbnail_keep_unused_days", "preview_thumbnail_keep_unused_days", _l("Thumbnails not used in (days)"),
         _l("A thumbnail nobody asked for in these days is deleted. 0 = only by the size of the cache."), 0, 36500),
    )),
    (_l("Vulnerabilities"), _l("Vulnerabilities"), _l("The checks of the libraries"), "shield", (
        ("advisories.history_keep_days", "advisories_history_keep_days", _l("Keep the history of checks (days)"),
         _l("What the Status tab draws: for each check, its figures and which libraries were installed in which "
            "version, ready, waiting or with vulnerabilities (a few KB). 0 = forever."), 0, 3650),
    )),
    (_l("Maintenance"), _l("Maintenance"), _l("What the tasks note: runs, summary, sizes and space"), "wrench", (
        ("maintenance.max_history_runs", "max_history_runs", _l("Runs kept of each task"),
         _l("Whole runs, with what each one found (the clock of each task). 0 = all of them."), 0, None),
        ("maintenance.summary_keep_days", "summary_keep_days", _l("Days of the summary"),
         _l("How many times each task ran and how it went, hour by hour (the Now tab). 0 = forever."), 0, None),
        ("maintenance.db_size_keep_days", "db_size_keep_days", _l("Days of database size"),
         _l("One a day, for Database → How it has grown. 0 = forever."), 0, 36500),
        ("maintenance.space_history_keep_days", "space_history_keep_days", _l("Days of disk and location space"),
         _l("One a day, for the Overview and Storage: how fast they fill up. 0 = forever."), 0, 36500),
        ("maintenance.location_max_sizes", "location_max_sizes", _l("Folder sizes kept per location"),
         _l("What the explorer of each location measured, the most recent. From 10 to 100,000."), 10, 100000),
    )),
)


# Todos los ajustes de la pestaña (la página sabe así en qué pestaña está cada uno)
PATHS = tuple(field for *_group, fields in GROUPS for field, *_rest in fields)

# Los que no van por días: su unidad (los demás, días; 0 = siempre)
UNITS = {"storage.search_max_history": _l("searches"), "maintenance.max_history_runs": _l("runs"),
         "storage.upload_keep_unused_hours": _l("hours"), "storage.search_gone_keep_hours": _l("hours"),
         "maintenance.location_max_sizes": _l("measures")}
# La página de cada tema (nav), para «Ir a su página» en la ficha
PAGES = {"audit": "audit", "link": "sharing", "bell": "notifications", "fingerprint": "integrity", "search": "search", "trend": "monitoring",
         "upload": "files", "image": "preview", "shield": "vulnerabilities", "wrench": ""}
# El icono del aviso de cada límite, por su tono (core/database.retention_facts: ``note``)
NOTE_ICONS = {"forever": "infinity", "would": "delete", "none": "check"}
VIEWS = ("table", "panels")             # en este orden en el selector
VIEW_LABELS = {"table": _l("Table"), "panels": _l("List and detail")}
VIEW_ICONS = {"panels": "panels", "table": "list"}


def rows(cfg: dict, facts: dict | None = None) -> list[dict]:
    """Los temas para la pestaña: cada campo con su valor de ahora, si va por días (``days``: 0 = siempre) o su unidad,
    y lo que hay (``facts``: core/database.retention_facts)."""
    facts = facts or {}
    out = []
    for label, short, about, icon, fields in GROUPS:
        items = []
        for field, name, field_label, hint, low, high in fields:
            section, key = field.split(".", 1)
            items.append({"field": field, "name": name, "label": field_label, "hint": hint, "min": low, "max": high,
                          "value": (cfg.get(section) or {}).get(key), "days": field not in UNITS,
                          "unit": UNITS.get(field, _l("days")), "fact": facts.get(field) or {}})
        out.append({"label": label, "short": short, "about": about, "icon": icon, "fields": items,
                    "key": items[0]["name"]})
    return out


def parse() -> dict:
    """Lo que llega del formulario de la tarjeta, por secciones (``{"notifications": {"history_keep_days": 30}, …}``):
    solo los campos que vienen (los bloqueados no se envían)."""
    out: dict[str, dict] = {}
    for *_group, fields in GROUPS:
        for field, name, field_label, *_rest in fields:
            if name in request.form:
                section, key = field.split(".", 1)
                out.setdefault(section, {})[key] = form_int(name, field, str(field_label))
    return out
