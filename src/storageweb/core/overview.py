"""Lo que enseña el Resumen de la administración y no tiene otra página: el espacio de los discos del servidor y de las
ubicaciones con cómo crece y las cuotas más llenas (la actividad por días, en ``trends.py``; qué ocupa el disco del
servidor, en ``disk_usage.py``).

Al pedir la página nada recorre carpetas ni conecta con una ubicación remota: los discos del servidor se miran al
momento (``server_folders.usage_of``, inmediato), y lo remoto y la historia los anota la tarea ``storage_usage`` una vez
al día (en ``state:maintenance``). Las cuotas salen de lo ya medido (``quota.levels``).
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path

from ..db.types import Connection, DatabaseError
from ..clock import local_today, now_iso
from ..i18n import N_, _, _l, format_size
from ..settings import location_types, server_paths
from . import alerts, disk_usage, maintenance, quota, server_folders
from .diagnostics import home_base
from .locations import modes as location_modes, space as location_space

VIEWS = ("zones", "pending", "trends", "space", "security", "features")
DEFAULT_VIEW = "zones"
SPACE_KEY = location_space.SPACE_KEY  # en state:maintenance: lo que anotó la tarea (discos, ubicaciones, historia)
HISTORY_DAYS = location_space.HISTORY_DAYS  # cuántos días de historia del espacio se guardan
SPACE_LAYOUTS = ("list", "forecast", "usage")   # cómo se enseña Espacio: dónde se guarda, cuánto queda o qué lo ocupa
PAST_DAYS, AHEAD_DAYS = 30, 180       # lo que enseña la gráfica de «Cuánto queda»: hacia atrás y, como mucho, hacia delante
LONG_DAYS = 365                       # a más días vista que estos, «más de un año»: no se dice cuántos


# --------------------------------------------------------------------------- el espacio

def _local_paths(cfg: dict) -> list[tuple[str, str]]:
    """Las carpetas del disco del servidor que usa StorageWeb: (ruta, para qué). Las de red no: no son de este disco, y
    mirarlas podría tardar."""
    out = [(cfg.get("data_dir") or "", _("StorageWeb data"))]
    storage_cfg = cfg["storage"]
    if not storage_cfg.get("home_location"):
        out.append((str(home_base(storage_cfg.get("home_template", "")) or ""), _("Personal folders")))
    out += [(s["path"], s.get("label") or s["address"]) for s in storage_cfg.get("shares", []) if not s.get("location_uid")]
    return [(p, what) for p, what in out if p and not server_paths.is_network_path(p)]


def local_disks(cfg: dict, memo: dict | None = None) -> list[dict]:
    """Cada disco del servidor que usa StorageWeb (uno por dispositivo), con lo que tiene y cuánto le queda, del más
    lleno al menos. ``memo``: lo ya calculado en esta petición (la página y el aviso de poco espacio)."""
    if memo is not None and "local_disks" in memo:
        return memo["local_disks"]
    found: dict[object, dict] = {}
    for raw, what in _local_paths(cfg):
        path = Path(raw)
        while not path.exists() and path.parent != path:   # una carpeta que aún no existe: su disco
            path = path.parent
        try:
            dev = os.stat(path).st_dev
            usage = server_folders.usage_of(path) if dev not in found else None
        except OSError:
            continue
        if usage is not None:           # el espacio y el punto de montaje, una vez por disco
            found[dev] = {"mount": server_folders.mount_of(str(path.resolve())), "total": usage.total, "used": usage.used,
                          "free": usage.free, "uses": []}
        disk = found[dev]
        if what not in disk["uses"]:
            disk["uses"].append(what)
    out = []
    for disk in found.values():
        disk["percent"] = round(disk["used"] * 100 / disk["total"]) if disk["total"] else 0
        disk["tone"] = "warn" if disk["percent"] >= server_folders.FULL_PERCENT else "ok"
        out.append(disk)
    out.sort(key=lambda d: -d["percent"])
    if memo is not None:
        memo["local_disks"] = out
    return out


@alerts.source("server_disk_space", order=64)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Queda poco espacio en un disco de este servidor (:data:`server_folders.FULL_PERCENT` usado): con él lleno no se
    puede subir nada ni, si es el de los datos, guardar nada en la base de datos. Lleva al disco del servidor en *Almacenamiento*, que lo dice
    igual (``server_folders.disk``), o a *Información* si en el lleno no hay ninguna carpeta en uso (solo los datos de
    StorageWeb) y allí no sale."""
    if not ctx.cfg.get("database") or "storage" not in ctx.cfg:
        return []
    full = [d for d in local_disks(ctx.cfg, ctx.memo) if d["percent"] >= server_folders.FULL_PERCENT]
    if not full:
        return []
    detail = " · ".join(_("%(disk)s: %(free)s free of %(total)s (%(uses)s)", disk=d["mount"], free=format_size(d["free"]),
                          total=format_size(d["total"]), uses=", ".join(d["uses"][:3]) + ("…" if len(d["uses"]) > 3 else ""))
                        for d in full)
    try:
        with ctx.database() as conn:
            listed = {d["name"] for d in server_folders.overview_once(ctx.memo, conn, ctx.cfg)["disks"]}
    except DatabaseError:
        listed = set()
    there = any(server_folders.disk_name(d["mount"]) in listed for d in full)
    return [alerts.alert("warn", "server_disk_space", _("Little space left on the server disk"), detail,
                         "locations" if there else "about", _("See it"), "loc-server" if there else "")]


def grown_in(history: list[dict], days: int = 7) -> int | None:
    """Cuánto ha crecido lo usado en los discos del servidor en ``days`` días (``None`` sin historia bastante)."""
    if len(history) < 2:
        return None
    last = history[-1]
    target = (datetime.fromisoformat(last["date"]) - timedelta(days=days)).date().isoformat()
    older = [h for h in history if h["date"] <= target] or history[:1]
    return last["used"] - older[-1]["used"]


def growth(history: list[dict]) -> dict | None:
    """Cómo ha crecido lo usado en los discos del servidor (lo que anota la tarea cada día), para su línea (``points``, en un
    dibujo de 100 × 100): de ``low`` a ``high``, no desde cero, para que se vea cambiar; ``days``: cada día con su hueco
    (``x``, ``width``) para decir lo suyo. ``None`` con menos de dos días."""
    if len(history) < 2:
        return None
    first = date.fromisoformat(history[0]["date"])
    span = max((date.fromisoformat(history[-1]["date"]) - first).days, 1)
    low, high = min(h["used"] for h in history), max(h["used"] for h in history)
    spots = [((date.fromisoformat(h["date"]) - first).days * 100 / span,
              96 - (h["used"] - low) * 92 / (high - low) if high > low else 50) for h in history]
    edges = [0.0, *((a[0] + b[0]) / 2 for a, b in zip(spots, spots[1:], strict=False)), 100.0]
    return {"points": " ".join(f"{x:.1f},{y:.1f}" for x, y in spots), "low": low, "high": high, "span": span,
            "first": history[0]["date"], "last": history[-1]["date"],
            "days": [{"date": h["date"], "used": h["used"], "x": f"{left:.2f}", "width": f"{right - left:.2f}"}
                     for h, left, right in zip(history, edges, edges[1:], strict=False)]}


def forecast(history: list[dict], free: int) -> dict | None:
    """Cuánto queda en los discos del servidor si lo usado sigue creciendo como estos días (``location_space.rate``):
    ``per_day``, ``days_left`` y ``full_on`` (el día; ``None`` si no crece) y su dibujo de 100 × 100: lo de los últimos
    :data:`PAST_DAYS` días (``points`` y cada día con su hueco: ``days``), lo que vendría (``ahead``: hasta llenarse o
    :data:`AHEAD_DAYS` días), la línea de lo que cabe (``capacity``, ``capacity_y``) y las fechas de abajo (``marks``).
    ``None`` con menos de dos días."""
    per_day = location_space.rate(history)
    if per_day is None:
        return None
    past = history[-PAST_DAYS:]
    first, last = date.fromisoformat(past[0]["date"]), date.fromisoformat(past[-1]["date"])
    used, capacity = past[-1]["used"], past[-1]["used"] + free
    days_left = int(free / per_day) if per_day > 0 else None
    ahead = 0 if days_left is None else min(max(days_left, 1), AHEAD_DAYS)
    span = max((last - first).days + ahead, 1)
    low = min(h["used"] for h in past)
    low -= (capacity - low) * 0.06                               # algo de aire debajo de la línea
    scale = max(capacity - low, 1)

    def spot(day: int, size: float) -> tuple[float, float]:
        return day * 100 / span, 96 - (size - low) * 92 / scale
    spots = [spot((date.fromisoformat(h["date"]) - first).days, h["used"]) for h in past]
    edges = [0.0, *((a[0] + b[0]) / 2 for a, b in zip(spots, spots[1:], strict=False)), spots[-1][0]]
    end = last + timedelta(days=ahead)
    today = spots[-1][0]
    marks = [{"date": first.isoformat(), "x": "0%", "anchor": "start"}] if today > 12 else []
    if today < 88:
        marks += [{"date": last.isoformat(), "x": f"{today:.1f}%", "anchor": "middle" if today > 4 else "start", "today": True},
                  {"date": end.isoformat(), "x": "100%", "anchor": "end"}]
    else:
        marks.append({"date": last.isoformat(), "x": "100%", "anchor": "end", "today": True})
    projected = spot((last - first).days + ahead, min(used + per_day * ahead, capacity) if ahead else used)
    return {"per_day": per_day, "days_left": days_left, "used": used, "capacity": capacity,
            "full_on": (last + timedelta(days=days_left)).isoformat() if days_left is not None and days_left <= LONG_DAYS else None,
            "points": " ".join(f"{x:.2f},{y:.2f}" for x, y in spots), "today_x": f"{today:.2f}", "first_x": f"{spots[0][0]:.2f}",
            "ahead": f"{today:.2f},{spots[-1][1]:.2f} {projected[0]:.2f},{projected[1]:.2f}" if ahead else "",
            "capacity_y": f"{spot(0, capacity)[1]:.2f}", "marks": marks,
            "days": [{"date": h["date"], "used": h["used"], "x": f"{left:.2f}", "width": f"{right - left:.2f}"}
                     for h, left, right in zip(past, edges, edges[1:], strict=False)]}


def _places(cfg: dict, disks: list[dict], sample: dict) -> list[dict]:
    """Dónde se guarda: cada disco del servidor y cada ubicación (``uid``, vacío en un disco), con ``label``, ``where``, ``icon``, ``uses``, su
    espacio (``space``: ``location_space.view``) y ``tone``: ``warn`` si le queda poco, ``bad`` si no respondió."""
    from . import locations as location_core  # noqa: PLC0415 (locations importa storage, que importa de aquí)
    out = [{"uid": "", "label": _("Server disk"), "where": d["mount"], "icon": "server", "uses": d["uses"], "tone": d["tone"],
            "space": {"state": "ok", **{key: d[key] for key in ("total", "free", "used", "percent")}}} for d in disks]
    for loc in cfg["storage"].get("locations", []):
        got = (sample.get("locations") or {}).get(loc["uid"])
        view, schema = location_space.view(loc, got), location_types.get(loc.get("type", ""))
        out.append({"uid": loc["uid"], "label": loc.get("label") or loc["uid"], "where": location_core.describe(loc),
                    "icon": schema.icon if schema else "nas", "uses": location_core.use_labels(cfg, loc["uid"]), "space": view,
                    "tone": "bad" if view["state"] == "failed" else "warn" if view.get("tone") == "bad" else "ok"})
    return out


def space(conn: Connection, cfg: dict, maint_state: dict, memo: dict | None = None) -> dict:
    """La vista Espacio: dónde se guarda (``places``: los discos del servidor, al momento, y cada ubicación, lo último que anotó la
    tarea), cuánto crece lo usado (``grew`` en 7 días, ``growth``) y cuánto queda (``forecast``), lo que midió la tarea en el disco del
    servidor (``noted``: ``disk_usage.measure``) y las cuotas de más llena a menos."""
    sample = maint_state.get(SPACE_KEY) or {}
    disks = local_disks(cfg, memo)
    history = sample.get("history") or []
    free, total = sum(d["free"] for d in disks), sum(d["total"] for d in disks)
    return {"disks": disks, "free": free, "total": total, "tone": "warn" if any(d["tone"] == "warn" for d in disks) else "ok",
            "places": _places(cfg, disks, sample), "measured_at": sample.get("at"), "grew": grown_in(history), "growth": growth(history),
            "forecast": forecast(history, free), "noted": sample.get(disk_usage.SERVER_KEY), "quotas": quota.levels(conn, cfg, memo)}


@maintenance.task("storage_usage", minutes=1440, order=63, icon="package", topic="monitoring", details_page="overview",
                  label=_l("Storage space"),
                  hint=_l("Notes once a day how much space is left on the server's disks and in each storage "
                          "location, for the Overview: how full they are, how fast they fill up and what takes the disk "
                          "of the server; and the size of the database, for Maintenance."))
def _sample(conn: Connection, cfg: dict, run) -> None:
    """La tarea *Espacio del almacenamiento*: mide los discos y las ubicaciones y guarda el punto de hoy de su
    historia (el de una segunda medida del día lo sustituye). A una ubicación en mantenimiento no se conecta:
    conserva lo último."""
    disks = local_disks(cfg)
    locations = cfg["storage"].get("locations", [])
    run.total = len(locations)
    found = {}
    for loc in locations:
        run.step(loc.get("label") or loc["uid"], done=0)
        if (location_modes.of(cfg, loc["uid"]) or {}).get("mode") == location_modes.MAINTENANCE:
            run.step(None)               # en mantenimiento: ni se conecta; se queda lo último medido
            continue
        found[loc["uid"]] = location_space.measure(cfg, loc)
        if found[loc["uid"]]["ok"]:     # y lo que ocupan ahí las carpetas de StorageWeb (con un tiempo acotado)
            found[loc["uid"]]["ours"] = location_space.measure_own(conn, cfg, loc)
        run.step(None)
    server = disk_usage.measure(conn, cfg)      # recorre las carpetas del disco: antes de escribir nada
    today = {"date": local_today(cfg).isoformat(), "used": sum(d["used"] for d in disks)}

    def with_today(before: dict | None) -> dict:
        history = [*(h for h in (before or {}).get("history") or [] if h.get("date") != today["date"]), today]
        return {**(before or {}), "at": now_iso(), "history": location_space.keep_days(history, cfg),
                disk_usage.SERVER_KEY: server}
    maintenance.change_state(conn, SPACE_KEY, with_today)
    location_space.note(conn, cfg, found)    # cada ubicación, con su historia y lo último bueno
    from . import database  # noqa: PLC0415 (lo que ocupa hoy la base de datos: «Cómo ha crecido», en Mantenimiento)
    database.note_size(conn, cfg)
    if found:            # también es una prueba de cada ubicación (Almacenamiento externo la enseña)
        from . import locations as location_core  # noqa: PLC0415 (locations importa storage, que importa de aquí)
        location_core.note_tests(conn, {name: {"ok": bool(got.get("ok")), "error": got.get("error"), "ms": None,
                                               "at": now_iso(), "test_origin": "task"} for name, got in found.items()})
    failing = sum(1 for got in found.values() if not got.get("ok"))
    run.figure("disks", len(disks), N_("server disks"))
    if locations:
        run.figure("locations", len(locations) - failing, N_("locations answered"))
    if failing:
        run.figure("failing", failing, N_("locations did not answer"), "warn")
