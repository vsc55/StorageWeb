"""Cómo está ahora cada ubicación (Sistema → Almacenamiento): activa, **solo lectura** (se ve y se descarga,
no se escribe: para migrar o copiar sin cambios) o **en mantenimiento** (sus carpetas no se abren y StorageWeb no se
conecta a ella para nada), con un mensaje para la gente y, si se quiere, la hora en que vuelve sola.

No es configuración: se guarda aparte (``settings.store.LOCATION_MODES``) y vale también para las ubicaciones de
config.json o del entorno. Llega a los ajustes efectivos como ``cfg["location_modes"]`` (``RuntimeSettings.current``)
y lo aplica ``storage.make_root``: en mantenimiento, un :class:`~.backends.PausedBackend`; en solo lectura, la raíz
``read_only``. Pasada la hora de vuelta (``until``) cuenta como activa sin que nadie toque nada.
"""
from __future__ import annotations

from datetime import datetime, timezone
from sqlite3 import Connection

from ...clock import now_iso, utcnow, zone_of
from ...i18n import _, _l, format_datetime
from ...settings import store
from ...settings.errors import UserError
from .. import alerts

ACTIVE, READ_ONLY, MAINTENANCE = "active", "read_only", "maintenance"
MODES = (ACTIVE, READ_ONLY, MAINTENANCE)
LABELS = {ACTIVE: _l("In service"), READ_ONLY: _l("Read only"), MAINTENANCE: _l("Under maintenance")}
MAX_MESSAGE = 300


class ModeError(UserError):
    pass


def _expired(entry: dict) -> bool:
    until = entry.get("until")
    return bool(until) and until <= now_iso()


def of(cfg: dict, uid: str) -> dict | None:
    """El estado en vigor de una ubicación (``{mode, message, until, set_at, set_by, set_by_id}``) o ``None`` si está activa."""
    entry = (cfg.get("location_modes") or {}).get(uid)
    if not entry or entry.get("mode") not in (READ_ONLY, MAINTENANCE) or _expired(entry):
        return None
    return entry


def text(entry: dict, label: str) -> str:
    """Lo que ve la gente: «NAS está en mantenimiento: Cambio de discos. Vuelve hacia el 3/12/26, 18:00.»"""
    head = (_("«%(label)s» is under maintenance", label=label) if entry["mode"] == MAINTENANCE
            else _("«%(label)s» is read only for now", label=label))
    out = head + (f": {entry['message']}" if entry.get("message") else "") + "."
    if entry.get("until"):
        out += " " + _("Back around %(time)s.", time=format_datetime(entry["until"]))
    return out


def parse_until(value: str, cfg: dict) -> str | None:
    """La hora de vuelta del formulario (``datetime-local``, en la zona horaria de StorageWeb) en UTC; vacía = sin hora."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        local = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ModeError(_("The return time is not valid.")) from exc
    if local.tzinfo is None:
        local = local.replace(tzinfo=zone_of(cfg))
    when = local.astimezone(timezone.utc).replace(microsecond=0)
    if when <= utcnow():
        raise ModeError(_("The return time has already passed."))
    return when.isoformat()


def set_mode(conn: Connection, cfg: dict, uid: str, mode: str, message: str = "", until: str | None = None,
             by: str | None = None, by_id: int | None = None) -> dict | None:
    """Cambia el estado de una ubicación (``active`` lo quita). Devuelve el nuevo (``None``: activa). Quién lo puso se
    guarda por su nombre de entonces (``set_by``) y por su cuenta (``set_by_id``), con la que core/people da su nombre de
    ahora."""
    if mode not in MODES:
        raise ModeError(_("Unknown state: %(mode)s", mode=mode))
    uids = {loc["uid"] for loc in cfg["storage"].get("locations", [])}
    if uid not in uids:
        raise ModeError(_("The storage location %(name)s does not exist.", name=uid))
    # Lo que ya no vale (vencido o de ubicaciones que ya no existen) se va de paso
    modes = {k: v for k, v in store.read_location_modes(conn).items() if k in uids and not _expired(v)}
    entry = None
    if mode == ACTIVE:
        modes.pop(uid, None)
    else:
        entry = {"mode": mode, "message": " ".join(str(message or "").split())[:MAX_MESSAGE], "until": until,
                 "set_at": now_iso(), "set_by": by, "set_by_id": by_id}
        modes[uid] = entry
    store.put_location_modes(conn, modes, by)
    return entry


def views(cfg: dict) -> dict[str, dict]:
    """Para la lista y la ficha: el estado en vigor de cada ubicación que no está activa, con su texto y etiqueta."""
    out = {}
    for loc in cfg["storage"].get("locations", []):
        entry = of(cfg, loc["uid"])
        if entry:
            out[loc["uid"]] = {**entry, "label": str(LABELS[entry["mode"]]),
                                "text": text(entry, loc.get("label") or loc["uid"])}
    return out


@alerts.source("location_modes", order=63)
def _alerts(ctx: alerts.Context) -> list[dict]:
    out = []
    for loc in ctx.cfg["storage"].get("locations", []):
        entry = of(ctx.cfg, loc["uid"])
        if not entry:
            continue
        label = loc.get("label") or loc["uid"]
        title = (_("«%(label)s» is under maintenance", label=label) if entry["mode"] == MAINTENANCE
                 else _("«%(label)s» is read only for now", label=label))
        detail = _("Since %(time)s.", time=format_datetime(entry["set_at"])) if entry.get("set_at") else ""
        if entry.get("message"):
            detail = f"{entry['message']}. {detail}".strip()
        if entry.get("until"):
            detail += " " + _("Back around %(time)s.", time=format_datetime(entry["until"]))
        out.append(alerts.alert("info", f"location_mode_{loc['uid']}", title, detail.strip(), "locations",
                                _("Open the location"), f"loc-{loc['uid']}", mark=True))
    return out
