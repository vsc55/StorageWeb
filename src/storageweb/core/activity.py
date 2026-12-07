"""«Mi actividad» (Mi perfil): lo que cada persona ha hecho en StorageWeb, sacado de la auditoría.

Solo lo suyo (``db/repositories/audit.Mine``): lo que hizo ella con archivos, enlaces y su cuenta; lo que otros
hicieron con sus enlaces; y lo que un administrador o el sistema hizo sobre su cuenta, **sin decir quién** (nunca el
nombre del administrador). No entra el ruido de nivel *debug* (cada carpeta abierta, cada búsqueda) ni lo que está
oculto para todos (``storage.hidden``). Se guarda lo que guarda la auditoría (``maintenance.audit_retention_days``).

Cada entrada se enseña con una frase en segunda persona («Subiste *Informe.pdf*»): :func:`entry` la parte en trozos
(texto y nombres, ``parts``) para que la plantilla ponga los nombres en negrita sin meter HTML en las traducciones.
La línea de tiempo junta lo seguido (:func:`runs`: «Subiste 14 archivos»). :data:`EXPORTERS` son los formatos de
*Exportar* (CSV, JSON; uno nuevo es una entrada más).
"""
from __future__ import annotations

import json
import posixpath
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from ..clock import iso_ago, utcnow, zone_of
from . import audit
from ..i18n import N_, _, _l, format_date, ngettext
from ..text import csv_text, fold

# --------------------------------------------------------------------------- qué es «lo de» una persona

FILES = ("upload", "copy", "download", "mkdir", "rename", "move", "delete", "edit", "trash_restored", "trash_purged",
         "trash_emptied")
LINKS_OWN = ("link_created", "link_revoked")
LINKS_OTHERS = ("link_download", "link_upload")                # otros, con sus enlaces (``owner=`` en el detalle)
ACCOUNT_OWN = ("login", "logout", "login_failed", "login_blocked", "mfa_enrolled", "mfa_disabled", "mfa_recovery_used",
               "mfa_recovery_regenerated", "passkey_added", "passkey_removed", "password_changed",
               "password_change_failed", "api_token_created", "api_token_rotated", "api_token_revoked", "app_authorized",
               "telegram_linked", "telegram_unlinked", "profile_updated", "role_changed")
ABOUT = ("user_updated", "user_enabled", "user_disabled", "password_reset_by_admin", "mfa_reset_by_admin",
         "sessions_closed", "session_closed", "api_token_revoked", "role_changed")   # otro, sobre su cuenta
MEMBER = ("group_member_added", "group_member_removed")

KINDS = ("all", "files", "links", "account")
KIND_LABELS = {"all": _l("All"), "files": _l("Files"), "links": _l("Links"), "account": _l("Account and security")}
PERIODS = ("today", "7", "30", "all")
PERIOD_LABELS = {"today": _l("Today"), "7": _l("7 days"), "30": _l("30 days"), "all": _l("All")}
VIEWS = ("table", "timeline")
SORTS = ("ts", "action", "target", "ip")   # las columnas de la tabla (claves de ``audit.SORTS``): Cuándo, Qué, Dónde, Desde
SIZED = ("upload", "link_upload")  # su detalle lleva el tamaño en bytes
GONE = ("delete", "trash_purged", "trash_emptied")   # ya no está donde estaba: «Dónde» sin enlace a la carpeta
SYSTEM_ACTORS = ("system",)        # lo hizo StorageWeb solo (el directorio): «automáticamente»; si no, «un administrador»
RUN_MINUTES = 15                   # la línea de tiempo junta lo mismo seguido en la misma carpeta con menos de esto entre medias


def mine(kind: str = "all", cfg: dict | None = None) -> audit.Mine:
    """Las acciones de cada vía (:class:`audit.Mine`) para el filtro ``kind``; con ``cfg``, solo desde el nivel
    ``audit.own_activity_level`` (lo que cada persona puede ver de lo suyo)."""
    from .. import audit_levels  # noqa: PLC0415
    lowest = ((cfg or {}).get("audit") or {}).get("own_activity_level") or "debug"
    levels = tuple(audit_levels.levels_from(lowest)) if lowest != "debug" else ()
    if kind == "files":
        return audit.Mine(own=FILES, levels=levels)
    if kind == "links":
        return audit.Mine(own=LINKS_OWN, links=LINKS_OTHERS, levels=levels)
    if kind == "account":
        return audit.Mine(own=ACCOUNT_OWN, about=ABOUT, member=MEMBER, levels=levels)
    return audit.Mine(own=FILES + LINKS_OWN + ACCOUNT_OWN, about=ABOUT, member=MEMBER, links=LINKS_OTHERS, levels=levels)


def kind_of(action: str) -> str:
    if action in FILES:
        return "files"
    if action in LINKS_OWN or action in LINKS_OTHERS:
        return "links"
    return "account"


def since_of(cfg: dict, period: str) -> str | None:
    """Desde cuándo (ISO, UTC) para el filtro ``period``: hoy = desde la medianoche en la zona de StorageWeb."""
    if period == "today":
        zone = zone_of(cfg)
        midnight = utcnow().astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight.astimezone(timezone.utc).isoformat()
    if period in ("7", "30"):
        return iso_ago(days=int(period))
    return None


# --------------------------------------------------------------------------- cada entrada, en palabras

_MARK = "\x01"


def _parts(template: str, **names) -> list[tuple[str, bool]]:
    """La frase ya traducida en trozos ``(texto, es_un_nombre)``: los nombres van en negrita en la página, sin HTML
    en las traducciones."""
    marked = {k: f"{_MARK}{k}{_MARK}" for k in names}
    out = []
    for i, piece in enumerate((template % marked if names else template).split(_MARK)):
        if not piece:
            continue
        if i % 2:
            out.append((str(names.get(piece, piece)), True))
        else:
            out.append((piece, False))
    return out


# Las frases (en inglés: se traducen con gettext). La segunda tupla: plantilla y nombre del icono (_icons.html)
SENTENCES: dict[str, tuple[str, str, str]] = {
    "upload": (N_("You uploaded %(name)s"), "upload", "file"),
    "download": (N_("You downloaded %(name)s"), "download", "file"),
    "mkdir": (N_("You created the folder %(name)s"), "folder", "file"),
    "rename": (N_("You renamed %(name)s to %(new)s"), "rename", "file"),
    "move": (N_("You moved %(name)s to %(new)s"), "arrow-right", "file"),
    "copy": (N_("You copied %(name)s"), "copy", "file"),
    "delete": (N_("You deleted %(name)s"), "delete", "del"),
    "edit": (N_("You edited %(name)s"), "doc", "file"),
    "trash_restored": (N_("You restored %(name)s from the trash"), "restore", "file"),
    "trash_purged": (N_("You deleted %(name)s from the trash for good"), "delete", "del"),
    "trash_emptied": (N_("You emptied the trash"), "delete", "del"),
    "link_created": (N_("You shared %(name)s with a link"), "link", "link"),
    "link_revoked": (N_("You stopped sharing %(name)s"), "link-off", "link"),
    "link_download": (N_("Someone downloaded %(name)s with your link"), "download", "link"),
    "link_upload": (N_("Someone uploaded %(name)s with your link"), "upload", "link"),
    "login": (N_("You signed in"), "login", "acct"),
    "logout": (N_("You signed out"), "logout", "acct"),
    "login_failed": (N_("Failed sign-in with your name"), "alert", "warn"),
    "login_blocked": (N_("Sign-in blocked for your account"), "alert", "warn"),
    "mfa_enrolled": (N_("You set up two-step verification"), "shield", "acct"),
    "mfa_disabled": (N_("You turned off two-step verification"), "shield", "warn"),
    "mfa_recovery_used": (N_("You signed in with a recovery code"), "shield", "warn"),
    "mfa_recovery_regenerated": (N_("You made new recovery codes"), "shield", "acct"),
    "passkey_added": (N_("You added a passkey"), "key", "acct"),
    "passkey_removed": (N_("You removed a passkey"), "key", "acct"),
    "password_changed": (N_("You changed your password"), "key", "acct"),
    "password_change_failed": (N_("A change of your password failed"), "key", "warn"),
    "api_token_created": (N_("You created the API token %(name)s"), "key", "acct"),
    "api_token_rotated": (N_("You renewed the API token %(name)s"), "key", "acct"),
    "api_token_revoked": (N_("You revoked the API token %(name)s"), "key", "acct"),
    "app_authorized": (N_("You connected %(name)s"), "monitor", "acct"),
    "telegram_linked": (N_("You linked Telegram"), "send", "acct"),
    "telegram_unlinked": (N_("You unlinked Telegram"), "send", "acct"),
    "profile_updated": (N_("You changed your profile"), "user", "acct"),
    "role_changed": (N_("Your role changed: %(name)s"), "users", "admin"),
}
# Lo de otro sobre su cuenta: «un administrador» (nunca su nombre) o, si lo hizo StorageWeb solo, «automáticamente»
ABOUT_SENTENCES: dict[str, tuple[str, str]] = {
    "user_updated": (N_("An administrator changed your account"), "settings"),
    "user_enabled": (N_("An administrator enabled your account"), "check"),
    "user_disabled": (N_("An administrator disabled your account"), "ban"),
    "password_reset_by_admin": (N_("An administrator reset your password"), "key"),
    "mfa_reset_by_admin": (N_("An administrator reset your two-step verification"), "shield"),
    "sessions_closed": (N_("An administrator closed your sessions"), "logout"),
    "session_closed": (N_("An administrator closed one of your sessions"), "logout"),
    "api_token_revoked": (N_("An administrator revoked your API token %(name)s"), "key"),
    "role_changed": (N_("Your role changed: %(name)s"), "users"),
    "group_member_added": (N_("An administrator added you to the group %(name)s"), "users"),
    "group_member_removed": (N_("An administrator removed you from the group %(name)s"), "users"),
}
SYSTEM_SENTENCES = {
    "user_enabled": N_("Your account was enabled automatically"),
    "user_disabled": N_("Your account was disabled automatically"),
    "role_changed": N_("Your role changed automatically: %(name)s"),
}
ROLE_SENTENCE = N_("An administrator changed your role to %(name)s")
VIA_LABELS = {"web": _l("Web"), "drive": _l("Network drive"), "api": _l("API"), "vscode": _l("VS Code"),
              "link": _l("Share link"), "admin": _l("Administration"), "system": _l("Automatic")}


def _split_target(target: str | None) -> tuple[str, str]:
    """``("raíz", "ruta")`` de ``raíz:/ruta``; ``("", "")`` si no es una ruta."""
    text = str(target or "")
    if ":/" not in text:
        return "", ""
    root, _sep, rel = text.partition(":/")
    return root, rel.strip("/")


def via_of(row) -> str:
    """Por dónde: la web, la unidad de red, la API, VS Code, un enlace o la administración."""
    detail = str(row["detail"] or "")
    if row["action"] in LINKS_OTHERS:
        return "link"
    if "token=Visual Studio Code" in detail or detail.startswith("connect"):
        return "vscode"
    if detail.startswith("webdav"):
        return "drive"
    if "token=" in detail or detail == "api" or detail.startswith("api") or " api" in detail:
        return "api"
    return "web"


@dataclass(frozen=True)
class Places:
    """El nombre que se enseña de cada carpeta (``home`` = «Mi carpeta», las compartidas por su etiqueta)."""
    labels: dict

    @classmethod
    def of(cls, cfg: dict) -> "Places":
        labels = {s["name"]: s.get("label") or s["name"] for s in cfg["storage"].get("shares", [])}
        labels["home"] = str(_("My folder"))
        return cls(labels)

    def label(self, root: str) -> str:
        return self.labels.get(root, root)


def entry(row, user_uid: str, places: Places) -> dict:
    """Una fila de la auditoría lista para enseñar: ``parts`` (la frase), ``icon``, ``tone`` (file, del, link,
    acct, warn, admin), ``kind``, ``where`` (la carpeta, con ``root``/``folder`` para abrirla), ``via``, ``ip``,
    ``hint`` (``failed``: qué hacer si no fue ella), ``by`` (you | admin | system | others)."""
    action, detail = row["action"], str(row["detail"] or "")
    actor = row["username"]
    root, rel = _split_target(row["target"])
    name = posixpath.basename(rel) if rel else (places.label(root) if root else "")
    out = {"id": row["id"], "ts": row["ts"], "action": action, "kind": kind_of(action), "ip": row["ip"] or "",
           "root": root, "rel": rel, "folder": posixpath.dirname(rel) if rel else "", "via": via_of(row),
           "where": "", "hint": "", "extra": "", "by": "you", "name": name, "to_trash": False, "forever": False,
           "size": None, "gone": action in GONE}
    if root:
        parent = posixpath.dirname(rel)
        out["where"] = places.label(root) + (f" / {parent}" if parent else "")
    if action in MEMBER or (row["user_uid"] != user_uid and action in ABOUT):
        out["by"] = "system" if actor in SYSTEM_ACTORS else "admin"
        out["via"] = out["by"]
        template, icon = ABOUT_SENTENCES[action]
        if out["by"] == "system" and action in SYSTEM_SENTENCES:
            template = SYSTEM_SENTENCES[action]
        names = {}
        if action in MEMBER:
            names["name"] = row["target"] or ""
        elif action == "api_token_revoked":
            names["name"] = detail
        elif action == "role_changed":
            names["name"] = detail.split(" ")[0].replace("->", " → ")
        elif action == "user_updated" and detail.startswith("role="):
            template, names["name"] = ROLE_SENTENCE, detail.split()[0][5:]
        out.update(parts=_parts(_(template), **names), icon=icon, tone="admin")
        return out
    if action in LINKS_OTHERS:
        out["by"] = "others"
    template, icon, tone = SENTENCES.get(action, (action, "doc", "acct"))
    names = {}
    if "%(name)s" in template:
        if action in ("api_token_created", "api_token_rotated", "api_token_revoked", "app_authorized"):
            # Desde el perfil el destino es la persona y el detalle el token; desde /connect, el destino es el token
            names["name"] = detail if (row["target"] or "") == (actor or "") else (row["target"] or detail)
        elif action == "role_changed":
            names["name"] = detail.split(" ")[0].replace("->", " → ")
        else:
            names["name"] = name or str(row["target"] or "")
    if action == "rename":
        new = detail.split(" ")[0] if detail and not detail.startswith("webdav") else ""
        if new:
            names["new"] = new
        else:
            template = N_("You renamed %(name)s")
    if action in ("move", "copy"):
        # El detalle es la otra ruta (<raíz>:/<ruta>, por la unidad de red con «webdav:» delante): a dónde se movió o
        # de dónde viene la copia
        other_root, _sep, other_rel = detail.removeprefix("webdav:").split(" ")[0].partition(":/")
        if action == "move":
            parent = posixpath.dirname(other_rel)
            names["new"] = (places.label(other_root) if other_root else "") +                 (f" / {parent.replace('/', ' / ')}" if parent else "")
        elif other_rel:
            out["extra"] = str(_("from «%(name)s»", name=posixpath.basename(other_rel)))
    if action == "download" and "zip" in detail:
        template = N_("You downloaded %(name)s as a ZIP")
    if action == "link_download" and "zip" in detail.split():
        template = N_("Someone downloaded %(name)s as a ZIP with your link")
    if action in SIZED:
        out["size"] = next((int(t) for t in detail.split() if t.isdigit()), None)
    if action == "delete":
        if "forever" in detail:
            out["extra"], out["forever"] = str(_("for good")), True
        elif "trash" in detail:
            out["extra"], out["to_trash"] = str(_("to the trash")), True
    if action in ("login_failed", "login_blocked"):
        out["hint"] = "failed"
    out.update(parts=_parts(_(template), **names), icon=icon, tone=tone)
    return out


def note(entry_: dict) -> str:
    """La línea bajo la frase en el detalle: qué significa (a la papelera y se puede recuperar, quién lo hizo…)."""
    if entry_["to_trash"]:
        return str(_("It went to the trash: it can be restored"))
    if entry_["forever"]:
        return str(_("Deleted for good: it cannot be restored"))
    if entry_["hint"] == "failed":
        return str(_("Someone tried to sign in with your name"))
    if entry_["by"] == "admin":
        return str(_("An administrator did it on your account"))
    if entry_["by"] == "system":
        return str(_("StorageWeb did it on its own"))
    if entry_["by"] == "others":
        return str(_("With one of your share links"))
    return ""


def hidden(entry_: dict, cfg: dict) -> bool:
    """Si la entrada toca algo oculto para todos (``storage.hidden``): no se enseña."""
    from . import storage  # noqa: PLC0415
    return bool(entry_["rel"]) and storage.is_hidden(cfg, entry_["rel"])


def entries(conn: Connection, cfg: dict, user, kind: str = "all", period: str = "30", query: str = "",
            limit: int = 25, offset: int = 0, sort: str = "ts", descending: bool = True) -> list[dict]:
    """Una página de lo de ``user``, lo más nuevo primero o por ``sort`` (:data:`SORTS`), sin lo oculto para todos."""
    uid = user["uid"]
    rows = audit.mine(conn, uid, mine(kind, cfg), since_of(cfg, period), fold(query) if query else "", limit, offset,
                      sort if sort in SORTS else "ts", descending)
    places = Places.of(cfg)
    return [e for e in (entry(r, uid, places) for r in rows) if not hidden(e, cfg)]


def count(conn: Connection, cfg: dict, user, kind: str = "all", period: str = "30", query: str = "") -> int:
    """Cuántas hay con esos filtros (para las páginas y los números de cada tipo)."""
    return audit.mine_count(conn, user["uid"], mine(kind, cfg), since_of(cfg, period), fold(query) if query else "")


# --------------------------------------------------------------------------- la línea de tiempo

# Lo seguido, junto: «Subiste 14 archivos» (con ngettext literal, para que se extraiga como plural)
RUN_SENTENCES = {
    "upload": lambda n: ngettext("You uploaded %(num)s file", "You uploaded %(num)s files", n),
    "copy": lambda n: ngettext("You copied %(num)s file", "You copied %(num)s files", n),
    "download": lambda n: ngettext("You downloaded %(num)s file", "You downloaded %(num)s files", n),
    "delete": lambda n: ngettext("You deleted %(num)s item", "You deleted %(num)s items", n),
    "rename": lambda n: ngettext("You renamed %(num)s item", "You renamed %(num)s items", n),
    "move": lambda n: ngettext("You moved %(num)s item", "You moved %(num)s items", n),
    "mkdir": lambda n: ngettext("You created %(num)s folder", "You created %(num)s folders", n),
    "edit": lambda n: ngettext("You edited %(num)s file", "You edited %(num)s files", n),
    "link_download": lambda n: ngettext("Someone downloaded %(num)s file with your links",
                                        "Someone downloaded %(num)s files with your links", n),
}


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def runs(items: list[dict]) -> list[dict]:
    """Lo seguido junto: la misma acción de archivos en la misma carpeta con menos de :data:`RUN_MINUTES` entre una y
    otra es una sola entrada (``run``: cuántas y sus nombres). Lo de la cuenta nunca se junta (cada aviso cuenta)."""
    out: list[dict] = []
    for item in items:
        last = out[-1] if out else None
        if (last and item["action"] in RUN_SENTENCES and last["action"] == item["action"]
                and last["root"] == item["root"] and last["folder"] == item["folder"]
                and _ts(last["first_ts"]) - _ts(item["ts"]) <= timedelta(minutes=RUN_MINUTES)):
            last["run"].append(item)
            last["first_ts"] = item["ts"]
            continue
        out.append({**item, "run": [item], "first_ts": item["ts"]})
    for group in out:
        count = len(group["run"])
        if count > 1:
            group["parts"] = [(RUN_SENTENCES[group["action"]](count), False)]
            group["names"] = [i["name"] for i in group["run"]]
    return out


def days(items: list[dict], cfg: dict) -> list[tuple[str, str, list[dict]]]:
    """Las entradas (ya juntadas) por día, en la zona horaria de StorageWeb: ``(fecha ISO, «Hoy»/«Ayer»/la fecha,
    entradas)`` (la fecha une el día de un trozo con el del anterior, «Mostrar más»)."""
    zone = zone_of(cfg)
    today = utcnow().astimezone(zone).date()
    out: list[tuple[str, list[dict]]] = []
    for item in items:
        local = _ts(item["ts"]).astimezone(zone).date()
        if local == today:
            label = str(_("Today"))
        elif local == today - timedelta(days=1):
            label = str(_("Yesterday"))
        else:
            label = format_date(local.isoformat(), "full")
        if not out or out[-1][0] != local.isoformat():
            out.append((local.isoformat(), label, []))
        out[-1][2].append(item)
    return out


TIMELINE_CHUNK = 50                # la línea de tiempo carga de tantas en tantas (sin páginas: «Mostrar más»)
RUN_REACH = 200                    # lo que mira de más para no partir un grupo entre dos trozos


def timeline(conn: Connection, cfg: dict, user, kind: str = "all", period: str = "30", query: str = "",
             offset: int = 0, chunk: int = TIMELINE_CHUNK) -> tuple[list[dict], int | None]:
    """Un trozo de la línea de tiempo desde ``offset``: las entradas juntadas (:func:`runs`) hasta sumar ``chunk``,
    sin partir un grupo (mira hasta :data:`RUN_REACH` más), y dónde empieza el siguiente (``None``: no hay más)."""
    uid, reach = user["uid"], chunk + RUN_REACH
    rows = audit.mine(conn, uid, mine(kind, cfg), since_of(cfg, period), fold(query) if query else "", reach, offset)
    places = Places.of(cfg)
    items = []
    for pos, row in enumerate(rows, 1):          # pos: filas leídas hasta esta (lo oculto también cuenta para seguir)
        e = entry(row, uid, places)
        if not hidden(e, cfg):
            items.append({**e, "pos": pos})
    kept, used, read = [], 0, 0
    for group in runs(items):
        if used >= chunk:
            break
        kept.append(group)
        used += len(group["run"])
        read = group["run"][-1]["pos"]
    if not kept:
        read = len(rows)
    more = read < len(rows) or len(rows) == reach
    return kept, (offset + read if more else None)


# --------------------------------------------------------------------------- la cabecera: la semana y la cuenta

FIGURES = (("upload", _l("Uploads")), ("download", _l("Downloads")), ("delete", _l("Deletions")),
           ("link_created", _l("Links created")), ("login", _l("Sign-ins")))


def week(conn: Connection, cfg: dict, user_uid: str) -> tuple[dict[str, int], list[dict]]:
    """Los últimos 7 días (en la zona horaria de StorageWeb, hoy incluido): cuántas de cada acción y las barras del
    gráfico (``label``, ``count``, ``percent`` sobre el día con más)."""
    from .overview import local_days, tz_offset  # noqa: PLC0415
    which = mine("all", cfg)
    labels = local_days(cfg, 7)
    first = datetime.fromisoformat(f"{labels[0]}T00:00:00").replace(tzinfo=zone_of(cfg)).astimezone(timezone.utc)
    since = first.isoformat()
    per_action: dict[str, int] = {}
    per_day: dict[str, int] = {}
    for row in audit.mine_per_day_action(conn, user_uid, which, since, tz_offset(cfg)):     # una consulta para las dos
        per_action[row["action"]] = per_action.get(row["action"], 0) + row["n"]
        per_day[row["d"]] = per_day.get(row["d"], 0) + row["n"]
    top = max([per_day.get(d, 0) for d in labels] or [0]) or 1
    bars = [{"day": d, "label": format_date(d, "EEE"), "count": per_day.get(d, 0),
             "percent": round(per_day.get(d, 0) * 100 / top)} for d in labels]
    return per_action, bars


def summary(conn: Connection, cfg: dict, user) -> dict:
    """Lo de arriba de la página: las cifras de los últimos 7 días, cuántas por día (para el gráfico) y el estado de
    su cuenta (último inicio de sesión, intentos fallidos, VS Code conectado)."""
    from . import home  # noqa: PLC0415 (home importa casi todo core)
    uid = user["uid"]
    per_action, bars = week(conn, cfg, uid)
    figures = [{"key": key, "label": str(label), "value": per_action.get(key, 0)} for key, label in FIGURES]
    failed = per_action.get("login_failed", 0) + per_action.get("login_blocked", 0)
    figures.append({"key": "failed", "label": str(_("Failed attempts")), "value": failed, "bad": bool(failed)})
    last_login = audit.last_of(conn, uid, "login")
    last_failed = audit.last_of(conn, uid, "login_failed")
    return {"figures": figures, "bars": bars,
            "last_login": dict(last_login) if last_login else None,
            "failed": failed, "last_failed": dict(last_failed) if failed and last_failed else None,
            "vscode": home.vscode(conn, cfg, user)["connected"]}


def glance(conn: Connection, cfg: dict, user, limit: int = 5) -> dict:
    """El widget del Inicio: el gráfico de la semana, cuántas lleva y las últimas ``limit`` (con lo seguido junto)."""
    per_action, bars = week(conn, cfg, user["uid"])
    items = runs(entries(conn, cfg, user, "all", "7", limit=limit * 3))[:limit]
    return {"bars": bars, "total": sum(per_action.values()), "items": items,
            "failed": per_action.get("login_failed", 0) + per_action.get("login_blocked", 0)}


# --------------------------------------------------------------------------- exportar

def plain(entry_: dict) -> str:
    """La frase sin formato (para exportar)."""
    text = "".join(t for t, _bold in entry_["parts"])
    return f"{text} ({entry_['extra']})" if entry_.get("extra") else text


def _record(e: dict) -> dict:
    return {"ts": e["ts"], "action": e["action"], "kind": e["kind"], "text": plain(e), "where": e["where"],
            "via": str(VIA_LABELS.get(e["via"], e["via"])), "by": e["by"], "ip": e["ip"]}


def _csv(items: Iterable[dict]) -> bytes:
    header = ["ts", "action", "kind", "text", "where", "via", "by", "ip"]
    return csv_text(header, (list(_record(e).values()) for e in items)).encode("utf-8")


def _json(items: Iterable[dict]) -> bytes:
    return json.dumps([_record(e) for e in items], ensure_ascii=False, indent=1).encode("utf-8")


@dataclass(frozen=True)
class Exporter:
    label: object
    note: object
    mimetype: str
    extension: str
    write: Callable[[Iterable[dict]], bytes]


# Los formatos de *Exportar*: uno nuevo (XLSX, NDJSON…) es una entrada más; la página y la ruta los leen de aquí
EXPORTERS: dict[str, Exporter] = {
    "csv": Exporter(_l("CSV"), _l("For Excel or a spreadsheet"), "text/csv", "csv", _csv),
    "json": Exporter(_l("JSON"), _l("For programs: every entry with all its data"), "application/json", "json", _json),
}
EXPORT_LIMIT = 100_000             # como mucho, en un archivo


def export(conn: Connection, cfg: dict, user, fmt: str, kind: str, period: str, query: str) -> tuple[bytes, Exporter, int]:
    """Lo de ``user`` con esos filtros en el formato ``fmt`` (una de :data:`EXPORTERS`): ``(contenido, formato,
    cuántas)``."""
    exporter = EXPORTERS[fmt]
    items = entries(conn, cfg, user, kind, period, query, limit=EXPORT_LIMIT)
    return exporter.write(items), exporter, len(items)
