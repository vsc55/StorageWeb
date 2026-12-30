"""Dónde viven los archivos de cada carpeta: disco local o una ubicación externa (S3, SMB…).

Una **ubicación** (``storage.locations``) es una conexión con nombre a un almacenamiento externo; las
carpetas compartidas y las personales eligen una (``location``; vacía = disco local) y una ruta dentro
de ella. :func:`backend_for` devuelve el :class:`Backend` de una raíz.

**Tipos de ubicación.** Cada módulo de este paquete puede definir una subclase de
:class:`RemoteBackend` con su ``schema``; :func:`discover` los encuentra y los registra (también el
esquema en ``settings.location_types``, que usan el cargador, la web y la documentación). Para añadir
un tipo basta con un fichero nuevo aquí.

Los clientes de cada biblioteca se crean una vez por proceso y ubicación. Los tests sustituyen
:data:`CLIENT_FACTORIES` por clientes en memoria.

**Proveedores de almacenamiento.** Cada tipo es el proveedor de su servicio, como los de ``storageweb/providers``
(ADR 0021), pero habla su propio protocolo (``boto3``, ``azure-storage-blob``, ``smbprotocol``, ``paramiko``,
``ftplib``; WebDAV, ``urllib`` con sus métodos y en streaming) en vez de :mod:`storageweb.httpclient`: por eso este
paquete está entre los permitidos de ``tests/unit/test_network_boundary.py``.
"""
from __future__ import annotations

import importlib
import inspect
import json
import pkgutil
import threading
from pathlib import Path

from ...i18n import _
from ...settings import location_types
from .base import (  # noqa: F401 (lo que usan los demás de este paquete)
    Backend, BackendError, BusyError, Entry, PausedBackend, RemoteBackend, Saved, TooSlowError, UnavailableBackend,
    UnreachableError, claim, claimed_inside, clean_rel, copy_between, copy_over, download_to, error_text,
    is_safe_name, join_rel, limits_of, must_be_free, name_of, parent_rel, read_at, temp_name,
)
from .gate import Gate
from .local import LocalBackend
from .. import named

TYPES: dict[str, type[RemoteBackend]] = {}
CLIENT_FACTORIES: dict[str, object] = {}  # tipo → función que crea el cliente (los tests la sustituyen)
_clients: dict[str, object] = {}
_gates: dict[str, tuple[str, Gate]] = {}      # uid de la ubicación → (cómo es ahora, su puerta)
_connecting: dict[str, threading.Lock] = {}   # uno por ubicación: la que tarda en conectar no hace esperar a las demás
_lock = threading.Lock()


def discover() -> dict[str, type[RemoteBackend]]:
    """Importa los módulos del paquete y registra cada subclase de RemoteBackend con ``schema``."""
    for info in pkgutil.iter_modules(__path__):
        if info.name in ("base", "local"):
            continue
        module = importlib.import_module(f"{__name__}.{info.name}")
        for _name, cls in inspect.getmembers(module, inspect.isclass):
            if issubclass(cls, RemoteBackend) and cls.schema is not None and cls.__module__ == module.__name__:
                register(cls)
    return TYPES


def register(cls: type[RemoteBackend]) -> None:
    """Registra un tipo de ubicación (lo hace :func:`discover`; también sirve para plugins externos)."""
    type_key = cls.schema.type
    if type_key in TYPES and TYPES[type_key] is not cls:
        raise RuntimeError(f"Storage type {type_key!r} defined twice: {TYPES[type_key]} and {cls}")
    TYPES[type_key] = cls
    CLIENT_FACTORIES.setdefault(type_key, cls.connect)
    location_types.register(cls.schema)


# Una ubicación que elige una credencial guardada (``credential``: su uid) no lleva su usuario ni su contraseña: los
# pone :func:`connectable` justo antes de conectar, con lo que diga la credencial *ahora*. La marca dice que ya se
# pusieron (una ubicación sin ella no conecta: se ve enseguida si a alguien se le olvida)
READY = "_credential_ready"


def connectable(cfg: dict, location: dict | None, values: dict | None = None) -> dict | None:
    """``location`` lista para conectar: con cuánto se la espera y con los campos de su credencial guardada, si la
    tiene (``values``: otros, sin guardar, para probarlos)."""
    if not location or location.get(READY):
        return location
    location = {**location, **{name: location.get(name) or value for name, value in general_limits(cfg).items()}}
    if not location.get("credential"):
        return location
    from ...settings import credentials  # noqa: PLC0415
    found = values or credentials.find((cfg.get("security") or {}).get("credentials"), location["credential"])
    out = location
    spec = credentials.kind((found or {}).get("kind", ""))
    if spec is not None:
        out.update({name: found.get(name, "") for name in spec.names})
    out[READY] = True
    return out


def general_limits(cfg: dict) -> dict:
    """Cuánto se espera a una ubicación que no dice otra cosa (``storage.remote_…``)."""
    return {o.name: cfg["storage"][f"remote_{o.name}"] for o in location_types.LIMITS}


def _unready(location: dict) -> None:
    if location.get("credential") and not location.get(READY):
        raise BackendError(_("The credential of the storage location %(name)s was not loaded.",
                             name=location.get("label") or location.get("uid")))


def _key(location: dict) -> str:
    return json.dumps(location, sort_keys=True)     # si cambian las credenciales, cliente nuevo


def _gate(location: dict) -> Gate:
    """La puerta de la ubicación; una nueva si ha cambiado algo de ella: puede que ahora conteste."""
    uid, key = location["uid"], _key(location)
    with _lock:
        if uid not in _gates or _gates[uid][0] != key:
            _gates[uid] = (key, Gate(location.get("label") or uid, limits_of(location), uid))
        return _gates[uid][1]


def gates() -> dict[str, Gate]:
    """La de cada ubicación (por su uid) que se ha usado desde que arrancó el servidor, para decir cómo está."""
    with _lock:
        return {uid: gate for uid, (_how, gate) in _gates.items()}


def _client(location: dict):
    _unready(location)
    key = _key(location)
    with _lock:
        if key in _clients:
            return _clients[key]
        connecting = _connecting.setdefault(key, threading.Lock())
    with connecting:
        client = _clients.get(key)     # quien esperaba se encuentra el del anterior
        if client is None:
            client = _clients[key] = CLIENT_FACTORIES[location["type"]](location)
        return client


def clear_cache() -> None:
    with _lock:
        _clients.clear()
        _connecting.clear()
        _gates.clear()


def new_client(location: dict):
    """Un cliente solo para quien lo pide, fuera de la caché (el de probar algo sin guardar): nadie más lo usa, y
    :func:`close_client` lo cierra al acabar."""
    _unready(location)
    return CLIENT_FACTORIES[type_of(location).schema.type](location)


def close_client(client) -> None:
    """Cierra un cliente de :func:`new_client`, si se puede."""
    close = getattr(client, "close", None)
    if callable(close):
        try:
            close()
        except Exception:  # noqa: BLE001 (cerrar lo que ya no se usa: un fallo no importa)
            pass


def find_location(cfg: dict, uid: str) -> dict | None:
    """La ubicación ``uid`` de la configuración (las referencias a una ubicación van por su uid)."""
    return named.find(cfg["storage"].get("locations", []), uid, "uid")


def type_of(location: dict) -> type[RemoteBackend]:
    try:
        return TYPES[location["type"]]
    except KeyError:
        raise BackendError(_("Unknown storage type: %(type)s", type=location["type"])) from None


def address(location: dict, path: str = "") -> str:
    """Dirección legible de ``path`` dentro de la ubicación (``s3://…``, ``\\\\servidor\\…``)."""
    return type_of(location).address(location, path)


def backend_for(location: dict | None, base: str, staging: Path, client=None) -> Backend:
    """Backend de una raíz: ``base`` es la ruta local (sin ubicación) o la ruta dentro de la ubicación. ``client``:
    uno propio (:func:`new_client`) en vez del compartido de la caché."""
    if not location:
        return LocalBackend(Path(base), staging)
    try:
        cls = type_of(location)
        backend = cls.create(client if client is not None else _client(location), location, base, staging)
        backend.windows_names = bool(location.get("windows_server"))
        backend.location_label = location.get("label") or location["uid"]
        backend.limits = limits_of(location)
        backend.gate = _gate(location) if client is None else None
        return backend
    except BackendError as exc:
        return UnavailableBackend(exc.message, staging)
    except Exception as exc:  # noqa: BLE001 (p. ej. no se puede abrir la sesión SMB)
        return UnavailableBackend(_("Cannot connect to the storage location %(name)s: %(error)s",
                                    name=location.get("label") or location["uid"], error=exc), staging)


def staging_dir(cfg: dict) -> Path:
    """Zona local donde se reciben las subidas con destino S3 o SMB antes de enviarlas."""
    return Path(cfg["data_dir"]) / "uploads"


discover()

__all__ = ["CLIENT_FACTORIES", "TYPES", "Backend", "BackendError", "Entry", "LocalBackend", "RemoteBackend",
           "UnavailableBackend", "UnreachableError", "PausedBackend", "READY", "address", "backend_for", "connectable",
           "clean_rel", "clear_cache", "copy_between", "discover", "download_to", "error_text", "find_location",
           "is_safe_name", "join_rel", "name_of", "parent_rel", "read_at", "register", "staging_dir", "temp_name",
           "type_of"]
