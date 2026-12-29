"""Ubicaciones de almacenamiento (``storage.locations``): alta, cambios, borrado y prueba de conexión.

Una ubicación es una conexión a un almacenamiento externo, con su etiqueta (lo que ve la gente, se puede cambiar)
y su ``uid`` (un UUID: la web lo crea al guardarla, en config.json se escribe uno; no cambia nunca). Las carpetas
compartidas y las personales, y la copia fuera, la eligen por su uid (``location_uid``); su estado (la última prueba, el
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
from .. import alerts, backends, named
from ...settings.errors import UserError


class LocationError(UserError):
    pass


def find(locations: list[dict], uid: str) -> dict | None:
    """La ubicación ``uid`` de la lista (las ubicaciones van por su uid, nunca por un nombre)."""
    return named.find(locations, uid, "uid")


def schema(type_key: str) -> LocationSchema:
    found = location_types.get(type_key)
    if found is None:
        raise LocationError(_("Unknown storage type: %(type)s", type=type_key))
    return found


def schemas() -> list[LocationSchema]:
    return location_types.all_schemas()


def type_cards() -> list[dict]:
    """*Nueva ubicación*: una tarjeta por tipo, con lo que da (``gives``: ``(texto, sí o no)``: si dice su espacio, si
    trae su huella al listar, si mover es rápido), lo que va a hacer falta (``needs``: sus datos obligatorios y las
    credenciales), lo que costará (``costs``) y ``missing``: los paquetes de su extra que no están instalados."""
    from .. import diagnostics  # noqa: PLC0415 (lee los metadatos instalados: solo esta página)
    absent: dict[str, list[str]] = {}
    for row in diagnostics.components().get("optional") or []:
        if row["state"] == "missing":
            absent.setdefault(row["extra"], []).append(row["name"])
    out = []
    for s in schemas():
        gives = [{"volume": (_("tells its space"), True), "unlimited": (_("no space limit"), True)}.get(
                     s.space, (_("does not tell its space"), False)),
                 {"yes": (_("fingerprint when listing"), True), "sometimes": (_("fingerprint (sometimes)"), True)}.get(
                     s.own_hash, (_("no fingerprint"), False)),
                 (_("moving is copying"), False) if getattr(backends.TYPES.get(s.type), "slow_move", False)
                 else (_("fast moves"), True)]
        needs = [str(o.label) for o in s.options if o.required and o.section == "place"]
        credentials = [str(o.label) for o in s.options if o.section == "credentials"]
        lines = [", ".join(needs)] if needs else []
        if credentials:
            lines.append(_("Credentials: %(what)s (better an account only for StorageWeb)", what=", ".join(credentials)))
        if s.windows_option:
            lines.append(_("If the server is Windows: names it does not take as they are are refused"))
        costs = [_("Searching inside the files downloads each file read"),
                 _("The fingerprints for the duplicates come free when listing") if s.own_hash == "yes"
                 else _("The fingerprint is computed by reading the file")]
        if s.extra:
            costs.append(_("The optional package storageweb[%(extra)s]", extra=s.extra))
        out.append({"schema": s, "gives": gives, "needs": lines, "costs": costs, "missing": absent.get(s.extra, [])})
    return out


def blank(type_key: str) -> dict:
    """Una ubicación nueva de ese tipo: sus opciones y las comunes (cuota, aviso de poco espacio)."""
    from .space import LOW_DEFAULT  # noqa: PLC0415
    return {**schema(type_key).blank(), "description": "", "quota_exempt": False, "search_mode": "names",
            "low_space_percent": LOW_DEFAULT, "credential": ""}


def credential_options(type_key: str) -> tuple[str, ...]:
    """Las opciones de un tipo que puede poner una credencial guardada (usuario, contraseña, claves): las de los
    tipos de credencial que acepta."""
    from ...settings import credentials  # noqa: PLC0415
    names: list[str] = []
    for key in schema(type_key).credential_kinds:
        names += [n for n in credentials.kind(key).names if n not in names]
    return tuple(names)


def clone(locations: list[dict], loc: dict) -> dict:
    """*Clonar*: una ubicación nueva como ``loc`` (su tipo y sus opciones), con la etiqueta de copia y sin sus
    secretos ni su uid (se escriben y se prueba antes de guardarla)."""
    out = {**blank(loc["type"]), **{k: copy.deepcopy(v) for k, v in loc.items() if k not in ("uid", "origin")}}
    for name in schema(loc["type"]).secrets:
        out[name] = ""
    out["label"] = named.copy_label(loc.get("label") or loc["uid"], (x.get("label") or "" for x in locations))
    return out


# Las opciones que dicen a dónde y con quién se conecta (servidor, dirección, puerto, usuario, cuenta…): si cambia
# alguna, el secreto guardado no se reusa (si no, se mandaría a otro servidor sin que nadie lo volviera a escribir)
# Los interruptores también (cifrar en FTP, comprobar el certificado…): quitarlos mandaría la guardada con menos
# protección. La carpeta (path) y el tiempo de espera no.
DESTINATION_KINDS = ("text", "url", "port", "multiline", "bool")


def from_form(form: dict, original: dict | None) -> dict:
    """La ubicación del formulario (sin validar: lo hace el cargador). Un secreto vacío conserva el anterior, salvo
    que haya cambiado a dónde se conecta (:data:`DESTINATION_KINDS`): entonces :class:`LocationError` pide que se
    vuelva a escribir. El guardado no se borra: sigue ahí hasta que se guarde otro."""
    type_key = original["type"] if original else str(form.get("type", ""))
    loc = blank(type_key)
    # Su uid: el de siempre, o uno nuevo y aleatorio (nunca se reusa: una ubicación nueva no hereda nada de otra)
    loc["uid"] = original["uid"] if original else str(uuid.uuid4())
    loc["label"] = str(form.get("label", "")).strip()
    loc["description"] = " ".join(str(form.get("description", "")).split())      # un párrafo (la ventana: un cuadro)
    loc["quota_exempt"] = form.get("quota_exempt") == "on"
    loc["search_mode"] = str(form.get("search_mode") or "names")
    # El aviso de poco espacio (solo en los tipos que lo dicen; vacío o sin el campo = el de antes o el de serie); lo
    # que no sea un número lo rechaza el cargador
    low = str(form.get("low_space_percent", "")).strip()
    loc["low_space_percent"] = (int(low) if low.isdigit() else low) if low else         (original or {}).get("low_space_percent", blank(type_key)["low_space_percent"])
    loc["windows_server"] = schema(type_key).windows_option and form.get("windows_server") == "on"
    # Con qué entra: una credencial guardada (su uid; sus campos los pone ella) o lo escrito aquí
    saved = form.get("credential_mode") == "saved" and str(form.get("credential") or "").strip()
    loc["credential"] = str(form.get("credential")).strip().lower() if saved else ""
    from_credential = credential_options(type_key) if saved else ()
    kept = []                                   # los secretos que venían en blanco: se reusa el guardado
    for option in schema(type_key).options:
        if option.name in from_credential:
            loc[option.name] = option.empty
            continue
        if option.kind == "bool":
            loc[option.name] = form.get(option.name) == "on"
        else:
            loc[option.name] = str(form.get(option.name, "")).strip()
        if option.secret and not loc[option.name] and original:
            loc[option.name] = original.get(option.name, "")
            if loc[option.name]:
                kept.append(option)
    _check_kept_secrets(type_key, loc, original, kept)
    return loc


def _check_kept_secrets(type_key: str, loc: dict, original: dict | None, kept: list) -> None:
    """Un secreto que se reusa (``kept``: vacío en el formulario, no uno escrito otra vez) solo va al mismo destino
    que antes."""
    if not original or not kept:
        return
    moved = [o for o in schema(type_key).options if o.kind in DESTINATION_KINDS and not o.secret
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


def put(locations: list[dict], original_uid: str | None, loc: dict) -> list[dict]:
    return named.put(
        locations, original_uid, loc,
        duplicate=lambda: LocationError(_("Duplicate storage location uid: %(uid)s", uid=repr(loc["uid"]))),
        missing=lambda: LocationError(_("The storage location %(name)s does not exist.", name=original_uid)), key="uid")


def uses(cfg: dict, uid: str) -> list[dict]:
    """Qué la usa, cada cosa con su tipo (``home``, ``share`` con su ``uid``, ``offsite``) y su ruta dentro: para
    enlazarla."""
    found = ([{"kind": "home", "label": str(_("Personal folders")),
               "path": cfg["storage"].get("home_location_template") or ""}]
             if cfg["storage"].get("home_location") == uid else [])
    found += [{"kind": "share", "uid": s["uid"], "label": s["label"] or s["address"], "path": s.get("path") or ""}
              for s in cfg["storage"]["shares"] if s.get("location_uid") == uid]
    if (cfg.get("maintenance") or {}).get("offsite_location") == uid:
        found.append({"kind": "offsite", "label": str(_("Copy of the backups outside the server")),
                      "path": (cfg.get("maintenance") or {}).get("offsite_path") or ""})
    return found


def use_labels(cfg: dict, uid: str) -> list[str]:
    """Qué la usa: etiquetas de las carpetas compartidas y «Carpetas personales»."""
    return [u["label"] for u in uses(cfg, uid)]


def remove(cfg: dict, uid: str) -> list[dict]:
    used = use_labels(cfg, uid)
    if used:
        raise LocationError(_("It is in use by: %(names)s. Move those folders to another location first.",
                              names=", ".join(used)))
    return [copy.deepcopy(loc) for loc in cfg["storage"]["locations"] if loc["uid"] != uid]


def describe(loc: dict, path: str = "") -> str:
    """Dirección legible de ``path`` en la ubicación; la da su tipo (``s3://…``, ruta UNC…)."""
    try:
        return backends.address(loc, path)
    except backends.BackendError:
        return f"{loc.get('type')}://{loc.get('label') or loc.get('uid')}/{path}".rstrip("/")


def address_of_form(form: dict) -> str:
    """La dirección como queda con lo escrito en el formulario (la pestaña Conexión, mientras se escribe): sin
    secretos, sin validar y sin conectarse; vacía si el tipo no existe o no se puede componer todavía."""
    try:
        type_schema = schema(str(form.get("type", "")))
    except LocationError:
        return ""
    loc = blank(type_schema.type)
    for option in type_schema.options:
        if option.secret:
            continue
        value = str(form.get(option.name, "")).strip()
        if option.kind == "bool":
            loc[option.name] = form.get(option.name) == "on"
        elif option.kind == "port":
            loc[option.name] = int(value) if value.isdigit() else loc.get(option.name)
        else:
            loc[option.name] = value
    try:
        return backends.address(loc, "")
    except Exception:  # noqa: BLE001 (a medio escribir: lo que falte no es un error que enseñar)
        return ""


def where(cfg: dict, location_uid: str, path: str) -> str:
    """Dónde está una carpeta, para mostrarlo en la administración."""
    if not location_uid:
        return path
    loc = find(cfg["storage"].get("locations", []), location_uid)
    return describe(loc, path) if loc else f"{location_uid}:/{path}"


def local_exists(location_uid: str, path: str) -> bool | None:
    """Si la carpeta existe en el disco del servidor; ``None`` si está en una ubicación remota."""
    if location_uid:
        return None
    return bool(path) and Path(path).exists()


TESTS_KEY = "location_tests"        # en state:maintenance: la última prueba de cada ubicación


def test(cfg: dict, loc: dict, draft: bool = False) -> dict:
    """Prueba la conexión y cuánto tardó: ``{ok, error, ms, at}`` (lo que se guarda con :func:`note_tests`). Con
    ``draft`` (algo escrito sin guardar), con un cliente propio que se cierra al acabar: no pasa por la caché (ni
    se queda en ella con sus credenciales, ni comparte el de otra prueba o una ubicación guardada)."""
    from ...clock import now_iso  # noqa: PLC0415
    start = time.monotonic()
    client = None
    try:
        if draft:
            client = backends.new_client(backends.connectable(cfg, loc))
        error = connection_error(cfg, loc, client)
    except Exception as exc:  # noqa: BLE001 (crear el cliente: una biblioteca que falta, una opción mala…)
        error = backends.error_text(exc)
    finally:
        if client is not None:
            backends.close_client(client)
    return {"ok": error is None, "error": error, "ms": int((time.monotonic() - start) * 1000), "at": now_iso()}


PROBE_WORKERS = 4                   # «Probar todas»: cuántas a la vez (cada una espera, como mucho, su tiempo de red)


def test_many(cfg: dict, locs: list[dict]) -> dict[str, tuple[dict, dict | None]]:
    """Prueba cada ubicación y, si conecta, mide su espacio (se conecta: solo a mano, con «Probar» o «Probar
    todas»): ``{nombre: (prueba, espacio o None)}``. Varias, a la vez (:data:`PROBE_WORKERS`)."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
    from . import space as location_space  # noqa: PLC0415

    def one(loc: dict) -> tuple[dict, dict | None]:
        result = test(cfg, loc)
        return result, (location_space.measure(cfg, loc, checked=True) if result["ok"] else None)

    if len(locs) == 1:
        return {locs[0]["uid"]: one(locs[0])}
    with ThreadPoolExecutor(max_workers=min(PROBE_WORKERS, len(locs)) or 1, thread_name_prefix="storageweb-probe") as pool:
        return dict(zip((loc["uid"] for loc in locs), pool.map(one, locs), strict=True))


def note_probes(conn, cfg: dict, found: dict[str, tuple[dict, dict | None]]) -> None:
    """Apunta lo de :func:`probe`: la última prueba (``test_origin`` web) y el espacio de las que conectaron."""
    from . import space as location_space  # noqa: PLC0415
    note_tests(conn, {name: {**test, "test_origin": "web"} for name, (test, _space) in found.items()})
    spaces = {name: space for name, (_test, space) in found.items() if space is not None}
    if spaces:
        location_space.note(conn, cfg, spaces)


LOG_HOURS = 31 * 24                 # las horas con prueba que se guardan de cada una (la rejilla de *Ahora*: 30 días)
CHANGES_KEPT = 30                   # los cambios de conecta a falla (y vuelta) que se guardan de cada una


def note_tests(conn, found: dict[str, dict]) -> None:
    """Apunta la última prueba de cada ubicación (``{nombre: {ok, error, ms, at, test_origin}}``): la anotan el botón
    *Probar*, la tarea de monitorización y la del espacio; la enseñan la lista y la ficha sin conectarse. Con ella,
    ``log`` (cada hora con pruebas, en UTC ``AAAA-MM-DDTHH``: ``ok`` o ``bad`` si alguna falló esa hora; la rejilla
    «Las pruebas de cada día») y ``changes`` (cuándo dejó de conectar y cuándo volvió, con el error y quién probó:
    «Lo que ha pasado»)."""
    from .. import maintenance  # noqa: PLC0415 (maintenance importa, a través de offsite, este módulo)
    maintenance.change_state(conn, TESTS_KEY, lambda before: _with_tests(before or {}, found))


def _with_tests(current: dict, found: dict[str, dict]) -> dict:
    """Lo guardado de cada ubicación (``current``) con las pruebas que se acaban de hacer."""
    for uid, test in found.items():
        before = current.get(uid) or {}
        log = dict(before.get("log") or {})
        hour = str(test.get("at") or "")[:13]
        if hour and log.get(hour) != "bad":
            log[hour] = "ok" if test.get("ok") else "bad"
        changes = list(before.get("changes") or [])
        if before and "ok" in before and bool(before["ok"]) != bool(test.get("ok")):
            changes.append({"at": test.get("at"), "ok": bool(test.get("ok")), "error": test.get("error"),
                            "test_origin": test.get("test_origin")})
        current[uid] = {**test, "log": dict(sorted(log.items())[-LOG_HOURS:]), "changes": changes[-CHANGES_KEPT:]}
    return current


def last_tests(maint_state: dict) -> dict[str, dict]:
    """La última prueba de cada ubicación, de lo que guarda ``state:maintenance``; o lo que se ha visto después al
    usarla: que ahora no responde (``cut``: se ha dejado de preguntar, ``backends/gate.py``) o que ha vuelto."""
    found = dict(maint_state.get(TESTS_KEY) or {})
    for uid, gate in backends.gates().items():
        before, cut_at, back_at = found.get(uid) or {}, gate.cut_at, gate.back_at
        if cut_at:
            found[uid] = {**before, "ok": False, "error": gate.reason, "at": cut_at, "ms": None, "cut": True}
        elif back_at and before.get("ok") is False and str(before.get("at") or "") < back_at:
            found[uid] = {**before, "ok": True, "error": None, "at": back_at, "ms": None}
    return found


@alerts.source("location_tests", order=61)
def _test_alerts(ctx: alerts.Context) -> list[dict]:
    """Una ubicación cuya última prueba falló (la ficha la pone en rojo y la banda de *Almacenamiento* en naranja); las
    que están en mantenimiento no se prueban y ya tienen el suyo. De lo guardado: nunca se conecta."""
    from . import modes  # noqa: PLC0415
    tests = last_tests(ctx.maint_state or {})
    out = []
    for loc in (ctx.cfg.get("storage") or {}).get("locations", []):
        found = tests.get(loc["uid"])
        mode = modes.of(ctx.cfg, loc["uid"])
        if not found or found.get("ok") or (mode and mode.get("mode") == modes.MAINTENANCE):
            continue
        out.append(alerts.alert("warn", f"location_failing:{loc['uid']}",
                                _("«%(label)s» does not connect", label=loc.get("label") or loc["uid"]),
                                str(found.get("error") or ""), "locations", _("Open the location"),
                                f"loc-{loc['uid']}"))
    return out


def connection_error(cfg: dict, loc: dict, client=None) -> str | None:
    """Comprueba la conexión y el acceso. Devuelve el error o ``None`` si todo va bien. ``client``: uno propio
    (:func:`storageweb.core.backends.new_client`) en vez del de la caché."""
    try:
        backend = backends.backend_for(backends.connectable(cfg, loc), "", backends.staging_dir(cfg), client)
        backend.forced = True               # aunque esté cortada: es justo lo que se quiere saber
        backend.check()
    except Exception as exc:  # noqa: BLE001 (red, DNS, certificados…: se muestra tal cual)
        return getattr(exc, "detail", None) or backends.error_text(exc)
    return None
