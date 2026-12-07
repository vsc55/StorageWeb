"""Lo que enseña el Resumen de la administración y no tiene otra página: la actividad por días (de la auditoría), el
espacio de los discos del servidor y de las ubicaciones con cómo crece, las cuotas más llenas y lo último que ha
pasado contado en frases.

Al pedir la página nada recorre carpetas ni conecta con una ubicación remota: los discos del servidor se miran al
momento (``shutil.disk_usage``, inmediato), y lo remoto y la historia los anota la tarea ``storage_usage`` una vez
al día (en ``maintenance_state``). Las cuotas salen de lo ya medido (``quota.peek``).
"""
from __future__ import annotations

import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlite3 import Connection

from ..clock import iso_ago, now_iso, utcnow, zone_of
from ..i18n import N_, _, _l
from . import audit, maintenance, quota
from .locations import modes as location_modes, space as location_space

VIEWS = ("zones", "pending", "trends", "space", "security")
DEFAULT_VIEW = "zones"
PERIODS = (7, 30)                   # días de la vista Tendencias
STATE_KEY = location_space.STATE_KEY  # en maintenance_state: lo que anotó la tarea (discos, ubicaciones, historia)
HISTORY_DAYS = location_space.HISTORY_DAYS  # cuántos días de historia del espacio se guardan
FILE_ACTIONS = ("upload", "copy", "download", "delete", "rename", "move", "mkdir", "edit")
WARN_PERCENT = 90                   # un disco o una cuota a partir de aquí se pinta como aviso


# --------------------------------------------------------------------------- la actividad por días

def tz_offset(cfg: dict) -> str:
    """El desfase de la zona horaria de StorageWeb ahora, para ``date(ts, ?)`` de SQLite (``+60 minutes``)."""
    delta = utcnow().astimezone(zone_of(cfg)).utcoffset() or timedelta(0)
    return f"{int(delta.total_seconds() // 60):+d} minutes"


def local_days(cfg: dict, days: int) -> list[str]:
    today = utcnow().astimezone(zone_of(cfg)).date()
    return [(today - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]


def sparkline(values: list[int], width: int = 120, height: int = 32) -> str:
    """Los puntos de una línea pequeña (``<polyline points>``), de izquierda a derecha, con 2 px de margen."""
    if not values:
        return ""
    top, low = max(values), min(values)
    span = (top - low) or 1
    step = width / max(len(values) - 1, 1)
    return " ".join(f"{i * step:.1f},{height - 2 - (v - low) * (height - 4) / span:.1f}" for i, v in enumerate(values))


def bars(values: list[int]) -> list[int]:
    """La altura de cada barra en tanto por ciento del día con más (0 si no hubo nada)."""
    top = max(values or [0])
    return [round(v * 100 / top) if top else 0 for v in values]


_BYTES = re.compile(r"(?:^|:)(\d+)(?=$|:)")


def _uploaded_bytes(detail: str | None) -> int:
    found = _BYTES.search(detail or "")
    return int(found.group(1)) if found else 0


def trends(conn: Connection, cfg: dict, days: int = 7) -> dict:
    """La actividad de los últimos ``days`` días, día a día y en la zona horaria de StorageWeb: entradas, subidas
    (y lo que ocupaban), descargas y entradas fallidas; quién más trabaja con archivos y la comparación con el
    periodo anterior."""
    off, labels = tz_offset(cfg), local_days(cfg, days)
    since = f"{labels[0]}T00:00:00"
    first = datetime.fromisoformat(since).replace(tzinfo=zone_of(cfg)).astimezone(timezone.utc).isoformat()
    actions = ("login", "upload", "download", "login_failed", "mfa_failed")
    per_day = {a: dict.fromkeys(labels, 0) for a in actions}
    for row in audit.per_day(conn, off, first, actions):
        if row["d"] in per_day[row["action"]]:
            per_day[row["action"]][row["d"]] = row["n"]
    uploaded = dict.fromkeys(labels, 0)
    for row in audit.details_per_day(conn, off, first, "upload"):
        if row["d"] in uploaded:
            uploaded[row["d"]] += _uploaded_bytes(row["detail"])
    failed = [per_day["login_failed"][d] + per_day["mfa_failed"][d] for d in labels]
    logins = [per_day["login"][d] for d in labels]
    uploads = [per_day["upload"][d] for d in labels]
    sizes = [uploaded[d] for d in labels]
    before = iso_ago(days=days * 2)
    previous = audit.count_between(conn, "login", before, first)
    people = audit.people_since(conn, "login", first)
    top = [{"username": r["username"], "count": r["n"]} for r in audit.busiest_people(conn, first, FILE_ACTIONS, 5)]
    most = max((t["count"] for t in top), default=0)
    for row in top:
        row["percent"] = round(row["count"] * 100 / most) if most else 0
    busiest = max(range(len(labels)), key=lambda i: uploads[i]) if any(uploads) else None
    total_logins = sum(logins)
    return {
        "days": days, "labels": labels,
        "logins": {"total": total_logins, "points": sparkline(logins), "people": people,
                   "change": round((total_logins - previous) * 100 / previous) if previous else None},
        "uploads": {"total": sum(uploads), "bytes": sum(sizes), "points": sparkline(sizes or uploads),
                    "bars": bars(uploads), "values": uploads,
                    "busiest": labels[busiest] if busiest is not None else None},
        "downloads": {"total": sum(per_day["download"][d] for d in labels)},
        "failed": {"total": sum(failed), "points": sparkline(failed), "worst": max(failed or [0])},
        "top": top,
    }


# --------------------------------------------------------------------------- el espacio

def _mount(path: Path) -> str:
    """El punto de montaje (o la unidad, en Windows) donde está ``path``."""
    current = path
    while not os.path.ismount(current) and current.parent != current:
        current = current.parent
    return str(current)


def _local_paths(cfg: dict) -> list[tuple[str, str]]:
    """Las carpetas del disco del servidor que usa StorageWeb: (ruta, para qué)."""
    out = [(cfg.get("data_dir") or "", _("StorageWeb data"))]
    storage_cfg = cfg["storage"]
    if not storage_cfg.get("home_location"):
        base = storage_cfg.get("home_template", "").split("{", 1)[0]
        out.append((base, _("Personal folders")))
    out += [(s["path"], s.get("label") or s["name"]) for s in storage_cfg.get("shares", []) if not s.get("location")]
    return [(p, what) for p, what in out if p]


def local_disks(cfg: dict) -> list[dict]:
    """Cada disco del servidor que usa StorageWeb (uno por dispositivo), con lo que tiene y cuánto le queda."""
    found: dict[object, dict] = {}
    for raw, what in _local_paths(cfg):
        path = Path(raw)
        while not path.exists() and path.parent != path:   # una carpeta que aún no existe: su disco
            path = path.parent
        try:
            dev = os.stat(path).st_dev
            usage = shutil.disk_usage(path)
        except OSError:
            continue
        disk = found.setdefault(dev, {"mount": _mount(path.resolve()), "total": usage.total, "used": usage.used,
                                      "free": usage.free, "uses": []})
        if what not in disk["uses"]:
            disk["uses"].append(what)
    out = []
    for disk in found.values():
        disk["percent"] = round(disk["used"] * 100 / disk["total"]) if disk["total"] else 0
        disk["level"] = "warn" if disk["percent"] >= WARN_PERCENT else "ok"
        out.append(disk)
    return sorted(out, key=lambda d: -d["percent"])


def growth(history: list[dict], days: int = 7) -> int | None:
    """Cuánto ha crecido lo usado en los discos del servidor en ``days`` días (``None`` sin historia bastante)."""
    if len(history) < 2:
        return None
    last = history[-1]
    target = (datetime.fromisoformat(last["date"]) - timedelta(days=days)).date().isoformat()
    older = [h for h in history if h["date"] <= target] or history[:1]
    return last["used"] - older[-1]["used"]


def space(conn: Connection, cfg: dict, state: dict) -> dict:
    """La vista Espacio: los discos del servidor (al momento), cada ubicación (lo último que anotó la tarea), cuánto
    crece lo usado y las cuotas de más llena a menos."""
    sample = state.get(STATE_KEY) or {}
    disks = local_disks(cfg)
    history = sample.get("history") or []
    grew = growth(history)
    free = sum(d["free"] for d in disks)
    per_day = (grew / 7) if grew and grew > 0 else None
    locations = []
    from . import locations as location_core  # noqa: PLC0415 (locations importa storage, que importa de aquí)
    for loc in cfg["storage"].get("locations", []):
        got = (sample.get("locations") or {}).get(loc["uid"]) or {}
        row = {"uid": loc["uid"], "label": loc.get("label") or loc["uid"], "type": loc.get("type", ""),
               "where": location_core.describe(loc), "uses": location_core.users_of(cfg, loc["uid"]),
               "measured": sample.get("at"), **got}
        if row.get("total"):
            row["used"] = row["total"] - row["free"]
            row["percent"] = round(row["used"] * 100 / row["total"])
            row["level"] = "warn" if row["percent"] >= WARN_PERCENT else "ok"
        locations.append(row)
    return {"disks": disks, "locations": locations, "measured": sample.get("at"), "grew": grew,
            "days_left": int(free / per_day) if per_day else None, "quotas": quotas(conn, cfg)}


def quotas(conn: Connection, cfg: dict, limit: int | None = None) -> list[dict]:
    """Las carpetas con cuota, de más llena a menos, con lo que se midió por última vez (sin medir nada ahora)."""
    out = []
    for root in quota.quota_roots(conn, cfg):
        cap = quota.limit_bytes(root)
        hit = quota.peek(root)
        row = {"name": root["name"], "label": root["label"], "home": root["name"] == "home", "limit": cap,
               "used": hit[0] if hit else None}
        row["percent"] = round(row["used"] * 100 / cap) if hit else None
        row["level"] = ("over" if hit and hit[0] > cap else "warn" if row["percent"] is not None
                        and row["percent"] >= WARN_PERCENT else "ok")
        out.append(row)
    out.sort(key=lambda r: -(r["percent"] if r["percent"] is not None else -1))
    return out[:limit] if limit else out


@maintenance.task("storage_usage", minutes=1440, order=63, icon="package", group="monitoring", details="overview",
                  label=_l("Storage space"),
                  hint=_l("Notes once a day how much space is left on the server's disks and in each storage "
                          "location, for the Overview: how full they are and how fast they fill up."))
def _sample(conn: Connection, cfg: dict, run) -> None:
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
            found[loc["uid"]]["ours"] = location_space.ours(conn, cfg, loc)
        run.step(None)
    state = maintenance.state(conn).get(STATE_KEY) or {}
    today = utcnow().astimezone(zone_of(cfg)).date().isoformat()
    history = [h for h in state.get("history") or [] if h.get("date") != today]
    history.append({"date": today, "used": sum(d["used"] for d in disks)})
    maintenance.put_state(conn, STATE_KEY, {**state, "at": now_iso(), "history": history[-HISTORY_DAYS:]})
    location_space.note(conn, cfg, found)    # cada ubicación, con su historia y lo último bueno
    if found:            # también es una prueba de cada ubicación (Almacenamiento externo la enseña)
        from . import locations as location_core  # noqa: PLC0415 (locations importa storage, que importa de aquí)
        location_core.note_tests(conn, {name: {"ok": bool(got.get("ok")), "error": got.get("error"), "ms": None,
                                               "at": now_iso(), "by": "task"} for name, got in found.items()})
    failing = sum(1 for got in found.values() if not got.get("ok"))
    run.figure("disks", len(disks), N_("server disks"))
    if locations:
        run.figure("locations", len(locations) - failing, N_("locations answered"))
    if failing:
        run.figure("failing", failing, N_("locations did not answer"), "warn")


# --------------------------------------------------------------------------- lo último, en frases

SENTENCES = {
    "login": _l("signed in"),
    "logout": _l("signed out"),
    "upload": _l("uploaded %(target)s"),
    "download": _l("downloaded %(target)s"),
    "delete": _l("deleted %(target)s"),
    "rename": _l("renamed %(target)s"),
    "move": _l("moved %(target)s"),
    "copy": _l("copied into %(target)s"),
    "mkdir": _l("created the folder %(target)s"),
    "edit": _l("edited %(target)s"),
    "link_created": _l("shared %(target)s with a link"),
    "link_revoked": _l("stopped sharing %(target)s"),
    "login_failed": _l("failed sign-in as %(target)s"),
    "login_blocked": _l("sign-in blocked for %(target)s"),
    "login_wait": _l("sign-in slowed down for %(target)s"),
    "integrity_changed": _l("%(target)s changed outside StorageWeb"),
    "integrity_blocked": _l("%(target)s was put in quarantine"),
    "integrity_mismatch": _l("%(target)s no longer matches its fingerprint"),
    "integrity_mass_change": _l("possible mass change in %(target)s"),
    "integrity_refused": _l("an attempt on %(target)s was refused (in quarantine)"),
    "ip_banned": _l("blocked the IP %(target)s"),
    "ip_ban_reviewed": _l("reviewed the block of %(target)s (it stays blocked)"),
    "backup_created": _l("made a backup"),
    "backup_restored": _l("restored a backup"),
    "user_created": _l("created the user %(target)s"),
    "user_updated": _l("changed the user %(target)s"),
    "user_deleted": _l("deleted the user %(target)s"),
    "user_disabled": _l("disabled the user %(target)s"),
    "group_member_added": _l("added someone to the group %(target)s"),
    "group_access_updated": _l("changed which groups enter shared folders"),
    "share_created": _l("created the shared folder %(target)s"),
    "share_updated": _l("changed the shared folder %(target)s"),
    "share_deleted": _l("removed the shared folder %(target)s"),
    "settings_updated": _l("changed the settings"),
    "api_token_created": _l("created an API token"),
    "api_token_revoked": _l("revoked the API token of %(target)s"),
    "maintenance_run": _l("ran the maintenance task %(target)s"),
    "maintenance_scheduled": _l("scheduled task %(target)s done"),
    "dependencies_checked": _l("checked the installed libraries for vulnerabilities"),
    "maintenance_failed": _l("the maintenance task %(target)s failed"),
    "trash_emptied": _l("emptied the trash"),
    "password_list_updated": _l("updated the list of common passwords"),
    "password_list_reset": _l("went back to the default list of common passwords"),
}


def _target_text(target: str | None) -> str:
    """``home:/Proyectos/a.pdf`` → ``Proyectos/a.pdf``; ``contabilidad:/2027`` → ``contabilidad/2027``."""
    if not target:
        return ""
    root, sep, rel = target.partition(":/")
    if not sep:
        return target
    return rel if root == "home" else f"{root}/{rel}".rstrip("/")


# Lo que se guarda con el nombre que se probó al entrar (no con quien lo hizo): ese nombre es su objeto
WITH_TRIED_NAME = ("login_failed", "login_blocked")


def sentence(row, who=None) -> dict:
    """Un suceso de la auditoría para el Resumen: quién (``who``: su ``people.Person``, con su nombre de ahora; si no
    se da, el nombre guardado), qué (en una frase si la acción es de las conocidas; si no, su nombre) y lo grave que
    es."""
    template = SENTENCES.get(row["action"])
    target = _target_text(row["target"])
    detail = row["detail"] or ""
    if not target and detail.startswith("task="):        # las tareas de mantenimiento: su nombre va en el detalle
        name = detail.split()[0][len("task="):]
        found = maintenance.find_task(name)
        target = f"«{found.label}»" if found is not None and found.label else name
    if not target and row["action"] in WITH_TRIED_NAME and row["username"]:
        # El nombre que se probó no es de nadie que lo hiciera: va en la frase, sin quién
        target, who = row["username"], None
    elif row["username"] in (None, "system"):              # lo del propio servicio: sin quién
        who = None
    elif who is None:
        who = row["username"]
    text = str(template) % {"target": target} if template else ""
    if text and not who:
        text = text[:1].upper() + text[1:]
    return {"who": who, "text": text, "action": row["action"], "target": target, "ts": row["ts"],
            "level": row["level"] or "info"}

