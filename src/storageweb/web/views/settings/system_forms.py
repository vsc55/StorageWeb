"""Lo que se lee de los formularios de las páginas de ajustes de la zona Sistema (general, apariencia, red, carpetas del
servidor, archivos, buscador, papelera, vista previa, copias, monitorización); los de mantenimiento y notificaciones,
en sus módulos."""
from __future__ import annotations

from flask import request

from ....core import browse as browse_core
from ....i18n import _
from ...forms import split_lines, split_list
from .common import checked, form_int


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
                         "share_panel": request.form.get("share_panel", "").strip(),
                         "unsaved_mark": request.form.get("unsaved_mark", "").strip()},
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


def _monitoring() -> dict:
    return {"metrics": {
        "enabled": checked("metrics_enabled"),
        "token": request.form.get("metrics_token", "").strip(),  # vacío = conservar el que hay
        "allowed_networks": split_list(request.form.get("metrics_allowed_networks", "")),
    }}


# Página → lo que se lee de su formulario (forms.PARSERS los junta)
PARSERS = {"general": _general, "appearance": _appearance, "server_folders": _server_folders, "files": _files, "search": _search, "trash": _trash, "network": _network, "preview": _preview, "backups": _backups, "monitoring": _monitoring}
