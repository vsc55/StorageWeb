"""Comprobar las carpetas: las ubicaciones, las carpetas personales y permitidas, las compartidas y sus cuotas, la
búsqueda y los listados (las columnas del explorador).
"""
from __future__ import annotations

import re

from ... import patterns, uids
from ...i18n import _
from .. import checks, credentials, location_types
from ..defaults import BROWSE_COLUMN_KEYS, BROWSE_WIDTH_RANGE, DEFAULTS, LISTING_MODES, PAGE_SIZE_RANGE
from ..errors import ConfigError, in_form
from .values import (_allowed_folders, _check_allowed, _group_refs, _inside_location, _int_range, _non_negative_int,
    _positive_int, _resolve, _str_list)


SHARE_ADDRESS_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")     # la dirección de una carpeta compartida


# El uid de una ubicación: un UUID (la web lo crea al guardarla; en config.json se escribe uno). Nunca un nombre: así
# una ubicación borrada y otra nueva no comparten nada (su estado, sus avisos, su papelera)
MAX_LOCATION_DESCRIPTION_CHARS = 300      # caracteres de la descripción de una ubicación


# Qué busca la página Buscar en cada ubicación externa (storage.locations[].search_mode) y los motores (finder.engine)
SEARCH_MODES = ("off", "names", "content", "hash")


FINDER_ENGINES = ("live", "index")


# Límites de los ajustes numéricos: (mínimo, máximo)
FINDER_RANGES = {"max_results": (10, 5000), "max_seconds": (1, 120), "max_folders": (100, 1_000_000),
                 "content_max_mb": (1, 200), "hash_min_mb": (0, 10240), "moves_keep_days": (0, 36500),
                 "gone_keep_hours": (1, 720), "max_history": (1, 500)}


QUOTA_WARN_RANGE = (50, 99)         # quotas.warn_percent


UPLOAD_KEEP_RANGE = (1, 720)        # uploads.keep_unused_hours


STORAGE_RANGES = {"recent_keep_days": (0, 36500), "live_seconds": (0, 600), "live_scan_seconds": (0, 3600), "recent_hours": (0, 720)}


def _credential_of(item: dict, schema, name: str, saved: list[dict]) -> dict | None:
    """La credencial guardada que elige la ubicación (``credential``: su uid), o ``None``; :class:`ConfigError` si no
    existe o no es de un tipo que acepte la ubicación."""
    uid = str(item.get("credential") or "").strip().lower()
    if not uid:
        return None
    found = credentials.find(saved, uid)
    if found is None:
        raise ConfigError(_("Storage location %(name)s uses the credential %(uid)s, which does not exist",
                            name=repr(name), uid=repr(uid)), "storage.locations", form_field="credential")
    if found["kind"] not in schema.credential_kinds:
        raise ConfigError(_("Storage location %(name)s: the credential %(credential)s is not of a type it can use",
                            name=repr(name), credential=repr(found["label"])), "storage.locations",
                          form_field="credential")
    return found


def _person_refs(values: list[str], share: str) -> list[str]:
    """Las personas de los accesos de una carpeta: «*» (todas) o el uid de cada una, como los grupos (nunca su nombre:
    cambia, el uid no)."""
    out = []
    for value in values:
        ref = value.strip().lower()
        if ref != "*" and not uids.is_uuid(ref):
            raise ConfigError(_("Shared folder %(name)s: %(ref)s is not a person's uid (people go by their uid, "
                                "as in their record; * = everyone)", name=repr(share), ref=repr(value)), "storage.shares")
        out.append(ref)
    return out


def _locations(items, saved: list[dict] | None = None) -> list[dict]:
    """Valida y normaliza ``storage.locations``: lo común aquí; las opciones, con el esquema de su tipo. ``saved``:
    las credenciales guardadas (ya validadas), que una ubicación puede elegir por su uid."""
    if not isinstance(items, list):
        raise ConfigError(_("storage.locations must be a list"), "storage.locations")
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict):
            raise ConfigError(_("storage.locations must be a list of objects"), "storage.locations")
        uid = str(item.get("uid", "")).strip().lower()
        if not uids.is_uuid(uid):
            raise ConfigError(_("Invalid storage location uid %(uid)s: it must be a UUID (for example "
                                "3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19)", uid=repr(uid)), "storage.locations")
        if uid in seen:
            raise ConfigError(_("Duplicate storage location uid: %(uid)s", uid=repr(uid)), "storage.locations")
        seen.add(uid)
        name = str(item.get("label") or "").strip()
        # En su ficha sobra decir de cuál es: el mensaje va sin ello, junto al campo
        with in_form(where=_("Storage location %(name)s", name=repr(name or uid))):
            result.append(_location(item, uid, name, saved or []))
    return result


def _location(item: dict, uid: str, name: str, saved: list[dict]) -> dict:
    """Una ubicación validada (``name``: su etiqueta)."""
    if not name:
        raise ConfigError(_("Storage location %(uid)s: it needs a label (the name people see)", uid=repr(uid)),
                          "storage.locations", form_field="label")
    kind = str(item.get("type", "")).strip().lower()
    schema = location_types.get(kind)
    if schema is None:  # los tipos los declara cada backend (core/backends)
        raise ConfigError(_("Storage location %(name)s: the type must be one of: %(values)s", name=repr(name),
                            values=", ".join(location_types.types())), "storage.locations")
    credential = _credential_of(item, schema, name, saved)
    # Con una credencial elegida, sus campos (usuario, contraseña…) no se guardan en la ubicación: los pone ella
    loc = schema.normalize(item, uid, credentials.kind(credential["kind"]).names if credential else ())
    loc["credential"] = credential["uid"] if credential else ""
    # Común a todos los tipos: sus carpetas no tienen cuota (p. ej. un bucket que ya limita el proveedor)
    loc["quota_exempt"] = str(item.get("quota_exempt", False)).strip().lower() in ("1", "true", "yes", "on")
    # Común a todos: qué busca en ella la página Buscar (off: nada; names: nombre, tamaño y fecha; content: también
    # lo de dentro, que es descargar cada archivo: tráfico y coste)
    loc["search_mode"] = str(item.get("search_mode") or "names").strip().lower()
    if loc["search_mode"] not in SEARCH_MODES:
        raise ConfigError(_("Storage location %(name)s: search_mode must be one of: %(values)s", name=repr(name),
                            values=", ".join(SEARCH_MODES)), "storage.locations")
    # Común a todos: con menos de este % libre, el Resumen avisa (0 = nunca; core/locations/space)
    with in_form("low_space_percent"):
        loc["low_space_percent"] = checks.int_range(item.get("low_space_percent", 10), 0, 99,
                                                    _("Storage location %(name)s: warn with less free space than",
                                                      name=repr(name)), "storage.locations")
    # El servidor es Windows (SFTP, FTP, WebDAV): sus rutas no admiten los nombres especiales de Windows
    loc["windows_server"] = schema.windows_option and str(item.get("windows_server", False)).strip().lower() in (
        "1", "true", "yes", "on")
    # Común a todos: una nota libre para quien administra (para qué es, quién la gestiona…)
    loc["description"] = str(item.get("description") or "").strip()
    if len(loc["description"]) > MAX_LOCATION_DESCRIPTION_CHARS:
        raise ConfigError(_("Storage location %(name)s: the description is longer than %(max)s characters",
                            name=repr(name), max=MAX_LOCATION_DESCRIPTION_CHARS), "storage.locations",
                          form_field="description")
    loc["origin"] = item.get("origin", "file")
    return loc


def _browse(tables: dict) -> None:
    """Lo de serie del explorador: ``browse_columns`` (claves de BROWSE_COLUMN_KEYS, sin repetir, en su orden; una
    lista o un texto separado por comas), ``browse_widths`` ({clave o «name»: píxeles}) y ``browse_details``."""
    columns = []
    for key in _str_list(tables.get("browse_columns") or [], "tables.browse_columns"):
        key = key.strip().lower()
        if key != "name" and key not in BROWSE_COLUMN_KEYS:
            raise ConfigError(_("tables.browse_columns: unknown column «%(key)s» (valid: %(values)s)", key=key,
                                values=", ".join(("name", *BROWSE_COLUMN_KEYS))), "tables.browse_columns")
        if key not in columns:
            columns.append(key)
    if "name" not in columns:                   # Nombre siempre se ve: si no se dice dónde, la primera
        columns.insert(0, "name")
    tables["browse_columns"] = columns
    widths = tables.get("browse_widths") or {}
    if not isinstance(widths, dict):
        raise ConfigError(_("tables.browse_widths must be an object {column: pixels}"), "tables.browse_widths")
    clean = {}
    for key, value in widths.items():
        key = str(key).strip().lower()
        if key != "name" and key not in BROWSE_COLUMN_KEYS:
            raise ConfigError(_("tables.browse_widths: unknown column «%(key)s» (valid: %(values)s)", key=key,
                                values=", ".join(("name", *BROWSE_COLUMN_KEYS))), "tables.browse_widths")
        clean[key] = _int_range(value, *BROWSE_WIDTH_RANGE, "tables.browse_widths")
    tables["browse_widths"] = clean
    tables["browse_details"] = bool(tables.get("browse_details", True))


def _folder_listing(cfg) -> None:
    """Cómo se ve una carpeta en el explorador (dentro de ``tables``): cuántos elementos de una vez, qué pasa con el
    resto y lo de serie de sus columnas."""
    tables = cfg["tables"]
    tables["folder_page_size"] = _positive_int(tables.get("folder_page_size"), "tables.folder_page_size")
    low, high = PAGE_SIZE_RANGE
    if not low <= tables["folder_page_size"] <= high:
        raise ConfigError(_("tables.folder_page_size must be between %(low)s and %(high)s", low=low, high=high),
                          "tables.folder_page_size")
    tables["listing_mode"] = str(tables.get("listing_mode") or "scroll").strip().lower()
    if tables["listing_mode"] not in LISTING_MODES:
        raise ConfigError(_("tables.listing_mode must be one of: %(values)s", values=", ".join(LISTING_MODES)),
                          "tables.listing_mode")
    _browse(tables)


def _quotas(cfg) -> None:
    """Las cuotas de espacio: la de serie, la de cada grupo, si se exigen y cuándo se avisa."""
    quotas = cfg["quotas"]
    quotas["home_quota_mb"] = _non_negative_int(quotas.get("home_quota_mb", 0), "quotas.home_quota_mb")
    quotas["enforce"] = bool(quotas.get("enforce", True))
    quotas["warn_percent"] = _int_range(quotas["warn_percent"], *QUOTA_WARN_RANGE, "quotas.warn_percent")
    group_quotas = quotas.get("group_quotas") or {}
    if not isinstance(group_quotas, dict):
        raise ConfigError(_("quotas.group_quotas must be an object {group: MB}"), "quotas.group_quotas")
    quotas["group_quotas"] = {key: _non_negative_int(v, "quotas.group_quotas")
                              for key, v in zip(_group_refs(group_quotas, "quotas.group_quotas"),
                                                group_quotas.values(), strict=True) if key}


def _uploads(cfg) -> None:
    """Las subidas: el tamaño máximo de cada archivo y cuándo se descartan las que quedan a medias."""
    uploads = cfg["uploads"]
    uploads["max_file_size_mb"] = _non_negative_int(uploads["max_file_size_mb"], "uploads.max_file_size_mb")
    uploads["keep_unused_hours"] = _int_range(uploads["keep_unused_hours"], *UPLOAD_KEEP_RANGE,
                                              "uploads.keep_unused_hours")


def _finder(cfg) -> None:
    """La búsqueda: el motor, sus topes, el contenido, las huellas y lo que recuerda."""
    finder = cfg["finder"]
    for key in ("content", "index_content", "hashes", "service_hashes"):
        finder[key] = bool(finder[key])
    finder["engine"] = str(finder.get("engine") or "live").strip().lower()
    if finder["engine"] not in FINDER_ENGINES:
        raise ConfigError(_("finder.engine must be one of: %(values)s", values=", ".join(FINDER_ENGINES)),
                          "finder.engine")
    for key, (low, high) in FINDER_RANGES.items():
        finder[key] = _int_range(finder.get(key, DEFAULTS["finder"][key]), low, high, f"finder.{key}")


def _storage(cfg, base_dir) -> None:
    """Las carpetas: ubicaciones, carpetas personales, permitidas y compartidas."""
    storage = cfg["storage"]
    for key in ("remote_connect_seconds", "remote_query_seconds", "remote_read_seconds", "remote_write_seconds",
                "remote_total_seconds", "remote_cut_seconds"):
        storage[key] = _int_range(storage[key], 1, location_types.MAX_SECONDS, f"storage.{key}")
    storage["remote_attempts"] = _int_range(storage["remote_attempts"], 1, location_types.MAX_ATTEMPTS,
                                            "storage.remote_attempts")
    storage["remote_at_once"] = _int_range(storage["remote_at_once"], 0, location_types.MAX_AT_ONCE,
                                           "storage.remote_at_once")
    storage["remote_cut_after"] = _int_range(storage["remote_cut_after"], 1, location_types.MAX_CUT_AFTER,
                                             "storage.remote_cut_after")
    storage["locations"] = _locations(storage.get("locations", []), cfg["security"].get("credentials") or [])
    location_names = {loc["uid"] for loc in storage["locations"]}       # las referencias van por su uid
    storage["home_location"] = str(storage.get("home_location") or "").strip().lower()
    if storage["home_location"] and storage["home_location"] not in location_names:
        raise ConfigError(_("storage.home_location: there is no storage location %(uid)s",
                            uid=repr(storage["home_location"])), "storage.home_location")
    storage["allowed_folders"] = _allowed_folders(storage.get("allowed_folders") or [], base_dir)
    tmpl = str(storage["home_template"]).strip()
    if "{username}" not in tmpl:
        raise ConfigError(_("storage.home_template must contain {username}"), "storage.home_template")
    storage["home_template"] = tmpl = str(_resolve(base_dir, tmpl))
    if not storage["home_location"]:
        _check_allowed(tmpl.split("{username}")[0] or tmpl, storage["allowed_folders"], "storage.home_template",
                       _("the personal folders"))
    inside = str(storage.get("home_location_template") or "").strip()
    if "{username}" not in inside:
        raise ConfigError(_("storage.home_location_template must contain {username}"),
                          "storage.home_location_template")
    storage["home_location_template"] = _inside_location(inside, "storage.home_location_template")
    for key in ("home_enabled", "create_home", "create_shares", "show_dotfiles"):
        storage[key] = bool(storage[key])
    try:
        storage["hidden_patterns"] = patterns.normalize(_str_list(storage.get("hidden_patterns") or [], "storage.hidden_patterns"))
    except patterns.PatternError as exc:
        raise ConfigError(str(exc), "storage.hidden_patterns") from exc
    for key, (low, high) in STORAGE_RANGES.items():
        storage[key] = _int_range(storage.get(key, DEFAULTS["storage"][key]), low, high, f"storage.{key}")

    # Cada carpeta es su uid (ADR 0024); su address es su dirección (/f/<address>/): obligatoria (en config.json se
    # escribe; la web y la API la sacan del label al crearla), única, nunca «home» ni con forma de uid
    seen, seen_uids = {"home"}, set()
    shares = []
    for share in storage["shares"]:
        name = str(share.get("address", "")).strip()
        if not SHARE_ADDRESS_RE.match(name):
            raise ConfigError(_("Invalid shared folder address %(name)s (letters, digits, _ and -)", name=repr(name)),
                              "storage.shares", form_field="address")
        if uids.is_uuid(name.lower()):          # con esa forma se nombra por su uid en WebDAV (web/views/dav._root)
            raise ConfigError(_("Invalid shared folder address %(name)s: it cannot look like a uid", name=repr(name)),
                              "storage.shares", form_field="address")
        if name.lower() in seen:
            raise ConfigError(_("Duplicate or reserved shared folder address: %(name)s", name=repr(name)),
                              "storage.shares", form_field="address")
        seen.add(name.lower())
        uid = str(share.get("uid", "")).strip().lower()
        if not uids.is_uuid(uid):
            raise ConfigError(_("Shared folder %(name)s: invalid uid %(uid)s, it must be a UUID (for example "
                                "3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19)", name=repr(name), uid=repr(uid)), "storage.shares")
        if uid in seen_uids:
            raise ConfigError(_("Duplicate shared folder uid: %(uid)s", uid=repr(uid)), "storage.shares")
        seen_uids.add(uid)
        location_uid = str(share.get("location_uid") or "").strip().lower()
        if location_uid and location_uid not in location_names:
            raise ConfigError(_("Shared folder %(name)s uses the storage location %(location)s, which does not exist",
                                name=repr(name), location=repr(location_uid)), "storage.shares",
                              form_field="location_uid")
        if not share.get("path") and not location_uid:
            raise ConfigError(_("Shared folder %(name)s has no path", name=repr(name)), "storage.shares", form_field="path",
                              form_message=_("%(field)s is required", field="«" + _("Path") + "»"))
        raw_path = str(share.get("path") or "").strip()
        # En el disco: ruta absoluta (las relativas, respecto al config.json). En una ubicación: ruta dentro de ella
        with in_form("path", label=_("Path")):
            path = _inside_location(raw_path, "storage.shares") if location_uid else str(_resolve(base_dir, raw_path))
            if not location_uid:
                _check_allowed(path, storage["allowed_folders"], "storage.shares",
                               _("the shared folder %(name)s", name=name))
        with in_form("quota_mb", label=_("Quota (MB)")):
            quota_mb = _non_negative_int(share.get("quota_mb", 0) or 0, "storage.shares")
        shares.append({
            "uid": uid,
            "address": name,
            "label": str(share.get("label") or name).strip(),
            "location_uid": location_uid,
            "path": path,
            "read_only": bool(share.get("read_only", False)),
            "quota_mb": quota_mb,
            "trash_enabled": bool(share.get("trash_enabled", True)),
            "users": _person_refs(_str_list(share.get("users", ["*"]), f"{name}.users"), name),
            "read_only_users": _person_refs(_str_list(share.get("read_only_users", []), f"{name}.read_only_users"),
                                            name),
            "groups": _group_refs(_str_list(share.get("groups", []), f"{name}.groups"), "storage.shares"),
            "read_only_groups": _group_refs(_str_list(share.get("read_only_groups", []), f"{name}.read_only_groups"),
                                            "storage.shares"),
            "origin": share.get("origin", "file"),  # file | env (solo lectura) | web (tabla shares)
        })
    storage["shares"] = shares
