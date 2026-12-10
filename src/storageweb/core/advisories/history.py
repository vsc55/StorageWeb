"""El historial de las comprobaciones de vulnerabilidades (*Seguridad → Vulnerabilidades → Estado*): cómo ha ido y qué ha
pasado. Única puerta al repositorio ``advisory_checks`` (migración 031).

Cada comprobación deja una fila (:func:`record`) con sus cifras y, por biblioteca (su clave de
``dependencies.key_of``), la versión instalada, si estaba lista para actualizar o esperando al plazo (con
``advisories.ripeness`` en ese momento) y sus vulnerabilidades. De ahí salen (:func:`status`):

- las cifras de arriba: con vulnerabilidades (y los días seguidos sin ninguna, o desde cuándo está abierta la más vieja),
  listas para actualizar (y desde cuándo lo está la más antigua), esperando (y cuándo estará lista la próxima) y cuánto
  se tarda de media en actualizar desde que una versión está lista;
- una serie por día (la última comprobación de cada día) de cada cifra, para los gráficos pequeños;
- los hechos, comparando cada comprobación con la anterior: vulnerabilidad nueva o resuelta, biblioteca actualizada,
  instalada o quitada, versión nueva publicada (esperando) o que ya está lista.

Puro salvo :func:`record` y la lectura: nunca sale a internet."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from ...clock import utcnow
from ...db.repositories import advisory_checks as repo
from ...i18n import format_day

RANGES = (30, 90, 365)        # los días que se pueden ver en los gráficos
DEFAULT_RANGE = 90
MEAN_DAYS = 90                # el tiempo medio hasta actualizar, de lo actualizado en estos días
EVENTS_SHOWN = 60
SEVERITY_ORDER = ("critical", "high", "moderate", "low", "none", "")
# De qué grupo es cada hecho (los botones de encima de la lista)
EVENT_GROUPS = {"first": "", "vuln_new": "vulns", "vuln_fixed": "vulns", "updated": "updates", "added": "updates",
                "removed": "updates", "published": "versions", "ready": "versions"}


def _when(iso: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _worst(vulns: list[dict]) -> str:
    found = [str(v.get("severity") or "") for v in vulns]
    return next((s for s in SEVERITY_ORDER if s in found), "")


def snapshot(result: dict, now: datetime | None = None) -> tuple[dict, dict]:
    """De un resultado de ``advisories.check``: sus cifras y lo de cada biblioteca, como se guarda."""
    from .. import advisories  # noqa: PLC0415 (advisories llama aquí: sin importarse en círculo)
    from . import dependencies  # noqa: PLC0415
    min_days = int(result.get("min_days") or 0)
    data: dict = {"names": {}, "installed": {}, "ready": {}, "wait": {}, "vulns": {}}
    counts = {"packages": 0, "vulnerable": 0, "advisories": 0, "ready": 0, "waiting": 0}
    for row in result.get("rows") or []:
        if not row.get("name"):
            continue
        key = dependencies.key_of(row)
        counts["packages"] += 1
        data["names"][key] = str(row["name"])
        data["installed"][key] = str(row.get("installed") or "")
        ripe = advisories.ripeness(row, min_days, now)
        if ripe["ripe"] == "ready":
            data["ready"][key] = ripe["to"]
            counts["ready"] += 1
        elif ripe["ripe"] == "wait":
            data["wait"][key] = [ripe["to"], ripe["ready_on"]]
            counts["waiting"] += 1
        vulns = row.get("vulns") or []
        if vulns:
            data["vulns"][key] = {"ids": sorted(str(v.get("id") or "") for v in vulns), "worst": _worst(vulns)}
            counts["vulnerable"] += 1
            counts["advisories"] += len(vulns)
    return counts, data


def record(conn: Connection, result: dict | None, keep_days: int, now: datetime | None = None) -> None:
    """Apunta una comprobación (si salió bien: sin la base de vulnerabilidades, las cifras dirían «ninguna») y borra lo
    de hace más de ``keep_days`` días (0 = sin historial: se borra todo)."""
    now = now or utcnow()
    if not keep_days:
        repo.purge_all(conn)
        return
    if result and result.get("rows") and result.get("vulns_ok", True):
        counts, data = snapshot(result, now)
        repo.add(conn, str(result.get("at") or now.isoformat()), data=data, **counts)
    repo.purge_before(conn, (now - timedelta(days=int(keep_days))).isoformat())


def checks(conn: Connection, days: int, now: datetime | None = None) -> list[dict]:
    """Las comprobaciones de los últimos ``days`` días, de la más vieja a la más nueva."""
    now = now or utcnow()
    return repo.since(conn, (now - timedelta(days=int(days))).isoformat())


# ---------------------------------------------------------------------------------------------------------- análisis

def _since(snaps: list[dict], part: str, key: str) -> str:
    """Desde cuándo (``at``) está ``key`` en ``part`` (ready, vulns…) sin cortes hasta la última comprobación; «» si
    no está en la última."""
    since = ""
    for snap in reversed(snaps):
        if key not in snap["data"].get(part, {}):
            break
        since = snap["at"]
    return since


def _days(now: datetime, iso: str) -> int | None:
    when = _when(iso)
    return max(0, (now - when).days) if when else None


def events(snaps: list[dict], start: str = "") -> list[dict]:
    """Lo que pasó entre cada comprobación y la anterior (desde ``start``), el más nuevo primero: ``{at, kind, group,
    key, name, ...}`` (``from``/``to``, ``worst``, ``ids``, ``days``: lo que llevaba lista o abierta)."""
    out: list[dict] = []
    # La primera guardada: desde dónde se cuenta (sin ella, con dos comprobaciones iguales no habría nada que contar)
    if snaps and snaps[0]["at"] >= start:
        first = snaps[0]
        out.append({"at": first["at"], "kind": "first", "group": "", "key": "", "name": "",
                    "packages": first["packages"], "vulnerable": first["vulnerable"], "ready": first["ready"],
                    "waiting": first["waiting"]})
    for i in range(1, len(snaps)):
        prev, cur = snaps[i - 1]["data"], snaps[i]["data"]
        at = snaps[i]["at"]
        if at < start:
            continue
        names = {**prev.get("names", {}), **cur.get("names", {})}

        def add(kind, key, **more):
            out.append({"at": at, "kind": kind, "group": EVENT_GROUPS[kind], "key": key,
                        "name": names.get(key, key), **more})

        p_inst, c_inst = prev.get("installed", {}), cur.get("installed", {})
        for key, version in c_inst.items():
            old = p_inst.get(key)
            if old is None:
                add("added", key, to=version)
            elif old != version:
                # Lo que llevaba lista (o, si no llegó a estarlo, desde que salió su versión nueva)
                offered = _since(snaps[:i], "ready", key) or _since(snaps[:i], "wait", key)
                add("updated", key, **{"from": old, "to": version,
                                       "days": _days(_when(at), offered) if offered else None})
        for key, version in p_inst.items():
            if key not in c_inst:
                add("removed", key, **{"from": version})
        p_vul, c_vul = prev.get("vulns", {}), cur.get("vulns", {})
        for key, info in c_vul.items():
            new = set(info.get("ids") or []) - set((p_vul.get(key) or {}).get("ids") or [])
            if new:
                add("vuln_new", key, ids=sorted(new), worst=info.get("worst", ""))
        for key, info in p_vul.items():
            gone = set(info.get("ids") or []) - set((c_vul.get(key) or {}).get("ids") or [])
            if gone:
                opened = _since(snaps[:i], "vulns", key)
                add("vuln_fixed", key, ids=sorted(gone), days=_days(_when(at), opened) if opened else None)
        updated = {e["key"] for e in out if e["at"] == at and e["kind"] == "updated"}
        p_ready, c_ready = prev.get("ready", {}), cur.get("ready", {})
        for key, version in c_ready.items():
            if key not in updated and p_ready.get(key) != version:
                add("ready", key, to=version)
        p_wait, c_wait = prev.get("wait", {}), cur.get("wait", {})
        for key, (version, ready_on) in c_wait.items():
            if (p_wait.get(key) or [None])[0] != version:
                add("published", key, to=version, ready_on=ready_on, ready_day=format_day(ready_on) if ready_on else "")
    out.sort(key=lambda e: (e["at"], e["kind"] != "first"), reverse=True)
    return out


def series(snaps: list[dict], days: int, now: datetime) -> dict:
    """Una columna por día de los últimos ``days``: cuántas con vulnerabilidades, listas y esperando según la última
    comprobación de ese día o, si ese día no hubo, la de antes (el estado sigue siendo ese); ``None`` antes de la
    primera. ``checked``: si ese día hubo comprobación."""
    last: dict[str, dict] = {}
    for snap in snaps:
        when = _when(snap["at"])
        if when:
            last[when.date().isoformat()] = snap
    out = {"days": [], "checked": [], "vulnerable": [], "ready": [], "waiting": []}
    first = (now - timedelta(days=days - 1)).date().isoformat()
    known = None
    for snap in snaps:                     # lo que se sabía al empezar (la última de antes de los días que se ven)
        when = _when(snap["at"])
        if when and when.date().isoformat() < first:
            known = snap
    for n in range(days - 1, -1, -1):
        day = (now - timedelta(days=n)).date().isoformat()
        known = last.get(day) or known
        out["days"].append(day)
        out["checked"].append(day in last)
        for part in ("vulnerable", "ready", "waiting"):
            out[part].append(known[part] if known else None)
    return out


def status(conn: Connection, current: dict | None, range_days: int = DEFAULT_RANGE,
           now: datetime | None = None) -> dict:
    """Lo que enseña la pestaña Estado, con ``current`` el resultado de ahora (``advisories.with_ripeness``): ``figures``
    (las cuatro cifras), ``series`` (los gráficos), ``events`` (los hechos de ``range_days``) y ``empty`` (aún sin
    historial)."""
    now = now or utcnow()
    range_days = range_days if range_days in RANGES else DEFAULT_RANGE
    snaps = checks(conn, max(RANGES), now)
    rows = (current or {}).get("rows") or []
    from . import dependencies  # noqa: PLC0415
    vulnerable = [r for r in rows if r.get("vulns")]
    ready = [r for r in rows if r.get("ripe") == "ready"]
    waiting = [r for r in rows if r.get("ripe") == "wait"]
    figures: dict = {"vulnerable": len(vulnerable), "ready": len(ready), "waiting": len(waiting)}
    # Con vulnerabilidades: desde cuándo la más vieja abierta, o cuántos días seguidos sin ninguna
    if vulnerable:
        opened = [_since(snaps, "vulns", dependencies.key_of(r)) for r in vulnerable]
        figures["open_days"] = max((_days(now, s) for s in opened if s), default=None)
    elif snaps:
        # Desde la primera comprobación limpia después de la última con alguna (o desde la primera de todas)
        dirty = [i for i, snap in enumerate(snaps) if snap["vulnerable"]]
        clean_from = snaps[dirty[-1] + 1] if dirty and dirty[-1] + 1 < len(snaps) else (None if dirty else snaps[0])
        figures["clean_days"] = _days(now, clean_from["at"]) if clean_from else 0
        figures["clean_all"] = not dirty           # en todo el historial
    # Listas: desde cuándo lo está la más antigua
    since = [_since(snaps, "ready", dependencies.key_of(r)) for r in ready]
    figures["ready_days"] = max((_days(now, s) for s in since if s), default=None)
    # Esperando: cuándo estará lista la próxima
    next_on = min((str(r.get("ready_on") or "") for r in waiting if r.get("ready_on")), default="")
    figures["next_ready_day"] = format_day(next_on) if next_on else ""
    # Cuánto se tarda en actualizar desde que está lista (lo actualizado en MEAN_DAYS días)
    all_events = events(snaps)
    start_mean = (now - timedelta(days=MEAN_DAYS)).isoformat()
    took = [e["days"] for e in all_events if e["kind"] == "updated" and e["at"] >= start_mean and e.get("days") is not None]
    figures["mean_update_days"] = round(sum(took) / len(took), 1) if took else None
    figures["updated_count"] = len([e for e in all_events if e["kind"] == "updated" and e["at"] >= start_mean])
    start = (now - timedelta(days=range_days)).isoformat()
    shown = [e for e in all_events if e["at"] >= start]
    return {"figures": figures, "series": series(snaps, range_days, now), "events": shown[:EVENTS_SHOWN],
            "more_events": max(0, len(shown) - EVENTS_SHOWN), "range": range_days, "ranges": RANGES,
            "checks": len([s for s in snaps if s["at"] >= start]), "empty": not snaps,
            "groups": sorted({e["group"] for e in shown})}
