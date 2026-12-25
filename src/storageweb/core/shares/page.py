"""Lo que enseña *Acceso → Carpetas compartidas* (la lista, la matriz y la ficha de cada una) sin recorrer nada ni
conectarse: dónde está cada carpeta, si existe, lo que ocupa (lo último medido, ``quota.peek``) frente a su cuota, su
estado, lo último que pasó dentro (la auditoría), los filtros de la lista, la banda y «Lo que ha pasado»."""
from __future__ import annotations

from sqlite3 import Connection

from ...clock import parse_iso, utcnow, zone_of
from ...i18n import _l
from ...settings import location_types
from ...text import fold
from .. import audit, locations, people, quota, storage
from ..audit.details import split_target
from ..audit.sentences import sentence

# Los filtros de la lista (``?state=``): la clave, su nombre y si una fila entra
BUCKETS = {
    "all": _l("All folders"),
    "problems": _l("With problems"),
    "full": _l("Almost full"),
    "read_only": _l("Read only"),
    "open": _l("Open to everyone"),
}
STATE_LABELS = {"ok": _l("In order"), "warn": _l("Almost full"), "bad": _l("It does not exist on the server")}
STORY_SHOWN = 40
# La cronología común (admin/settings/_timeline.html): el icono de cada suceso (``other``, los demás)
ICONS = {"upload": "upload", "download": "download", "delete": "delete", "rename": "rename", "move": "rename",
         "copy": "copy", "mkdir": "folder", "edit": "rename", "folder_listed": "folder", "search": "search",
         "share_created": "plus", "share_updated": "settings", "group_access_updated": "users",
         "trash_restored": "restore", "trash_purged": "delete", "link_created": "link", "link_updated": "link",
         "link_revoked": "link-off", "link_downloaded": "download", "link_uploaded": "upload", "link_password_failed": "alert",
         "favorite_added": "star", "favorite_removed": "star", "quota_exceeded": "alert", "upload_failed": "alert",
         "download_cut": "alert", "integrity_changed": "alert", "integrity_mismatch": "alert", "integrity_mass_changed": "alert",
         "integrity_blocked": "shield", "integrity_quarantined": "shield", "integrity_refused": "shield",
         "integrity_accepted": "check", "integrity_restored": "check", "other": "doc"}
# Y su color, el de los que no están bien
TONES = {"integrity_mass_changed": "bad", "integrity_mismatch": "bad",
         **dict.fromkeys(("integrity_changed", "integrity_blocked", "integrity_quarantined", "integrity_refused", "quota_exceeded",
                          "upload_failed", "download_cut", "link_password_failed"), "warn")}


def _usage_key(share: dict) -> dict:
    """Lo que ``quota`` necesita para leer lo medido de una carpeta sin crear su root (que, en una ubicación remota,
    podría conectar)."""
    return {"quota_key": f"{share.get('location_uid', '')}:{share['path']}", "quota_mb": share.get("quota_mb", 0)}


def where_of(cfg: dict, share: dict) -> dict:
    """Dónde está: ``kind`` disk|location, su nombre, el icono de su tipo y la ruta tal como se enseña."""
    loc = locations.find(cfg["storage"].get("locations", []), share.get("location_uid", "")) if share.get("location_uid") else None
    schema = location_types.get(loc["type"]) if loc else None
    return {"kind": "location" if loc else "disk", "label": (loc.get("label") or loc["uid"]) if loc else "",
            "icon": (schema.icon if schema else "nas") if loc else "server",
            "text": locations.where(cfg, share.get("location_uid", ""), share["path"])}


def row_of(cfg: dict, share: dict, last=None) -> dict:
    """Una carpeta, lista para la página: dónde está, si existe, lo que ocupa frente a su cuota (``percent`` y
    ``quota_tone`` ok|warn|bad, o sin cuota), su estado (ok, warn casi llena, bad no existe) y lo último que pasó."""
    exists = locations.local_exists(share.get("location_uid", ""), share["path"])
    key = _usage_key(share)
    seen = quota.peek(key)
    limit = quota.limit_bytes(key)
    used = seen[0] if seen else None
    percent = round(used * 100 / limit) if used is not None and limit else None
    quota_tone = None
    if percent is not None:
        quota_tone = "bad" if used > limit else "warn" if percent >= quota.warn_percent() else "ok"
    missing = exists is False and not cfg["storage"].get("create_shares")
    state = "bad" if missing else "warn" if quota_tone in ("warn", "bad") else "ok"
    return {"share": share, "where": where_of(cfg, share), "exists": exists, "missing": missing,
            "used": used, "size_complete": seen[1] if seen else True, "limit": limit, "percent": percent, "quota_tone": quota_tone,
            "state": state, "state_label": STATE_LABELS[state],
            "open": "*" in share.get("users", []), "read_only": bool(share.get("read_only")),
            "last": {"at": last["at"], "username": last["username"], "user_uid": last["user_uid"]}
            if last is not None else None}


def rows(conn: Connection, cfg: dict) -> list[dict]:
    """Todas las carpetas (:func:`row_of`), con lo último que pasó dentro de cada una (una consulta por carpeta)."""
    shares = cfg["storage"]["shares"]
    lasts = audit.last_under(conn, [f"{s['address']}:/" for s in shares])
    return [row_of(cfg, s, lasts.get(f"{s['address']}:/")) for s in shares]


def bucket_of(row: dict, key: str) -> bool:
    return {"all": True, "problems": row["state"] == "bad", "full": row["quota_tone"] in ("warn", "bad"),
            "read_only": row["read_only"], "open": row["open"]}[key]


def buckets(items: list[dict]) -> list[dict]:
    """Los filtros con cuántas entran en cada uno (los vacíos, salvo «Todas», no se enseñan)."""
    out = []
    for key, label in BUCKETS.items():
        n = sum(1 for r in items if bucket_of(r, key))
        if n or key == "all":
            out.append({"key": key, "label": label, "count": n})
    return out


def filtered(items: list[dict], show: str, query: str) -> list[dict]:
    """Las del filtro ``show`` cuyo nombre, dirección, ruta o quién entra contiene ``query`` (sin acentos ni
    mayúsculas; quién entra viene en cada fila como ``who_text``)."""
    q = fold(query or "")
    return [r for r in items if bucket_of(r, show if show in BUCKETS else "all")
            and (not q or q in fold(" ".join(str(x) for x in (r["share"].get("label"), r["share"]["address"],
                                                               r["where"]["text"], r.get("who_text", "")))))]


def people_inside(conn: Connection, cfg: dict) -> int:
    """Cuántas cuentas habilitadas entran en alguna carpeta compartida."""
    shares = cfg["storage"]["shares"]
    count = 0
    for user in people.list_all(conn, enabled=True):
        groups = storage.effective_groups(user)
        if any(storage.share_access(s, user["uid"], groups) != "none" for s in shares):
            count += 1
    return count


def band(items: list[dict], inside: int) -> dict:
    """La banda: ``tone`` (bad si alguna no existe, warn si alguna está casi llena, ok; off sin ninguna), las cifras
    y la primera con problemas (``first``), para «Ver la que falla»."""
    if not items:
        return {"tone": "off", "total": 0}
    bad = [r for r in items if r["state"] == "bad"]
    full = [r for r in items if r["quota_tone"] in ("warn", "bad")]
    on_disk = sum(1 for r in items if r["where"]["kind"] == "disk")
    return {"tone": "bad" if bad else "warn" if full else "ok", "total": len(items), "bad": len(bad),
            "full": len(full), "on_disk": on_disk, "elsewhere": len(items) - on_disk, "inside": inside,
            "used": sum(r["used"] or 0 for r in items), "first": (bad or full or [None])[0]}


def story(conn: Connection, cfg: dict, share: dict) -> list[dict]:
    """«Lo que ha pasado» en la carpeta: lo último de la auditoría dentro de ella y en la carpeta misma (crearla,
    cambiar quién entra), por días, para la cronología común (``admin/settings/_timeline.html``)."""
    zone = zone_of(cfg)
    groups: dict = {}
    order = []
    today = utcnow().astimezone(zone).date()
    for row in audit.under(conn, f"{share['address']}:/", share["address"], STORY_SHOWN):
        day = parse_iso(row["at"]).astimezone(zone).date()
        # Sobre qué, sin repetir la carpeta: la ruta dentro de ella o, si es ella misma, su nombre
        said = sentence(row, target=split_target(row["target"])[1] or share.get("label") or share["address"])
        item = {"kind": row["action"] if row["action"] in ICONS else "other", "first_at": row["at"], "last_at": row["at"],
                "who": said["who"], "username": row["username"], "user_uid": row["user_uid"], "parts": said["parts"]}
        if day not in groups:
            groups[day] = {"day": day, "today": day == today, "yesterday": (today - day).days == 1,
                           "items": []}
            order.append(day)
        groups[day]["items"].append(item)
    return [groups[d] for d in order]

