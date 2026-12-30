"""Lo que enseñan *Acceso → Carpetas personales* y *Acceso → Cuotas* además de sus ajustes, sin recorrer ninguna
carpeta ni conectarse: la carpeta personal de cada cuenta habilitada (dónde está, si existe —solo en el disco del
servidor—, lo que ocupa según lo último medido, ``quota.peek``, y de dónde sale su cuota), las cifras, la banda de cada
página, cómo de llenas están, las cuotas puestas a mano y «Probar con una persona»."""
from __future__ import annotations

import shutil

from ..db.types import Connection
from ..i18n import _l
from ..settings import location_types
from ..text import fold
from . import diagnostics, groups, locations, people, quota, storage
from .shares import page as share_page

LARGEST_SHOWN = 8                  # las que más ocupan, en Ahora
FOLDERS_SHOWN = 12              # las que aún no se han creado y las propias, como mucho
SOURCE_LABELS = {"own": _l("their own"), "group": _l("of a group"), "default": _l("the one of everyone")}


def _person_row(user, cfg: dict, noted: tuple[int, bool] | None = None) -> dict:
    location = cfg["storage"].get("home_location", "")
    path = storage.home_path_for(user, cfg)
    source = storage.home_quota_source(user, cfg)
    key = {"quota_key": f"{location}:{path}", "quota_mb": source["mb"]}
    seen = quota.peek(key) or noted
    limit = quota.limit_bytes(key)
    used = seen[0] if seen else None
    percent, tone = quota.level(used, limit)
    return {"user": user, "path": path, "own": bool(user["home_path"]), "exists": locations.local_exists(location, path),
            "used": used, "size_complete": seen[1] if seen else True, "quota": source, "limit": limit, "percent": percent,
            "tone": tone}


def person_rows(conn: Connection, cfg: dict) -> list[dict]:
    """Una por cuenta habilitada: ``user``, ``path``, ``own`` (ruta propia, fuera de la plantilla), ``exists`` (``None``
    en una ubicación: no se mira), lo que ocupa (``used``, ``size_complete``; ``None`` sin medir), su cuota (``quota``:
    :func:`storage.home_quota_source`), ``limit``, ``percent`` y ``tone``."""
    return [_person_row(user, cfg) for user in people.list_all(conn, enabled=True)]


def largest(conn: Connection, cfg: dict, limit: int = LARGEST_SHOWN, noted: dict | None = None) -> dict:
    """Las que más ocupan, de lo último medido (``rows``, como las de :func:`person_rows`), cuántas hay medidas
    (``measured_count``) y cuántas en total (``total``): el Resumen, sin preparar la fila de cada persona. ``noted``: lo que midió la
    tarea del espacio (``disk_usage.measure``), para las que no tienen cuota (las que la tienen se miden por ella, más a menudo)."""
    location, everyone = cfg["storage"].get("home_location", ""), people.list_all(conn, enabled=True)
    measured = []
    by_task = {} if location else {h["uid"]: (h["used"], h["size_complete"]) for h in (noted or {}).get("homes", [])}
    for user in everyone:
        seen = quota.peek({"quota_key": f"{location}:{storage.home_path_for(user, cfg)}"}) or by_task.get(user["uid"])
        if seen:
            measured.append((seen[0], user))
    measured.sort(key=lambda found: found[0], reverse=True)
    return {"rows": [_person_row(user, cfg, by_task.get(user["uid"])) for used, user in measured[:limit] if used],
            "measured_count": min(max(len(measured), (noted or {}).get("homes_measured", 0) if by_task else 0), len(everyone)),
            "total": len(everyone)}


def where(cfg: dict) -> dict:
    """Dónde viven: el disco del servidor (con lo libre de la carpeta base, si existe) o una ubicación (su nombre y
    su icono; su espacio, en su ficha: aquí no se conecta)."""
    location = cfg["storage"].get("home_location", "")
    if location:
        loc = locations.find(cfg["storage"].get("locations", []), location)
        schema = location_types.get(loc["type"]) if loc else None
        return {"kind": "location", "label": (loc.get("label") or loc["uid"]) if loc else location,
                "icon": schema.icon if schema else "nas", "uid": location, "free": None}
    base = diagnostics.home_base(cfg["storage"]["home_template"])
    try:
        free = shutil.disk_usage(base).free if base else None
    except OSError:
        free = None
    return {"kind": "disk", "label": "", "icon": "server", "uid": "", "free": free, "base": str(base or "")}


def overview(conn: Connection, cfg: dict) -> dict:
    """*Carpetas personales → Ahora*: las cifras, las que más ocupan, las que aún no se han creado y las propias."""
    rows = person_rows(conn, cfg)
    missing = [r for r in rows if r["exists"] is False]
    near = [r for r in rows if r["tone"] in ("warn", "bad")]
    measured = [r for r in rows if r["used"] is not None]
    return {"enabled": storage.homes_enabled(cfg), "rows": rows, "total": len(rows),
            "missing": missing[:FOLDERS_SHOWN], "missing_count": len(missing),
            "own": [r for r in rows if r["own"]][:FOLDERS_SHOWN],
            "near": near, "used": sum(r["used"] for r in measured), "measured_count": len(measured),
            "top": sorted(measured, key=lambda r: r["used"], reverse=True)[:LARGEST_SHOWN], "where": where(cfg),
            "create": bool(cfg["storage"].get("create_home"))}


def without_shares(users: list, cfg: dict) -> int:
    """Cuántas de esas cuentas no entran en ninguna carpeta compartida: sin las personales, no tienen ninguna."""
    found = 0
    for user in users:
        names = storage.effective_groups(user)
        found += all(storage.share_access(s, user["uid"], names) == "none" for s in cfg["storage"]["shares"])
    return found


def homes_band(overview: dict) -> dict:
    """La banda de *Carpetas personales*: off si están apagadas; bad si alguna pasa de su cuota; warn si alguna pasa
    del aviso o, sin crearlas al entrar, alguna no existe; ok si no."""
    if not overview["enabled"]:
        return {"tone": "off", "near_count": 0, "missing_count": 0, "bad_missing": False}
    bad_missing = overview["missing_count"] and not overview["create"]
    over = any(r["tone"] == "bad" for r in overview["near"])
    return {"tone": "bad" if over else "warn" if overview["near"] or bad_missing else "ok", "near_count": len(overview["near"]),
            "missing_count": overview["missing_count"], "bad_missing": bool(bad_missing)}


# --------------------------------------------------------------------------- Cuotas

def histogram(rows: list[dict]) -> list[dict]:
    """Cómo de llenas están las personales con cuota y medidas: seis tramos hasta el aviso, desde él y las llenas."""
    warn = quota.warn_percent()
    edges = [(0, 25, "ok"), (25, 50, "ok"), (50, 75, "ok"), (75, warn, "ok"), (warn, 100, "warn")]
    out = [{"label": f"{lo}–{hi} %", "tone": tone, "count": sum(1 for r in rows if r["percent"] is not None
                                                               and lo <= r["percent"] < hi)}
           for lo, hi, tone in edges if hi > lo]
    out.append({"label": _l("full"), "tone": "bad", "count": sum(1 for r in rows if r["percent"] is not None
                                                                   and r["percent"] >= 100)})
    top = max((b["count"] for b in out), default=0)
    for b in out:
        b["percent"] = round(b["count"] * 100 / top) if top else 0
    return out


def quota_overview(conn: Connection, cfg: dict) -> dict:
    """*Cuotas → Ahora*: cómo de llenas están, las que pasan del aviso (personales y compartidas), de dónde sale la
    cuota de cada persona (la suya, la de sus grupos, la de todos) y las puestas a mano. Con las personales apagadas,
    solo las compartidas."""
    rows = person_rows(conn, cfg) if storage.homes_enabled(cfg) else []
    with_quota = [r for r in rows if r["limit"]]
    shares = [share_page.row_of(cfg, s) for s in cfg["storage"]["shares"] if s.get("quota_mb")]
    over = ([{"kind": "home", "label": people.shown_name(r["user"]), "uid": r["user"]["uid"], "used": r["used"],
              "limit": r["limit"], "percent": r["percent"], "tone": r["tone"]}
             for r in with_quota if r["tone"] in ("warn", "bad")]
            + [{"kind": "share", "label": s["share"].get("label") or s["share"]["address"], "uid": s["share"]["uid"],
                "used": s["used"], "limit": s["limit"], "percent": s["percent"], "tone": s["quota_tone"]}
               for s in shares if s["quota_tone"] in ("warn", "bad")])
    by_group = cfg["quotas"].get("group_quotas") or {}
    known = {g["uid"]: g for g in groups.list_all(conn)}
    names = dict(zip(by_group, groups.names_of(conn, list(by_group)), strict=True)) if by_group else {}
    group_rows = [{"ref": ref, "label": names.get(ref, ref), "mb": int(mb), "uid": known[ref]["uid"] if ref in known else "",
                   "member_count": known[ref]["member_count"] if ref in known else None,
                   "using": sum(1 for r in rows if r["quota"]["source"] == "group" and r["quota"]["ref"] == ref)}
                  for ref, mb in sorted(by_group.items(), key=lambda kv: str(names.get(kv[0], kv[0])).lower())]
    own_rows = [r for r in rows if r["quota"]["source"] == "own"]
    return {"homes_enabled": storage.homes_enabled(cfg), "rows": rows, "histogram": histogram(with_quota),
            "measured_count": sum(1 for r in with_quota if r["percent"] is not None),
            "over": sorted(over, key=lambda o: -(o["percent"] or 0)),
            "default_mb": int(cfg["quotas"].get("home_quota_mb", 0) or 0),
            "default_using": sum(1 for r in rows if r["quota"]["source"] == "default"),
            "groups": group_rows, "own": own_rows, "shares_total": len(cfg["storage"]["shares"]),
            "shares_with_quota": len(shares), "enforce": quota.enforced(cfg)}


def quotas_band(overview: dict) -> dict:
    """La banda de *Cuotas*: bad si alguna carpeta pasa de su cuota; warn si pasa del aviso; off sin ninguna cuota (las
    de las personas no cuentan con las carpetas personales apagadas); ok si no."""
    of_people = overview["homes_enabled"] and (overview["default_mb"] or overview["groups"] or overview["own"])
    if not of_people and not overview["shares_with_quota"]:
        return {"tone": "off"}
    full = any(r["tone"] == "bad" for r in overview["over"])
    return {"tone": "bad" if full else "warn" if overview["over"] else "ok", "over_count": len(overview["over"])}


def explain(conn: Connection, cfg: dict, query: str) -> dict | None:
    """«Probar con una persona»: la primera cuenta habilitada cuyo usuario, nombre o correo contiene ``query`` (sin
    acentos ni mayúsculas), con su cuota y de dónde sale (``group_label`` si es de un grupo); ``None`` si no hay."""
    q = fold(query or "").strip()
    if not q:
        return None
    for user in people.list_all(conn, enabled=True):
        if any(q in fold(str(v or "")) for v in (user["username"], user["display_name"], user["email"])):
            source = storage.home_quota_source(user, cfg)
            label = groups.names_of(conn, [source["ref"]])[0] if source["source"] == "group" else ""
            return {"user": user, "quota": source, "group_label": label}
    return {"user": None}
