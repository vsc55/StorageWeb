"""Lo que enseña *Sistema → Archivos* además de sus ajustes, solo datos: la pestaña *Ahora* (las subidas del periodo por
vía y por columna, las rechazadas por motivo, quién sube más y la cronología), las subidas a medias de todos, lo que ha
supuesto el tamaño máximo (*Subidas*), lo que tapa cada patrón de *Ocultos* (``patterns.explain``) y cómo están las
carpetas compartidas del disco del servidor (*Carpetas compartidas*). Todo sale de la auditoría (``upload``,
``link_upload``, ``upload_failed``, ``quota_exceeded``, ``upload_discarded``), de ``core/uploads`` y de la tarea
``upload_cleanup``; nunca recorre carpetas ni se conecta a una ubicación."""
from __future__ import annotations

import os
import re
from datetime import timedelta
from sqlite3 import Connection

from ... import patterns
from ...clock import iso, iso_ago, parse_iso, utcnow, zone_of
from ...i18n import _, _l
from ...settings import server_paths
from .. import audit, maintenance, people, periods, storage, uploads
from ..storage.roots import HOME

# Por dónde llega una subida (el detalle de su ``upload``: web/writing.py, web/api, la marca de la extensión), en
# este orden siempre (su color: ``SERIES``, el de las columnas de *Inicio de sesión*)
VIAS = ("web", "webdav", "vscode", "api", "links")
VIA_LABELS = {"web": _l("Web"), "webdav": _l("WebDAV"), "vscode": _l("VS Code"), "api": _l("API"),
              "links": _l("Upload links")}
SERIES = {"web": "m1", "webdav": "m2", "vscode": "m3", "api": "m4", "links": "m5"}
# Por qué no se guardó una subida (``upload_failed``: el código HTTP de la respuesta o ``client:`` si la dio por
# perdida el navegador; ``quota_exceeded``: la cuota llena)
REFUSALS = {"too_large": _l("Too large"), "quota": _l("Quota full"), "invalid": _l("Invalid name or size"),
            "denied": _l("Not allowed there"), "too_many": _l("Too many unfinished"),
            "cut": _l("The connection was cut"), "write": _l("Error writing"), "other": _l("Something else")}
REFUSAL_SERIES = {"too_large": "failed", "quota": "m4", "invalid": "m1", "denied": "m1", "too_many": "m1",
                  "cut": "m2", "write": "failed", "other": "m2"}
UPLOAD_ACTIONS = ("upload", "link_upload")
REFUSED_ACTIONS = ("upload_failed", "quota_exceeded")
STORY_ACTIONS = (*UPLOAD_ACTIONS, *REFUSED_ACTIONS, "upload_discarded")
CLEANUP_TASK = "upload_cleanup"
ROWS = 20000                  # lo que se lee de la auditoría como mucho para un periodo (se ve: «Todo» con mucho)
STORY_ITEMS = 12              # la cronología: como mucho estas líneas
RUN_GAP_MINUTES = 15          # las subidas de una persona a una carpeta por una vía, así de seguidas, en una línea
TOP_PEOPLE = 5                # *Quién sube más*
LARGEST = 3                   # *Subidas*: las más grandes del mes
LIMIT_DAYS = 30               # *Subidas*: el mes que se mira para «lo que ha supuesto el tamaño máximo»

_SIZE = re.compile(r"(?:^|[\s:])(\d+)(?:\s|$)")      # «webdav:236560 token=…», «123», «link=… owner=… 123»
_STATUS = re.compile(r"^(\d{3})\b")
_OWNER = re.compile(r"\bowner=(\S+)")
_STATUS_REASONS = {413: "too_large", 400: "invalid", 403: "denied", 429: "too_many"}


def via_of(row) -> str:
    """Por dónde llegó una subida (:data:`VIAS`)."""
    detail = row["detail"] or ""
    if row["action"] == "link_upload":
        return "links"
    if audit.EXTENSION_MARK in detail:
        return "vscode"
    if detail.startswith("webdav:"):
        return "webdav"
    return "api" if detail.startswith("api:") or "token=" in detail else "web"


def is_shortcut(row) -> bool:
    """Si un ``upload`` es el acceso directo que deja *Quedarme con una* (duplicados): no es una subida."""
    return (row["detail"] or "").startswith("shortcut")


def size_of(row) -> int | None:
    """Los bytes de una subida (su detalle), o ``None`` si no los dice (el acceso directo, alguna antigua)."""
    found = _SIZE.search(row["detail"] or "")
    return int(found.group(1)) if found else None


def refusal_of(row) -> str | None:
    """Por qué no se guardó (:data:`REFUSALS`), o ``None`` si no es una subida (la cuota llena al editar un texto)."""
    detail = row["detail"] or ""
    if row["action"] == "quota_exceeded":
        return None if detail.startswith("edit:") else "quota"
    if detail.startswith("client"):
        return "cut"
    found = _STATUS.match(detail)
    status = int(found.group(1)) if found else 0
    return _STATUS_REASONS.get(status) or ("write" if status >= 500 else "other")


def _split(target: str | None) -> tuple[str, str]:
    """``carpeta:/ruta`` → (la carpeta de StorageWeb, la ruta dentro)."""
    root, _sep, rel = (target or "").partition(":/")
    return root, rel


def where_of(cfg: dict, root: str, rel: str = "") -> str:
    """Una carpeta en palabras: «Carpeta personal» o el nombre de la compartida, con la ruta dentro."""
    if root == HOME:
        head = _("Personal folder")
    else:
        head = next((s.get("label") or s["address"] for s in cfg["storage"].get("shares", []) if s["address"] == root), root)
    return f"{head}/{rel}" if rel else head


def _owner(detail: str | None) -> str:
    """De quién era lo que dice un detalle con ``owner=<nombre>`` (un buzón, una subida descartada)."""
    found = _OWNER.search(detail or "")
    return found.group(1) if found else ""


def _who(row) -> tuple[str, str | None]:
    """De quién es una subida: (su nombre, su cuenta); la de un enlace, la de quien lo creó."""
    if row["action"] == "link_upload":
        return _owner(row["detail"]), None
    return row["username"] or "", row["user_uid"]


def _period_rows(conn: Connection, period: str, zone) -> tuple:
    frame = periods.frame(period, zone)
    rows = audit.recent(conn, limit=ROWS, actions=STORY_ACTIONS, since=frame.since)
    if frame.period == "all" and rows:
        frame = periods.frame(period, zone, oldest=rows[-1]["at"])
    return frame, rows


def overview(conn: Connection, cfg: dict, period: str) -> dict:
    """*Ahora*: el periodo (``period``, ``step``), las subidas (``uploads`` cuántas, ``bytes``, ``by_via`` cuántas por
    vía), las rechazadas (``refused``, ``reasons`` por motivo, ``most_reason``), las columnas del gráfico (por vía; las
    que tuvieron rechazos, ``refused``), quién sube más (``people``: nombre, cuenta, ``bytes``, ``n``; los buzones,
    ``link`` con su dueño) y la cronología (``story``, por días)."""
    zone = zone_of(cfg)
    frame, rows = _period_rows(conn, period, zone)
    counts = [dict.fromkeys(VIAS, 0) for _s in frame.starts]
    refused_at = [0] * len(frame.starts)
    by_via, reasons, people_bytes = dict.fromkeys(VIAS, 0), dict.fromkeys(REFUSALS, 0), {}
    total_bytes = refused = 0
    for row in rows:
        at = frame.place(row["at"])
        if row["action"] in UPLOAD_ACTIONS:
            if is_shortcut(row):
                continue
            size = size_of(row) or 0
            via = via_of(row)
            by_via[via] += 1
            total_bytes += size
            if at is not None:
                counts[at][via] += 1
            name, uid = _who(row)
            key = (row["action"] == "link_upload", name)
            got = people_bytes.setdefault(key, {"username": name, "user_uid": uid, "link": key[0], "bytes": 0, "n": 0})
            got["bytes"] += size
            got["n"] += 1
        elif row["action"] in REFUSED_ACTIONS and (reason := refusal_of(row)):
            reasons[reason] += 1
            refused += 1
            if at is not None:
                refused_at[at] += 1
    columns = frame.columns(counts)
    for column, n in zip(columns, refused_at):
        column["refused"] = n
    top = sorted(people_bytes.values(), key=lambda p: (p["bytes"], p["n"]), reverse=True)[:TOP_PEOPLE]
    return {"period": frame.period, "step": frame.step, "columns": columns, "uploads": sum(by_via.values()),
            "bytes": total_bytes, "by_via": by_via, "refused": refused, "reasons": reasons,
            "most_reason": max(reasons.values()) or 1, "people": top,
            "most_bytes": (top[0]["bytes"] if top else 0) or 1,
            "story": periods.by_day(story(conn, cfg, rows, frame.since), zone)}


def story(conn: Connection, cfg: dict, rows, since: str | None) -> list[dict]:
    """*Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_ITEMS`): las subidas de una persona a una
    carpeta por una vía, seguidas (a menos de :data:`RUN_GAP_MINUTES`), en una línea (``kind`` ``upload``: ``n``,
    ``bytes``, ``via``, ``where``, ``user``/``uid``, ``link``); cada rechazo (``refused``: ``reason``, ``name`` el
    archivo, ``size`` si lo dice); lo que descartó un administrador (``discarded``) y lo que descartó la tarea de
    limpieza (``cleanup``: ``n``) desde ``since`` (ISO; ``None`` = desde siempre)."""
    items: list[dict] = []
    for row in rows:                                # lo más reciente primero
        root, rel = _split(row["target"])
        folder, _sep, name = rel.rpartition("/")
        if row["action"] in UPLOAD_ACTIONS:
            if is_shortcut(row):
                continue
            size = size_of(row) or 0
            user, uid = _who(row)
            via, where = via_of(row), where_of(cfg, root, folder)
            last = items[-1] if items and items[-1]["kind"] == "upload" else None
            if (last and last["username"] == user and last["via"] == via and last["where"] == where
                    and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
                last.update(first_at=row["at"], n=last["n"] + 1, bytes=last["bytes"] + size)
                continue
            item = {"kind": "upload", "first_at": row["at"], "last_at": row["at"], "username": user, "user_uid": uid, "via": via,
                    "where": where, "n": 1, "bytes": size, "name": name, "link": row["action"] == "link_upload"}
        elif row["action"] in REFUSED_ACTIONS:
            reason = refusal_of(row)
            if reason is None:
                continue
            item = {"kind": "refused", "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                    "user_uid": row["user_uid"], "reason": reason, "name": name or rel, "where": where_of(cfg, root, folder)}
        else:                                       # upload_discarded
            item = {"kind": "discarded", "first_at": row["at"], "last_at": row["at"], "username": row["username"] or "",
                    "user_uid": row["user_uid"], "name": name or rel, "where": where_of(cfg, root, folder),
                    "owner": _owner(row["detail"])}
        if len(items) >= STORY_ITEMS:
            break
        items.append(item)
    for run in maintenance.history(conn, CLEANUP_TASK, STORY_ITEMS):
        removed = sum(f["value"] for f in (run["result"] or {}).get("figures", []) if f["key"] == "removed")
        when = run["finished_at"] or run["started_at"]
        if removed and when and (since is None or when >= since):
            items.append({"kind": "cleanup", "first_at": when, "last_at": when, "n": removed, "by_hand": run["by_hand"]})
    return sorted(items, key=lambda it: it["last_at"], reverse=True)[:STORY_ITEMS]


def pending(conn: Connection, cfg: dict) -> list[dict]:
    """Las subidas a medias de todos, la que lleva más sin avanzar primero, con de quién es (``username``, ``uid``),
    dónde (``where``), cuánto lleva sin avanzar (``idle``, segundos; ``moving``: avanzó hace menos de un minuto) y
    cuándo se descartará (``expires_at``, ISO, y ``expires_in``, los segundos que le quedan)."""
    hours = int(cfg["storage"]["upload_stale_hours"])
    now = utcnow()
    names: dict = {}
    out = []
    for up in uploads.everyone(conn):
        if up["user_id"] not in names:
            names[up["user_id"]] = people.get_by_id(conn, up["user_id"])
        user = names[up["user_id"]]
        updated = parse_iso(up["updated_at"] or up["created_at"])
        expires = updated + timedelta(hours=hours)
        idle = max(0, int((now - updated).total_seconds()))
        out.append({**up, "username": user["username"] if user else "", "user_uid": user["uid"] if user else None,
                    "where": where_of(cfg, storage.address_of(cfg, up["root"]), up["dir_rel"]), "idle": idle,
                    "moving": idle < 60,
                    "expires_at": iso(expires), "expires_in": max(0, int((expires - now).total_seconds()))})
    return out


def pending_owner(conn: Connection, row) -> str:
    """De quién era una subida a medias (su fila): el nombre de su cuenta, o vacío si ya no existe."""
    user = people.get_by_id(conn, row["user_id"])
    return user["username"] if user else ""


def limits(conn: Connection, cfg: dict) -> dict:
    """*Subidas → Lo que ha supuesto el tamaño máximo*, del último mes (:data:`LIMIT_DAYS`): las más grandes que
    llegaron (``largest``: nombre del archivo, de quién, ``bytes``), cuántas (``uploads``), las rechazadas por grandes
    (``too_large``) y, con un límite, cuántas más se habrían rechazado con la mitad (``half_mb``, ``over_half``). Las
    subidas las suma SQLite (pueden ser decenas de miles al mes con VS Code); las de un enlace y las rechazadas, pocas,
    se leen aquí."""
    since = iso_ago(days=LIMIT_DAYS)
    limit_mb = int(cfg["storage"]["max_file_size_mb"] or 0)
    half = limit_mb // 2
    over = half * 1024 * 1024 if half else 0
    found = audit.upload_sizes(conn, since, over, LARGEST)
    sized = [{"name": _split(r["target"])[1].rpartition("/")[2], "username": r["username"] or "", "user_uid": r["user_uid"],
              "bytes": r["size"], "link": False} for r in found["largest"]]
    uploads, over_half, too_large = found["count"], found["over"] if half else 0, 0
    for row in audit.of_actions_since(conn, ("link_upload", "upload_failed"), since, ROWS):
        if row["action"] == "upload_failed":
            too_large += refusal_of(row) == "too_large"
            continue
        size = size_of(row)
        if size is not None:
            user, uid = _who(row)
            uploads += 1
            over_half += bool(half and size > over)
            sized.append({"name": _split(row["target"])[1].rpartition("/")[2], "username": user, "user_uid": uid,
                          "bytes": size, "link": True})
    sized.sort(key=lambda s: s["bytes"], reverse=True)
    return {"days": LIMIT_DAYS, "largest": sized[:LARGEST], "uploads": uploads, "too_large": too_large,
            "half_mb": half, "over_half": over_half}


def last_cleanup(conn: Connection) -> dict | None:
    """La última vez que pasó la tarea de limpieza de subidas: cuándo (``when``) y cuántas descartó (``removed``)."""
    for run in maintenance.history(conn, CLEANUP_TASK, 1):
        removed = sum(f["value"] for f in (run["result"] or {}).get("figures", []) if f["key"] == "removed")
        return {"last_at": run["finished_at"] or run["started_at"], "removed": removed}
    return None


def test_paths(lines, paths) -> list[dict]:
    """*Ocultos → Probar una ruta*: con los patrones ``lines`` (lo escrito, aunque no esté guardado), si cada ruta de
    ``paths`` queda oculta y por qué (``pattern``, ``at``: la parte que tapa). Una ruta que acaba en «/» es una
    carpeta. Lanza :class:`patterns.PatternError` si los patrones no valen."""
    clean = patterns.normalize(lines)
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
        elif server_paths.network_path(row["path"]):
            row["state"] = "network"
        elif not server_paths.permitted(row["path"], allowed):
            row["state"] = "not_allowed"
        else:
            row["state"] = "exists" if os.path.isdir(row["path"]) else "missing"
        out.append(row)
    return out
