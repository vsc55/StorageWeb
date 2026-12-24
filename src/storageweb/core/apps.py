"""*Seguridad → API y WebDAV*: lo que enseña la página y no tiene otra casa. Cómo entran los programas (los
tokens, de :mod:`core.tokens`; lo que hicieron, de la auditoría) y con qué se conectan (el último programa de cada
token, ``api_tokens.last_user_agent``); los equipos con la extensión de VS Code; lo que necesitan las aplicaciones (la
dirección pública, HTTPS, la unidad de red…) y la prueba de la unidad de red (``check_drive``: una petición a la propia
dirección, como la haría un cliente).

Solo lee (y la prueba guarda su resultado en ``maintenance_state['webdav_check']``)."""
from __future__ import annotations

import re
import time
from sqlite3 import Connection
from urllib.parse import urlsplit

from .. import httpclient, providers
from ..clock import iso_ago, iso_in, now_iso, parse_iso, tz_offset, zone_of
from ..i18n import _, _l
from .. import changes
from . import alerts, audit, connect, maintenance, periods, tokens
from .audit.details import split_target

CHECK_KEY = "webdav_check"             # maintenance_state: la última «Probar la conexión»
SOON_DAYS = 30                         # «caducan pronto»

# Con qué programa se conecta cada token, por su User-Agent (en orden: el primero que encaja). La extensión de VS Code
# se presenta como «StorageWeb-Sync/<versión> (<editor>; <equipo>)» (desde la 0.8.1; las de antes, solo por el nombre
# de sus tokens)
AGENT = "storageweb-sync/"
PROGRAMS = (
    ("vscode", _l("Visual Studio Code"), (AGENT,)),
    ("windows", _l("Windows Explorer"), ("microsoft-webdav-miniredir", "microsoft office")),
    ("macos", _l("macOS Finder"), ("webdavfs", "webdavlib", "cfnetwork", "darwin")),
    ("linux", _l("Linux file manager"), ("gvfs", "davfs2", "dolphin", "kio")),
    ("rclone", "rclone", ("rclone",)),
    ("cyberduck", "Cyberduck", ("cyberduck", "mountain duck")),
    ("winscp", "WinSCP", ("winscp",)),
    ("curl", "curl", ("curl/",)),
    ("script", _l("A script (Python, PowerShell…)"), ("python", "powershell", "requests", "aiohttp", "go-http", "okhttp")),
    ("browser", _l("A browser"), ("mozilla/",)),
)
PROGRAM_LABELS = {key: label for key, label, _words in PROGRAMS} | {"other": _l("Another program")}
VIA_LABELS = {"api": _l("API"), "webdav": _l("WebDAV"), "vscode": _l("VS Code")}


# Lo que cambia la página aunque no lo haga un programa: tokens nuevos, revocados o rotados, aplicaciones que se
# conectan y la prueba de la unidad de red
LIVE_ACTIONS = frozenset({"api_token_created", "api_token_revoked", "api_token_rotated", "app_authorized",
                          "webdav_checked"})


@audit.listen
def _live(conn: Connection, event: dict) -> None:
    """La página, abierta, se pone al día sola (static/js/live.js): lo que hace un programa (con un token o por la
    unidad de red: lo que cuenta *Ahora*) y :data:`LIVE_ACTIONS`."""
    detail = event.get("detail") or ""
    if event["action"] in LIVE_ACTIONS or detail.startswith("webdav") or "token=" in detail:
        changes.bump(changes.APPS)


def program_of(token) -> str:
    """Con qué se conecta ``token`` (una de :data:`PROGRAMS` u ``other``): por su nombre si es de la extensión de VS
    Code; si no, por su último User-Agent."""
    if is_vscode(token["label"]):
        return "vscode"
    agent = (token["last_user_agent"] or "").lower()
    for key, _label, words in PROGRAMS:
        if words and any(w in agent for w in words):
            return key
    return "other"


def is_vscode(label: str) -> bool:
    """Si un token es de la extensión de VS Code (por su nombre, :func:`connect.device_of`)."""
    return connect.device_of(label) is not None


def is_extension_agent(user_agent: str | None) -> bool:
    """Si quien pide se presenta como la extensión de VS Code (:data:`AGENT`)."""
    return (user_agent or "").lower().startswith(AGENT)


# Lo que hace la extensión queda marcado en la auditoría (``… app=vscode token=<nombre>``, web/guards/auditing): su
# historia no depende de que el token siga existiendo (revocado o caducado, lo hecho con él sigue siendo de VS Code)
EXTENSION_MARK = audit.EXTENSION_MARK


def from_extension(row) -> bool:
    """Si un suceso de la auditoría lo hizo la extensión de VS Code: lleva su marca o es de un token que creó ella."""
    detail = row["detail"] or ""
    return f" {EXTENSION_MARK} token=" in f" {detail}" or is_vscode(_token_of(detail))


def is_vscode_token(token) -> bool:
    """Si un token lo usa la extensión de VS Code: lo creó ella (su nombre) o es uno hecho a mano con el que la
    extensión se presentó (su último programa, :func:`is_extension_agent`)."""
    return is_vscode(token["label"]) or is_extension_agent(token["last_user_agent"])


def agent_device(user_agent: str | None) -> str:
    """El equipo que dice el User-Agent de la extensión («StorageWeb-Sync/0.8.1 (Code 1.99; PC-ANA)» → «PC-ANA»)."""
    found = re.search(r"\(([^()]*)\)", user_agent or "") if is_extension_agent(user_agent) else None
    parts = found.group(1).split(";") if found else []
    return parts[-1].strip()[:80] if len(parts) > 1 else ""


def _valid(rows, max_days: int, now_iso: str) -> list:
    """Los que siguen valiendo (por su fecha o por la política), con cuándo dejan de valer."""
    return [{**dict(t), "expires_at": tokens.expiry(t, max_days)} for t in rows if tokens.valid(t, max_days, now_iso)]


def overview(conn: Connection, cfg: dict, period: str = periods.DEFAULT) -> dict:
    """Lo de la pestaña *Ahora* y la banda: cifras de los tokens (de ahora), y del periodo elegido (:mod:`periods`) lo
    hecho por los programas por vía (API, unidad de red, VS Code; en columnas por hora, día o semana, de la
    auditoría), con qué programas se conectan y la cronología: cada token (o la unidad de red con la contraseña de una
    cuenta) con lo que hizo seguido en una línea, y cuándo se creó, rotó o revocó cada token; sin la extensión de VS
    Code, que tiene la suya (:func:`vscode_overview`)."""
    sec = cfg["security"]
    now = now_iso()
    valid = _valid(tokens.list_all(conn), sec["api_token_max_days"], now)
    by_scope = {s: sum(t["scope"] == s for t in valid) for s in tokens.SCOPES}
    admin = sorted((t for t in valid if t["scope"] == "admin"), key=lambda t: t["expires_at"] or "9999")
    soon_limit = iso_in(days=SOON_DAYS)
    soon = sorted((t for t in valid if t["expires_at"] and t["expires_at"] <= soon_limit), key=lambda t: t["expires_at"])
    unused_days = sec.get("api_token_unused_days") or 0
    unused = ([t for t in valid if (t["last_used_at"] or t["created_at"]) < iso_ago(days=unused_days)]
              if unused_days else [])
    drive_day = sum(r["n"] for r in audit.via_per_day(conn, tz_offset(cfg), iso_ago(hours=24))
                    if r["via"] in ("webdav", "vscode"))
    # Lo del periodo: lo hecho por vía y la cronología
    zone = zone_of(cfg)
    frame, rows = _period_rows(conn, period, zone)
    by_label = {t["label"]: t for t in tokens.list_all(conn)}

    def via_of(row) -> str:
        if from_extension(row):
            return "vscode"
        return "webdav" if (row["detail"] or "").startswith("webdav") else "api"
    counts = [{v: 0 for v in VIA_LABELS} for _ in frame.starts]
    for row in rows:
        if row["action"] in TOKEN_EVENTS:
            continue
        at = frame.place(row["at"])
        if at is not None:
            counts[at][via_of(row)] += 1
    columns = frame.columns(counts)
    totals = {via: sum(c["parts"][via] for c in columns) for via in VIA_LABELS}
    # La cronología, sin la extensión de VS Code (tiene la suya, con sus equipos, en Seguridad → VS Code): ni lo que hizo
    # (su marca o un token suyo) ni las altas, renovaciones y bajas de sus tokens. El gráfico sí la cuenta
    extension = {_token_of(row["detail"]) for row in rows if row["action"] not in TOKEN_EVENTS and from_extension(row)}

    def key_of(row) -> str:
        if from_extension(row):
            return ""
        return _token_of(row["detail"]) or (f"@{row['username']}" if (row["detail"] or "").startswith("webdav") else "")

    def not_extension(label: str) -> bool:
        token = by_label.get(label)
        return not (is_vscode(label) or label in extension or (token is not None and is_vscode_token(token)))
    items = _runs(rows, key_of, keep=not_extension)
    for item in items:
        token = by_label.get(item["token"])
        item["via"] = via_of(item["row"]) if item["kind"] == "sync" else ""
        item["program"] = program_of(token) if token else ""
        item["password"] = item["token"].startswith("@")
    # Con qué programa: los tokens usados en el periodo, por programa, cuántas personas
    used = [{**dict(t), "program": program_of(t)} for t in tokens.used_since(conn, frame.since or "0000")]
    programs: dict[str, set] = {}
    for t in used:
        programs.setdefault(t["program"], set()).add(t["user_id"])
    clients = sorted(({"key": k, "label": PROGRAM_LABELS[k], "people": len(v)} for k, v in programs.items()),
                     key=lambda c: -c["people"])
    most = max((c["people"] for c in clients), default=0) or 1
    for c in clients:
        c["percent"] = round(c["people"] * 100 / most)
    return {"valid": len(valid), "by_scope": by_scope, "admin": admin, "soon": soon, "unused": unused,
            "unused_days": unused_days, "period": frame.period, "step": frame.step, "columns": columns,
            "totals": totals, "total": sum(totals.values()), "drive_day": drive_day, "clients": clients,
            "timeline": periods.by_day(items, zone), "devices": sum(is_vscode_token(t) for t in valid)}


# Lo que hicieron los programas, por tipo (las series del gráfico de VS Code y el resumen de cada línea de las
# cronologías, en este orden): de la acción de la auditoría
OPS = {"upload": "up", "edit": "up", "mkdir": "up", "download": "down", "delete": "del"}
OP_KEYS = ("up", "down", "del", "other")
OP_LABELS = {"up": _l("Uploaded"), "down": _l("Downloaded"), "del": _l("Deleted"), "other": _l("Other")}
# La historia de un token en las cronologías: la acción de la auditoría → su ``kind`` (created: su nombre en el
# objetivo y cómo en el detalle; rotated: mismo nombre, otro valor —Mi perfil o reutilizado al conectar—; revoked: su
# nombre en el detalle)
TOKEN_KINDS = {"api_token_created": "created", "api_token_rotated": "rotated", "api_token_revoked": "revoked"}
TOKEN_EVENTS = tuple(TOKEN_KINDS)
TIMELINE = 10                     # *Ahora*: los últimos sucesos de las cronologías
RUN_GAP_MINUTES = 30              # lo hecho por un mismo token así de seguido, una línea


def _token_of(detail: str | None) -> str:
    """El nombre del token de un suceso («webdav token=Visual Studio Code (PC)» → «Visual Studio Code (PC)»)."""
    found = re.search(r"token=(.+)$", detail or "")
    return found.group(1).strip() if found else ""


def _period_rows(conn: Connection, period: str, zone) -> tuple:
    """El periodo (:mod:`periods`; con todo, desde lo más antiguo que hay) y lo hecho en él por los programas."""
    frame = periods.frame(period, zone)
    rows = audit.program_activity(conn, frame.since)
    if frame.period == "all" and rows:
        frame = periods.frame(period, zone, oldest=rows[-1]["at"])
    return frame, rows


def _runs(rows, key_of, keep=lambda key: True) -> list[dict]:
    """La cronología de los *Ahora* (lo más reciente primero, como mucho :data:`TIMELINE`): lo hecho seguido con un
    mismo token (``key_of(row)``: su nombre o otra clave; vacío = no cuenta), a menos de :data:`RUN_GAP_MINUTES` del
    siguiente, en una línea (``kind`` ``sync``, ``ops`` por tipo, ``first``/``last``); y cuándo se creó un token
    (``created``, ``how``: ``connect``, ``connect-desktop`` o hecho a mano), se rotó (``rotated``) o se revocó
    (``revoked``): :data:`TOKEN_KINDS`. ``keep(clave)``
    deja fuera los de otros (VS Code: solo los suyos)."""
    items: list[dict] = []
    for row in rows:                                # lo más reciente primero
        if row["action"] in TOKEN_EVENTS:
            kind = TOKEN_KINDS[row["action"]]
            name = row["detail"] if kind == "revoked" else row["target"]
            if not name or not keep(name):
                continue
            if len(items) < TIMELINE:
                items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "token": name, "row": row,
                              "how": row["detail"] if kind != "revoked" else ""})
            continue
        key = key_of(row)
        if not key or not keep(key):
            continue
        op = OPS.get(row["action"], "other")
        last = items[-1] if items else None
        if (last and last["kind"] == "sync" and last["token"] == key
                and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
            last["first_at"] = row["at"]
            last["ops"][op] += 1
            continue
        if len(items) >= TIMELINE:
            break
        items.append({"kind": "sync", "first_at": row["at"], "last_at": row["at"], "token": key, "row": row,
                      "ops": {**{k: 0 for k in OP_KEYS}, op: 1}})
    return items


# «Conectado ahora»: la extensión pidió algo hace menos de esto (abierta, consulta el servidor cada
# storageweb.pollSeconds, 60 s de serie y 15 como poco, y cada petición apunta el último uso del token)
ONLINE_MINUTES = 5


def devices(conn: Connection, cfg: dict) -> list[dict]:
    """Los equipos con la extensión de VS Code: sus tokens vigentes (``device``, la persona, cuándo se usó, cuándo
    caduca, ``online`` si está conectado ahora (:data:`ONLINE_MINUTES`), ``state`` (``online``, ``recent``, ``idle`` —sin
    usar en ``security.api_token_unused_days`` días, el mismo aviso de tokens sin usar— o ``never``), ``version`` y
    ``editor`` (lo que dice la
    extensión de sí misma, :func:`agent_parts`), ``last_ip`` (la del último uso) y ``how``: ``connect`` desde el navegador,
    ``connect-desktop`` con la cuenta del sistema o ``token``, uno hecho a mano con el que se presentó la extensión)."""
    valid = [t for t in _valid(tokens.list_all(conn), cfg["security"]["api_token_max_days"], now_iso())
             if is_vscode_token(t)]
    how = audit.app_tokens_created(conn, sorted({t["label"] for t in valid}))
    online_since = iso_ago(minutes=ONLINE_MINUTES)
    unused_days = cfg["security"].get("api_token_unused_days") or 0
    idle_before = iso_ago(days=unused_days) if unused_days else ""
    for t in valid:
        t["online"] = bool(t["last_used_at"]) and t["last_used_at"] >= online_since
        t["state"] = ("online" if t["online"] else "never" if not t["last_used_at"]
                      else "idle" if t["last_used_at"] < idle_before else "recent")
        t["version"], t["editor"] = agent_parts(t["last_user_agent"])
        # Su equipo: el del nombre (los que crea la conexión) o el que dice la extensión; si no, el nombre del token
        t["device"] = connect.device_of(t["label"]) or agent_device(t["last_user_agent"]) or t["label"]
        # Cómo se conectó: desde el navegador, con la cuenta del equipo o con un token hecho a mano
        t["how"] = how.get(t["label"]) or ("" if is_vscode(t["label"]) else "token")
    return sorted(valid, key=lambda t: t["last_used_at"] or "", reverse=True)


# Cómo se conectó cada equipo («Cómo se conectó» de la tabla) → la cifra de *Ahora*
DEVICE_HOW = {"connect": "browser", "connect-desktop": "computer", "token": "token"}


def agent_parts(user_agent: str | None) -> tuple[str, str]:
    """La versión de la extensión y el editor que dice su User-Agent («StorageWeb-Sync/0.8.1 (Visual Studio Code 1.99;
    PC)» → «0.8.1», «Visual Studio Code»); ``("", "")`` si no es de la extensión."""
    if not is_extension_agent(user_agent):
        return "", ""
    version = user_agent[len(AGENT):].split(" ", 1)[0].strip()[:20]
    found = re.search(r"\(([^()]*)\)", user_agent)
    editor = found.group(1).split(";")[0].strip() if found else ""
    return version, re.sub(r"\s+[\d.]+$", "", editor)[:60]


def vscode_overview(conn: Connection, cfg: dict, period: str = periods.DEFAULT, *, found: list | None = None) -> dict:
    """*Seguridad → VS Code → Ahora* (solo datos) en el periodo elegido (:mod:`periods`): los equipos y
    sus personas, los activos y lo que hizo la extensión en el periodo (por tipo: subir, bajar, borrar, lo demás; en
    columnas por hora, día o semana), los que caducan en 30 días, con qué versiones y editores (lo que dice su
    User-Agent) y la cronología (:func:`_runs`): cada persona y equipo con lo que hizo seguido en una línea y cómo
    entra (``how``: navegador, cuenta de Windows o token hecho a mano), cuándo se conectó y cuándo se desconectó."""
    found = devices(conn, cfg) if found is None else found       # ``found``: el de la página, ya calculado
    zone = zone_of(cfg)
    frame, rows = _period_rows(conn, period, zone)
    by_label = {d["label"]: d for d in found}
    # Lo de la extensión: lo que lleva su marca (aunque el token ya no exista); sus tokens, los de hoy y los que usó
    used = {_token_of(row["detail"]) for row in rows if row["action"] not in TOKEN_EVENTS and from_extension(row)}

    def mine(label: str) -> bool:
        return label in by_label or label in used or is_vscode(label)

    def key_of(row) -> str:
        return _token_of(row["detail"]) if from_extension(row) else ""
    counts = [{k: 0 for k in OP_KEYS} for _ in frame.starts]
    active, total_ops = set(), {k: 0 for k in OP_KEYS}
    for row in rows:
        name = key_of(row)
        if row["action"] in TOKEN_EVENTS or not name:
            continue
        op = OPS.get(row["action"], "other")
        at = frame.place(row["at"])
        if at is not None:
            counts[at][op] += 1
        total_ops[op] += 1
        active.add(name)
    items = _runs(rows, key_of, keep=mine)
    for item in items:                              # el equipo y cómo entra: el de hoy, el de su nombre o el nombre
        known = by_label.get(item["token"])
        item["device"] = (known["device"] if known else connect.device_of(item["token"])) or item["token"]
        if item["kind"] != "created":
            item["how"] = known["how"] if known else ""
    soon = iso_in(days=SOON_DAYS)

    def tally(key):
        found_by: dict[str, int] = {}
        for d in found:
            value = agent_parts(d["last_user_agent"])[key]
            if value:
                found_by[value] = found_by.get(value, 0) + 1
        most = max(found_by.values(), default=0) or 1
        return [{"label": k, "count": n, "percent": round(n * 100 / most)}
                for k, n in sorted(found_by.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {"period": frame.period, "step": frame.step, "total": len(found), "people": len({d["user_id"] for d in found}),
            "active": len(active), "how": {key: sum(DEVICE_HOW.get(d["how"]) == key for d in found)
                                         for key in ("browser", "computer", "token")},
            "soon": sum(bool(d["expires_at"]) and d["expires_at"] <= soon for d in found),
            "columns": frame.columns(counts), "operations": sum(total_ops.values()), "totals": total_ops,
            "versions": tally(0), "editors": tally(1), "timeline": periods.by_day(items, zone)}


DETAIL_DAYS = 30                  # la ficha de un equipo: lo hecho y las carpetas, en estos días
DETAIL_IPS = 8                    # las direcciones desde las que entró (las de uso más reciente)
DETAIL_FOLDERS = 6                # las carpetas que más toca
DETAIL_LAST = 8                   # los últimos archivos
_UPLOADED = re.compile(r"^[a-z-]+:(\d+)\b")       # «webdav:236560 …»: lo que se subió, en bytes (web/writing.py)


def device_detail(conn: Connection, vscode_device: dict) -> dict:
    """La ficha de un equipo (*Seguridad → VS Code → Conexión*, al abrir su fila), de la auditoría de su token
    (:func:`audit.token_history`): desde qué direcciones entró (cuántas veces y la última), lo que hizo en
    :data:`DETAIL_DAYS` días (por tipo y lo subido en bytes), las carpetas que más toca (la raíz y su primer nivel), la
    historia del token (creado, rotado, revocado: :data:`TOKEN_KINDS`) y los últimos archivos."""
    rows = audit.token_history(conn, vscode_device["label"])
    since = iso_ago(days=DETAIL_DAYS)
    ips: dict[str, dict] = {}
    ops = {k: 0 for k in OP_KEYS}
    uploaded = 0
    folders: dict[str, int] = {}
    history, last = [], []
    for row in rows:                                 # lo más reciente primero
        if row["action"] in TOKEN_KINDS:
            history.append({"kind": TOKEN_KINDS[row["action"]], "at": row["at"], "how": row["detail"] or "",
                            "username": row["username"], "user_uid": row["user_uid"]})
            continue
        if row["ip"]:
            seen = ips.setdefault(row["ip"], {"ip": row["ip"], "count": 0, "last_at": row["at"], "first_at": row["at"]})
            seen["count"] += 1
            seen["first_at"] = row["at"]
        target = row["target"] or ""
        if len(last) < DETAIL_LAST and ":/" in target:
            last.append({"at": row["at"], "op": OPS.get(row["action"], "other"), "action": row["action"], "target": target})
        if row["at"] < since:
            continue
        op = OPS.get(row["action"], "other")
        ops[op] += 1
        size = _UPLOADED.match(row["detail"] or "") if row["action"] == "upload" else None
        uploaded += int(size.group(1)) if size else 0
        address, rel = split_target(target)
        if address:
            top = rel.split("/", 1)[0] if "/" in rel else ""
            key = f"{address}:/{top}" if top else f"{address}:/"
            folders[key] = folders.get(key, 0) + 1
    most = max(folders.values(), default=0) or 1
    return {"ips": sorted(ips.values(), key=lambda s: s["last_at"], reverse=True)[:DETAIL_IPS], "ip_count": len(ips),
            "ops": ops, "operations": sum(ops.values()), "uploaded": uploaded, "days": DETAIL_DAYS,
            "folders": [{"path": k, "count": n, "percent": round(n * 100 / most)}
                        for k, n in sorted(folders.items(), key=lambda kv: -kv[1])[:DETAIL_FOLDERS]],
            "history": history, "last": last}


def desktop_methods(cfg: dict) -> list:
    """Los métodos de inicio de sesión con los que una aplicación entra con la cuenta del sistema (``AuthMethod.desktop``):
    se encienden en su tarjeta de *Inicio de sesión*; aquí solo se ven."""
    return [m for m in providers.methods() if m.enabled(cfg) and m.desktop(m.section(cfg))]


def desktop_capable(cfg: dict) -> list:
    """Los métodos de inicio de sesión que pueden dejar entrar con la cuenta del sistema (tienen el ajuste
    ``desktop_sign_in``, encendido o no): adonde lleva «Cambiar» (su campo en *Inicio de sesión*)."""
    return [m for m in providers.methods() if "desktop_sign_in" in (m.section(cfg) or {})]


def needs(cfg: dict, external: str) -> list[dict]:
    """Lo que necesitan las aplicaciones para encontrar este servidor y fiarse de él: ``{key, ok, title, text, page}``
    (la página donde se arregla). ``external``: la dirección con la que se ve el servidor ahora."""
    sec, public = cfg["security"], (cfg.get("network") or {}).get("public_url") or ""
    seen = urlsplit(public or external)
    # Este mismo equipo vale sin HTTPS (las aplicaciones lo aceptan para probar: la extensión, solo https o loopback)
    loopback = (seen.hostname or "") in ("localhost", "127.0.0.1", "::1")
    https = seen.scheme == "https" or loopback
    return [
        {"key": "public_url", "ok": bool(public), "page": "network", "title": _("Public address"),
         "text": public or _("Not set: the «Open in VS Code» links and the passkeys use the address of each request.")},
        {"key": "https", "ok": https, "page": "network", "title": _("HTTPS"),
         "text": _("Applications send their token in every request: only over HTTPS.") if not https
         else (_("This same computer: fine for trying it out.") if loopback and seen.scheme != "https"
               else _("Connections are encrypted."))},
        {"key": "api_tokens", "ok": bool(sec["api_tokens"]), "page": "clients", "title": _("API tokens"),
         "text": _("Allowed.") if sec["api_tokens"] else _("Off: no application can connect.")},
        {"key": "webdav", "ok": bool(sec["webdav"]), "page": "clients", "title": _("WebDAV"),
         "text": _("On: VS Code and the other programs use it.") if sec["webdav"]
         else _("Off: VS Code and the other programs cannot reach the files.")},
    ]


def check_drive(conn: Connection, url: str) -> dict:
    """«Probar la conexión»: ``OPTIONS`` a la dirección de la unidad de red, como un cliente (desde este mismo servidor:
    si no contesta, tampoco lo hará para nadie que use esa dirección). ``{at, ok, url, ms, status, error, https}``;
    se guarda (la pestaña enseña la última)."""
    started = time.monotonic()
    found = {"at": now_iso(), "url": url, "https": urlsplit(url).scheme == "https", "ok": False, "ms": None,
             "status": None, "error": ""}
    try:
        answer = httpclient.fetch(url, method="OPTIONS", timeout=10)
    except httpclient.HTTPFailure as exc:
        found["error"] = str(exc) or _("No answer.")
    else:
        found.update(status=answer.status, ms=round((time.monotonic() - started) * 1000))
        dav = {k.lower(): v for k, v in answer.headers.items()}.get("dav", "")
        found["ok"] = answer.status < 400 and "1" in dav
        if not found["ok"]:
            found["error"] = (_("It answers, but not as WebDAV (HTTP %(status)s): a proxy in between may "
                                "be stopping it.", status=answer.status))
    maintenance.put_state(conn, CHECK_KEY, found)
    return found


@alerts.source("apps", order=82)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Lo que pone en naranja *Seguridad → API y WebDAV* y *Seguridad → Extensión de VS Code*, un aviso informativo con
    punto por cosa: lo que les falta a las aplicaciones (:func:`needs`, con la dirección pública: sin ella, si es HTTPS
    no se sabe), la última prueba de la unidad de red fallida, WebDAV apagado para VS Code o esta instalación sin la
    extensión."""
    from ..settings import vscode_client  # noqa: PLC0415
    sec = ctx.cfg.get("security")
    if not sec or "webdav" not in sec:
        return []
    public = (ctx.cfg.get("network") or {}).get("public_url") or ""
    missing = [n for n in needs(ctx.cfg, public) if not n["ok"] and (n["key"] != "https" or public)]
    out = []
    if missing:
        out.append(alerts.alert("info", "apps_missing", _("The applications are missing something"),
                                ", ".join(str(n["title"]) for n in missing), "clients", _("See what"), mark=True))
    check = (ctx.maint_state or {}).get(CHECK_KEY)
    if sec["webdav"] and check and not check.get("ok"):
        out.append(alerts.alert("info", "webdav_check_failed", _("The last test of WebDAV failed"),
                                str(check.get("error") or ""), "clients", _("Test it again"),
                                mark=True))
    if not sec["webdav"]:
        out.append(alerts.alert("info", "vscode_no_webdav", _("VS Code cannot synchronize: WebDAV is off"),
                                _("The extension reaches the files through WebDAV."), "vscode", _("See it"), mark=True))
    elif not vscode_client.known():
        out.append(alerts.alert("info", "vscode_unknown", _("This installation does not have the VS Code extension"),
                                _("What the server proposes and requires cannot be checked here."), "vscode",
                                _("See it"), mark=True))
    return out
