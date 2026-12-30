"""*Seguridad → API y WebDAV*: lo que enseña la página y no tiene otra casa. Cómo entran los programas (los
tokens, de :mod:`core.tokens`; lo que hicieron, de la auditoría) y con qué se conectan (el último programa de cada
token, ``api_tokens.last_user_agent``); los equipos con la extensión de VS Code; lo que necesitan las aplicaciones (la
dirección pública, HTTPS, la unidad de red…) y la prueba de la unidad de red (``check_drive``: una petición a la propia
dirección, como la haría un cliente).

Solo lee (y la prueba guarda su resultado en ``state:maintenance['webdav_check']``)."""
from __future__ import annotations

import re
import time
from collections.abc import Iterable
from datetime import timedelta
from urllib.parse import urlsplit

from ..db.types import Connection
from .. import httpclient, providers
from ..clock import iso, iso_ago, iso_in, now_iso, parse_iso, tz_offset, zone_of
from ..i18n import _, _l, ngettext
from .. import changes
from . import alerts, audit, connect, maintenance, people, periods, tokens, vias
from .audit.details import detail_pairs, value_of

CHECK_KEY = "webdav_check"             # state:maintenance: la última «Probar la conexión»
TOKEN_WARN_DAYS = 30                         # «caducan pronto»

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
PROGRAM_VIAS = ("api", "webdav", "vscode")                    # las de los programas (core/vias), en el orden del gráfico


# Lo que cambia la página aunque no lo haga un programa: tokens nuevos, revocados o rotados, aplicaciones que se
# conectan y la prueba de la unidad de red
LIVE_ACTIONS = frozenset({"api_token_created", "api_token_revoked", "api_token_expired", "api_token_rotated",
                          "api_token_expiry_changed", "api_token_disabled", "api_token_enabled", "api_token_offered", "api_token_offer_withdrawn", "app_authorized", "webdav_tested"})


@audit.listen
def _live(conn: Connection, event: dict) -> None:
    """La página, abierta, se pone al día sola (static/js/live.js): lo que hace un programa (con un token o por la
    unidad de red: lo que cuenta *Ahora*) y :data:`LIVE_ACTIONS`."""
    detail = event.get("detail") or ""
    if event["action"] in LIVE_ACTIONS or vias.in_detail(detail) == "webdav" or value_of(detail, "token"):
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


def is_vscode_token(token) -> bool:
    """Si un token lo usa la extensión de VS Code: lo creó ella (su nombre) o es uno hecho a mano con el que la
    extensión se presentó (su último programa, :func:`is_extension_agent`)."""
    return is_vscode(token["label"]) or is_extension_agent(token["last_user_agent"])


def agent_device(user_agent: str | None) -> str:
    """El equipo que dice el User-Agent de la extensión («StorageWeb-Sync/0.8.1 (Code 1.99; PC-ANA)» → «PC-ANA»)."""
    found = re.search(r"\(([^()]*)\)", user_agent or "") if is_extension_agent(user_agent) else None
    parts = found.group(1).split(";") if found else []
    return parts[-1].strip()[:80] if len(parts) > 1 else ""


# Para qué se usa un token (el filtro de *Sesiones y tokens*): los de la extensión de VS Code, los de una unidad de red
# (los programas que se conectan por WebDAV) y los demás
KIND_LABELS = {"programs": _l("Programs"), "vscode": _l("VS Code"), "drive": _l("Network drive")}
DRIVE_PROGRAMS = frozenset({"windows", "macos", "linux", "rclone", "cyberduck", "winscp"})
# «Conectado ahora»: el token se usó hace menos de esto (la extensión de VS Code, abierta, consulta el servidor cada
# storageweb.pollSeconds, 60 s de serie y 15 como poco, y cada petición apunta el último uso del token)
ONLINE_MINUTES = 5


def token_rows(conn: Connection, cfg: dict, *, ended: bool = False) -> list[dict]:
    """Los tokens que valen y, con ``ended``, también los que terminaron, con lo que enseñan de cada uno *Sesiones y tokens* y
    *VS Code*: cuándo deja de valer (``expires_at``, por su fecha o por la política), ``soon`` si es dentro de
    :data:`TOKEN_WARN_DAYS` días, ``online`` si está conectado ahora (:data:`ONLINE_MINUTES`), ``state`` (``online``,
    ``recent``, ``idle`` —sin usar en ``security.api_token_unused_days`` días—, ``never``, ``disabled`` —en pausa— o, si terminó,
    ``expired`` o ``revoked``) y desde cuándo (``state_at``), ``end`` (cómo terminó: ``tokens.ending``; ``None`` si vale),
    ``extensions`` (los plazos de un clic: ``tokens.extensions``), ``program`` (:func:`program_of`) y ``kind``
    (:data:`KIND_LABELS`)."""
    found = _shown(tokens.list_all(conn, ended=ended), cfg)
    return found if ended else [t for t in found if t["end"] is None]


def token_row(conn: Connection, cfg: dict, token_id: int) -> dict | None:
    """Uno, haya terminado o no, como en :func:`token_rows`."""
    row = tokens.get_by_id(conn, token_id)
    return _shown([row], cfg)[0] if row is not None else None


def _shown(rows: Iterable, cfg: dict) -> list[dict]:
    """Los tokens de ``rows`` como los enseña la página: su estado (``state``: terminado, desactivado, en uso ahora,
    sin usar, parado o reciente), desde cuándo, si caduca pronto y qué programa lo usa."""
    sec, now, soon = cfg["security"], now_iso(), iso_in(days=TOKEN_WARN_DAYS)
    online_since, unused_days = iso_ago(minutes=ONLINE_MINUTES), sec.get("api_token_unused_days") or 0
    idle_before = iso_ago(days=unused_days) if unused_days else ""
    out = []
    for row in rows:
        end = tokens.ending(row, sec["api_token_max_days"], now)
        t = {**dict(row), "expires_at": tokens.expiry(row, sec["api_token_max_days"]), "end": end}
        t["extensions"] = [] if end else tokens.extensions(row, sec["api_token_max_days"])
        used = t["last_used_at"] or ""
        paused = end is None and bool(t["disabled_at"])
        t["online"] = end is None and not paused and used >= online_since
        t["state"] = (end["kind"] if end else "disabled" if paused else "online" if t["online"] else "never" if not used
                      else "idle" if used < idle_before else "recent")
        t["state_at"] = end["at"] if end else t["disabled_at"] if paused else t["last_used_at"]
        t["soon"] = end is None and not paused and bool(t["expires_at"]) and t["expires_at"] <= soon
        t["program"] = program_of(row)
        t["kind"] = "vscode" if t["program"] == "vscode" else "drive" if t["program"] in DRIVE_PROGRAMS else "programs"
        out.append(t)
    return out


def token_figures(rows: list[dict], cfg: dict) -> dict:
    """Las cifras de los tokens que valen (``rows``: :func:`token_rows`, sin los terminados), las mismas en *API y WebDAV* y en *Sesiones y
    tokens*: ``valid`` (los que dejan entrar), ``disabled`` (cuántos están en pausa: no entran en las demás), ``person_count`` y ``service_count`` (de personas y de cuentas de
    servicio), los de administración, los que caducan pronto y los que nadie usa (sin usar en
    ``security.api_token_unused_days`` días; los que nunca se han usado, desde que se crearon)."""
    unused_days, every = cfg["security"].get("api_token_unused_days") or 0, len(rows)
    rows = [t for t in rows if t["state"] != "disabled"]
    unused = ([t for t in rows if (t["last_used_at"] or t["created_at"]) < iso_ago(days=unused_days)]
              if unused_days else [])
    services = sum(people.is_service(t) for t in rows)
    return {"valid": len(rows), "disabled": every - len(rows), "person_count": len(rows) - services, "service_count": services,
            "admin": sorted((t for t in rows if t["scope"] == "admin"), key=lambda t: t["expires_at"] or "9999"),
            "soon": sorted((t for t in rows if t["soon"]), key=lambda t: t["expires_at"]),
            "unused": unused, "unused_days": unused_days}


def overview(conn: Connection, cfg: dict, period: str = periods.DEFAULT_PERIOD) -> dict:
    """Lo de la pestaña *Ahora* y la banda: cifras de los tokens (de ahora), y del periodo elegido (:mod:`periods`) lo
    hecho por los programas por vía (API, unidad de red, VS Code; en columnas por hora, día o semana, de la
    auditoría), con qué programas se conectan y la cronología: cada token (o la unidad de red con la contraseña de una
    cuenta) con lo que hizo seguido en una línea, y cuándo se creó, rotó o revocó cada token; sin la extensión de VS
    Code, que tiene la suya (:func:`vscode_overview`)."""
    found = token_rows(conn, cfg)
    webdav_24h = sum(r["count"] for r in audit.via_per_day(conn, tz_offset(cfg), iso_ago(hours=24))
                    if r["via"] in ("webdav", "vscode"))
    # Lo del periodo: lo hecho por vía y la cronología
    zone = zone_of(cfg)
    frame, rows = _period_rows(conn, period, zone)
    by_label = {t["label"]: t for t in found}
    counts = [{v: 0 for v in PROGRAM_VIAS} for _ in frame.starts]
    for row in rows:
        if row["action"] in TOKEN_EVENTS:
            continue
        at = frame.place(row["at"])
        if at is not None:
            counts[at][row["via"]] += row["count"]
    columns = frame.columns(counts)
    totals = {via: sum(c["parts"][via] for c in columns) for via in PROGRAM_VIAS}
    # La cronología, sin la extensión de VS Code (tiene la suya, con sus equipos, en Seguridad → VS Code): ni lo que hizo
    # (su marca o un token suyo) ni las altas, renovaciones y bajas de sus tokens. El gráfico sí la cuenta
    extension = {row["token"] for row in rows if row["action"] not in TOKEN_EVENTS and row["via"] == "vscode"}

    def key_of(row) -> str:
        if row["via"] == "vscode":
            return ""
        return row["token"] or (f"@{row['username']}" if row["via"] == "webdav" else "")

    def not_extension(label: str) -> bool:
        token = by_label.get(label)
        return not (is_vscode(label) or label in extension or (token is not None and is_vscode_token(token)))
    items = _joined(rows, key_of, wanted=not_extension)
    for item in items:
        token = by_label.get(item["token"])
        item["via"] = item["row"]["via"] if item["kind"] == "sync" else ""
        item["program"] = program_of(token) if token else ""
        item["password"] = item["token"].startswith("@")
    # Con qué programa: los tokens usados en el periodo, por programa, cuántas personas
    used = [{**dict(t), "program": program_of(t)} for t in tokens.used_since(conn, frame.since or "0000")]
    programs: dict[str, set] = {}
    for t in used:
        programs.setdefault(t["program"], set()).add(t["user_id"])
    clients = sorted(({"key": k, "label": PROGRAM_LABELS[k], "user_count": len(v)} for k, v in programs.items()),
                     key=lambda c: -c["user_count"])
    most = max((c["user_count"] for c in clients), default=0) or 1
    for c in clients:
        c["percent"] = round(c["user_count"] * 100 / most)
    return {**token_figures(found, cfg), "period": frame.period, "step": frame.step, "columns": columns,
            "totals": totals, "total": sum(totals.values()), "webdav_24h": webdav_24h, "clients": clients,
            "timeline": periods.by_day(items, zone), "device_count": sum(t["kind"] == "vscode" for t in found)}


# Lo que hicieron los programas, por tipo (las series del gráfico de VS Code y el resumen de cada línea de las
# cronologías, en este orden): de la acción de la auditoría
OPS = {"upload": "upload", "edit": "upload", "mkdir": "upload", "download": "download", "delete": "delete"}
OP_KEYS = ("upload", "download", "delete", "other")
OP_LABELS = {"upload": _l("Uploaded"), "download": _l("Downloaded"), "delete": _l("Deleted"), "other": _l("Other")}
# La historia de un token en las cronologías: la acción de la auditoría → su ``kind`` (created: su nombre en el
# objetivo y cómo, ``flow=``, en el detalle; rotated: mismo nombre, otro valor —Mi perfil o reutilizado al conectar—;
# revoked, expired, expiry —se cambió cuándo caduca—, disabled y enabled —se dejó en pausa y se activó—: su nombre, ``label=``, en el detalle, con el motivo que se escribió,
# ``note=``)
TOKEN_KINDS = {"api_token_created": "created", "api_token_rotated": "rotated", "api_token_revoked": "revoked",
               "api_token_expired": "expired", "api_token_expiry_changed": "expiry", "api_token_disabled": "disabled",
               "api_token_enabled": "enabled"}
ENDED_KINDS = ("revoked", "expired")
LABEL_KINDS = (*ENDED_KINDS, "expiry", "disabled", "enabled")
TOKEN_EVENTS = tuple(TOKEN_KINDS)
TIMELINE = 10                     # *Ahora*: los últimos sucesos de las cronologías
RUN_GAP_MINUTES = 30              # lo hecho por un mismo token así de seguido, una línea


def _period_rows(conn: Connection, period: str, zone, *, vscode: bool = False) -> tuple:
    """El periodo (:mod:`periods`; con todo, desde lo más antiguo que hay) y lo hecho en él por los programas (con
    ``vscode``, solo por la extensión), agrupado por minuto (:func:`audit.program_activity`), con lo que dice su detalle:
    ``via`` (``api`` si no dice ninguna) y ``token``, su nombre. Sigue diciéndolo aunque el token ya no exista."""
    frame = periods.frame(period, zone)
    rows = []
    for row in audit.program_activity(conn, frame.since, vscode=vscode):
        said = detail_pairs(row["detail"])            # una vez por fila
        rows.append({**dict(row), "via": said.get("via") or "api", "token": said.get("token", "")})
    if frame.period == "all" and rows:
        frame = periods.frame(period, zone, oldest=min(row["first_at"] for row in rows))
    return frame, rows


def _joined(rows, key_of, wanted=lambda key: True) -> list[dict]:
    """La cronología de los *Ahora* (lo más reciente primero, como mucho :data:`TIMELINE`): lo hecho seguido con un
    mismo token (``key_of(row)``: su nombre o otra clave; vacío = no cuenta), a menos de :data:`RUN_GAP_MINUTES` del
    siguiente, en una línea (``kind`` ``sync``, ``ops`` por tipo, ``first``/``last``); y cuándo se creó un token
    (``created``, ``how``: ``connect``, ``connect-desktop`` o hecho a mano), se rotó (``rotated``), se revocó
    (``revoked``, con su ``note``), caducó (``expired``), se cambió cuándo caduca (``expiry``), se desactivó (``disabled``) o se activó (``enabled``): :data:`TOKEN_KINDS`. ``keep(clave)``
    deja fuera los de otros (VS Code: solo los suyos)."""
    items: list[dict] = []
    for row in rows:                                # lo más reciente primero
        if row["action"] in TOKEN_EVENTS:
            kind = TOKEN_KINDS[row["action"]]
            name = value_of(row["detail"], "label") if kind in LABEL_KINDS else row["target"]
            if not name or not wanted(name):
                continue
            if len(items) < TIMELINE:
                items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "token": name, "row": row,
                              "how": value_of(row["detail"], "flow") if kind not in LABEL_KINDS else "",
                              "note": value_of(row["detail"], "note")})
            continue
        key = key_of(row)
        if not key or not wanted(key):
            continue
        op = OPS.get(row["action"], "other")
        last = items[-1] if items else None
        if (last and last["kind"] == "sync" and last["token"] == key
                and (parse_iso(last["first_at"]) - parse_iso(row["at"])).total_seconds() <= RUN_GAP_MINUTES * 60):
            last["first_at"] = min(last["first_at"], row["first_at"])
            last["ops"][op] += row["count"]
            continue
        if len(items) >= TIMELINE:
            break
        items.append({"kind": "sync", "first_at": row["first_at"], "last_at": row["at"], "token": key, "row": row,
                      "ops": {**{k: 0 for k in OP_KEYS}, op: row["count"]}})
    return items


def devices(conn: Connection, cfg: dict) -> list[dict]:
    """Los equipos con la extensión de VS Code: sus tokens vigentes (lo de :func:`token_rows` y, además, ``device``,
    ``version`` y ``editor`` —lo que dice la extensión de sí misma, :func:`agent_parts`— y ``how``: ``connect`` desde el
    navegador, ``connect-desktop`` con la cuenta del sistema o ``token``, uno hecho a mano con el que se presentó la
    extensión)."""
    valid = [t for t in token_rows(conn, cfg) if t["kind"] == "vscode"]
    how = audit.app_tokens_created(conn, sorted({t["label"] for t in valid}))
    for t in valid:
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


def vscode_overview(conn: Connection, cfg: dict, period: str = periods.DEFAULT_PERIOD, *, found: list | None = None) -> dict:
    """*Seguridad → VS Code → Ahora* (solo datos) en el periodo elegido (:mod:`periods`): los equipos y
    sus personas, los activos y lo que hizo la extensión en el periodo (por tipo: subir, bajar, borrar, lo demás; en
    columnas por hora, día o semana), los que caducan en 30 días, con qué versiones y editores (lo que dice su
    User-Agent) y la cronología (:func:`_joined`): cada persona y equipo con lo que hizo seguido en una línea y cómo
    entra (``how``: navegador, cuenta de Windows o token hecho a mano), cuándo se conectó y cuándo se desconectó."""
    found = devices(conn, cfg) if found is None else found       # ``found``: el de la página, ya calculado
    zone = zone_of(cfg)
    frame, rows = _period_rows(conn, period, zone, vscode=True)
    by_label = {d["label"]: d for d in found}
    # Lo de la extensión: lo que lleva su marca (aunque el token ya no exista); sus tokens, los de hoy y los que usó
    used = {row["token"] for row in rows if row["action"] not in TOKEN_EVENTS}

    def mine(label: str) -> bool:
        return label in by_label or label in used or is_vscode(label)

    counts = [{k: 0 for k in OP_KEYS} for _ in frame.starts]
    active, total_ops = set(), {k: 0 for k in OP_KEYS}
    for row in rows:
        name = row["token"]
        if row["action"] in TOKEN_EVENTS or not name:
            continue
        op = OPS.get(row["action"], "other")
        at = frame.place(row["at"])
        if at is not None:
            counts[at][op] += row["count"]
        total_ops[op] += row["count"]
        active.add(name)
    items = _joined(rows, lambda row: row["token"], wanted=mine)
    for item in items:                              # el equipo y cómo entra: el de hoy, el de su nombre o el nombre
        known = by_label.get(item["token"])
        item["device"] = (known["device"] if known else connect.device_of(item["token"])) or item["token"]
        if item["kind"] != "created":
            item["how"] = known["how"] if known else ""

    def tally(key):
        found_by: dict[str, int] = {}
        for d in found:
            value = agent_parts(d["last_user_agent"])[key]
            if value:
                found_by[value] = found_by.get(value, 0) + 1
        most = max(found_by.values(), default=0) or 1
        return [{"label": k, "count": n, "percent": round(n * 100 / most)}
                for k, n in sorted(found_by.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {"period": frame.period, "step": frame.step, "total": len(found), "user_count": len({d["user_id"] for d in found}),
            "active_count": len(active), "how": {key: sum(DEVICE_HOW.get(d["how"]) == key for d in found)
                                                 for key in ("browser", "computer", "token")},
            "soon": sum(d["soon"] for d in found),
            "columns": frame.columns(counts), "operations": sum(total_ops.values()), "totals": total_ops,
            "versions": tally(0), "editors": tally(1), "timeline": periods.by_day(items, zone)}


DETAIL_DAYS = 30                  # la ficha de un token: lo hecho y las carpetas, en estos días
DETAIL_IPS = 8                    # las direcciones desde las que entró (las de uso más reciente)
DETAIL_FOLDERS = 6                # las carpetas que más toca
DETAIL_RUNS = 4                   # lo último que hizo, junto (_last_runs)
DETAIL_RUN_NAMES = 6              # … y los archivos que se nombran de cada vez

# Lo último que hizo un token, junto y en una frase: la acción de la auditoría → cuántos (con ngettext literal, para que
# se extraiga como plural). Editar es subir; lo que no está, ``other``
RUN_SENTENCES = {
    "upload": lambda n: ngettext("It uploaded %(num)s file", "It uploaded %(num)s files", n),
    "download": lambda n: ngettext("It downloaded %(num)s file", "It downloaded %(num)s files", n),
    "delete": lambda n: ngettext("It deleted %(num)s item", "It deleted %(num)s items", n),
    "mkdir": lambda n: ngettext("It created %(num)s folder", "It created %(num)s folders", n),
    "rename": lambda n: ngettext("It renamed %(num)s item", "It renamed %(num)s items", n),
    "move": lambda n: ngettext("It moved %(num)s item", "It moved %(num)s items", n),
    "copy": lambda n: ngettext("It copied %(num)s item", "It copied %(num)s items", n),
    "other": lambda n: ngettext("It changed %(num)s item", "It changed %(num)s items", n),
}


def _last_runs(rows: Iterable) -> list[dict]:
    """Lo último que hizo un token (``rows``: ``at``, ``action``, ``target``, lo más reciente primero), junto: lo mismo en la
    misma carpeta de primer nivel, con menos de :data:`RUN_GAP_MINUTES` entre una vez y otra, es una entrada, aunque en medio
    haga otra cosa (una sincronización sube y borra a la vez). De cada una (:data:`DETAIL_RUNS`): ``kind`` (la acción),
    ``op`` (:data:`OPS`), ``count`` archivos distintos y su frase (``said``), la carpeta común (``folder``), los primeros
    ``names`` desde ella y de cuándo a cuándo. Lee hasta que esas entradas están enteras: ``count`` nunca se queda corto."""
    gap, runs = timedelta(minutes=RUN_GAP_MINUTES), []
    for row in rows:
        at, (root, _sep, rel) = parse_iso(row["at"]), row["target"].partition(":/")
        parts = rel.strip("/").split("/")
        kind = "upload" if row["action"] == "edit" else row["action"] if row["action"] in RUN_SENTENCES else "other"
        key = (kind, root, parts[0] if len(parts) > 1 else "")
        open_ones = [r for r in runs if r["since"] - at <= gap]
        run = next((r for r in open_ones if r["key"] == key), None)
        if run is None:
            if len(runs) == DETAIL_RUNS:
                if not open_ones:
                    break
                continue
            run = {"key": key, "kind": kind, "op": OPS.get(row["action"], "other"), "parents": parts[:-1], "targets": {},
                   "last_at": row["at"]}
            runs.append(run)
        while run["parents"] != parts[:len(run["parents"])]:
            run["parents"].pop()
        run["targets"][rel.strip("/")] = None
        run["since"], run["first_at"] = at, row["at"]
    return [{"kind": r["kind"], "op": r["op"], "count": len(r["targets"]), "said": RUN_SENTENCES[r["kind"]](len(r["targets"])),
             "folder": f"{r['key'][1]}:/{'/'.join(r['parents'])}", "first_at": r["first_at"], "last_at": r["last_at"],
             "names": ["/".join(t.split("/")[len(r["parents"]):]) for t in list(r["targets"])[:DETAIL_RUN_NAMES]]}
            for r in runs]



def token_detail(conn: Connection, token: dict) -> dict:
    """La ficha de un token (al abrir su fila en *Sesiones y tokens* o la de su equipo en *VS Code → Conexión*), de la
    auditoría y solo de mientras valió (otro de la misma persona puede llamarse igual), contándolo todo
    (:func:`audit.token_activity`: lo suma la base de datos): desde qué direcciones entró (cuántas
    veces y la última), lo que hizo en :data:`DETAIL_DAYS` días (por tipo y lo subido en bytes), las carpetas que más toca
    (la raíz y su primer nivel), su historia (:func:`_history`) y lo último que
    hizo, junto (:func:`_last_runs`)."""
    label, owner, ended_at = token["label"], token["user_uid"], token["end"]["at"] if token["end"] else None
    span = (token["created_at"], ended_at)
    since = iso(parse_iso(ended_at) - timedelta(days=DETAIL_DAYS)) if ended_at else iso_ago(days=DETAIL_DAYS)
    ips: dict[str, dict] = {}
    ops = {k: 0 for k in OP_KEYS}
    uploaded = 0
    folders: dict[str, int] = {}
    for row in audit.token_activity(conn, label, owner, since, span):
        if row["ip"]:
            seen = ips.setdefault(row["ip"], {"ip": row["ip"], "count": 0, "first_at": row["first_at"], "last_at": row["last_at"]})
            seen["count"] += row["count"]
            seen["first_at"], seen["last_at"] = min(seen["first_at"], row["first_at"]), max(seen["last_at"], row["last_at"])
        if not row["is_recent"]:
            continue
        ops[OPS.get(row["action"], "other")] += row["count"]
        uploaded += row["size"]
        if row["folder"]:
            folders[row["folder"]] = folders.get(row["folder"], 0) + row["count"]
    most = max(folders.values(), default=0) or 1
    return {"ips": sorted(ips.values(), key=lambda s: s["last_at"], reverse=True)[:DETAIL_IPS], "ip_count": len(ips),
            "ops": ops, "operations": sum(ops.values()), "uploaded": uploaded, "days": DETAIL_DAYS,
            "folders": [{"path": k, "count": n, "percent": round(n * 100 / most)}
                        for k, n in sorted(folders.items(), key=lambda kv: -kv[1])[:DETAIL_FOLDERS]],
            "history": _history(audit.token_history(conn, label, owner), token["prefix"]),
            "runs": _last_runs(audit.files_of_token(conn, label, owner, span))}


def _history(rows: Iterable, prefix: str) -> list[dict]:
    """La historia del token de ese ``prefix`` (``rows``: los sucesos de los que se llaman como él, lo más reciente primero):
    cuándo se creó, cada vez que se renovó, se cambió cuándo caduca (``to``, la fecha nueva), se desactivó o se activó (con
    ``note``, el motivo). Cómo terminó lo dice ``end``. Al renovarlo cambia de prefijo: sigue con lo del anterior
    (``replaces``)."""
    found = []
    for row in rows:
        kind, said = TOKEN_KINDS[row["action"]], detail_pairs(row["detail"])
        if kind in ENDED_KINDS or said.get("prefix") != prefix:
            continue
        prefix = said.get("replaces", prefix)
        found.append({"kind": kind, "at": row["at"], "how": said.get("flow", ""), "to": said.get("to", ""), "note": said.get("note", "")})
    return found


def desktop_methods(cfg: dict) -> list:
    """Los métodos de inicio de sesión con los que una aplicación entra con la cuenta del sistema (``AuthMethod.desktop``):
    se encienden en su tarjeta de *Inicio de sesión*; aquí solo se ven."""
    return [m for m in providers.methods() if m.enabled(cfg) and m.desktop(m.section(cfg))]


def desktop_capable(cfg: dict) -> list:
    """Los métodos de inicio de sesión que pueden dejar entrar con la cuenta del sistema (tienen el ajuste
    ``desktop_login``, encendido o no): adonde lleva «Cambiar» (su campo en *Inicio de sesión*)."""
    return [m for m in providers.methods() if "desktop_login" in (m.section(cfg) or {})]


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
        {"key": "api_tokens", "ok": bool(sec["api_tokens_enabled"]), "page": "apps", "title": _("API tokens"),
         "text": _("Allowed.") if sec["api_tokens_enabled"] else _("Off: no application can connect.")},
        {"key": "webdav", "ok": bool(sec["webdav_enabled"]), "page": "apps", "title": _("WebDAV"),
         "text": _("On: VS Code and the other programs use it.") if sec["webdav_enabled"]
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
    if not sec or "webdav_enabled" not in sec:
        return []
    public = (ctx.cfg.get("network") or {}).get("public_url") or ""
    missing = [n for n in needs(ctx.cfg, public) if not n["ok"] and (n["key"] != "https" or public)]
    out = []
    if missing:
        out.append(alerts.alert("info", "apps_missing", _("The applications are missing something"),
                                ", ".join(str(n["title"]) for n in missing), "apps", _("See what"), mark=True))
    check = (ctx.maint_state or {}).get(CHECK_KEY)
    if sec["webdav_enabled"] and check and not check.get("ok"):
        out.append(alerts.alert("info", "webdav_check_failed", _("The last test of WebDAV failed"),
                                str(check.get("error") or ""), "apps", _("Test it again"),
                                mark=True))
    if not sec["webdav_enabled"]:
        out.append(alerts.alert("info", "vscode_no_webdav", _("VS Code cannot synchronize: WebDAV is off"),
                                _("The extension reaches the files through WebDAV."), "vscode", _("See it"), mark=True))
    elif not vscode_client.known():
        out.append(alerts.alert("info", "vscode_unknown", _("This installation does not have the VS Code extension"),
                                _("What the server proposes and requires cannot be checked here."), "vscode",
                                _("See it"), mark=True))
    return out
