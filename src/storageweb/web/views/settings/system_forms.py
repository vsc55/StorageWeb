"""Lo que se lee de los formularios de las páginas de ajustes de la zona Sistema (general, apariencia, red, carpetas del
servidor, archivos, buscador, papelera, vista previa, copias, monitorización); los de mantenimiento y notificaciones,
en sus módulos."""
from __future__ import annotations

from flask import request

from ....core import browse as browse_core
from ....i18n import _
from ....settings.checks import BACKUP_KEEP_LIMITS
from ....settings.fields import FIELDS
from ...forms import split_lines, split_list
from .common import checked, form_int


def _general() -> dict:
    return {"app_name": request.form.get("app_name", "").strip(),
            "default_locale": request.form.get("default_locale", ""),
            "timezone": request.form.get("timezone", "").strip()}


def _share_art() -> list[str]:
    """El fondo de la página de un enlace: los marcados (uno o varios); sin ninguno, «Aleatoria» (``["random"]``) o
    «Como la entrada» (``[]``)."""
    chosen = [a for a in request.form.getlist("branding_link_art") if a]
    if chosen:
        return chosen
    return ["random"] if request.form.get("branding_link_art_mode") == "random" else []


def _appearance() -> dict:
    # El color: una muestra (su valor), la de serie («») u «Otro…» (``custom``: el del selector de color)
    color = request.form.get("branding_primary_color", "").strip()
    if color == "custom":
        color = request.form.get("branding_primary_custom", "").strip()
    return {"default_theme": request.form.get("default_theme", ""),
            "tables": _tables(),
            "branding": {"primary_color": color, "login_art": request.form.get("branding_login_art", "").strip(),
                         "link_art": _share_art(),
                         "link_layout": request.form.get("branding_link_layout", "").strip(),
                         "link_panel": request.form.get("branding_link_panel", "").strip(),
                         "unsaved_mark": request.form.get("branding_unsaved_mark", "").strip()},
            "storage": {
                "recent_hours": form_int("storage_recent_hours", "storage.recent_hours",
                                         _("Mark files modified in the last (hours)")),
                "show_dotfiles": checked("storage_show_dotfiles"),
            }}


def _tables() -> dict:
    """Tablas y listas, y cómo se ve una carpeta en el explorador (dos pestañas de Apariencia)."""
    tables = {"folder_page_size": form_int("tables_folder_page_size", "tables.folder_page_size", _("Items shown at once")),
              "listing_mode": request.form.get("tables_listing_mode", "").strip(),
              "browse_details": checked("tables_browse_details")}
    # Los dos campos ocultos de la tabla del explorador: solo si llegan (vacío = ninguna columna, que vale)
    if "tables_browse_columns" in request.form:
        tables["browse_columns"] = request.form["tables_browse_columns"]
    if "tables_browse_widths" in request.form:
        tables["browse_widths"] = _browse_widths()
    if "tables_page_sizes" in request.form:
        tables["page_sizes"] = request.form.get("tables_page_sizes", "").strip()
    if "tables_per_page" in request.form:
        tables["per_page"] = form_int("tables_per_page", "tables.per_page", _("«Per page» by default"))
    return tables


def _files() -> dict:
    return {"uploads": {
        "max_file_size_mb": form_int("uploads_max_file_size_mb", "uploads.max_file_size_mb", _("Maximum size per file")),
    }, "storage": {
        "create_shares": checked("storage_create_shares"),
        "hidden_patterns": split_lines("storage_hidden_patterns"),
        "live_seconds": form_int("storage_live_seconds", "storage.live_seconds",
                                 _("Keep open pages up to date (every … seconds)")),
        "live_scan_seconds": form_int("storage_live_scan_seconds", "storage.live_scan_seconds",
                                      _("Look for changes made outside StorageWeb (every … seconds)")),
    }}


def _finder() -> dict:
    return {"finder": {
        "engine": request.form.get("finder_engine", "").strip(),
        "index_content": checked("finder_index_content"),
        "hashes": checked("finder_hashes"),
        "service_hashes": checked("finder_service_hashes"),
        "hash_min_mb": form_int("finder_hash_min_mb", "finder.hash_min_mb", _("Minimum size (MB)")),
        "max_results": form_int("finder_max_results", "finder.max_results", _("Search: at most (results)")),
        "max_seconds": form_int("finder_max_seconds", "finder.max_seconds", _("Search: at most (seconds)")),
        "max_folders": form_int("finder_max_folders", "finder.max_folders", _("Search: at most (folders looked at)")),
        "content": checked("finder_content"),
        "content_max_mb": form_int("finder_content_max_mb", "finder.content_max_mb", _("Search inside files of at most (MB)")),
    }}


def _browse_widths() -> dict:
    """El campo oculto de los anchos de serie → {clave: píxeles}, sin los que son el de StorageWeb (siguen a él si un
    día cambia); lo que no vale, lo dice el loader."""
    from .browse import parse_widths  # noqa: PLC0415 (importa este paquete)
    return {k: v for k, v in parse_widths(request.form.get("tables_browse_widths", "")).items()
            if v != browse_core.builtin_width(k)}


def _trash() -> dict:
    return {"trash": {
        "enabled": checked("trash_enabled"),
        "home_enabled": checked("trash_home_enabled"),
        "counts_quota": checked("trash_counts_quota"),
        "keep_days": form_int("trash_keep_days", "trash.keep_days", _("Keep deleted items (days)")),
        "max_percent": form_int("trash_max_percent", "trash.max_percent", _("Largest trash (percent)")),
        "max_mb": form_int("trash_max_mb", "trash.max_mb", _("Largest trash (MB)")),
    }}


def _network() -> dict:
    found = {"public_url": request.form.get("network_public_url", "").strip()}
    # Los del proxy solo se enseñan con server.behind_proxy: si no llegan (sin proxy), se quedan como están
    if "network_proxy_hops" in request.form:
        found["proxy_hops"] = form_int("network_proxy_hops", "network.proxy_hops", _("Chained proxies"))
    if "network_trusted_proxies" in request.form:
        # Una por línea o separadas por comas; el loader las valida y las deja como red (10.0.0.1 → 10.0.0.1/32)
        found["trusted_proxies"] = split_list(request.form["network_trusted_proxies"])
    return {"network": found}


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
        "offsite_location": request.form.get("maintenance_offsite_location", "").strip(),
        "offsite_path": request.form.get("maintenance_offsite_path", "").strip(),
        "backup_rotate_manual": checked("maintenance_backup_rotate_manual"),
        **{key: form_int(f"maintenance_{key}", f"maintenance.{key}", FIELDS[f"maintenance.{key}"].label)
           for key in BACKUP_KEEP_LIMITS},
    }}


def _monitoring() -> dict:
    return {"metrics": {
        "enabled": checked("metrics_enabled"),
        "token": request.form.get("metrics_token", "").strip(),  # vacío = conservar el que hay
        "allowed_networks": split_list(request.form.get("metrics_allowed_networks", "")),
    }}


# Página → lo que se lee de su formulario (forms.PARSERS los junta)
PARSERS = {"general": _general, "appearance": _appearance, "files": _files, "finder": _finder, "trash": _trash, "network": _network, "preview": _preview, "backups": _backups, "monitoring": _monitoring}
