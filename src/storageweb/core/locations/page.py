"""Sistema → Almacenamiento: lo que enseña la página sin conectarse a nada (lo apuntado por «Probar», las
tareas y la auditoría). La banda de arriba (:func:`band`), *Ahora* (:func:`counts`, :func:`test_grid`: las pruebas de
cada día u hora del periodo, y :func:`story`: lo que ha pasado) y, de la ficha de una, la gráfica de su espacio
(:func:`space_chart`) y la historia de su estado (:func:`state_history`)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from ...clock import parse_iso, utcnow, zone_of
from ...i18n import _, _l, format_day, format_time, ngettext
from .. import audit, periods
from ..audit.details import detail_pairs, number_of
from . import space as location_space

# El periodo de *Ahora*: la rejilla de pruebas (por horas en 24 h, por días en los demás) y «Lo que ha pasado»
PERIODS = ("24h", "14d", "30d")
PERIOD_LABELS = {"24h": _l("24 hours"), "14d": _l("14 days"), "30d": _l("30 days")}
DEFAULT_PERIOD = "14d"
PERIOD_DAYS = {"14d": 14, "30d": 30}

# Lo que ha pasado: lo que hace la auditoría con las ubicaciones
ACTIONS = ("location_created", "location_updated", "location_deleted", "location_tested", "location_paused",
           "location_set_read_only", "location_enabled", "location_browsed", "location_folder_deleted")
STATE_ACTIONS = ("location_paused", "location_set_read_only", "location_enabled")
STORY_SHOWN = 30                          # sucesos en «Lo que ha pasado»
# «Lo que ha pasado» va en la cronología común (admin/settings/_timeline.html activity_timeline): el icono de cada
# suceso (_icons.html), y su tono, si no es ``ok`` (``TONES``)
ICONS = {"location_created": "plus", "location_updated": "rename", "location_deleted": "delete",
         "location_tested": "check-circle", "tested_bad": "alert", "down": "alert", "back": "check-circle",
         "location_paused": "wrench", "location_set_read_only": "lock", "location_enabled": "power",
         "location_browsed": "search", "location_folder_deleted": "delete"}
TONES = {"tested_bad": "bad", "down": "bad", "location_paused": "warn", "location_created": "info",
         "location_updated": "info", "location_set_read_only": "info", "location_browsed": "info",
         "location_deleted": "info"}


# Lo que mira la búsqueda en una ubicación (su ``search``), en el Resumen de la ficha
SEARCH_MODES = {"off": _l("nothing: its folders never appear"), "names": _l("names only"),
          "content": _l("names and what is inside"), "hash": _l("names, what is inside and fingerprints")}


def uses_text(uses: list[dict]) -> str:
    """Quién usa una ubicación, en una frase (la cabecera de su ficha): «la usan las carpetas personales y 3
    compartidas»; vacío si nadie."""
    shares = [u for u in uses if u["kind"] == "share"]
    parts = [str(_("the personal folders"))] if any(u["kind"] == "home" for u in uses) else []
    if len(shares) == 1:
        parts.append(_("the shared folder «%(name)s»", name=shares[0]["label"]))
    elif shares:
        parts.append(ngettext("%(num)s shared folder", "%(num)s shared folders", len(shares)))
    if any(u["kind"] == "offsite" for u in uses):
        parts.append(str(_("the copy of the backups")))
    if not parts:
        return ""
    what = parts[0] if len(parts) == 1 else _("%(first)s and %(last)s", first=", ".join(parts[:-1]), last=parts[-1])
    return ngettext("used by %(what)s", "used by %(what)s", len(uses), what=what)


def diagram_parts(schema) -> dict:
    """El esquema de la pestaña Conexión (StorageWeb → protocolo → servidor → cuenta → carpeta), de las opciones de su
    tipo, sin nada fijo por tipo: ``host`` (la primera opción de «dónde» que no es puerto, interruptor, ruta ni
    tiempo: el servidor, el bucket, la URL), ``path`` (las rutas y las demás obligatorias: la compartida, el
    contenedor, la carpeta), ``extra`` (las demás de texto: región, punto de acceso), ``port``, ``flags`` (los
    interruptores de «dónde»: cifrar, comprobar el certificado), ``user`` (la primera credencial que no es secreta) y ``secrets``. Cada una, por su nombre en el formulario
    (admin/locations.js las lee mientras se escribe)."""
    out = {"host": None, "extra": [], "port": None, "flags": [], "path": [], "user": None, "secrets": []}
    for o in schema.options:
        if o.section == "credentials":
            if o.secret:
                out["secrets"].append(o.name)
            elif out["user"] is None:
                out["user"] = o.name
            continue
        if o.secret or o.kind == "seconds":
            continue
        if o.kind == "port":
            out["port"] = o.name
        elif o.kind == "bool":
            out["flags"].append({"name": o.name, "label": str(o.label)})
        elif out["host"] is None and o.kind not in ("path", "server_path"):
            out["host"] = o.name
        elif o.kind in ("path", "server_path") or o.required:     # la compartida, el contenedor, la carpeta
            out["path"].append(o.name)
        else:
            out["extra"].append(o.name)
    return out


def period_of(value: str | None) -> str:
    return value if value in PERIODS else DEFAULT_PERIOD


# --------------------------------------------------------------------------- las cifras y la banda

def counts(rows: list[dict], cfg: dict, maint_state: dict) -> dict:
    """Las cifras de la página (``rows``: cada ubicación con su ``test``, ``space``, ``mode`` y ``uses``): cuántas
    hay, cuántas se usan (y para qué: cuántas compartidas, dónde las personales y las copias), cuántas conectan,
    fallan o están sin probar (las que están en mantenimiento no se prueban; ``failing_names``, ``maintenance_rows``),
    cuántas en pausa (solo lectura o mantenimiento), el espacio libre de las que lo dicen (``unlimited_names``: las
    que no tienen límite) y cuál se llenará antes."""
    maintenance = [r for r in rows if r["mode"] and r["mode"]["mode"] == "maintenance"]
    tested = [r for r in rows if r not in maintenance]
    failing = [r for r in tested if r["test"] and not r["test"]["ok"]]
    soonest = min((r for r in rows if r["space"].get("days_left") is not None),
                  key=lambda r: r["space"]["days_left"], default=None)
    uses = [(r, u) for r in rows for u in r["uses"]]
    unlimited = [r for r in rows if r["space"]["state"] == "unlimited"]
    return {"total": len(rows), "used": sum(1 for r in rows if r["uses"]),
            "connect": sum(1 for r in tested if r["test"] and r["test"]["ok"]),
            "failing_count": len(failing), "failing_names": [_label(r) for r in failing],
            "untested": sum(1 for r in tested if not r["test"]),
            "maintenance_count": len(maintenance), "maintenance_rows": maintenance,
            "paused": sum(1 for r in rows if r["mode"]),
            "unlimited_count": len(unlimited), "unlimited_names": [_label(r) for r in unlimited],
            "share_count": sum(1 for _r, u in uses if u["kind"] == "share"),
            "homes_in": next((_label(r) for r, u in uses if u["kind"] == "home"), None),
            "offsite_in": next((_label(r) for r, u in uses if u["kind"] == "offsite"), None),
            "soonest": soonest, **location_space.summary(cfg, maint_state)}


def _label(row: dict) -> str:
    return row["location"].get("label") or row["location"]["uid"]


def band(c: dict) -> dict:
    """La banda: ``tone`` (off sin ninguna; warn si alguna falla, tiene poco espacio o está en pausa; ok)."""
    if not c["total"]:
        return {"tone": "off", "state": "none"}
    warn = c["failing_count"] or c["low_space_count"] or c["paused"]
    return {"tone": "warn" if warn else "ok", "state": "warn" if warn else "fine"}


# --------------------------------------------------------------------------- las pruebas de cada día

def _columns(period: str, zone, now: datetime | None = None) -> tuple[str, list[datetime]]:
    """El paso (``hour`` o ``day``) y el comienzo de cada casilla del periodo, en la zona de StorageWeb."""
    now = (now or utcnow()).astimezone(zone)
    if period == "24h":
        first = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
        return "hour", [first + timedelta(hours=n) for n in range(24)]
    first = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=PERIOD_DAYS[period] - 1)
    return "day", [first + timedelta(days=n) for n in range(PERIOD_DAYS[period])]


def _place(step: str, starts: list[datetime], at: datetime) -> int | None:
    moment = at.astimezone(starts[0].tzinfo)
    if step == "hour":
        pos = int((moment.replace(minute=0, second=0, microsecond=0) - starts[0]).total_seconds() // 3600)
    else:
        pos = (moment.date() - starts[0].date()).days
    return pos if 0 <= pos < len(starts) else None


def _paused(conn: Connection, rows: list[dict], since: datetime, now: datetime) -> dict[str, list[tuple]]:
    """Los ratos en mantenimiento de cada ubicación (``{uid: [(desde, hasta)]}``), de la auditoría (por su nombre,
    el de entonces) y de su estado de ahora."""
    by_label = {_label(r): r["location"]["uid"] for r in rows}
    found = audit.on_targets(conn, list(by_label), STATE_ACTIONS, limit=500)
    out: dict[str, list[tuple]] = {}
    opened: dict[str, datetime] = {}
    for row in reversed(found):                       # de la más antigua a la más reciente
        uid = by_label.get(row["target"])
        when = parse_iso(row["at"])
        if uid is None or when is None:
            continue
        if row["action"] == "location_paused":
            opened.setdefault(uid, when)
        elif uid in opened:
            out.setdefault(uid, []).append((opened.pop(uid), when))
    for r in rows:
        uid = r["location"]["uid"]
        if r["mode"] and r["mode"]["mode"] == "maintenance":
            start = opened.pop(uid, None) or parse_iso(r["mode"].get("at")) or since
            out.setdefault(uid, []).append((start, now))
    return out


def test_grid(conn: Connection, cfg: dict, rows: list[dict], period: str, now: datetime | None = None) -> dict:
    """«Las pruebas de cada día»: una fila por ubicación y una casilla por día (por hora en 24 h) del periodo, cada
    una ``ok`` (conectó), ``bad`` (alguna prueba falló), ``mt`` (en mantenimiento: no se prueba) o ``none`` (sin
    pruebas), con su ``title``; ``first``, cómo se llama la primera casilla (el eje)."""
    zone = zone_of(cfg)
    now = now or utcnow()
    step, starts = _columns(period, zone, now)
    paused = _paused(conn, rows, starts[0], now)
    span = timedelta(hours=1) if step == "hour" else timedelta(days=1)
    names = {"ok": _("connects"), "bad": _("fails"), "mt": _("under maintenance"), "none": _("no test")}
    out = []
    for r in rows:
        states = ["none"] * len(starts)
        for i, start in enumerate(starts):
            if any(a < start + span and b >= start for a, b in paused.get(r["location"]["uid"], [])):
                states[i] = "mt"
        for key, state in ((r["test"] or {}).get("log") or {}).items():
            try:
                when = datetime.fromisoformat(key + ":00:00").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            i = _place(step, starts, when)
            if i is not None and states[i] != "bad":
                states[i] = state
        cells = [{"state": s, "title": f"{_when(step, start)} · {names[s]}"} for start, s in zip(starts, states)]
        out.append({"location": r["location"], "cells": cells})
    return {"step": step, "rows": out, "first": _when(step, starts[0], short=True)}


def _when(step: str, start: datetime, short: bool = False) -> str:
    if step == "hour":
        return format_time(start) if short else f"{format_day(start.date().isoformat())}, {format_time(start)}"
    return format_day(start.date().isoformat())


# --------------------------------------------------------------------------- lo que ha pasado

def _story_text(kind: str, detail: dict) -> str:
    """Lo que se lee del detalle de un suceso: por qué falló una prueba, dónde está la ubicación o el mensaje de una pausa."""
    if kind == "location_tested":
        return detail.get("error", "")
    return detail.get("note" if kind in STATE_ACTIONS else "where", "")


def story(conn: Connection, cfg: dict, rows: list[dict], period: str, now: datetime | None = None) -> list[dict]:
    """«Lo que ha pasado» en el periodo, por días: lo de la auditoría (crear, cambiar, probar a mano, el estado;
    explorar, con lo que se borró, junto en un suceso por persona, ubicación y día) y, de las pruebas de las tareas,
    cuándo una dejó de conectar (``down``, con ``back_at`` si volvió) o volvió (``back``)."""
    zone = zone_of(cfg)
    now = now or utcnow()
    _step, starts = _columns(period, zone, now)
    since = starts[0].astimezone(timezone.utc).isoformat()
    items: list[dict] = []
    explored: dict[tuple, dict] = {}
    for row in audit.recent(conn, limit=STORY_SHOWN * 4, actions=ACTIONS, since=since):
        kind, detail, target = row["action"], detail_pairs(row["detail"]), row["target"] or ""
        day = parse_iso(row["at"]).astimezone(zone).date()
        base = {"kind": kind, "first_at": row["at"], "last_at": row["at"], "username": row["username"], "user_uid": row["user_uid"], "label": target,
                "detail": _story_text(kind, detail), "draft": detail.get("draft") == "yes"}
        if kind == "location_tested" and detail.get("result") != "ok":
            base["kind"] = "tested_bad"
        if kind in ("location_browsed", "location_folder_deleted"):
            label, rel = (target.rpartition(":")[0], target.rpartition(":")[2]) if kind == "location_folder_deleted" \
                else (target, detail.get("path", "/"))
            key = (row["username"], label, day)
            group = explored.get(key)
            if group is None:
                group = explored[key] = {**base, "kind": "location_browsed", "label": label, "paths": [],
                                         "deleted": []}
                items.append(group)
            group["first_at"] = row["at"]                   # de la primera a la última de ese día
            if kind == "location_browsed":
                if rel not in group["paths"]:
                    group["paths"].insert(0, rel)
            else:
                group["deleted"].append({"rel": rel, "size": number_of(row["detail"], "size") if "size" in detail else None,
                                         "size_complete": detail.get("size_complete") != "no"})
            continue
        items.append(base)
    for r in rows:
        changes = [c for c in (r["test"] or {}).get("changes") or [] if c.get("test_origin") != "web"]
        for i, c in enumerate(changes):
            if not c.get("at") or c["at"] < since:
                continue
            if c["ok"]:
                if i and not changes[i - 1]["ok"] and changes[i - 1]["at"] >= since:
                    continue                                  # va con su caída: «a las 03:10 volvió»
                items.append({"kind": "back", "first_at": c["at"], "last_at": c["at"], "label": _label(r), "detail": ""})
            else:
                back = changes[i + 1]["at"] if i + 1 < len(changes) else None
                items.append({"kind": "down", "first_at": c["at"], "last_at": c["at"], "label": _label(r), "detail": c.get("error") or "",
                              "back_at": back, "back_same_day": bool(back) and parse_iso(back).astimezone(zone).date()
                              == parse_iso(c["at"]).astimezone(zone).date()})
    items.sort(key=lambda e: e["last_at"], reverse=True)
    return periods.by_day(items[:STORY_SHOWN], zone, now)


# --------------------------------------------------------------------------- la ficha

def space_chart(maint_state: dict, uid: str, space: dict) -> dict | None:
    """«Cómo se ha llenado»: una barra por día medido (lo de StorageWeb y lo demás, en % del total de ahora; sin lo
    de StorageWeb medido ese día, todo junto), la raya del aviso (``line``, en % usado) y la primera fecha. ``None``
    sin total o sin dos días medidos."""
    total = space.get("total")
    history = list((location_space.last(maint_state).get(uid) or {}).get("history") or [])[-location_space.HISTORY_DAYS:]
    if not total or len(history) < 2:
        return None
    bars = []
    for h in history:
        used = min(int(h["used"]), total)
        ours = min(int(h["ours"]), used) if h.get("ours") is not None else None
        part = used if ours is None else ours        # sin lo de StorageWeb de ese día: todo lo usado, de un color
        bars.append({"date": h["date"], "used": used, "ours": ours, "ours_percent": round(part * 100 / total, 1),
                     "others_percent": round((used - part) * 100 / total, 1), "known": ours is not None})
    threshold = space.get("threshold") or 0
    return {"bars": bars, "first": history[0]["date"], "days": len(history),
            "line": 100 - threshold if threshold else None, "threshold": threshold,
            "ours_known": any(b["known"] for b in bars)}


def state_history(conn: Connection, cfg: dict, label: str, limit: int = 12) -> list[dict]:
    """Los cambios de estado de una ubicación (por su nombre, el de la auditoría), por días para la cronología común
    (admin/settings/_timeline.html): cada uno con ``kind`` (su acción), ``was`` (el estado de antes, si era una
    pausa) y ``duration_seconds`` (cuánto duró)."""
    found = [{"kind": row["action"], "first_at": row["at"], "last_at": row["at"], "username": row["username"],
              "user_uid": row["user_uid"], "detail": _story_text(row["action"], detail_pairs(row["detail"]))}
             for row in audit.on_targets(conn, [label], STATE_ACTIONS, limit=limit + 1)]
    for newer, older in zip(found, found[1:]):
        if older["kind"] in ("location_paused", "location_set_read_only"):
            start, end = parse_iso(older["last_at"]), parse_iso(newer["last_at"])
            if start and end:
                newer.update(was=older["kind"], duration_seconds=(end - start).total_seconds())
    return periods.by_day(found[:limit], zone_of(cfg))
