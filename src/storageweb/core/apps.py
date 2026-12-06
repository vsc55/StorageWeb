"""*Seguridad → Aplicaciones y API*: lo que enseña la página y no tiene otra casa. Cómo entran los programas (los
tokens, de :mod:`core.tokens`; lo que hicieron, de la auditoría) y con qué se conectan (el último programa de cada
token, ``api_tokens.last_agent``); los equipos con la extensión de VS Code; lo que necesitan las aplicaciones (la
dirección pública, HTTPS, la unidad de red…) y la prueba de la unidad de red (``check_drive``: una petición a la propia
dirección, como la haría un cliente).

Solo lee (y la prueba guarda su resultado en ``maintenance_state['webdav_check']``)."""
from __future__ import annotations

import threading
import time
from datetime import date, datetime, time as day_time, timezone
from sqlite3 import Connection
from urllib.parse import urlsplit

from .. import httpclient, providers
from ..clock import iso, iso_ago, iso_in, now_iso, zone_of
from ..i18n import _, _l
from .. import changes
from . import audit, maintenance, tokens

VSCODE = "Visual Studio Code"          # core/connect.CLIENTS: sus tokens se llaman «Visual Studio Code (equipo)»
CHECK_KEY = "webdav_check"             # maintenance_state: la última «Probar la conexión»
DAYS = 30                              # el gráfico de uso
SOON_DAYS = 30                         # «caducan pronto»
CLIENT_DAYS = 7                        # «con qué se conectan»
RECENT_ROWS = 6                        # «tokens usados últimamente»

# Con qué programa se conecta cada token, por su User-Agent (en orden: el primero que encaja). Los tokens de la
# extensión se reconocen por su nombre (Node no dice quién es)
PROGRAMS = (
    ("vscode", _l("Visual Studio Code"), ()),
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
VIA_LABELS = {"api": _l("API"), "webdav": _l("Network drive"), "vscode": _l("VS Code")}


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
    if is_vscode(token["name"]):
        return "vscode"
    agent = (token["last_agent"] or "").lower()
    for key, _label, words in PROGRAMS:
        if words and any(w in agent for w in words):
            return key
    return "other"


def is_vscode(name: str) -> bool:
    return name == VSCODE or name.startswith(VSCODE + " (")


def _valid(rows, max_days: int, now: str) -> list:
    """Los que siguen valiendo (por su fecha o por la política), de cuentas activas."""
    found = []
    for t in rows:
        expires = tokens.effective_expiry(t, tokens.max_days_of(t, max_days))
        if expires and expires <= now:
            continue
        found.append({**dict(t), "expires": expires})
    return found


def overview(conn: Connection, cfg: dict) -> dict:
    """Lo de la pestaña *Ahora* y la banda: cifras de los tokens, el uso por día y vía (:data:`DAYS` días, de la
    auditoría), los tokens usados últimamente y con qué programas se conectan (:data:`CLIENT_DAYS` días)."""
    from .overview import local_days, tz_offset  # noqa: PLC0415 (overview importa medio core)
    sec = cfg["security"]
    now = now_iso()
    valid = _valid(tokens.list_all(conn), sec["api_token_max_days"], now)
    by_scope = {s: sum(t["scope"] == s for t in valid) for s in tokens.SCOPES}
    admin = sorted((t for t in valid if t["scope"] == "admin"), key=lambda t: t["expires"] or "9999")
    soon_limit = iso_in(days=SOON_DAYS)
    soon = sorted((t for t in valid if t["expires"] and t["expires"] <= soon_limit), key=lambda t: t["expires"])
    unused_days = sec.get("api_token_unused_days") or 0
    unused = ([t for t in valid if (t["last_used_at"] or t["created_at"]) < iso_ago(days=unused_days)]
              if unused_days else [])
    # El uso por día: una columna por día con un tramo por vía (API, unidad de red, VS Code)
    labels = local_days(cfg, DAYS)
    per_day = _usage(conn, cfg, labels, tz_offset(cfg))
    top = max((sum(v.values()) for v in per_day.values()), default=0) or 1
    columns = [{"day": d, "parts": per_day[d], "total": sum(per_day[d].values()),
                "h": round(sum(per_day[d].values()) * 100 / top)} for d in labels]
    totals = {via: sum(c["parts"][via] for c in columns) for via in VIA_LABELS}
    drive_day = sum(r["n"] for r in audit.via_per_day(conn, tz_offset(cfg), iso_ago(hours=24))
                    if r["via"] in ("webdav", "vscode"))
    # Lo usado: los últimos y con qué programa; y por programa, cuántas personas en CLIENT_DAYS días
    used = [{**dict(t), "program": program_of(t)} for t in tokens.used_since(conn, iso_ago(days=365))]
    week = [t for t in used if t["last_used_at"] >= iso_ago(days=CLIENT_DAYS)]
    programs: dict[str, set] = {}
    for t in week:
        programs.setdefault(t["program"], set()).add(t["user_id"])
    clients = sorted(({"key": k, "label": PROGRAM_LABELS[k], "people": len(v)} for k, v in programs.items()),
                     key=lambda c: -c["people"])
    most = max((c["people"] for c in clients), default=0) or 1
    for c in clients:
        c["percent"] = round(c["people"] * 100 / most)
    return {"valid": len(valid), "by_scope": by_scope, "admin": admin, "soon": soon, "unused": unused,
            "unused_days": unused_days, "columns": columns, "totals": totals, "total": sum(totals.values()),
            "drive_day": drive_day, "recent": used[:RECENT_ROWS], "clients": clients,
            "devices": sum(is_vscode(t["name"]) for t in valid)}


# Los días ya pasados del gráfico de uso no cambian: se cuentan una vez por proceso (por base de datos y zona
# horaria) y luego solo se cuenta hoy. Contar 30 días de una unidad de red con mucho uso son decenas de miles de filas
_PAST: dict[tuple, dict[str, dict]] = {}
_PAST_LOCK = threading.Lock()


def _start_of(day: str, zone) -> str:
    """El primer instante de ``day`` (en la zona ``zone``), en UTC: el límite de la consulta."""
    return iso(datetime.combine(date.fromisoformat(day), day_time(0), zone).astimezone(timezone.utc))


def _usage(conn: Connection, cfg: dict, labels: list[str], offset: str) -> dict[str, dict]:
    """Por cada día de ``labels`` (el último, hoy), cuánto se hizo por cada vía (:data:`VIA_LABELS`). Los días ya
    pasados salen de :data:`_PAST` si ya se contaron; se pregunta a la auditoría desde el primero que falte."""
    key, today, zone = (cfg.get("database"), offset), labels[-1], zone_of(cfg)
    with _PAST_LOCK:
        known = dict(_PAST.get(key, {}))
    missing = [d for d in labels[:-1] if d not in known]
    since = _start_of(missing[0] if missing else today, zone)
    found = {d: {"api": 0, "webdav": 0, "vscode": 0} for d in labels if d >= (missing[0] if missing else today)}
    for row in audit.via_per_day(conn, offset, since):
        if row["d"] in found:
            found[row["d"]][row["via"]] += row["n"]
    past = {d: parts for d, parts in found.items() if d != today}
    if past:
        with _PAST_LOCK:
            kept = _PAST.setdefault(key, {})
            kept.update(past)
            for old in [d for d in kept if d < labels[0]]:       # lo que ya salió del gráfico
                del kept[old]
    return {d: dict(found.get(d) or known[d]) for d in labels}


def forget() -> None:
    """Olvida los días contados (las pruebas)."""
    with _PAST_LOCK:
        _PAST.clear()


def devices(conn: Connection, cfg: dict) -> list[dict]:
    """Los equipos con la extensión de VS Code: sus tokens vigentes (``device``, la persona, cuándo se usó, cuándo
    caduca y ``how``: ``connect`` desde el navegador o ``connect-desktop`` con la cuenta del sistema)."""
    valid = [t for t in _valid(tokens.list_all(conn), cfg["security"]["api_token_max_days"], now_iso())
             if is_vscode(t["name"])]
    how = audit.app_tokens_created(conn, sorted({t["name"] for t in valid}))
    for t in valid:
        t["device"] = t["name"][len(VSCODE) + 2:-1] if t["name"].endswith(")") else ""
        t["how"] = how.get(t["name"], "")
    return sorted(valid, key=lambda t: t["last_used_at"] or "", reverse=True)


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
        {"key": "webdav", "ok": bool(sec["webdav"]), "page": "clients", "title": _("Network drive"),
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
            found["error"] = (_("It answers, but not as a network drive (HTTP %(status)s): a proxy in between may "
                                "be stopping it.", status=answer.status))
    maintenance.put_state(conn, CHECK_KEY, found)
    return found
