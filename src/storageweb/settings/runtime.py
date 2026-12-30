"""Ajustes efectivos por capas: predeterminados < web (SQLite) < config.json < entorno.

Los ajustes web se guardan por perfil y campo (``settings.store``: tabla ``settings_values``), como la
diferencia mínima con los valores predeterminados, y el perfil lleva un número de revisión. ``RuntimeSettings``
cachea la configuración combinada y solo la recalcula cuando cambia la revisión. No depende de Flask: recibe la
conexión en cada llamada.

Un campo presente en config.json o en una variable de entorno está **bloqueado** (:meth:`locked`):
la web no lo puede cambiar ni restablecer, y lo que hubiera guardado para él no se usa.
"""
from __future__ import annotations

import copy
import logging
import threading
from pathlib import Path

from ..databases import SQLITE, engine_of
from ..db.types import Connection, DatabaseError
from ..db.connection import LockedDatabaseError, NoDriverError, UnknownSchemaError, begin_immediate, init_db
from .. import fsutil
from ..i18n import _
from .defaults import SECRET_FIELDS
from .env import env_name
from .errors import ConfigError
from .layers import (CONFIG_ORIGINS, _get, _set, diff_overrides, drop_path, leaf_paths, runtime_part, runtime_view,
                     entity_id, without_origin)
from .loader import normalize
from . import items, secretbox, store

_UNSET = object()


def _is_entity(field: str) -> bool:
    return any(field == p or field.startswith(p + ".") for p in store.ENTITY_PATHS)


def _merge_entities(current: dict, wanted: dict, base: dict | None) -> dict:
    """Sobre lo guardado *ahora*, solo lo que quien guarda cambió respecto a lo que tenía en pantalla (``base``):
    carpetas y ubicaciones por su uid, cuotas por grupo. Así no se deshace lo que otro guardó entre medias."""
    out = copy.deepcopy(current)
    for key in ("shares", "locations"):
        if key not in wanted:
            continue
        mine = {entity_id(key, i): i for i in wanted[key]}
        before = {entity_id(key, i): i for i in (base or {}).get(key, [])}
        items = [i for i in out.get(key, [])]
        names = [entity_id(key, i) for i in items]
        for name in before.keys() - mine.keys():  # las que quitó
            if name in names:
                items = [i for i in items if entity_id(key, i) != name]
                names.remove(name)
        for name, item in mine.items():
            if before.get(name) == item:
                continue
            if name in names:
                items[names.index(name)] = item
            else:
                items.append(item)
                names.append(name)
        out[key] = items
    if "group_quotas" in wanted:
        quotas = dict(out.get("group_quotas", {}))
        before = (base or {}).get("group_quotas", {})
        for name in before.keys() | wanted["group_quotas"].keys():
            if wanted["group_quotas"].get(name) != before.get(name):
                if name in wanted["group_quotas"]:
                    quotas[name] = wanted["group_quotas"][name]
                else:
                    quotas.pop(name, None)
        out["group_quotas"] = quotas
    return out

ORIGINS = ("web", "file", "env")  # de dónde viene un valor que no es el predeterminado
_log = logging.getLogger(__name__)


class RuntimeSettings:
    """Los ajustes de este servidor, con sus capas: leerlos (:meth:`current`), saber de dónde sale cada uno y
    guardarlos.

    Hay uno por aplicación y lo usan todos los hilos. ``file_cfg`` y ``env_cfg`` son lo de ``config.json`` y del
    entorno, que se leen al arrancar; lo guardado desde la web se vuelve a leer cuando cambia su revisión."""

    def __init__(self, file_cfg: dict, config_path: Path, env_cfg: dict | None = None, profile: str = "default"):
        self.file_cfg = file_cfg
        self.config_path = config_path
        self.env_cfg = env_cfg or {}
        self.profile = profile
        self.labeler = lambda field: field  # la web lo sustituye por la etiqueta visible del campo
        # Clave de cifrado guardados (``secretbox``): con ella se cifran al guardar y se descifran al leer.
        # Sin clave (pruebas, herramientas) se guardan tal cual.
        self.encryption_key: bytes | None = None
        self._lock = threading.Lock()
        self._rev: int | None = None
        self._cfg: dict | None = None
        self._defaults: dict | None = None
        self._locked: dict[str, str] | None = None
        self._modified: tuple[dict, set[str]] | None = None    # (ajustes, campos cambiados): modified_paths

    def _normalize(self, overrides: dict | None = None) -> dict:
        return normalize(self.file_cfg, self.config_path, overrides, self.env_cfg)

    # ------------------------------------------------------------------ capas

    def defaults(self) -> dict:
        """Secciones editables con sus valores predeterminados (rutas ya resueltas)."""
        if self._defaults is None:
            self._defaults = runtime_view(normalize({}, self.config_path))
        return self._defaults

    def locked(self) -> dict[str, str]:
        """Campos fijados fuera de la web: ``{ruta: "file" | "env"}`` (el entorno gana). Las carpetas, ubicaciones y
        cuotas de grupo no cuentan: se bloquea cada una, no la lista (su ``origin``; ver :meth:`config_entities`)."""
        if self._locked is None:
            # Las listas de proveedores, campo a campo de cada uno (auth.oidc.providers.<uid>.<campo>: settings/items.py)
            file_rest, env_rest = items.split(self.file_cfg)[0], items.split(self.env_cfg)[0]
            found = {p: "file" for p in leaf_paths(runtime_part(file_rest or {}))}
            found.update({p: "env" for p in leaf_paths(runtime_part(env_rest or {}))})
            found.update(items.locks(self.file_cfg, self.env_cfg))
            self._locked = {p: o for p, o in found.items() if not _is_entity(p)}
        return self._locked

    def lock_of(self, field: str) -> str | None:
        """``"file"``/``"env"`` si el campo (o la lista o el diccionario que lo contiene) está bloqueado."""
        for locked, source in self.locked().items():
            if field == locked or field.startswith(locked + ".") or locked.startswith(field + "."):
                return source
        return None

    def lock_message(self, field: str) -> str:
        name = self.labeler(field)
        if self.lock_of(field) == "env":
            return _("«%(field)s» is set by the environment variable %(name)s and cannot be changed from the web.",
                     field=name, name=env_name(field))
        return _("«%(field)s» is set in config.json and cannot be changed from the web.", field=name)

    def lock_notice(self, field: str) -> str:
        """El mensaje de bloqueo si el campo está bloqueado; vacío si se puede cambiar."""
        return self.lock_message(field) if self.lock_of(field) else ""

    def field_stamp(self, conn: Connection, field: str):
        """Quién y cuándo se guardó un campo de este perfil desde la web (``store.field_stamp``)."""
        return store.field_stamp(conn, self.profile, field)

    def entity_stamps(self, conn: Connection, entity: str, uid: str):
        """Quién y cuándo de una carpeta compartida o una ubicación de este perfil (``store.entity_stamps``)."""
        return store.entity_stamps(conn, self.profile, entity, uid)

    def modified_paths(self, conn: Connection, cfg: dict | None = None) -> set[str]:
        """Campos cuyo valor efectivo no es el predeterminado (las entidades tienen sus propias páginas). ``cfg``: los
        ajustes que ya tiene quien llama (la petición: sin volver a la base de datos). Se calcula una vez por versión
        de los ajustes (el menú de la administración lo pide en cada página)."""
        cfg = cfg if cfg is not None else self.current(conn)
        cached = self._modified
        if cached is not None and cached[0] is cfg:
            return cached[1]
        found = {p for p in leaf_paths(diff_overrides(self.defaults(), runtime_view(cfg))) if not _is_entity(p)}
        self._modified = (cfg, found)
        return found

    def config_entities(self) -> dict:
        """Lo fijado en config.json o el entorno de cada entidad: ``{"shares": {uid}, "locations": {uid},
        "group_quotas": {grupo}}``. Esas no se pueden cambiar desde la web."""
        found = {"shares": set(), "locations": set(), "group_quotas": set()}
        for doc in (self.file_cfg, self.env_cfg):
            storage = (doc or {}).get("storage") or {}
            for key in ("shares", "locations"):
                if isinstance(storage.get(key), list):
                    found[key] = {entity_id(key, i) for i in storage[key] if isinstance(i, dict)}
            quotas = (doc or {}).get("quotas") or {}
            if isinstance(quotas.get("group_quotas"), dict):
                found["group_quotas"] |= {str(k).strip().lower() for k in quotas["group_quotas"]}
        return found

    def origins(self, conn: Connection, cfg: dict | None = None) -> dict[str, str]:
        """Origen de cada campo que no sale de los predeterminados: ``web``, ``file`` o ``env``. ``cfg``: como en
        :meth:`modified_paths`.

        Los bloqueados aparecen siempre, aunque su valor coincida con el predeterminado.
        """
        # Una lista de proveedores no tiene origen propio: lo tiene cada campo de cada uno (los fijados, de locked)
        listed = set(items.lists())
        result = {p: "web" for p in self.modified_paths(conn, cfg) if p not in listed}
        for field in list(result):
            source = self.lock_of(field)
            if source:
                result[field] = source
        result.update(self.locked())
        return result

    # ------------------------------------------------------------------ lectura

    def invalidate(self) -> None:
        """Olvida los ajustes ya calculados: la siguiente lectura los vuelve a validar aunque no haya cambiado nada
        guardado (lo que decide si son válidos cambió por otro lado: la simulación de PAM del panel de desarrollo)."""
        with self._lock:
            self._rev = None
            self._cfg = None
            self._modified = None

    def current(self, conn: Connection) -> dict:
        """Los ajustes que valen ahora, con los roles y con lo que está cerrado o en mantenimiento. Se calculan al
        cambiar la revisión; mientras tanto se devuelve el mismo diccionario a todos, así que quien lo recibe no lo
        cambia.

        Si lo guardado desde la web no vale, lo apunta en el log y sigue solo con ``config.json`` y el entorno."""
        rev = store.revisions(conn, self.profile)
        with self._lock:
            if self._rev != rev:
                overrides = self._with_entities(self.overrides(conn), self.entities(conn))
                try:
                    cfg = self._normalize(overrides)
                except ConfigError:
                    _log.exception("Invalid web settings; using only config.json and the environment")
                    cfg = self._normalize()
                # Los roles propios y los de los grupos (no son ajustes: core/roles.py), para calcular permisos; cómo
                # está ahora cada ubicación (solo lectura, en mantenimiento: core/locations/modes) y los servicios
                # cerrados (core/blocking/services)
                self._cfg = {**cfg, **store.read_roles(conn), "location_modes": store.read_location_modes(conn),
                             "service_closures": store.read_service_closures(conn)}
                self._rev = rev
            return self._cfg

    def overrides(self, conn: Connection) -> dict:
        """Los ajustes web guardados del perfil, con los secretos ya descifrados (las entidades van aparte)."""
        return secretbox.decrypt_doc(self.encryption_key, store.read_doc(conn, self.profile), lenient=True)

    def entities(self, conn: Connection) -> dict:
        """Carpetas, ubicaciones y cuotas de grupo guardadas desde la web (los secretos, descifrados)."""
        found = store.read_entities(conn, self.profile)
        opened = secretbox.decrypt_doc(self.encryption_key, {"storage": {"locations": found["locations"]}}, lenient=True)
        found["locations"] = opened["storage"]["locations"]
        return found

    def _with_entities(self, overrides: dict, entities: dict) -> dict:
        out = copy.deepcopy(overrides)
        for section, key in (field.split(".") for field in store.ENTITY_PATHS):
            if key in entities:
                out.setdefault(section, {})[key] = entities[key]
        return out

    def info(self, conn: Connection):
        """Último cambio del perfil (``updated_at``, ``updated_by``) o ``None``."""
        return store.info(conn, self.profile)

    def changes(self, conn: Connection) -> dict[str, dict]:
        """Quién y cuándo cambió cada campo guardado desde la web: ``{ruta: {"updated_by", "updated_by_id", "updated_at"}}``."""
        return store.changes(conn, self.profile)

    def validate(self, runtime: dict) -> dict:
        return self._normalize(runtime)

    def _minimal(self, full: dict) -> dict:
        """Lo que se guarda como ajustes: la diferencia con los predeterminados, sin lo bloqueado ni las entidades."""
        minimal = diff_overrides(self.defaults(), runtime_view(full))
        for field in [*self.locked(), *store.ENTITY_PATHS]:
            minimal = drop_path(minimal, field)
        # De cada proveedor, lo fijado fuera no se guarda (lo pone su capa; un secreto del entorno, nunca en la base)
        return items.strip_locked(minimal, self.locked())

    def _web_entities(self, view: dict) -> dict:
        """Las entidades de la web dentro de una vista de los ajustes (sin las de config.json ni el entorno)."""
        storage = view.get("storage") or {}
        config = self.config_entities()
        out = {}
        for key in ("shares", "locations"):
            if key in storage:
                out[key] = [without_origin(item) for item in storage[key]
                            if isinstance(item, dict) and item.get("origin") not in CONFIG_ORIGINS]
        quotas = view.get("quotas") or {}
        if "group_quotas" in quotas:
            out["group_quotas"] = {k: v for k, v in (quotas["group_quotas"] or {}).items()
                                   if k not in config["group_quotas"]}
        return out

    def _check_entities(self, conn: Connection, runtime: dict) -> None:
        """Lo de config.json o el entorno no se cambia desde la web, y una nueva no puede llamarse igual."""
        effective = self.current(conn)["storage"]
        storage = runtime.get("storage") or {}
        for key, label in (("shares", "storage.shares"), ("locations", "storage.locations")):
            if key not in storage:
                continue
            wanted = {entity_id(key, i): i for i in storage[key] if isinstance(i, dict)}
            for item in effective[key]:
                if item.get("origin") not in CONFIG_ORIGINS:
                    continue
                mine = wanted.get(entity_id(key, item))
                if mine is None or without_origin(mine) != without_origin(item):
                    raise ConfigError(self._entity_lock_message(key, item), label)
                if mine.get("origin") not in CONFIG_ORIGINS:
                    raise ConfigError(_("There is already one named %(name)s in config.json.",
                                        name=repr(entity_id(key, item))), label)
            if key == "shares":
                # La dirección de una carpeta de config.json no la puede tener otra de la web
                taken = {str(i.get("address", "")).lower(): entity_id(key, i) for i in effective[key]
                         if i.get("origin") in CONFIG_ORIGINS}
                for uid, mine in wanted.items():
                    owner = taken.get(str(mine.get("address", "")).strip().lower())
                    if owner and owner != uid:
                        raise ConfigError(_("The address %(name)s is already used by a shared folder of config.json.",
                                            name=repr(mine.get("address", ""))), label)
        quotas = runtime.get("quotas") or {}
        if "group_quotas" in quotas:
            current = self.current(conn)["quotas"]["group_quotas"]
            for name in self.config_entities()["group_quotas"]:
                if quotas["group_quotas"].get(name) != current.get(name):
                    raise ConfigError(_("The quota of the group %(name)s is set in config.json or the environment and "
                                        "cannot be changed from the web.", name=repr(name)), "quotas.group_quotas")

    def _entity_lock_message(self, key: str, item: dict) -> str:
        """Por qué ``item`` no se cambia desde la web (dicho con lo que ve la gente: el nombre de la carpeta, la
        etiqueta de la ubicación)."""
        what = _("The shared folder %(name)s", name=repr(item.get("label") or item.get("address", ""))) \
            if key == "shares" else \
            _("The storage location %(name)s", name=repr(item.get("label") or entity_id(key, item)))
        if item.get("origin") == "env":
            return _("%(what)s is set by an environment variable and cannot be changed from the web.", what=what)
        return _("%(what)s is set in config.json and cannot be changed from the web.", what=what)

    # ------------------------------------------------------------------ escritura

    def save(self, conn: Connection, runtime: dict, username: str | None, strict: bool = False,
             base: dict | None = None) -> dict:
        """Valida y guarda los ajustes editables. Lanza ConfigError si no son válidos.

        Los campos bloqueados no se guardan. Con ``strict`` (cambios que no vienen de un formulario
        completo: matriz, carpetas, logo, Entra ID…) intentar cambiar uno es un error.

        ``base`` es la vista de la que partió quien llama (lo que había en pantalla, normalmente
        ``runtime_view(settings())``): entonces solo se guardan los campos en los que ``runtime`` difiere de
        ``base``, sobre lo que haya guardado *ahora*, en una transacción. Así dos admins que guardan cosas
        distintas a la vez no se pisan. Sin ``base``, el perfil queda exactamente como ``runtime``.
        Solo se escriben las filas que cambian: cada campo conserva quién y cuándo lo cambió.
        """
        runtime = copy.deepcopy(runtime)
        previous = self.overrides(conn)
        for field in SECRET_FIELDS:
            if field[0] in runtime and not _get(runtime, field) and _get(previous, field):
                _set(runtime, field, _get(previous, field))  # vacío = conservar el anterior
        if strict:
            effective = runtime_view(self.current(conn))
            for field in self.locked():
                if items.get(runtime, field) != items.get(effective, field):
                    raise ConfigError(self.lock_message(field), field)
        self._check_entities(conn, runtime)
        wanted = store.flatten(self._minimal(self.validate(runtime)))
        before = store.flatten(self._minimal(self.validate(base))) if base is not None else None
        want_entities = self._web_entities(runtime)
        base_entities = self._web_entities(base) if base is not None else None

        begin_immediate(conn, "settings")  # nadie más escribe ajustes entre leer y guardar
        try:
            raw = store.read_doc(conn, self.profile)
            current = store.flatten(secretbox.decrypt_doc(self.encryption_key, raw, lenient=True))
            entities_now = self.entities(conn)
            if before is None:
                merged = wanted
                merged_entities = {**entities_now, **want_entities}
            else:
                touched = {p for p in wanted.keys() | before.keys() if wanted.get(p, _UNSET) != before.get(p, _UNSET)}
                merged = dict(current)
                for field in touched:
                    if field in wanted:
                        merged[field] = wanted[field]
                    else:
                        merged.pop(field, None)
                merged_entities = _merge_entities(entities_now, want_entities, base_entities)
                if touched:
                    # Con las carpetas y ubicaciones de ahora (viven en sus tablas): un ajuste que nombra una
                    # (storage.home_location) no se valida sin ellas; _minimal las deja fuera de lo que se guarda
                    merged = store.flatten(self._minimal(self.validate(
                        self._with_entities(store.unflatten(merged), merged_entities))))
            if merged_entities != entities_now:  # lo de otros más lo mío: se valida el conjunto
                self.validate(self._with_entities(store.unflatten(merged), merged_entities))
            self._write(conn, raw, current, merged, username)
            store.apply_entities(conn, self.profile, entities_now, merged_entities, username, encode=self._seal_entity)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        return store.unflatten(merged)  # los ajustes guardados (las entidades van a sus tablas)

    def _write(self, conn: Connection, raw: dict, current: dict, wanted: dict, username: str | None) -> None:
        """Escribe ``wanted`` (en claro) sobre lo guardado: cifra solo los campos que cambian; los demás se quedan
        como están, con su autor y su fecha."""
        out = store.flatten(raw)
        for field in current.keys() | wanted.keys():
            new = wanted.get(field, _UNSET)
            if new == current.get(field, _UNSET):
                continue
            if new is _UNSET:
                out.pop(field, None)
            elif self.encryption_key is not None:
                out[field] = store.flatten(secretbox.encrypt_doc(self.encryption_key, store.unflatten({field: new})))[field]
            else:
                out[field] = new
        store.put_doc(conn, self.profile, store.unflatten(out), username, commit=False)

    def _seal_entity(self, key: str, item: dict) -> dict:
        """Una ubicación se guarda con sus secretos cifrados."""
        if key != "locations" or self.encryption_key is None:
            return item
        return secretbox.encrypt_doc(self.encryption_key, {"storage": {"locations": [item]}})["storage"]["locations"][0]

    def reset_path(self, conn: Connection, field: str, username: str | None) -> None:
        """Vuelve un ajuste a su valor predeterminado."""
        if self.lock_of(field):
            raise ConfigError(self.lock_message(field), field)
        remaining = drop_path(self.overrides(conn), field)
        self.validate(remaining)
        raw = store.flatten(store.read_doc(conn, self.profile))
        kept = {p: v for p, v in raw.items() if not (p == field or p.startswith(field + "."))}
        store.put_doc(conn, self.profile, store.unflatten(kept), username)

    def reset(self, conn: Connection, username: str | None) -> None:
        """Descarta todos los ajustes web: vuelven los predeterminados (salvo lo bloqueado)."""
        store.put_doc(conn, self.profile, {}, username)


def prepare_database(cfg: dict) -> list[int]:
    """Crea la base de datos de la configuración o aplica sus migraciones pendientes (devuelve cuáles). Si es de una
    versión de StorageWeb que esta no puede usar, no se puede bloquear o el servidor no contesta, :class:`ConfigError`
    con lo que hay que hacer, y no la cambia."""
    try:
        return init_db(cfg["database"])
    except UnknownSchemaError as exc:
        if exc.older:
            text = _("The database %(path)s is from an earlier StorageWeb version and cannot be upgraded. It has not been "
                     "changed. Move that file to another folder and start StorageWeb again: it will create a new one, and "
                     "the accounts and settings will have to be created again.", path=cfg["database"])
        else:
            text = _("The database %(path)s is from a newer StorageWeb version (schema %(version)s; this one knows up to "
                     "%(latest)s). It has not been changed. Install that version again, or restore a backup made with this "
                     "one.", path=cfg["database"], version=exc.version, latest=exc.latest)
        raise ConfigError(text, "database") from exc
    except NoDriverError as exc:
        raise ConfigError(_("The library to connect to %(engine)s is missing: install %(package)s.", engine=exc.name,
                            package=exc.extra), "database") from exc
    except DatabaseError as exc:
        if engine_of(cfg["database"]) == SQLITE:
            raise
        raise ConfigError(_("The database %(path)s cannot be used: %(error)s", path=cfg["database"], error=exc),
                          "database") from exc
    except LockedDatabaseError as exc:
        raise ConfigError(_("The database %(path)s is locked and cannot be used. If it is on a network disk, move it to a "
                            "disk of this server. If it is not, another program has it open.", path=cfg["database"]),
                          "database") from exc


def open_runtime(config_path=None, *, create_key: bool = True) -> tuple[RuntimeSettings, dict]:
    """Los ajustes por capas como los usa el servidor: ``(RuntimeSettings, configuración de arranque)``. La
    configuración de arranque es config.json + entorno (con sus secretos cifrados ya descifrados); los ajustes
    efectivos, con lo guardado desde la web, salen de ``RuntimeSettings.current(conn)`` (p. ej. en la CLI)."""
    from .loader import decrypted_layers  # noqa: PLC0415
    file_cfg, config_path, env_cfg, key = decrypted_layers(config_path, create_key=create_key, always_key=True)
    cfg = normalize(file_cfg, config_path, env_cfg=env_cfg)
    fsutil.configure(cfg["durability"])
    runtime = RuntimeSettings(file_cfg, config_path, env_cfg, cfg["settings_profile"])
    runtime.encryption_key = key
    return runtime, cfg
