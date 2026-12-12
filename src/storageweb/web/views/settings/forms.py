"""Una página por sección de ajustes, con su formulario (se aplica al guardar) y restablecer campos."""
from __future__ import annotations

import json

from flask import abort, flash, g, jsonify, redirect, render_template, request, url_for

from .... import siem
from ....core import backups, branding, links, maintenance, passwords, server_folders, trash
from ....core.preview import thumbnails
from ....core.backups import offsite
from ....core import browse as browse_core
from ....providers import local
from ....core.backups.archive import BackupError
from ....core.permissions import PERMISSION_LABELS, ROLE_LABELS
from ....core import people
from ....core import tokens
from ....core import sessions
from ....i18n import LOCALES, _, _l, format_size, locale_display_name
from ....settings import PERMISSIONS, ROLES, ConfigError, fields, get_path, mask_secrets, runtime_view
from ... import nav
from ...context import boot_config, external_url, get_db, invalidate_settings, maintenance_state, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from . import bp
from . import auth_forms
from ....settings import store as settings_store
from ...forms import next_url, split_lines, split_list
from .common import checked, form_int, network_context, save_partial, to_section
from ..links import listing_context as link_listing


SECTIONS = ("general", "appearance", "storage", "quotas", "security_status", "vulnerabilities", "integrity", "auth", "passwords",
            "security",
            "clients",
            "sessions", "network",
            "sharing", "server_folders", "files", "search", "trash", "preview", "audit", "backups", "maintenance", "monitoring",
            "notifications", "system")
SECTION_LABELS = {name: nav.PAGES[name].label for name in SECTIONS}
SECTION_DESCRIPTIONS = {
    "integrity": _l("What changed outside StorageWeb and the check that each file is still what it was (its "
                    "fingerprint): it is blocked until an administrator releases it."),
    "general": _l("Name of the application, default language and time zone."),
    "appearance": _l("How the web looks and what each person starts with: theme, logo and color, tables and lists, "
                     "the file browser, folders and the page of shared links."),
    "storage": _l("Where personal folders live and how they are created."),
    "quotas": _l("How much each personal folder can hold and whether what does not fit is blocked; the usage is "
                 "measured again by a maintenance task."),
    "sharing": _l("Links to share a file or a folder with people without an account, and drop boxes to receive "
                  "files. Who can create them is the permission «Share with links» of the role."),
    "server_folders": _l("Which folders of the server disk can hold shared and personal folders, and the only ones "
                         "that Browse shows on it."),
    "files": _l("How the server treats files: the largest one, what does not exist for anyone, unfinished uploads "
                "and keeping open pages up to date."),
    "search": _l("How the Search page searches: at the moment, walking the folders, or in an index of the database "
                 "(much faster); its limits, what is read inside the files and the state of the index."),
    "audit": _l("Who did what and when: the log, a summary of what happens, how long it is kept and sending it to a "
                "SIEM."),
    "monitoring": _l("Metrics for Prometheus: who can read them and how."),
    "notifications": _l("Notices by email, Microsoft Teams, Telegram or a webhook when something needs attention, "
                        "and the personal ones each person gets by email or Telegram about their own things."),
    "auth": _l("How users sign in. Several methods can be enabled at the same time."),
    "security": _l("Who tries to get in by force: what happened in the last hours, the blocked addresses, the ones "
                   "that are never blocked and when an address or an account is blocked."),
    "passwords": _l("What a new password of a local account must have and which ones are rejected: common ones, "
                    "forbidden words and passwords from known data breaches."),
    "security_status": _l("Security at a glance: key figures, a review of what is right and what to review (with "
                          "where to change it) and the latest security events."),
    "vulnerabilities": _l("Known vulnerabilities and new versions of the installed libraries (Python and JavaScript), "
                          "checked with the button or automatically."),
    "clients": _l("How programs get in: API tokens, the administration API, the network drive (WebDAV) and connected "
                  "applications such as Visual Studio Code."),
    "trash": _l("What is deleted goes to the trash of its folder and can be restored. How long it is kept, how much it "
               "can hold and whether it counts for the quota. Who sees it is the permission «See the trash» of the role."),
    "preview": _l("Which files open in the browser without downloading them, how large they can be and whether "
                  "Markdown diagrams are drawn."),
    "backups": _l("The backups (create, restore, download), how many are kept and the copy outside the server; "
                  "how often they are made by themselves, in Maintenance."),
    "maintenance": _l("The scheduled tasks (cleanups, checks, measures): when each one ran, what it found and its "
                      "history, run them now and how often each one runs; and the database."),
    "sessions": _l("Who is signed in now and which API tokens exist. Closing a session signs that browser out on its "
                   "next request."),
    "network": _l("Public address, reverse proxy and HTTPS. The proxy and the certificate are configured outside "
                  "StorageWeb; here you can check that everything matches."),
    "system": _l("This installation (version, server, database, folders and components) with a report to download, "
                 "the startup settings and where each value comes from: default, web, config.json or environment."),
}
# Antiguas direcciones de secciones que ahora están en otra página
# Las que ya no existen, a la suya: Roles (roles.index), Registro de auditoría (unida a Auditoría)
MOVED = {"shares": "folders", "auto_backups": "backups", "permissions": "permissions", "audit_settings": "audit"}


def _general() -> dict:
    return {"app_name": request.form.get("app_name", "").strip(),
            "default_locale": request.form.get("default_locale", ""),
            "timezone": request.form.get("timezone", "").strip()}


def _share_art() -> list[str]:
    """El fondo de la página de un enlace: los marcados (uno o varios); sin ninguno, «Aleatoria» (``["random"]``) o
    «Como la entrada» (``[]``)."""
    chosen = [a for a in request.form.getlist("share_art") if a]
    if chosen:
        return chosen
    return ["random"] if request.form.get("share_art_mode") == "random" else []


def _appearance() -> dict:
    # El color: una muestra (su valor), la de serie («») u «Otro…» (``custom``: el del selector de color)
    color = request.form.get("primary_color", "").strip()
    if color == "custom":
        color = request.form.get("primary_custom", "").strip()
    return {"default_theme": request.form.get("default_theme", ""),
            "tables": _tables(),
            "branding": {"primary_color": color, "login_art": request.form.get("login_art", "").strip(),
                         "share_art": _share_art(),
                         "share_layout": request.form.get("share_layout", "").strip(),
                         "share_panel": request.form.get("share_panel", "").strip()},
            "storage": {
                "page_size": form_int("page_size", "storage.page_size", _("Items shown at once")),
                "listing_mode": request.form.get("listing_mode", "").strip(),
                "recent_hours": form_int("recent_hours", "storage.recent_hours",
                                         _("Mark files modified in the last (hours)")),
                "show_hidden": checked("show_hidden"),
                "browse_details": checked("browse_details"),
                # Los dos campos ocultos de la tabla del explorador: solo si llegan (vacío = ninguna columna, que vale)
                **({"browse_columns": request.form["browse_columns"]} if "browse_columns" in request.form else {}),
                **({"browse_widths": _browse_widths()} if "browse_widths" in request.form else {}),
            }}


def _tables() -> dict:
    """Tablas y listas (pestaña de Apariencia): solo lo que llega en el formulario."""
    tables = {}
    if "tables_page_sizes" in request.form:
        tables["page_sizes"] = request.form.get("tables_page_sizes", "").strip()
    if "tables_per_page" in request.form:
        tables["per_page"] = form_int("tables_per_page", "tables.per_page", _("«Per page» by default"))
    return tables


def _storage() -> dict:
    return {"storage": {
        "home_location": request.form.get("home_location", "").strip(),
        "home_template": request.form.get("home_template", "").strip(),
        "home_location_template": request.form.get("home_location_template", "").strip(),
        "create_home": checked("create_home"),
    }}


def _quotas() -> dict:
    return {"storage": {
        "home_quota_mb": form_int("home_quota_mb", "storage.home_quota_mb", _("Quota of personal folders (MB)")),
        "quota_enforce": checked("quota_enforce"),
        "quota_warn_percent": form_int("quota_warn_percent", "storage.quota_warn_percent",
                                       _("Warn from (percent of the quota)")),
    }}


def _sharing() -> dict:
    return {"sharing": {
        "links": checked("sharing_links"),
        "default_days": form_int("sharing_default_days", "sharing.default_days", _("Days a link lasts by default")),
        "max_days": form_int("sharing_max_days", "sharing.max_days", _("Days a link can last at most")),
        "require_password": checked("sharing_require_password"),
        "upload_links": checked("sharing_upload_links"),
        "keep_days": form_int("sharing_keep_days", "sharing.keep_days", _("Keep removed or expired links (days)")),
        "history_days": form_int("sharing_history_days", "sharing.history_days",
                                 _("Keep the history of the links (days)")),
    }}


def _passwords() -> dict:
    return {"security": {
        "password_min_length": form_int("password_min_length", "security.password_min_length",
                                        _("Minimum password length")),
        "password_min_distinct": form_int("password_min_distinct", "security.password_min_distinct",
                                          _("Different characters at least")),
        "password_require": request.form.getlist("password_require"),
        "password_reject_username": checked("password_reject_username"),
        "password_check": checked("password_check"),
        "password_list_urls": split_lines("password_list_urls"),
        "password_blocklist": split_lines("password_blocklist"),
        "password_breach_check": checked("password_breach_check"),
    }}


def _server_folders() -> dict:
    # Una por línea (una ruta puede tener espacios); el loader las valida y las deja absolutas
    return {"storage": {"allowed_folders": split_lines("allowed_folders")}}


def _files() -> dict:
    return {"storage": {
        "create_shares": checked("create_shares"),
        "max_file_size_mb": form_int("max_file_size_mb", "storage.max_file_size_mb", _("Maximum size per file")),
        "hidden": split_lines("hidden"),
        "upload_stale_hours": form_int("upload_stale_hours", "storage.upload_stale_hours",
                                       _("Discard unfinished uploads after (hours)")),
        "live_seconds": form_int("live_seconds", "storage.live_seconds",
                                 _("Keep open pages up to date (every … seconds)")),
        "live_scan_seconds": form_int("live_scan_seconds", "storage.live_scan_seconds",
                                      _("Look for changes made outside StorageWeb (every … seconds)")),
    }}


def _vulnerabilities() -> dict:
    """Seguridad → Vulnerabilidades, pestaña Ajustes: desde cuántos días publicada se recomienda una versión y cuánto se
    guarda el historial de comprobaciones."""
    return {"advisories": {
        "min_days": form_int("advisories_min_days", "advisories.min_days",
                             _("Recommend versions published at least (days)")),
        "history_days": form_int("advisories_history_days", "advisories.history_days",
                                 _("Keep the history of checks (days)"))}}


def _integrity() -> dict:
    """Seguridad → Integridad, pestaña Ajustes (I5)."""
    return {"integrity": {
        "watch_outside": checked("integrity_watch_outside"),
        "verify": checked("integrity_verify"),
        "block": checked("integrity_block"),
        "mass_alert": checked("integrity_mass_alert"),
        "mass_files": form_int("integrity_mass_files", "integrity.mass_files", _("Mass change: files")),
        "mass_minutes": form_int("integrity_mass_minutes", "integrity.mass_minutes", _("Mass change: in minutes")),
        "cycle_days": form_int("integrity_cycle_days", "integrity.cycle_days", _("Full round in (days)")),
        "run_minutes": form_int("integrity_run_minutes", "integrity.run_minutes", _("Each run, at most (minutes)")),
        "exclude": split_lines("integrity_exclude"),
    }}


def _search() -> dict:
    return {"storage": {
        "search_engine": request.form.get("search_engine", "").strip(),
        "search_index_content": checked("search_index_content"),
        "search_hashes": checked("search_hashes"),
        "search_service_hashes": checked("search_service_hashes"),
        "search_hash_min_mb": form_int("search_hash_min_mb", "storage.search_hash_min_mb", _("Minimum size (MB)")),
        "search_max_results": form_int("search_max_results", "storage.search_max_results",
                                       _("Search: at most (results)")),
        "search_seconds": form_int("search_seconds", "storage.search_seconds", _("Search: at most (seconds)")),
        "search_max_folders": form_int("search_max_folders", "storage.search_max_folders",
                                       _("Search: at most (folders looked at)")),
        "search_content": checked("search_content"),
        "search_content_max_mb": form_int("search_content_max_mb", "storage.search_content_max_mb",
                                          _("Search inside files of at most (MB)")),
    }}


def _browse_widths() -> dict:
    """El campo oculto de los anchos de serie → {clave: píxeles}, sin los que son el de StorageWeb (siguen a él si un
    día cambia); lo que no vale, lo dice el loader."""
    from .browse import parse_widths  # noqa: PLC0415 (importa este paquete)
    return {k: v for k, v in parse_widths(request.form.get("browse_widths", "")).items()
            if v != browse_core.builtin_width(k)}



def _trash() -> dict:
    return {"trash": {
        "enabled": checked("trash_enabled"),
        "home": checked("trash_home"),
        "counts_quota": checked("trash_counts_quota"),
        "keep_days": form_int("trash_keep_days", "trash.keep_days", _("Keep deleted items (days)")),
        "max_percent": form_int("trash_max_percent", "trash.max_percent", _("Largest trash (percent)")),
        "max_mb": form_int("trash_max_mb", "trash.max_mb", _("Largest trash (MB)")),
    }}


def _network() -> dict:
    found = {"public_url": request.form.get("public_url", "").strip()}
    # Los del proxy solo se enseñan con server.behind_proxy: si no llegan (sin proxy), se quedan como están
    if "proxy_hops" in request.form:
        found["proxy_hops"] = form_int("proxy_hops", "network.proxy_hops", _("Chained proxies"))
    if "trusted_proxies" in request.form:
        # Una por línea o separadas por comas; el loader las valida y las deja como red (10.0.0.1 → 10.0.0.1/32)
        found["trusted_proxies"] = split_list(request.form["trusted_proxies"])
    return {"network": found}


def _security() -> dict:
    return {"security": {
        "max_login_failures": form_int("max_login_failures", "security.max_login_failures", _("Failed attempts")),
        "account_lockout_failures": form_int("account_lockout_failures", "security.account_lockout_failures",
                                             _("Failed attempts")),
        "account_free_failures": form_int("account_free_failures", "security.account_free_failures",
                                          _("Failed attempts")),
        "account_max_wait_seconds": form_int("account_max_wait_seconds", "security.account_max_wait_seconds",
                                             _("Seconds")),
        "lockout_minutes": form_int("lockout_minutes", "security.lockout_minutes", _("Lockout minutes")),
        "ipban_enabled": checked("ipban_enabled"),
        "ipban_threshold": form_int("ipban_threshold", "security.ipban_threshold", _("Offenses")),
        "ipban_window_minutes": form_int("ipban_window_minutes", "security.ipban_window_minutes", _("Window")),
        "ipban_minutes": form_int("ipban_minutes", "security.ipban_minutes", _("Block duration")),
        "ipban_escalate": checked("ipban_escalate"),
        "ipban_names_threshold": form_int("ipban_names_threshold", "security.ipban_names_threshold",
                                          _("Different names that do not exist")),
        "ipban_names_window_minutes": form_int("ipban_names_window_minutes", "security.ipban_names_window_minutes",
                                               _("Window")),
        "ipban_trap_names": split_lines("ipban_trap_names"),
        "ipban_shared_accounts": form_int("ipban_shared_accounts", "security.ipban_shared_accounts",
                                          _("A shared address: people who signed in from it (7 days)")),
    }}


def _clients() -> dict:
    return {"security": {
        "api_tokens": checked("api_tokens"),
        "api_explorer": checked("api_explorer"),
        "api_token_max_days": form_int("api_token_max_days", "security.api_token_max_days",
                                       _("Longest API token lifetime (days)")),
        "api_token_unused_days": form_int("api_token_unused_days", "security.api_token_unused_days",
                                          _("Warn about tokens unused for (days)")),
        "webdav": checked("webdav"),
        "webdav_passwords": checked("webdav_passwords"),
        "webdav_read_only": checked("webdav_read_only"),
        "webdav_networks": split_list(request.form.get("webdav_networks", "")),
        "admin_tokens": checked("admin_tokens"),
        "admin_token_networks": split_list(request.form.get("admin_token_networks", "")),
        "api_token_mfa": checked("api_token_mfa"),
        "app_connect": checked("app_connect"),
        # Los que no son casillas, solo si llegan (un formulario a medias no los borra)
        **({"api_token_max_scope": "read" if request.form["api_token_max_scope"] == "read" else "write"}
           if "api_token_max_scope" in request.form else {}),
        **({"api_tokens_per_user": form_int("api_tokens_per_user", "security.api_tokens_per_user",
                                            _("Tokens per person, at most"))}
           if "api_tokens_per_user" in request.form else {}),
    },
        # Reemplazar carpetas solo pasa por la unidad de red (y VS Code): su ajuste está aquí, aunque sea de la papelera
        "trash": {"replaced_folders": checked("trash_replaced_folders")}}


def _preview() -> dict:
    return {"preview": {
        "enabled": checked("preview_enabled"),
        "diagrams": checked("preview_diagrams"),
        "highlight": checked("preview_highlight"),
        **{key: checked(f"preview_{key}") for key in ("images", "pdf", "video", "audio", "thumbnails")},
        "thumbnail_max_mb": form_int("preview_thumbnail_max_mb", "preview.thumbnail_max_mb",
                                     _("Thumbnails: largest image (MB)")),
        "thumbnail_cache_mb": form_int("preview_thumbnail_cache_mb", "preview.thumbnail_cache_mb",
                                       _("Thumbnails: space for the cache (MB)")),
        "max_mb": form_int("preview_max_mb", "preview.max_mb", _("Largest file to view (MB)")),
        "extensions": _extensions("preview_extensions"),
        "blocked_extensions": _extensions("preview_blocked_extensions"),
    }}


def _extensions(name: str) -> list[str]:
    """Una lista de extensiones escrita a mano: separadas por comas, espacios o líneas."""
    return [ext for item in split_list(request.form.get(name, "")) for ext in item.split()]


def _backups() -> dict:
    return {"maintenance": {
        "backup_keep": form_int("backup_keep", "maintenance.backup_keep", _("Backups to keep")),
        "offsite_location": request.form.get("offsite_location", "").strip(),
        "offsite_path": request.form.get("offsite_path", "").strip(),
        "offsite_keep": form_int("offsite_keep", "maintenance.offsite_keep", _("Backups to keep in the location")),
    }}


def _audit() -> dict:
    return {"maintenance": {
        "audit_retention_days": form_int("audit_retention_days", "maintenance.audit_retention_days", _("Audit retention")),
    }, "audit": {
        "min_level": request.form.get("audit_min_level", "debug"),
        "forward_min_level": request.form.get("audit_forward_min_level", "info"),
        "syslog": request.form.get("audit_syslog", "").strip(),
        "syslog_format": request.form.get("audit_syslog_format", "rfc5424"),
        "syslog_facility": request.form.get("audit_syslog_facility", "local0"),
        "syslog_ca": request.form.get("audit_syslog_ca", "").strip(),
        "tls_verify": checked("audit_tls_verify"),
        "file": request.form.get("audit_file", "").strip(),
        "own_activity": checked("audit_own_activity"),
        "own_activity_level": request.form.get("audit_own_activity_level", "debug"),
    }}


def _monitoring() -> dict:
    return {"metrics": {
        "enabled": checked("metrics_enabled"),
        "token": request.form.get("metrics_token", "").strip(),  # vacío = conservar el que hay
        "allowed_networks": split_list(request.form.get("metrics_allowed_networks", "")),
    }}


PARSERS = {"vulnerabilities": _vulnerabilities, "integrity": _integrity, "general": _general, "appearance": _appearance, "storage": _storage, "quotas": _quotas, "server_folders": _server_folders, "passwords": _passwords, "sharing": _sharing, "files": _files, "search": _search,
           "trash": _trash,
           "auth": auth_forms.parse, "security": _security, "clients": _clients, "network": _network, "preview": _preview,
           "audit": _audit, "backups": _backups, "monitoring": _monitoring,
           "maintenance": lambda: _maintenance_schedule(), "notifications": lambda: _notifications()}


# Lo que hace una página después de guardarse, con los ajustes de antes y los de ahora (lo que no es un ajuste: la
# cuenta del correo se desconecta si cambia la aplicación con la que inició sesión)
AFTER_SAVE = {"notifications": lambda before, after: _notifications_saved(before, after),
              "appearance": lambda before, after: _appearance_saved(before, after)}
# Lo que se conserva de la dirección al volver tras guardar (Apariencia → Explorador: la persona elegida)
KEEP_ARGS = {"appearance": ("person",)}


def _appearance_saved(before: dict, after: dict) -> None:
    from .browse import defaults_saved, save_person  # noqa: PLC0415 (importa este paquete)
    defaults_saved(before, after)
    save_person(before)


def _notifications_saved(before: dict, after: dict) -> None:
    from .notifications import after_save  # noqa: PLC0415 (importa este paquete)
    after_save(before, after)


def _notifications() -> dict:
    from .notifications import parse  # noqa: PLC0415 (importa este paquete)
    return parse()


def _maintenance_schedule() -> dict:
    from .maintenance import parse_schedule  # noqa: PLC0415 (importa este paquete)
    return parse_schedule()


def _share_rows(rows) -> list[dict]:
    """Los enlaces para la tabla de la administración: con su estado, sin el token (ni cifrado: un administrador no
    abre los enlaces de los demás desde aquí; los puede quitar)."""
    return [{**{k: row[k] for k in row.keys() if k not in ("token_hash", "token_enc", "password_hash")},
             "has_password": bool(row["password_hash"]), "state": links.state(row)} for row in rows]


def _slow_locations() -> list[str]:
    """Las ubicaciones donde mandar a la papelera copia cada archivo (S3, Azure)."""
    cfg = settings()
    return [loc.get("label") or loc["uid"] for loc in cfg["storage"]["locations"] if trash.slow_location(cfg, loc["uid"])]


def _display(draft: dict | None) -> dict:
    """Lo que se muestra tras un error: los ajustes efectivos con lo que escribió el admin encima."""
    if not draft:
        return settings()
    return {**settings(), **draft}


# --------------------------------------------------------------------------- páginas

def _context(section: str, cfg: dict) -> dict:
    # Lo que guarda StorageWeb no sale como «cambiado» ni con Restablecer; fijado en config.json o el entorno, sí
    defaults = runtime().defaults()
    # «modificado» y Restablecer solo donde es un cambio (fields.is_change); un secreto guardado, su *Borrar*
    origins = {path: source for path, source in runtime().origins(get_db(), cfg).items()
               if not (source == "web" and not fields.is_change(path, get_path(defaults, path))
                       and not fields.is_secret(path))}
    info = runtime().info(get_db())
    return {
        "section": section, "cfg": cfg, "SECTION_LABELS": SECTION_LABELS,
        "description": SECTION_DESCRIPTIONS.get(section, ""), "origins": origins,
        "is_locked": lambda path: bool(runtime().lock_of(path)), "is_secret": fields.is_secret,
        # «file»/«env» si está fijado (también un campo de un proveedor de una lista: auth.oidc.providers.<uid>.<campo>)
        "lock_source": lambda path: runtime().lock_of(path),
        "default_text": lambda path: fields.display(path, get_path(runtime().defaults(), path)),
        "form_default": lambda path: fields.form_value(path, get_path(runtime().defaults(), path)),
        "profile": runtime().profile,
        "info": info, "locales": [(code, locale_display_name(code)) for code in LOCALES],
        "server_tz": maintenance.server_tz_label(),
        "login_arts": list(branding.LOGIN_ART_LABELS.items()),
        "share_layouts": branding.SHARE_LAYOUT_TEXTS,
        "share_panels": branding.SHARE_PANEL_TEXTS,
        "primary_colors": branding.PRIMARY_COLORS,
        "permissions": PERMISSIONS, "PERMISSION_LABELS": PERMISSION_LABELS,
        "ROLES": ROLES, "ROLE_LABELS": ROLE_LABELS,
        "metrics_token_set": bool(settings()["metrics"]["token"]),
        "metrics_url": external_url("metrics.metrics_page"),
    }


def _origin_rows(origins: dict) -> list[dict]:
    """Campos que no tienen su valor predeterminado (o que están bloqueados), con su origen, su página y, los
    guardados desde la web, quién y cuándo los cambió."""
    order = {"env": 0, "file": 1, "web": 2}
    changes = runtime().changes(get_db())
    return [{"path": path, "label": fields.label(path), "origin": origin,
             "value": fields.display(path, get_path(settings(), path)),
             "changed": changes.get(path) if origin == "web" else None,
             "url": nav.PAGES[nav.page_for_path(path)].url() + "#f-" + path.replace(".", "-")}
            for path, origin in sorted(origins.items(), key=lambda item: (order[item[1]], item[0]))]


def _render(section: str, cfg: dict, status: int = 200, error: ConfigError | None = None):
    ctx = _context(section, cfg)
    if section == "system":
        boot = boot_config()
        ctx.update(boot={"config_path": boot["_config_path"], "database": boot["database"], "host": boot["server"]["host"],
                         "port": boot["server"]["port"], "max_upload_mb": boot["server"]["max_upload_mb"],
                         "behind_proxy": boot["server"]["behind_proxy"],
                         "cookie_secure": boot["session"]["cookie_secure"]},
                   effective_json=json.dumps(mask_secrets(runtime_view(settings())), indent=2, ensure_ascii=False),
                   origin_rows=_origin_rows(ctx["origins"]), info=ctx["info"],
                   profiles=settings_store.profiles(get_db()))
        from . import system as system_info  # noqa: PLC0415 (system importa este paquete)
        ctx.update(system_info.context(ctx["origin_rows"]))
    if section == "network":
        ctx.update(network_context(cfg))
    if section == "sharing":
        rows, extra = link_listing(_share_rows(links.all_links(get_db())), "admin_links_show")
        ctx.update(share_links=rows, **extra)
    if section == "trash":
        places = trash.summary(get_db(), settings())
        ctx.update(trash_places=places, trash_slow=_slow_locations(), trash_near=trash.NEAR_LIMIT,
                   trash_totals={"count": sum(p["count"] for p in places), "size": sum(p["size"] for p in places),
                                 "partial": sum(p["partial"] for p in places), "folders": len(places),
                                 "near": [p["label"] for p in places if (p["percent"] or 0) >= trash.NEAR_LIMIT]})
    if section == "preview":
        ctx.update(thumbnails_available=thumbnails.available(), pillow_version=thumbnails.pillow_version(),
                   thumbnail_usage=thumbnails.usage(boot_config()["data_dir"]))
    if section == "passwords":
        # La lista de comunes y su tarea (Lista de contraseñas comunes): cada cuánto se descarga sola y la próxima
        from .maintenance import how_often, next_text  # noqa: PLC0415 (importa este paquete)
        task, eff = maintenance.find_task("password_list"), settings()
        scheduled = bool(task.hours(eff))
        from .passwords import tester_rows  # noqa: PLC0415 (importa este paquete)
        ctx.update(pw_band={"tone": "ok" if cfg["security"]["password_check"] else "warn"},
                   password_kinds=list(local.KIND_LABELS.items()),
                   password_list=passwords.status(boot_config()["data_dir"]),
                   password_rules=tester_rows("", "", local.rules(eff)),       # el probador: las reglas, esperando
                   password_list_task={"scheduled": scheduled, "runs": task.available(eff),
                                       "every": how_often(task, eff) if scheduled else "",
                                       "next": next_text(task, eff, maintenance_state().get(task.name)) if scheduled
                                       else ""})
    if section == "server_folders":
        # Lo que hay ahora en el disco y si cabe en la lista que se muestra (tras un error, la que se escribió)
        view = server_folders.overview(get_db(), settings(), cfg["storage"]["allowed_folders"])
        # Lo que sabe la página de cada carpeta permitida, para la lista que se edita (admin/allowed-folders.js):
        # cuántas en uso tiene dentro y su espacio, por la ruta tal como está en el ajuste
        info = {g["path"]: {"shown": g["shown"], "used": len(g["rows"]), "exists": g["exists"], "network": g["network"],
                            "free": format_size(g["free"]) if g["total"] else ""} for g in view["groups"] if g["path"]}
        ctx.update(folders=view, folder_tabs=server_folders.tabs(view), allowed_info=info)
    if section == "security_status":
        from .security_status import security_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(security_context(cfg))
    if section == "vulnerabilities":
        from .vulnerabilities import vulnerabilities_context  # noqa: PLC0415
        ctx.update(vulnerabilities_context())
    if section == "search":
        from .search import context as search_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(search_context(cfg))
    if section == "integrity":
        from .integrity import context as integrity_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(integrity_context(cfg))
    if section == "general":
        from .general import context as general_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(general_context(cfg))      # las muestras de sus tres tarjetas: idiomas, hora de la zona, próxima tarea
    if section == "appearance":
        from .browse import context as browse_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(browse_context())          # la tabla de lo de serie (lo escrito va en sus campos ocultos) y las personas
    if section == "security":
        from .ips import context as blocking_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(blocking_context(cfg))
    if section == "clients":
        from .apps import context as apps_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(apps_context(cfg))
    if section == "audit":
        from .audit import context as audit_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(audit_context(cfg))
    if section == "backups":
        boot = boot_config()
        ctx.update(backups=backups.list_backups(boot),
                   backup_folder=str(backups.backup_dir(boot)), maint_state=maintenance_state(),
                   offsite_where=offsite.where(settings()) if offsite.enabled(settings()) else "")
        if offsite.enabled(settings()) and request.args.get("remote") == "1":
            # Solo si se pide: listar la ubicación es una conexión (no cada vez que se abre la página)
            try:
                ctx.update(remote_backups=offsite.list_remote(settings()), remote_error="")
            except BackupError as exc:
                ctx.update(remote_backups=[], remote_error=str(exc))
    if section == "maintenance":
        from .maintenance import context as maintenance_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(maintenance_context(settings(), maintenance_state()))
    if section == "sessions":
        rows = sessions.list_all(get_db())
        ctx.update(sessions=rows, current_sid=g.get("session_id"), all_tokens=tokens.list_all(get_db()),
                   session_users=len({r["user_id"] for r in rows}),
                   lifetime_hours=boot_config()["session"]["lifetime_hours"],
                   max_hours=boot_config()["session"]["max_hours"])
    if section == "auth":
        ctx.update(auth_forms.context(cfg), user_counts=people.count_by_source(get_db()))
        from .signin import context as signin_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(signin_context(cfg, ctx))
    if section == "notifications":
        from .notifications import context as notifications_context  # noqa: PLC0415 (importa este paquete)
        ctx.update(notifications_context(cfg))
    return render_template(f"admin/settings/{section}.html", error=error,
                           error_field=error.field if error else None, **ctx), status


@bp.route("", methods=["GET", "POST"])
@admin_required
def index():
    return redirect(url_for("settings.section", name="general"), code=303 if request.method == "POST" else 302)


@bp.route("/<name>", methods=["GET", "POST"])
@admin_required
def section(name: str):
    if name in MOVED and request.method == "GET":
        return redirect(nav.PAGES[MOVED[name]].url(), code=301)
    if name not in SECTIONS:
        abort(404)
    if request.method == "POST":
        if name not in PARSERS:
            abort(405)
        before = settings()
        draft, error = save_partial(PARSERS[name])
        if error:
            return _render(name, _display(draft), 400, error)
        if name in AFTER_SAVE:
            AFTER_SAVE[name](before, settings())
        audit_event("settings_updated", None, name)
        flash(_("Settings saved and applied."), "info")
        keep = {k: request.args[k] for k in KEEP_ARGS.get(name, ()) if request.args.get(k)}
        return redirect(url_for("settings.section", name=name, **keep))
    return _render(name, settings())


@bp.route("/reset", methods=["POST"])
@admin_required
def reset():
    runtime().reset(get_db(), g.user["username"])
    invalidate_settings()
    audit_event("settings_reset")
    flash(_("Web settings discarded: the default values apply again."), "info")
    return to_section("system")


@bp.route("/reset-field", methods=["POST"])
@admin_required
def reset_field():
    path = request.form.get("path", "")
    target = next_url(nav.PAGES[nav.page_for_path(path)].url())
    def done(message: str = "", ok: bool = True):
        # A admin/forms.js (data-quiet), JSON: el aviso y la parte del campo se renueva, sin recargar la página
        if wants_json():
            return jsonify(ok=ok, message=message)
        if message:
            flash(message, "info" if ok else "error")
        return redirect(target)
    if runtime().origins(get_db(), settings()).get(path) != "web" or fields.is_managed(path):
        return done()
    try:
        runtime().reset_path(get_db(), path, g.user["username"])
    except ConfigError as exc:
        return done(_("It cannot be reset: %(error)s", error=exc), False)
    invalidate_settings()
    audit_event("settings_field_reset", None, path)
    return done(_("«%(path)s» deleted.", path=fields.label(path)) if fields.is_secret(path) else
                _("«%(path)s» has its default value again.", path=fields.label(path)))
