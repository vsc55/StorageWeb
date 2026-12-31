"""El espacio de cada ubicación (Sistema → Almacenamiento): lo que dice el almacenamiento (total y libre), lo
que ocupan ahí las carpetas de StorageWeb, a qué ritmo se llena y el aviso de poco espacio.

Nunca se conecta al abrir una página: lo miden «Probar» (:func:`measure`) y la tarea diaria del espacio
(``storage_usage``, en core/overview), que además mide lo de StorageWeb (:func:`measure_own`). Se guarda con :func:`note`
en ``state:maintenance['storage_space']['locations']``, con la historia de lo usado de cada día (para el ritmo) y,
si una medida falla, la última buena. :func:`view` lo deja listo para la lista y la ficha, y el aviso del Resumen
(«Queda poco espacio») sale de lo mismo.
"""
from __future__ import annotations

import time
from datetime import date, timedelta

from ...db.types import Connection
from ...clock import local_today, now_iso, utcnow
from ...i18n import _, duration_since, format_duration, format_size
from ...settings import location_types
from .. import alerts, backends

SPACE_KEY = "storage_space"   # en state:maintenance: lo que anotan la tarea y «Probar» (discos, ubicaciones, historia)
HISTORY_DAYS = 120            # cuántos días de historia se guardan, de serie (maintenance.space_history_keep_days)
LOW_DEFAULT = 10              # se avisa con menos de este % libre (cada ubicación: ``low_space_percent``; 0 = nunca)
FILLING = 80                  # desde este % usado, la barra en ámbar («se está llenando»)
RATE_DAYS = 7                 # el ritmo, de lo medido estos días
OURS_SECONDS = 30.0           # lo que dedica la tarea a medir lo de StorageWeb en cada ubicación



def keep_days(history: list, cfg: dict) -> list:
    """Lo último de una historia de un dato por día: ``maintenance.space_history_keep_days`` días (0 = todo)."""
    days = int((cfg.get("maintenance") or {}).get("space_history_keep_days", HISTORY_DAYS))
    return history[-days:] if days else history

def low_percent(loc: dict) -> int:
    """Por debajo de qué % libre se avisa de esta ubicación (0 = no avisar)."""
    try:
        return max(0, min(99, int(loc.get("low_space_percent", LOW_DEFAULT))))
    except (TypeError, ValueError):
        return LOW_DEFAULT


# --------------------------------------------------------------------------- medir (se conecta)

def measure(cfg: dict, loc: dict, checked: bool = False) -> dict:
    """Pregunta su espacio: ``{ok, at, total, free}``, ``{ok, at, unlimited}``, ``{ok, at}`` (no lo dice) o
    ``{ok: False, at, error}``. ``checked``: ya se acaba de probar la conexión (no se repite)."""
    at = now_iso()
    try:
        backend = backends.backend_for(backends.connectable(cfg, loc), "", backends.staging_dir(cfg))
        if backend.type == "unavailable":
            return {"ok": False, "error": str(backend.message)[:200], "at": at}
        if not checked:
            backend.check()
        space = backend.measure_space("") or {}
    except Exception as exc:  # noqa: BLE001 (red, credenciales…: se anota y se enseña)
        return {"ok": False, "error": (getattr(exc, "detail", None) or backends.error_text(exc))[:200], "at": at}
    if space.get("unlimited"):
        return {"ok": True, "unlimited": True, "at": at}
    if space.get("total"):
        return {"ok": True, "total": int(space["total"]), "free": int(space["free"]), "at": at}
    return {"ok": True, "at": at}


def _size(root: dict, deadline: float) -> tuple[int, bool]:
    """Lo que ocupa una carpeta: lo que ya midieron las cuotas o, si no, recorriéndola en el tiempo que quede."""
    from .. import quota  # noqa: PLC0415 (quota importa maintenance, que llega hasta aquí)
    hit = quota.peek(root)
    if hit is not None:
        return hit
    left = deadline - time.monotonic()
    if left <= 0 or root["backend"].type == "unavailable":
        return 0, False
    try:
        return quota.measure(root["backend"], "", seconds=left)
    except Exception:  # noqa: BLE001 (sin conexión: se queda sin saber)
        return 0, False


def measure_own(conn: Connection, cfg: dict, loc: dict, seconds: float = OURS_SECONDS) -> dict:
    """Lo que ocupan ahí las carpetas de StorageWeb (se conecta: solo la tarea):
    ``{used, size_complete, folders: [{kind, name, label, used, size_complete, count, quota_mb}]}``."""
    from .. import people  # noqa: PLC0415 (people importa storage, que importa de aquí)
    from .. import storage  # noqa: PLC0415
    name = loc["uid"]
    deadline = time.monotonic() + seconds
    folders = []
    for share in cfg["storage"]["shares"]:
        if share.get("location_uid") != name:
            continue
        root = storage.share_root(cfg, share)
        used, size_complete = _size(root, deadline)
        folders.append({"kind": "share", "uid": share["uid"], "label": share.get("label") or share["address"],
                        "used": used, "size_complete": size_complete, "quota_mb": int(share.get("quota_mb") or 0)})
    if cfg["storage"].get("home_location") == name:
        used, size_complete, count = 0, True, 0
        for user in people.list_all(conn, enabled=True):
            root = storage.make_root(cfg, storage.HOME, user["username"], name, storage.home_path_for(user, cfg),
                                     key=storage.HOME)
            size, done = _size(root, deadline)
            used, size_complete, count = used + size, size_complete and done, count + 1
        folders.append({"kind": "home", "label": str(_("Personal folders")), "used": used, "size_complete": size_complete,
                        "count": count})
    maint = cfg.get("maintenance") or {}
    if maint.get("offsite_location") == name:
        backend = backends.backend_for(backends.connectable(cfg, loc), maint.get("offsite_path") or "", backends.staging_dir(cfg))
        used, size_complete = _size({"backend": backend, "quota_key": f"offsite:{name}"}, deadline)
        folders.append({"kind": "offsite", "label": str(_("Copy of the backups outside the server")), "used": used,
                        "size_complete": size_complete})
    return {"used": sum(f["used"] for f in folders), "size_complete": all(f["size_complete"] for f in folders),
            "folders": folders}


# --------------------------------------------------------------------------- guardar y leer (sin conectarse)

def last(maint_state: dict) -> dict[str, dict]:
    """Lo último anotado de cada ubicación, de lo que guarda ``state:maintenance``."""
    return (maint_state.get(SPACE_KEY) or {}).get("locations") or {}


def note(conn: Connection, cfg: dict, found: dict[str, dict]) -> None:
    """Anota lo medido de cada ubicación (``{nombre: lo de measure, con «ours» si se midió}``): lo usado de hoy va a
    su historia; si la medida falla se guarda la última buena (``last_good``), y lo de StorageWeb se conserva hasta
    la próxima vez que se mida. Las ubicaciones que ya no existen se olvidan."""
    from .. import maintenance  # noqa: PLC0415 (maintenance importa, a través de offsite, locations)
    maintenance.change_state(conn, SPACE_KEY, lambda before: _with_measures(before or {}, cfg, found))


def _with_measures(state: dict, cfg: dict, found: dict[str, dict]) -> dict:
    """Lo guardado (``state``) con lo que se acaba de medir."""
    known = dict(state.get("locations") or {})
    today = local_today(cfg).isoformat()
    for name, got in found.items():
        old = known.get(name) or {}
        new = dict(got)
        history = list(old.get("history") or [])
        if got.get("ok") and got.get("total"):     # la de hoy sustituye a la de antes del mismo día
            history = [h for h in history if h.get("date") != today]
            day = {"date": today, "used": got["total"] - got["free"]}
            if (got.get("ours") or {}).get("used") is not None:     # lo de StorageWeb, si se midió hoy
                day["ours"] = int(got["ours"]["used"])
            history.append(day)
        elif not got.get("ok"):
            good = old.get("last_good") or ({k: old[k] for k in ("total", "free", "at")} if old.get("total") else None)
            if good:
                new["last_good"] = good
        if "ours" not in new and old.get("ours"):
            new["ours"] = old["ours"]
        new["history"] = keep_days(history, cfg)
        known[name] = new
    names = {loc["uid"] for loc in cfg["storage"].get("locations", [])}
    return {**state, "locations": {k: v for k, v in known.items() if k in names}}


def rate(history: list[dict], days: int = RATE_DAYS) -> float | None:
    """Cuánto crece lo usado al día (bytes), de lo medido los últimos ``days`` días; ``None`` sin dos días medidos."""
    if len(history) < 2:
        return None
    last_day = date.fromisoformat(history[-1]["date"])
    window = [h for h in history if (last_day - date.fromisoformat(h["date"])).days <= days]
    first = window[0] if len(window) >= 2 else history[-2]
    span = (last_day - date.fromisoformat(first["date"])).days
    return (history[-1]["used"] - first["used"]) / span if span > 0 else None


def _ago(at: str | None) -> str:
    return duration_since(at)


def view(loc: dict, got: dict | None) -> dict:
    """Lo que enseñan la lista y la ficha. ``state``:

    - ``ok``: ``total``, ``free``, ``used``, ``percent`` (usado), ``free_percent``, ``tone`` (ok | warn llenándose | bad poco sitio),
      las partes de la barra (``ours_percent``, ``others_percent``), ``rate`` y ``days_left`` si se sabe el ritmo;
    - ``unlimited`` (S3, Azure); ``not_told`` (el tipo no lo dice: FTP); ``silent`` (el servidor no lo dijo);
    - ``never`` (sin medir); ``failed`` (``error`` y, si la hubo, la medida buena de antes en ``previous``).

    Siempre: ``threshold`` (el % del aviso), ``ago`` (cuánto hace que se midió) y ``ours`` si se midió lo de
    StorageWeb."""
    schema = location_types.get(loc.get("type", ""))
    kind = schema.space if schema else ""
    got = got or {}
    ours = got.get("ours") if (got.get("ours") or {}).get("folders") else None     # sin carpetas ahí: nada que contar
    out = {"threshold": low_percent(loc), "ago": _ago(got.get("at")), "at": got.get("at"), "ours": ours}
    if not got:
        out["state"] = "unlimited" if kind == "unlimited" else "never" if kind == "volume" else "not_told"
    elif not got.get("ok"):
        out.update(state="failed", error=got.get("error") or "", previous=got.get("last_good"))
        if out["previous"]:
            out["previous"] = {**out["previous"], "ago": _ago(out["previous"].get("at"))}
    elif got.get("unlimited"):
        out["state"] = "unlimited"
    elif not got.get("total"):
        out["state"] = "silent" if kind == "volume" else "not_told"
    else:
        total, free = int(got["total"]), min(int(got["free"]), int(got["total"]))
        used = total - free
        percent = round(used * 100 / total)
        free_percent = free * 100 / total
        low = out["threshold"] > 0 and free_percent < out["threshold"]
        ours_used = min(int((ours or {}).get("used") or 0), used)
        out.update(state="ok", total=total, free=free, used=used, percent=percent, free_percent=round(free_percent),
                   tone="bad" if low else "warn" if percent >= FILLING else "ok",
                   ours_percent=round(ours_used * 100 / total, 1), others_percent=round((used - ours_used) * 100 / total, 1),
                   others=used - ours_used)
        per_day = rate(got.get("history") or [])
        if per_day is not None:
            out["rate"] = per_day
            out["days_left"] = int(free / per_day) if per_day > 0 else None
            if out["days_left"] is not None:
                out["full_in"] = format_duration(max(out["days_left"], 1) * 86400)
                out["full_on"] = (utcnow().date() + timedelta(days=out["days_left"])).isoformat()
    return out


def summary(cfg: dict, maint_state: dict) -> dict:
    """Para la placa de la lista: cuántas tienen poco espacio y lo libre de las que lo dicen."""
    found = last(maint_state)
    views = [view(loc, found.get(loc["uid"])) for loc in cfg["storage"].get("locations", [])]
    told = [v for v in views if v["state"] == "ok"]
    return {"low_space_count": sum(1 for v in told if v["tone"] == "bad"), "told_count": len(told),
            "space_free": sum(v["free"] for v in told)}


# --------------------------------------------------------------------------- el aviso del Resumen

@alerts.source("location_space", order=64)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Un aviso por ubicación con poco espacio, con lo último que se midió: aquí no se conecta a ninguna. Las que
    están en mantenimiento no avisan."""
    found = last(ctx.maint_state)
    out = []
    from . import modes  # noqa: PLC0415
    for loc in ctx.cfg["storage"].get("locations", []):
        if (modes.of(ctx.cfg, loc["uid"]) or {}).get("mode") == modes.MAINTENANCE:
            continue
        space = view(loc, found.get(loc["uid"]))
        if space["state"] != "ok" or space["tone"] != "bad":
            continue
        label = loc.get("label") or loc["uid"]
        detail = _("%(free)s free of %(total)s (%(percent)s%%).", free=format_size(space["free"]),
                   total=format_size(space["total"]), percent=space["free_percent"])
        if space.get("days_left") is not None:
            detail += " " + _("At the pace of the last days (%(rate)s a day) it would be full in about %(time)s.",
                              rate=format_size(int(space["rate"])), time=space["full_in"])
        out.append(alerts.alert("warn", f"location_space:{loc['uid']}",
                                _("Little space left in «%(label)s»", label=label), detail,
                                "locations", _("Open the location"), f"loc-{loc['uid']}"))
    return out
