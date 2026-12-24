"""Comprobar las carpetas: las ubicaciones, las carpetas personales y permitidas, las compartidas y sus cuotas, la
búsqueda y los listados (las columnas del explorador).
"""
from __future__ import annotations

import re

from ... import patterns, uids
from ...i18n import _
from .. import checks, credentials, items, location_types
from ..defaults import BROWSE_COLUMN_KEYS, BROWSE_WIDTH_RANGE, DEFAULTS, LISTING_MODES, PAGE_SIZE_RANGE
from ..errors import ConfigError
from .values import (_allowed_folders, _check_allowed, _group_refs, _inside_location, _int_range, _non_negative_int,
    _positive_int, _resolve, _str_list)


SHARE_ADDRESS_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")     # la dirección de una carpeta compartida


# El uid de una ubicación: un UUID (la web lo crea al guardarla; en config.json se escribe uno). Nunca un nombre: así
# una ubicación borrada y otra nueva no comparten nada (su estado, sus avisos, su papelera)
LOCATION_DESCRIPTION_MAX = 300      # caracteres de la descripción de una ubicación


# Límites de los ajustes numéricos de storage: (mínimo, máximo)
# Qué busca la página Buscar en cada ubicación externa (storage.locations[].search) y los motores (storage.search_engine)
LOCATION_SEARCH = ("off", "names", "content", "hash")


SEARCH_ENGINES = ("live", "index")


STORAGE_RANGES = {"quota_warn_percent": (50, 99), "search_max_results": (10, 5000), "search_max_seconds": (1, 120),
                  "search_content_max_mb": (1, 200), "search_hash_min_mb": (0, 10240),
                  "search_moves_keep_days": (0, 36500), "search_max_history": (1, 500), "search_gone_keep_hours": (1, 720),
                  "search_max_folders": (100, 1_000_000), "upload_keep_unused_hours": (1, 720), "recent_keep_days": (0, 36500),
                  "live_seconds": (0, 600), "live_scan_seconds": (0, 3600), "recent_hours": (0, 720)}


def _credential_of(item: dict, schema, name: str, saved: list[dict]) -> dict | None:
    """La credencial guardada que elige la ubicación (``credential``: su uid), o ``None``; :class:`ConfigError` si no
    existe o no es de un tipo que acepte la ubicación."""
    uid = str(item.get("credential") or "").strip().lower()
    if not uid:
        return None
    found = credentials.find(saved, uid)
    if found is None:
        raise ConfigError(_("Storage location %(name)s uses the credential %(uid)s, which does not exist",
                            name=repr(name), uid=repr(uid)), "storage.locations")
    if found["kind"] not in schema.credential_kinds:
        raise ConfigError(_("Storage location %(name)s: the credential %(credential)s is not of a type it can use",
                            name=repr(name), credential=repr(found["label"])), "storage.locations")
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
        if not name:
            raise ConfigError(_("Storage location %(uid)s: it needs a label (the name people see)", uid=repr(uid)),
                              "storage.locations")
        kind = str(item.get("type", "")).strip().lower()
        schema = location_types.get(kind)
        if schema is None:  # los tipos los declara cada backend (core/backends)
            raise ConfigError(_("Storage location %(name)s: the type must be one of: %(values)s", name=repr(name),
                                values=", ".join(location_types.kinds())), "storage.locations")
        credential = _credential_of(item, schema, name, saved or [])
        # Con una credencial elegida, sus campos (usuario, contraseña…) no se guardan en la ubicación: los pone ella
        loc = schema.normalize(item, uid, credentials.kind(credential["kind"]).names if credential else ())
        loc["credential"] = credential["uid"] if credential else ""
        # Común a todos los tipos: sus carpetas no tienen cuota (p. ej. un bucket que ya limita el proveedor)
        loc["quota_exempt"] = str(item.get("quota_exempt", False)).strip().lower() in ("1", "true", "yes", "on")
        # Común a todos: qué busca en ella la página Buscar (off: nada; names: nombre, tamaño y fecha; content: también
        # lo de dentro, que es descargar cada archivo: tráfico y coste)
        loc["search"] = str(item.get("search") or "names").strip().lower()
        if loc["search"] not in LOCATION_SEARCH:
            raise ConfigError(_("Storage location %(name)s: search must be one of: %(values)s", name=repr(name),
                                values=", ".join(LOCATION_SEARCH)), "storage.locations")
        # Común a todos: con menos de este % libre, el Resumen avisa (0 = nunca; core/locations/space)
        loc["low_space_percent"] = checks.int_range(item.get("low_space_percent", 10), 0, 99,
                                                    _("Storage location %(name)s: warn with less free space than",
                                                      name=repr(name)), "storage.locations")
        # El servidor es Windows (SFTP, FTP, WebDAV): sus rutas no admiten los nombres especiales de Windows
        loc["windows_server"] = schema.windows_option and str(item.get("windows_server", False)).strip().lower() in (
            "1", "true", "yes", "on")
        # Común a todos: una nota libre para quien administra (para qué es, quién la gestiona…)
        loc["description"] = str(item.get("description") or "").strip()
        if len(loc["description"]) > LOCATION_DESCRIPTION_MAX:
            raise ConfigError(_("Storage location %(name)s: the description is longer than %(max)s characters",
                                name=repr(name), max=LOCATION_DESCRIPTION_MAX), "storage.locations")
        loc["origin"] = item.get("origin", "file")
        result.append(loc)
    return result


def _browse(storage: dict) -> None:
    """Lo de serie del explorador: ``browse_columns`` (claves de BROWSE_COLUMN_KEYS, sin repetir, en su orden; una
    lista o un texto separado por comas), ``browse_widths`` ({clave o «name»: píxeles}) y ``browse_details``."""
    columns = []
    for key in _str_list(storage.get("browse_columns") or [], "storage.browse_columns"):
        key = key.strip().lower()
        if key != "name" and key not in BROWSE_COLUMN_KEYS:
            raise ConfigError(_("storage.browse_columns: unknown column «%(key)s» (valid: %(values)s)", key=key,
                                values=", ".join(("name", *BROWSE_COLUMN_KEYS))), "storage.browse_columns")
        if key not in columns:
            columns.append(key)
    if "name" not in columns:                   # Nombre siempre se ve: si no se dice dónde, la primera
        columns.insert(0, "name")
    storage["browse_columns"] = columns
    widths = storage.get("browse_widths") or {}
    if not isinstance(widths, dict):
        raise ConfigError(_("storage.browse_widths must be an object {column: pixels}"), "storage.browse_widths")
    clean = {}
    for key, value in widths.items():
        key = str(key).strip().lower()
        if key != "name" and key not in BROWSE_COLUMN_KEYS:
            raise ConfigError(_("storage.browse_widths: unknown column «%(key)s» (valid: %(values)s)", key=key,
                                values=", ".join(("name", *BROWSE_COLUMN_KEYS))), "storage.browse_widths")
        clean[key] = _int_range(value, *BROWSE_WIDTH_RANGE, "storage.browse_widths")
    storage["browse_widths"] = clean
    storage["browse_details"] = bool(storage.get("browse_details", True))


def _storage(cfg, base_dir) -> None:
    """Las carpetas: ubicaciones, carpetas personales, permitidas, compartidas, cuotas, búsqueda y listados."""
    storage = cfg["storage"]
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
    for key in ("create_home", "create_shares", "show_hidden", "search_content", "search_index_content", "search_hashes",
                "search_service_hashes"):
        storage[key] = bool(storage[key])
    storage["page_size"] = _positive_int(storage.get("page_size"), "storage.page_size")
    low, high = PAGE_SIZE_RANGE
    if not low <= storage["page_size"] <= high:
        raise ConfigError(_("storage.page_size must be between %(low)s and %(high)s", low=low, high=high),
                          "storage.page_size")
    storage["search_engine"] = str(storage.get("search_engine") or "live").strip().lower()
    if storage["search_engine"] not in SEARCH_ENGINES:
        raise ConfigError(_("storage.search_engine must be one of: %(values)s", values=", ".join(SEARCH_ENGINES)),
                          "storage.search_engine")
    storage["listing_mode"] = str(storage.get("listing_mode") or "scroll").strip().lower()
    if storage["listing_mode"] not in LISTING_MODES:
        raise ConfigError(_("storage.listing_mode must be one of: %(values)s", values=", ".join(LISTING_MODES)),
                          "storage.listing_mode")
    _browse(storage)
    try:
        storage["hidden"] = patterns.normalize(_str_list(storage.get("hidden") or [], "storage.hidden"))
    except patterns.PatternError as exc:
        raise ConfigError(str(exc), "storage.hidden") from exc
    storage["max_file_size_mb"] = _non_negative_int(storage["max_file_size_mb"], "storage.max_file_size_mb")
    storage["home_quota_mb"] = _non_negative_int(storage.get("home_quota_mb", 0), "storage.home_quota_mb")
    storage["quota_enforce"] = bool(storage.get("quota_enforce", True))
    for key, (low, high) in STORAGE_RANGES.items():
        storage[key] = _int_range(storage.get(key, DEFAULTS["storage"][key]), low, high, f"storage.{key}")
    group_quotas = storage.get("group_quotas") or {}
    if not isinstance(group_quotas, dict):
        raise ConfigError(_("storage.group_quotas must be an object {group: MB}"), "storage.group_quotas")
    storage["group_quotas"] = {key: _non_negative_int(v, "storage.group_quotas")
                               for key, v in zip(_group_refs(group_quotas, "storage.group_quotas"),
                                                 group_quotas.values()) if key}

    # Cada carpeta es su uid (ADR 0024); su address es su dirección (/f/<address>/): obligatoria (en config.json se
    # escribe; la web y la API la sacan del label al crearla), única y nunca «home»
    seen, seen_uids = {"home"}, set()
    shares = []
    for share in storage["shares"]:
        name = str(share.get("address", "")).strip()
        if not SHARE_ADDRESS_RE.match(name):
            raise ConfigError(_("Invalid shared folder address %(name)s (letters, digits, _ and -)", name=repr(name)),
                              "storage.shares")
        if name.lower() in seen:
            raise ConfigError(_("Duplicate or reserved shared folder address: %(name)s", name=repr(name)),
                              "storage.shares")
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
                                name=repr(name), location=repr(location_uid)), "storage.shares")
        if not share.get("path") and not location_uid:
            raise ConfigError(_("Shared folder %(name)s has no path", name=repr(name)), "storage.shares")
        raw_path = str(share.get("path") or "").strip()
        if not location_uid:
            _check_allowed(str(_resolve(base_dir, raw_path)), storage["allowed_folders"], "storage.shares",
                           _("the shared folder %(name)s", name=name))
        shares.append({
            "uid": uid,
            "address": name,
            "label": str(share.get("label") or name).strip(),
            "location_uid": location_uid,
            # En el disco: ruta absoluta (las relativas, respecto al config.json). En una ubicación: ruta dentro de ella
            "path": _inside_location(raw_path, "storage.shares") if location_uid else str(_resolve(base_dir, raw_path)),
            "read_only": bool(share.get("read_only", False)),
            "quota_mb": _non_negative_int(share.get("quota_mb", 0) or 0, "storage.shares"),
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
