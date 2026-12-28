"""Lo que enseña *Sistema → Archivos* además de sus ajustes, solo datos: la pestaña *Ahora* (las subidas del periodo por
vía y por columna, las rechazadas por motivo, quién sube más y la cronología), las subidas a medias de todos, lo que ha
supuesto el tamaño máximo (*Subidas*), lo que tapa cada patrón de *Ocultos* (``patterns.explain``) y cómo están las
carpetas compartidas del disco del servidor (*Carpetas compartidas*). Todo sale de la auditoría (``upload``,
``link_uploaded``, ``upload_failed``, ``quota_exceeded``, ``upload_discarded``), de ``core/uploads`` y de la tarea
``upload_cleanup``; nunca recorre carpetas ni se conecta a una ubicación."""
from __future__ import annotations

import os
from datetime import timedelta
from sqlite3 import Connection

from ... import patterns
from ...clock import iso, iso_ago, parse_iso, tz_offset, utcnow, zone_of
from ...i18n import _, _l
from ...settings import server_paths
from .. import audit, maintenance, people, periods, storage, uploads, vias
from ..activity import DOWNLOAD_ACTIONS, UPLOAD_ACTIONS, since_of
from ..audit.details import detail_pairs, number_of, split_target, value_of
from ..storage.roots import HOME
from .common import FilesError

# Por dónde llega una subida (``core/vias``, siempre en ese orden) y su color: el de las columnas de *Inicio de sesión*
SERIES = {"web": "series-1", "webdav": "series-2", "vscode": "series-3", "api": "series-4", "links": "series-5"}
# Por qué no se guardó una subida (``upload_failed``: ``status=``, el código HTTP de la respuesta, o ``reason=client`` si
# la dio por perdida el navegador; ``quota_exceeded``: la cuota llena)
REFUSALS = {"too_large": _l("Too large"), "quota": _l("Quota full"), "invalid": _l("Invalid name or size"),
            "denied": _l("Not allowed there"), "too_many": _l("Too many unfinished"),
            "cut": _l("The connection was cut"), "write": _l("Error writing"), "other": _l("Something else")}
REFUSAL_SERIES = {"too_large": "failed", "quota": "series-4", "invalid": "series-1", "denied": "series-1", "too_many": "series-1",
                  "cut": "series-2", "write": "failed", "other": "series-2"}
REFUSED_ACTIONS = ("upload_failed", "quota_exceeded")
STORY_ACTIONS = (*UPLOAD_ACTIONS, *REFUSED_ACTIONS, "upload_discarded")
CLEANUP_TASK = "upload_cleanup"
STORY_SCAN = 20000            # lo que se lee de la auditoría como mucho para la cronología
STORY_BATCH = 500             # y de cuántas en cuántas entradas: casi siempre basta con las primeras
STORY_SHOWN = 12              # la cronología: como mucho estas líneas
RUN_GAP_MINUTES = 15          # las subidas de una persona a una carpeta por una vía, así de seguidas, en una línea
PEOPLE_SHOWN = 5                # *Quién sube más*
LARGEST_SHOWN = 3                   # *Subidas*: las más grandes del mes
LIMIT_DAYS = 30               # *Subidas*: el mes que se mira para «lo que ha supuesto el tamaño máximo»

_STATUS_REASONS = {413: "too_large", 400: "invalid", 403: "denied", 429: "too_many"}


def is_shortcut(row) -> bool:
    """Si un ``upload`` es el acceso directo que deja *Quedarme con una* (duplicados): no es una subida."""
    return value_of(row["detail"], "mode") == "shortcut"


def size_of(row) -> int | None:
    """Los bytes de una subida (``size=`` en su detalle), o ``None`` si no los dice (el acceso directo)."""
    return number_of(row["detail"], "size") if value_of(row["detail"], "size") else None


def refusal_of(row) -> str | None:
    """Por qué no se guardó (:data:`REFUSALS`), o ``None`` si no es una subida (la cuota llena al editar un texto)."""
    detail = detail_pairs(row["detail"])
    if row["action"] == "quota_exceeded":
        return None if detail.get("action") == "edit" else "quota"
    if detail.get("reason") == "client":
        return "cut"
    status = number_of(row["detail"], "status")
    return _STATUS_REASONS.get(status) or ("write" if status >= 500 else "other")


def where_of(cfg: dict, address: str, rel: str = "") -> str:
    """Una carpeta en palabras: «Carpeta personal» o el nombre de la compartida, con la ruta dentro."""
    if address == HOME:
        head = _("Personal folder")
    else:
        head = next((s.get("label") or s["address"] for s in cfg["storage"].get("shares", []) if s["address"] == address), address)
    return f"{head}/{rel}" if rel else head



def _who(row) -> tuple[str, str | None]:
    """De quién es una subida: (su nombre, su cuenta); la de un enlace, la de quien lo creó."""
    if row["action"] == "link_uploaded":
        return value_of(row["detail"], "owner"), None
    return row["username"] or "", row["user_uid"]


def _period_rows(conn: Connection, period: str, zone) -> tuple:
    """El periodo (:mod:`periods`; con todo, desde lo más antiguo que hay), sus subidas ya sumadas
    (:func:`audit.upload_counts`: pueden ser decenas de miles) y, una a una, lo demás, que es poco."""
    frame = periods.frame(period, zone)
    counted = audit.upload_counts(conn, frame.since)
    others = audit.recent(conn, limit=STORY_SCAN, actions=tuple(a for a in STORY_ACTIONS if a != "upload"), since=frame.since)
    if frame.period == "all" and (counted or others):
        frame = periods.frame(period, zone, oldest=min([r["first_at"] for r in counted[-1:]] + [r["at"] for r in others[-1:]]))
    return frame, counted, others


def _story_rows(conn: Connection, since: str | None):
    """Lo de la cronología, lo más reciente primero, por tandas: quien la hace para en cuanto tiene sus líneas."""
    for offset in range(0, STORY_SCAN, STORY_BATCH):
        rows = audit.recent(conn, limit=STORY_BATCH, offset=offset, actions=STORY_ACTIONS, since=since)
        yield from rows
        if len(rows) < STORY_BATCH:
            return


def today(conn: Connection, cfg: dict) -> dict:
    """Lo de hoy (desde la medianoche en la zona de StorageWeb), para el Resumen: los bytes subidos (``uploaded``, también a los
    buzones) y cuántas descargas (``downloads``, también con enlaces y sin lo que solo se abrió: la auditoría no dice cuánto ocupaban)."""
    rows = audit.files_per_day(conn, tz_offset(cfg), since_of(cfg, "today"), (*UPLOAD_ACTIONS, *DOWNLOAD_ACTIONS))
    return {"uploaded": sum(row["size"] for row in rows),
            "downloads": sum(row["count"] for row in rows if row["action"] in DOWNLOAD_ACTIONS)}


def overview(conn: Connection, cfg: dict, period: str) -> dict:
    """*Ahora*: el periodo (``period``, ``step``), las subidas (``uploads`` cuántas, ``size``, ``by_via`` cuántas por
    vía), las rechazadas (``refused``, ``reasons`` por motivo, ``most_reason``), las columnas del gráfico (por vía; las
    que tuvieron rechazos, ``refused``), quién sube más (``people``: nombre, cuenta, ``size``, ``count``; los buzones,
    ``link`` con su dueño) y la cronología (``story``, por días)."""
    zone = zone_of(cfg)
    frame, counted, others = _period_rows(conn, period, zone)
    counts = [dict.fromkeys(vias.VIAS, 0) for _s in frame.starts]
    refused_at = [0] * len(frame.starts)
    by_via, reasons, people_bytes = dict.fromkeys(vias.VIAS, 0), dict.fromkeys(REFUSALS, 0), {}
    total_bytes = refused = 0

    def add(at: int | None, via: str, who: tuple, link: bool, count: int, size: int) -> None:
        nonlocal total_bytes
        by_via[via] += count
        total_bytes += size
        if at is not None:
            counts[at][via] += count
        got = people_bytes.setdefault((link, who[0]), {"username": who[0], "user_uid": who[1], "link": link, "size": 0, "count": 0})
        got["size"] += size
        got["count"] += count
    for row in counted:
        add(frame.place(row["first_at"]), vias.in_detail(row["via_mark"]) or "web", (row["username"] or "", row["user_uid"]),
            False, row["count"], row["size"])
    for row in others:
        at = frame.place(row["at"])
        if row["action"] == "link_uploaded":
            add(at, "links", _who(row), True, 1, size_of(row) or 0)
        elif row["action"] in REFUSED_ACTIONS and (reason := refusal_of(row)):
            reasons[reason] += 1
            refused += 1
            if at is not None:
                refused_at[at] += 1
    columns = frame.columns(counts)
    for column, n in zip(columns, refused_at, strict=True):
        column["refused"] = n
    top = sorted(people_bytes.values(), key=lambda p: (p["size"], p["count"]), reverse=True)[:PEOPLE_SHOWN]
    return {"period": frame.period, "step": frame.step, "columns": columns, "uploads": sum(by_via.values()),
            "size": total_bytes, "by_via": by_via, "refused": refused, "reasons": reasons,
            "most_reason": max(reasons.values()) or 1, "people": top,
            "most_size": (top[0]["size"] if top else 0) or 1,
            "story": periods.by_day(story(conn, cfg, _story_rows(conn, frame.since), frame.since), zone)}


def story(conn: Connection, cfg: dict, rows, since: str | None) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_SHOWN`): las subidas de una persona a una
    carpeta por una vía, seguidas (a menos de :data:`RUN_GAP_MINUTES`), en una línea (``kind`` ``upload``: ``count``,
    ``size``, ``via``, ``where``, ``user``/``uid``, ``link``); cada rechazo (``refused``: ``reason``, ``name`` el
    archivo, ``size`` si lo dice); lo que descartó un administrador (``discarded``) y lo que descartó la tarea de
    limpieza (``cleanup``: ``count``) desde ``since`` (ISO; ``None`` = desde siempre)."""
    items: list[dict] = []
    for row in rows:                                # lo más reciente primero
        address, rel = split_target(row["target"])
        address = address or row["target"] or ""
        parent_rel, _sep, name = rel.rpartition("/")
        if row["action"] in UPLOAD_ACTIONS:
            if is_shortcut(row):
                continue
            size = size_of(row) or 0
            user, uid = _who(row)
            via, where = vias.via_of(row), where_of(cfg, address, parent_rel)
            last = items[-1] if items and items[-1]["kind"] == "upload" else None
            if (last and last["username"] == user and last["via"] == via and last["where"] == where
                    and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
                last.update(first_at=row["at"], count=last["count"] + 1, size=last["size"] + size)
                continue
            item = {"kind": "upload", "first_at": row["at"], "last_at": row["at"], "username": user, "user_uid": uid, "via": via,
                    "where": where, "count": 1, "size": size, "name": name, "link": row["action"] == "link_uploaded"}
        elif row["action"] in REFUSED_ACTIONS:
            reason = refusal_of(row)
            if reason is None:
                continue
            item = {"kind": "refused", "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                    "user_uid": row["user_uid"], "reason": reason, "name": name or rel, "where": where_of(cfg, address, parent_rel)}
        else:                                       # upload_discarded
            item = {"kind": "discarded", "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                    "user_uid": row["user_uid"], "name": name or rel, "where": where_of(cfg, address, parent_rel),
                    "owner": value_of(row["detail"], "owner")}
        if len(items) >= STORY_SHOWN:
            break
        items.append(item)
    for run in maintenance.history(conn, CLEANUP_TASK, STORY_SHOWN):
        removed = sum(f["value"] for f in (run["result"] or {}).get("figures", []) if f["key"] == "removed")
        when = run["finished_at"] or run["started_at"]
        if removed and when and (since is None or when >= since):
            items.append({"kind": "cleanup", "first_at": when, "last_at": when, "count": removed, "by_hand": run["by_hand"]})
    return sorted(items, key=lambda it: it["last_at"], reverse=True)[:STORY_SHOWN]


def pending(conn: Connection, cfg: dict) -> list[dict]:
    """Las subidas a medias de todos, la que lleva más sin avanzar primero, con de quién es (``username``, ``uid``),
    dónde (``where``), cuánto lleva sin avanzar (``idle``, segundos; ``moving``: avanzó hace menos de un minuto) y
    cuándo se descartará (``expires_at``, ISO, y ``expires_seconds``, los que le quedan)."""
    hours = int(cfg["uploads"]["keep_unused_hours"])
    now = utcnow()
    names: dict = {}
    out = []
    for up in uploads.list_all(conn):
        if up["user_id"] not in names:
            names[up["user_id"]] = people.get_by_id(conn, up["user_id"])
        user = names[up["user_id"]]
        updated = parse_iso(up["updated_at"] or up["created_at"])
        expires = updated + timedelta(hours=hours)
        idle = max(0, int((now - updated).total_seconds()))
        out.append({**up, "username": user["username"] if user else "", "user_uid": user["uid"] if user else None,
                    "where": where_of(cfg, storage.address_of(cfg, up["root_key"]), up["dir_rel"]), "idle": idle,
                    "moving": idle < 60,
                    "expires_at": iso(expires), "expires_seconds": max(0, int((expires - now).total_seconds()))})
    return out


def pending_owner(conn: Connection, row) -> str:
    """De quién era una subida a medias (su fila): el nombre de su cuenta, o vacío si ya no existe."""
    user = people.get_by_id(conn, row["user_id"])
    return user["username"] if user else ""


def limits(conn: Connection, cfg: dict) -> dict:
    """*Subidas → Lo que ha supuesto el tamaño máximo*, del último mes (:data:`LIMIT_DAYS`): las más grandes que
    llegaron (``largest``: nombre del archivo, de quién, ``size``), cuántas (``uploads``), las rechazadas por grandes
    (``too_large``) y, con un límite, cuántas más se habrían rechazado con la mitad (``half_mb``, ``over_half``). Las
    subidas las suma SQLite (pueden ser decenas de miles al mes con VS Code); las de un enlace y las rechazadas, pocas,
    se leen aquí."""
    since = iso_ago(days=LIMIT_DAYS)
    limit_mb = int(cfg["uploads"]["max_file_size_mb"] or 0)
    half = limit_mb // 2
    over = half * 1024 * 1024 if half else 0
    found = audit.upload_sizes(conn, since, over, LARGEST_SHOWN)
    sized = [{"name": split_target(r["target"])[1].rpartition("/")[2], "username": r["username"] or "", "user_uid": r["user_uid"],
              "size": r["size"], "link": False} for r in found["largest"]]
    uploads, over_half, too_large = found["count"], found["over_count"] if half else 0, 0
    for row in audit.of_actions_since(conn, ("link_uploaded", "upload_failed"), since, STORY_SCAN):
        if row["action"] == "upload_failed":
            too_large += refusal_of(row) == "too_large"
            continue
        size = size_of(row)
        if size is not None:
            user, uid = _who(row)
            uploads += 1
            over_half += bool(half and size > over)
            sized.append({"name": split_target(row["target"])[1].rpartition("/")[2], "username": user, "user_uid": uid,
                          "size": size, "link": True})
    sized.sort(key=lambda s: s["size"], reverse=True)
    return {"days": LIMIT_DAYS, "largest": sized[:LARGEST_SHOWN], "uploads": uploads, "too_large": too_large,
            "half_mb": half, "over_half": over_half}


def last_cleanup(conn: Connection) -> dict | None:
    """La última vez que pasó la tarea de limpieza de subidas: cuándo (``last_at``) y cuántas descartó (``removed``)."""
    for run in maintenance.history(conn, CLEANUP_TASK, 1):
        removed = sum(f["value"] for f in (run["result"] or {}).get("figures", []) if f["key"] == "removed")
        return {"last_at": run["finished_at"] or run["started_at"], "removed": removed}
    return None


def test_paths(lines, paths) -> list[dict]:
    """*Ocultos → Probar una ruta*: con los patrones ``lines`` (lo escrito, aunque no esté guardado), si cada ruta de
    ``paths`` queda oculta y por qué (``pattern``, ``at``: la parte que tapa). Una ruta que acaba en «/» es una
    carpeta. :class:`FilesError` si los patrones no valen."""
    try:
        clean = patterns.normalize(lines)
    except patterns.PatternError as exc:
        raise FilesError(str(exc)) from exc
    out = []
    for raw in paths:
        text = str(raw).strip().replace("\\", "/")
        rel = text.strip("/")
        if not rel:
            continue
        found = patterns.explain(clean, rel, text.endswith("/"))
        out.append({"path": text, "hidden": found is not None, "pattern": found[0] if found else "",
                    "folder": found[1] if found else "", "inside": bool(found and found[1] != rel)})
    return out


def shares(cfg: dict) -> list[dict]:
    """*Carpetas compartidas → Cómo están ahora*: cada carpeta compartida con dónde está y ``state``: ``exists`` /
    ``missing`` (las del disco del servidor: mirarlo es inmediato), ``remote`` (en una ubicación: no se conecta al abrir
    la página), ``network`` (una ruta de red: el servidor no la toca solo para mirarla) o ``not_allowed`` (fuera de
    las carpetas permitidas: nadie entra)."""
    allowed = cfg["storage"].get("allowed_folders") or []
    labels = {loc["uid"]: loc.get("label") or loc["uid"] for loc in cfg["storage"].get("locations", [])}
    out = []
    for share in cfg["storage"].get("shares", []):
        row = {"address": share["address"], "label": share.get("label") or share["address"], "path": share.get("path") or ""}
        if share.get("location_uid"):
            row.update(state="remote", location_label=labels.get(share["location_uid"], share["location_uid"]))
        elif server_paths.is_network_path(row["path"]):
            row["state"] = "network"
        elif not server_paths.permitted(row["path"], allowed):
            row["state"] = "not_allowed"
        else:
            row["state"] = "exists" if os.path.isdir(row["path"]) else "missing"
        out.append(row)
    return out
