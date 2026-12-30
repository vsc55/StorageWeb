"""Lo que enseña *Sistema → Papelera* además de sus campos, solo datos: *Ahora* (lo borrado, lo restaurado y lo que salió
para siempre en el periodo, por día; por qué sale de la papelera, quién borra más y la cronología), las papeleras cerca
de su límite y la de cada carpeta (*Carpetas*), quién la ve (*General*), lo que hicieron las tareas y lo que eliminó la
limpieza en el último mes (*Limpieza*). Sale de la auditoría (``delete``, ``trash_restored``, ``trash_purged``,
``trash_emptied``, ``trash_cleaned``, ``trash_missing``, ``trash_adopted``), de las cifras de cada sitio
(``trash_usage``, :func:`limits.summary`) y del historial de las tareas; nunca recorre el almacenamiento."""
from __future__ import annotations

from ...db.types import Connection, DatabaseError
from ...clock import iso_ago, parse_iso, utcnow, zone_of
from ...i18n import _, _l
from .. import alerts, audit, maintenance, periods, roles, vias
from ..audit.details import number_of, parent_target, split_target, value_of
from . import limits
from .common import NEAR_LIMIT

ACTIONS = ("delete", "trash_restored", "trash_purged", "trash_emptied", "trash_cleaned", "trash_missing", "trash_adopted")
STORY_SCAN = 20000            # lo que se lee de la auditoría como mucho para un periodo
STORY_SHOWN = 12
RUN_GAP_MINUTES = 15          # los borrados (o restauraciones) de una persona en una carpeta, así de seguidos, en una línea
PEOPLE_SHOWN = 5
CLEANED_DAYS = 30             # *Limpieza*: lo que eliminó cada límite en estos días
TASKS = ("trash_cleanup", "trash_measure", "trash_check")
# Lo que entra y sale, por día (el gráfico), en este orden y con el color de su serie
FLOWS = ("trashed", "forever", "restored", "left")
FLOW_LABELS = {"trashed": _l("To the trash"), "forever": _l("Straight for good"), "restored": _l("Restored"),
               "left": _l("Left the trash (cleanup, emptied)")}
FLOW_SERIES = {"trashed": "series-1", "forever": "failed", "restored": "series-2", "left": "series-4"}
# Por qué sale algo de la papelera
REASON_LABELS = {"restored": _l("Restored"), "clean_days": _l("Cleanup: days"), "clean_size": _l("Cleanup: size"),
                 "emptied": _l("Emptied"), "purged": _l("Deleted by hand"), "missing": _l("It was no longer there")}
REASON_SERIES = {"restored": "series-2", "clean_days": "series-4", "clean_size": "failed", "emptied": "series-4",
                 "purged": "failed",
              "missing": "series-3"}


def _cleaned(detail: str | None) -> dict:
    """Lo que eliminó una limpieza (``trash_cleaned``): ``days``, lo que había cumplido sus días, y ``size``, lo que no cabía."""
    return {"days": number_of(detail, "old_count"), "size": number_of(detail, "oversize_count")}


def to_trash(row) -> bool:
    """Si un ``delete`` mandó lo borrado a la papelera (``mode=trash``) y no para siempre."""
    return value_of(row["detail"], "mode") == "trash"


def overview(conn: Connection, cfg: dict, period: str) -> dict:
    """*Ahora*: el periodo (``period``, ``step``, ``columns`` por :data:`FLOWS`), lo borrado (``deleted``,
    ``trashed``, ``forever`` y de eso, ``forever_webdav`` por WebDAV y ``forever_hand`` a mano), lo restaurado
    (``restored``, ``elsewhere`` en otra carpeta, ``restored_percent`` de lo que fue a la papelera), lo que salió para siempre (``left``) y por qué (``why``, ``most``),
    quién borra más (``people``) y la cronología (``story``)."""
    zone = zone_of(cfg)
    frame = periods.frame(period, zone)
    rows = audit.recent(conn, limit=STORY_SCAN, actions=ACTIONS, since=frame.since)
    if frame.period == "all" and rows:
        frame = periods.frame(period, zone, oldest=rows[-1]["at"])
    counts = [dict.fromkeys(FLOWS, 0) for _s in frame.starts]
    why = dict.fromkeys(REASON_LABELS, 0)
    got = {"deleted": 0, "trashed": 0, "forever": 0, "forever_webdav": 0, "forever_hand": 0, "restored": 0, "elsewhere": 0}
    per_person: dict[str, dict] = {}
    for row in rows:
        at = frame.place(row["at"])
        action, detail = row["action"], row["detail"] or ""
        flow, n = None, 1
        if action == "delete":
            got["deleted"] += 1
            if to_trash(row):
                got["trashed"] += 1
                flow = "trashed"
            else:
                got["forever"] += 1
                got["forever_webdav"] += vias.in_detail(detail) == "webdav"
                got["forever_hand"] += value_of(detail, "mode") == "forever"
                flow = "forever"
            who = row["username"] or ""
            if who:
                p = per_person.setdefault(who, {"username": who, "user_uid": row["user_uid"], "count": 0})
                p["count"] += 1
        elif action == "trash_restored":
            got["restored"] += 1
            got["elsewhere"] += bool(value_of(detail, "from"))
            why["restored"] += 1
            flow = "restored"
        elif action == "trash_cleaned":
            gone = _cleaned(detail)
            why["clean_days"] += gone["days"]
            why["clean_size"] += gone["size"]
            flow, n = "left", gone["days"] + gone["size"]
        elif action == "trash_emptied":
            n = number_of(detail, "count")
            why["emptied"] += n
            flow = "left"
        elif action == "trash_purged":
            why["purged"] += 1
            flow = "left"
        elif action == "trash_missing":
            why["missing"] += 1
        if flow and at is not None:
            counts[at][flow] += n
    left = why["clean_days"] + why["clean_size"] + why["emptied"] + why["purged"]
    top = sorted(per_person.values(), key=lambda p: p["count"], reverse=True)[:PEOPLE_SHOWN]
    restored_percent = round(got["restored"] * 100 / got["trashed"]) if got["trashed"] else None
    return {"period": frame.period, "step": frame.step, "columns": frame.columns(counts), **got, "left": left,
            "restored_percent": restored_percent,
            "totals": {k: sum(c[k] for c in counts) for k in FLOWS}, "why": why, "most": max(why.values()) or 1,
            "people": top, "most_people": (top[0]["count"] if top else 0) or 1,
            "story": periods.by_day(story(rows), zone)}


def story(rows) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_SHOWN`): los borrados de una persona en una
    carpeta seguidos (a la papelera o para siempre), en una línea (``delete``/``forever``: ``count``, ``where``); lo
    restaurado (``restored``, seguidos igual), lo eliminado a mano (``purged``), lo vaciado (``emptied``: ``count``), lo
    que eliminó la limpieza (``cleaned``: ``days``, ``size``) y lo que encontró la comprobación (``missing``,
    ``adopted``)."""
    items: list[dict] = []
    for row in rows:                                    # lo más reciente primero
        action = row["action"]
        if action == "delete":
            kind = "delete" if to_trash(row) else "forever"
        else:
            kind = {"trash_restored": "restored", "trash_purged": "purged", "trash_emptied": "emptied",
                    "trash_cleaned": "cleaned", "trash_missing": "missing", "trash_adopted": "adopted"}[action]
        rel = split_target(row["target"])[1]
        where = parent_target(row["target"])
        last = items[-1] if items else None
        if (kind in ("delete", "forever", "restored", "purged") and last and last["kind"] == kind
                and last["username"] == (row["username"] or "") and last["parent_target"] == where
                and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
            last["first_at"] = row["at"]
            last["count"] += 1
            continue
        if len(items) >= STORY_SHOWN:
            break
        items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                      "user_uid": row["user_uid"], "parent_target": where, "rel": rel,
                      "name": rel.rpartition("/")[2] or rel, "count": number_of(row["detail"], "count") if kind == "emptied" else 1,
                      "cleaned": _cleaned(row["detail"]), "via": vias.in_detail(row["detail"])})
    return items


def usage(conn: Connection, cfg: dict) -> list[dict]:
    """*Carpetas*: la papelera de cada carpeta (:func:`limits.summary`), con lo que lleva la más antigua (``oldest_at``)
    y cuándo se irá por los días (``leaves_seconds``; ``None`` sin límite de días), si está cerca de su límite
    (``near``) y su carpeta para abrir la papelera filtrada (``root_key``: ``home:<id>`` o la compartida)."""
    keep_days = int(cfg["trash"].get("keep_days") or 0)
    now = utcnow()
    out = []
    for row in limits.summary(conn, cfg):
        leaves = None
        if keep_days and row["oldest_at"]:
            leaves = max(0, int(keep_days * 86400 - (now - parse_iso(row["oldest_at"])).total_seconds()))
        out.append({**row, "leaves_seconds": leaves, "near": (row["percent"] or 0) >= NEAR_LIMIT})
    return sorted(out, key=lambda p: (-(p["percent"] or -1), p["label"].lower()))


def who_sees(conn: Connection, cfg: dict) -> list[dict]:
    """*General → Quién la ve*: cada rol, si tiene el permiso «Ver la papelera» (el administrador, siempre) y cuántas
    personas y grupos lo tienen."""
    return [{"key": r["key"], "label": r["label"], "builtin": r["builtin"], "user_count": r["user_count"], "group_count": r["group_count"],
             "sees": r["key"] == "admin" or "view_trash" in r["permissions"]} for r in roles.all_roles(conn, cfg)
            if r["key"] != "none"]


def only_admins(who: list[dict]) -> bool:
    """Nadie más que los administradores ve la papelera (:func:`who_sees`): nadie más puede restaurar lo que borró."""
    return not any(r["sees"] for r in who if r["key"] != "admin")


@alerts.source("trash_who", order=73)
def _only_admins_alert(ctx: alerts.Context) -> list[dict]:
    """Con la papelera encendida, si solo la ven los administradores: informativo con punto (ámbar) en *Papelera*,
    como la banda y la pestaña *General* de la página."""
    if not (ctx.cfg.get("trash") or {}).get("enabled") or not ctx.cfg.get("database"):
        return []
    try:
        with ctx.database() as conn:
            alone = only_admins(who_sees(conn, ctx.cfg))
    except DatabaseError:
        return []
    if not alone:
        return []
    return [alerts.alert("info", "trash_only_admins", _("Only administrators see the trash"),
                         _("Nobody else can restore what they deleted: give the «See the trash» permission to a role."),
                         "trash", _("See who sees it"), mark=True)]


def tasks(conn: Connection) -> list[dict]:
    """*Limpieza → Las tareas que lo hacen*: cada una con su nombre, cada cuánto, cuándo pasó por última vez y lo que
    encontró (``result``: :func:`maintenance.describe`)."""
    out = []
    runs = maintenance.last_runs(conn, TASKS)
    for name in TASKS:
        task = maintenance.find_task(name)
        last = runs.get(name)
        out.append({"name": name, "label": task.label if task else name, "hint": task.hint if task else "",
                    "last_at": (last["finished_at"] or last["started_at"]) if last else None,
                    "result": last["result"] if last else None})
    return out


def cleaned(conn: Connection) -> dict:
    """Lo que eliminó la limpieza en :data:`CLEANED_DAYS` días (``window``): ``days`` (por los días) y ``size`` (por el
    tamaño)."""
    total = {"days": 0, "size": 0, "window": CLEANED_DAYS}
    for row in audit.recent(conn, limit=STORY_SCAN, actions=("trash_cleaned",), since=iso_ago(days=CLEANED_DAYS)):
        gone = _cleaned(row["detail"])
        total["days"] += gone["days"]
        total["size"] += gone["size"]
    return total


def shares_with_trash(cfg: dict) -> tuple[int, int]:
    """Cuántas carpetas compartidas tienen papelera (su casilla en la ficha) de cuántas."""
    shares = cfg["storage"].get("shares") or []
    return sum(1 for s in shares if s.get("trash_enabled", True)), len(shares)

