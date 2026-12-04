"""Ubicaciones de almacenamiento (``storage.locations``): alta, cambios, borrado y prueba de conexión.

Una ubicación es una conexión a un almacenamiento externo, con su etiqueta (lo que ve la gente, se puede cambiar)
y su ``uid`` (un UUID: la web lo crea al guardarla, en config.json se escribe uno; no cambia nunca). Las carpetas
compartidas y las personales, y la copia fuera, la eligen por su uid (``location``); su estado (la última prueba, el
espacio, el modo) y sus avisos también van por él, así que una nueva nunca hereda nada de una borrada.

Nada aquí depende del tipo: sus opciones están en su ``schema`` (``settings.location_types``), que
declara su backend en ``core/backends/<tipo>.py``.
"""
from __future__ import annotations

import copy
import time
import uuid
from pathlib import Path

from ...i18n import _
from ...settings import location_types
from ...settings.location_types import LocationSchema
from .. import backends, named
from ...settings.errors import UserError


class LocationError(UserError):
    pass


def find(locations: list[dict], uid: str) -> dict | None:
    """La ubicación ``uid`` de la lista (las ubicaciones van por su uid, nunca por un nombre)."""
    return named.find(locations, uid, "uid")


def schema(kind: str) -> LocationSchema:
    found = location_types.get(kind)
    if found is None:
        raise LocationError(_("Unknown storage type: %(type)s", type=kind))
    return found


def schemas() -> list[LocationSchema]:
    return location_types.all_schemas()


def blank(kind: str) -> dict:
    """Una ubicación nueva de ese tipo: sus opciones y las comunes (cuota, aviso de poco espacio)."""
    from .space import LOW_DEFAULT  # noqa: PLC0415
    return {**schema(kind).blank(), "description": "", "quota_exempt": False, "search": "names",
            "low_space_percent": LOW_DEFAULT}


# Las opciones que dicen a dónde y con quién se conecta (servidor, dirección, puerto, usuario, cuenta…): si cambia
# alguna, el secreto guardado no se reusa (si no, se mandaría a otro servidor sin que nadie lo volviera a escribir)
# Los interruptores también (cifrar en FTP, comprobar el certificado…): quitarlos mandaría la guardada con menos
# protección. La carpeta (path) y el tiempo de espera no.
DESTINATION_KINDS = ("text", "url", "port", "multiline", "bool")


def from_form(form: dict, original: dict | None) -> dict:
    """La ubicación del formulario (sin validar: lo hace el cargador). Un secreto vacío conserva el anterior, salvo
    que haya cambiado a dónde se conecta (:data:`DESTINATION_KINDS`): entonces :class:`LocationError` pide que se
    vuelva a escribir. El guardado no se borra: sigue ahí hasta que se guarde otro."""
    kind = original["type"] if original else str(form.get("type", ""))
    loc = blank(kind)
    # Su uid: el de siempre, o uno nuevo y aleatorio (nunca se reusa: una ubicación nueva no hereda nada de otra)
    loc["uid"] = original["uid"] if original else str(uuid.uuid4())
    loc["label"] = str(form.get("label", "")).strip()
    loc["description"] = str(form.get("description", "")).strip()
    loc["quota_exempt"] = form.get("quota_exempt") == "on"
    loc["search"] = str(form.get("search") or "names")
    # El aviso de poco espacio (solo en los tipos que lo dicen; vacío o sin el campo = el de antes o el de serie); lo
    # que no sea un número lo rechaza el cargador
    low = str(form.get("low_space_percent", "")).strip()
    loc["low_space_percent"] = (int(low) if low.isdigit() else low) if low else         (original or {}).get("low_space_percent", blank(kind)["low_space_percent"])
    loc["windows_server"] = schema(kind).windows_option and form.get("windows_server") == "on"
    kept = []                                   # los secretos que venían en blanco: se reusa el guardado
    for option in schema(kind).options:
        if option.kind == "bool":
            loc[option.name] = form.get(option.name) == "on"
        else:
            loc[option.name] = str(form.get(option.name, "")).strip()
        if option.secret and not loc[option.name] and original:
            loc[option.name] = original.get(option.name, "")
            if loc[option.name]:
                kept.append(option)
    _check_kept_secrets(kind, loc, original, kept)
    return loc


def _check_kept_secrets(kind: str, loc: dict, original: dict | None, kept: list) -> None:
    """Un secreto que se reusa (``kept``: vacío en el formulario, no uno escrito otra vez) solo va al mismo destino
    que antes."""
    if not original or not kept:
        return
    moved = [o for o in schema(kind).options if o.kind in DESTINATION_KINDS and not o.secret
             and _same_form(loc.get(o.name)) != _same_form(original.get(o.name))]
    if moved and kept:
        error = LocationError(_(
            "You changed where it connects (%(changed)s): write %(secrets)s again. The saved one is not sent to "
            "another server, and it is kept until you save a new one.",
            changed=", ".join(str(o.label) for o in moved), secrets=", ".join(str(o.label) for o in kept)))
        error.location = {**loc, **{o.name: "" for o in kept}}     # lo escrito, para volver a enseñarlo (sin secretos)
        raise error


def _same_form(value) -> str:
    """Para comparar una opción del formulario con la guardada: un interruptor, ``True``/``False``; lo demás, texto
    (el puerto llega como texto del formulario y guardado como número)."""
    return str(bool(value)) if isinstance(value, bool) else str(value if value is not None else "")


def replace(locations: list[dict], original: str | None, loc: dict) -> list[dict]:
    return named.replace(
        locations, original, loc,
        duplicate=lambda: LocationError(_("Duplicate storage location uid: %(uid)s", uid=repr(loc["uid"]))),
        missing=lambda: LocationError(_("The storage location %(name)s does not exist.", name=original)), key="uid")


def uses(cfg: dict, name: str) -> list[dict]:
    """Qué la usa, cada cosa con su tipo (``home``, ``share`` con su ``name``, ``offsite``): para enlazarla."""
    found = [{"kind": "home", "label": str(_("Personal folders"))}] if cfg["storage"].get("home_location") == name else []
    found += [{"kind": "share", "name": s["name"], "label": s["label"] or s["name"]}
              for s in cfg["storage"]["shares"] if s.get("location") == name]
    if (cfg.get("maintenance") or {}).get("offsite_location") == name:
        found.append({"kind": "offsite", "label": str(_("Copy of the backups outside the server"))})
    return found


def users_of(cfg: dict, name: str) -> list[str]:
    """Qué la usa: etiquetas de las carpetas compartidas y «Carpetas personales»."""
    return [u["label"] for u in uses(cfg, name)]


def remove(cfg: dict, name: str) -> list[dict]:
    used = users_of(cfg, name)
    if used:
        raise LocationError(_("It is in use by: %(names)s. Move those folders to another location first.",
                              names=", ".join(used)))
    return [copy.deepcopy(loc) for loc in cfg["storage"]["locations"] if loc["uid"] != name]


def describe(loc: dict, path: str = "") -> str:
    """Dirección legible de ``path`` en la ubicación; la da su tipo (``s3://…``, ruta UNC…)."""
    try:
        return backends.address(loc, path)
    except backends.BackendError:
        return f"{loc.get('type')}://{loc.get('label') or loc.get('uid')}/{path}".rstrip("/")


def where(cfg: dict, location: str, path: str) -> str:
    """Dónde está una carpeta, para mostrarlo en la administración."""
    if not location:
        return path
    loc = find(cfg["storage"].get("locations", []), location)
    return describe(loc, path) if loc else f"{location}:/{path}"


def local_exists(location: str, path: str) -> bool | None:
    """Si la carpeta existe en el disco del servidor; ``None`` si está en una ubicación remota."""
    if location:
        return None
    return bool(path) and Path(path).exists()


TESTS_KEY = "location_tests"        # en maintenance_state: la última prueba de cada ubicación


def check(cfg: dict, loc: dict, draft: bool = False) -> dict:
    """Prueba la conexión y cuánto tardó: ``{ok, error, ms, at}`` (lo que se guarda con :func:`note_tests`). Con
    ``draft`` (algo escrito sin guardar), con un cliente propio que se cierra al acabar: no pasa por la caché (ni
    se queda en ella con sus credenciales, ni comparte el de otra prueba o una ubicación guardada)."""
    from ...clock import now_iso  # noqa: PLC0415
    start = time.monotonic()
    client = None
    try:
        if draft:
            client = backends.new_client(loc)
        error = test(cfg, loc, client)
    except Exception as exc:  # noqa: BLE001 (crear el cliente: una biblioteca que falta, una opción mala…)
        error = backends.error_text(exc)
    finally:
        if client is not None:
            backends.close_client(client)
    return {"ok": error is None, "error": error, "ms": int((time.monotonic() - start) * 1000), "at": now_iso()}


PROBE_WORKERS = 4                   # «Probar todas»: cuántas a la vez (cada una espera, como mucho, su tiempo de red)


def probe(cfg: dict, locs: list[dict]) -> dict[str, tuple[dict, dict | None]]:
    """Prueba cada ubicación y, si conecta, mide su espacio (se conecta: solo a mano, con «Probar» o «Probar
    todas»): ``{nombre: (prueba, espacio o None)}``. Varias, a la vez (:data:`PROBE_WORKERS`)."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
    from . import space as location_space  # noqa: PLC0415

    def one(loc: dict) -> tuple[dict, dict | None]:
        result = check(cfg, loc)
        return result, (location_space.measure(cfg, loc, checked=True) if result["ok"] else None)

    if len(locs) == 1:
        return {locs[0]["uid"]: one(locs[0])}
    with ThreadPoolExecutor(max_workers=min(PROBE_WORKERS, len(locs)) or 1, thread_name_prefix="storageweb-probe") as pool:
        return dict(zip((loc["uid"] for loc in locs), pool.map(one, locs)))


def note_probes(conn, cfg: dict, found: dict[str, tuple[dict, dict | None]]) -> None:
    """Apunta lo de :func:`probe`: la última prueba (``by`` web) y el espacio de las que conectaron."""
    from . import space as location_space  # noqa: PLC0415
    note_tests(conn, {name: {**test, "by": "web"} for name, (test, _space) in found.items()})
    spaces = {name: space for name, (_test, space) in found.items() if space is not None}
    if spaces:
        location_space.note(conn, cfg, spaces)


def note_tests(conn, found: dict[str, dict]) -> None:
    """Apunta la última prueba de cada ubicación (``{nombre: {ok, error, ms, at, by}}``): la anotan el botón
    *Probar*, la tarea de monitorización y la del espacio; la enseñan la lista y la ficha sin conectarse."""
    from .. import maintenance  # noqa: PLC0415 (maintenance importa, a través de offsite, este módulo)
    current = maintenance.state(conn).get(TESTS_KEY) or {}
    current.update(found)
    maintenance.put_state(conn, TESTS_KEY, current)


def last_tests(state: dict) -> dict[str, dict]:
    """La última prueba de cada ubicación, de lo que guarda ``maintenance_state``."""
    return state.get(TESTS_KEY) or {}


def test(cfg: dict, loc: dict, client=None) -> str | None:
    """Comprueba la conexión y el acceso. Devuelve el error o ``None`` si todo va bien. ``client``: uno propio
    (:func:`storageweb.core.backends.new_client`) en vez del de la caché."""
    try:
        backends.backend_for(loc, "", backends.staging_dir(cfg), client).check()
    except Exception as exc:  # noqa: BLE001 (red, DNS, certificados…: se muestra tal cual)
        return backends.error_text(exc)
    return None
