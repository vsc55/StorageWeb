"""El Inicio de cada persona: piezas (widgets) con lo que StorageWeb ya sabe de ella, que puede quitar, añadir y
ordenar a su gusto.

Qué piezas hay (:data:`WIDGETS`), cuáles puede tener cada una (:func:`offered`: según los ajustes y sus permisos),
las que se ven (:func:`chosen`: las suyas, guardadas en ``users.home_widgets``, o las de serie) y los datos de cada
pieza (las funciones de abajo, que no tocan el almacenamiento salvo la cuota de su carpeta, que ya está en memoria).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from sqlite3 import Connection

from ..clock import iso_ago, now_iso, utcnow
from . import audit
from . import sessions as sessions_core
from ..i18n import _l
from . import backends, favorites, links, mfa, people, quota, recent, storage, trash
from . import tokens as token_core
from .permissions import is_admin, permissions_for


@dataclass(frozen=True)
class Widget:
    key: str
    title: object       # texto perezoso (_l)
    note: object        # lo que es, en la bandeja de «Añadir»
    span: int           # columnas que ocupa (de 3)
    icon: str           # el de _icons.html


WIDGETS = {w.key: w for w in (
    Widget("account", _l("Protect your account"), _l("only shown when something is missing"), 3, "shield"),
    Widget("dev", _l("For developers: VS Code and the API"), _l("the extension and your tokens"), 3, "code"),
    Widget("space", _l("My folder"), _l("your space and your quota"), 1, "home"),
    Widget("shares", _l("Shared folders"), _l("the ones you can open"), 1, "share"),
    Widget("links", _l("My links"), _l("downloads and drop boxes"), 1, "link"),
    Widget("news", _l("What is new"), _l("changes in the folders you share"), 2, "bell"),
    Widget("recent", _l("Recent"), _l("the last things you opened"), 2, "clock"),
    Widget("activity", _l("My activity"), _l("what you did this week"), 2, "audit"),
    Widget("fav", _l("Favorites"), _l("your folders at hand"), 1, "star"),
    Widget("trash", _l("Trash"), _l("what you deleted"), 1, "delete"),
    Widget("devices", _l("Where you are signed in"), _l("sessions and tokens"), 1, "monitor"),
    Widget("connect", _l("Your files, also outside the browser"), _l("network drive, VS Code, API"), 3, "globe"),
)}
# Las de serie: «Novedades» solo si entra en alguna compartida (si no, «Recientes»)
DEFAULT = ("account", "dev", "space", "shares", "links", "news", "fav")
VSCODE = "Visual Studio Code"       # core/connect.CLIENTS: los tokens de la extensión se llaman así («… (equipo)»)
NEWS_ACTIONS = ("upload", "copy", "edit", "mkdir", "rename", "move", "delete")
NEWS_DAYS = 7
SOON_DAYS = 3                       # un enlace que caduca antes avisa


def _shares(cfg: dict, user) -> list[dict]:
    return storage.available_roots(user, cfg)[1:]


def offered(conn: Connection, cfg: dict, user) -> list[str]:
    """Las piezas que la persona puede tener en su Inicio, en el orden de :data:`WIDGETS`."""
    security = cfg["security"]
    has = {"account", "space", "recent", "fav", "devices"}
    if security["api_tokens"]:
        has.add("dev")
    if security["api_tokens"] or security["webdav"]:
        has.add("connect")
    if _shares(cfg, user):
        has |= {"shares", "news"}
    if links.enabled(cfg) and ("share" in permissions_for(user, cfg) or links.for_user(conn, user)):
        has.add("links")
    if trash.can_see(cfg, user):
        has.add("trash")
    if cfg["audit"]["own_activity"]:
        has.add("activity")
    return [key for key in WIDGETS if key in has]


def stored(user) -> list[str] | None:
    """Lo que eligió la persona (``None``: nunca ha cambiado nada)."""
    raw = user["home_widgets"] if "home_widgets" in user.keys() else None
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return [str(k) for k in value] if isinstance(value, list) else None


def defaults(available: list[str]) -> list[str]:
    keys = ["recent" if k == "news" and "news" not in available else k for k in DEFAULT]
    return [k for k in keys if k in available]


def chosen(conn: Connection, cfg: dict, user, available: list[str] | None = None) -> list[str]:
    """Las piezas del Inicio de la persona, en su orden: las suyas que todavía puede tener, o las de serie."""
    available = available if available is not None else offered(conn, cfg, user)
    mine = stored(user)
    if mine is None:
        return defaults(available)
    return [k for k in dict.fromkeys(mine) if k in available]


def save(conn: Connection, cfg: dict, user, keys: list[str] | None) -> list[str]:
    """Guarda las piezas y su orden (``None``: volver a las de serie). Lo que no puede tener se descarta."""
    if keys is None:
        people.update(conn, user["id"], home_widgets=None)
        return defaults(offered(conn, cfg, user))
    available = offered(conn, cfg, user)
    clean = [k for k in dict.fromkeys(str(k) for k in keys) if k in available]
    people.update(conn, user["id"], home_widgets=json.dumps(clean))
    return clean


# --------------------------------------------------------------------------- los datos de cada pieza

def tokens_of(conn: Connection, user) -> list:
    """Los tokens de la persona, leídos una vez para todos los widgets que los usan (cuenta, dispositivos, desarrollo):
    se pasan como ``tokens=``."""
    return token_core.list_for_user(conn, user["id"])


def account(conn: Connection, cfg: dict, user, tokens: list | None = None) -> dict:
    """Lo que protege la cuenta: cada comprobación con ``ok`` y, la primera que falta, en ``missing``."""
    checks = []
    if mfa.applies(user):
        status = mfa.status(conn, user)
        checks.append({"key": "mfa", "ok": status["enrolled"], "label": _l("Two-step verification"),
                       "fix": _l("turn on two-step verification"),
                       "why": _l("with a code from your phone or a passkey, a stolen password is not enough to "
                                 "sign in.")})
        if status["enrolled"]:
            checks.append({"key": "recovery", "ok": status["recovery_left"] >= 3, "label": _l("Recovery codes"),
                           "fix": _l("make new recovery codes"),
                           "why": _l("you have almost none left, and they get you in if you lose your phone.")})
    days = int(cfg["security"].get("api_token_unused_days", 90) or 0)      # 0 = sin aviso (como en el Resumen)
    if cfg["security"]["api_tokens"] and days:
        cutoff, now, max_days = iso_ago(days=days), now_iso(), cfg["security"]["api_token_max_days"]
        forgotten = [t for t in (tokens_of(conn, user) if tokens is None else tokens)
                     if (t["last_used_at"] or t["created_at"]) < cutoff
                     and not ((exp := token_core.effective_expiry(t, max_days)) and exp <= now)]
        checks.append({"key": "tokens", "ok": not forgotten, "label": _l("API tokens in use"),
                       "fix": _l("revoke the tokens you no longer use"), "count": len(forgotten),
                       "why": _l("one that leaks keeps working until it expires.")})
    ok = sum(1 for c in checks if c["ok"])
    missing = next((c for c in checks if not c["ok"]), None)
    return {"checks": checks, "ok": ok, "total": len(checks), "missing": missing}


def _trash_totals(conn: Connection, found) -> dict:
    totals = {"items": 0, "size": 0}
    for row in trash.place_folders(conn, found) if found is not None else ():
        totals["items"] += int(row["items"] or 0)
        totals["size"] += int(row["size"] or 0)
    return totals


def home_trash(conn: Connection, cfg: dict, user) -> dict:
    """Lo que hay en la papelera de su carpeta personal (``items``, ``size``): lo usan *Espacio* y *Papelera*; la vista
    lo lee una vez y se lo pasa a los dos."""
    return _trash_totals(conn, trash.scope(cfg, user, f"home:{user['id']}"))


def space(conn: Connection, cfg: dict, user, in_trash: dict | None = None) -> dict:
    """Su carpeta personal: la cuota (o el espacio libre del disco) y lo que ocupa su papelera (``in_trash``: lo de
    :func:`home_trash`, si ya se leyó)."""
    home = storage.available_roots(user, cfg)[0]
    in_trash = in_trash if in_trash is not None else home_trash(conn, cfg, user)
    return {"root": home, "quota": quota.status(home), "space": storage.space_of(home), "trash": dict(in_trash),
            "trash_counts": trash.counts_quota(cfg)}


def shares(cfg: dict, user) -> list[dict]:
    return [{"name": r["name"], "label": str(r["label"]), "read_only": bool(r["read_only"])}
            for r in _shares(cfg, user)]


def my_links(conn: Connection, user) -> dict:
    """Sus enlaces: cuántos funcionan, cuántas descargas y subidas han tenido esta semana y los que caducan pronto."""
    rows = links.for_user(conn, user)
    active = [r for r in rows if links.state(r) == "ok"]
    soon_at = (utcnow() + timedelta(days=SOON_DAYS)).isoformat(timespec="seconds")
    soon = [{"name": backends.name_of(r["rel"]) or r["root"], "expires_at": r["expires_at"]}
            for r in active if r["expires_at"] and r["expires_at"] <= soon_at]
    counts = links.owner_counts(conn, user["id"], iso_ago(days=NEWS_DAYS))
    return {"active": len(active), "total": len(rows), "soon": sorted(soon, key=lambda s: s["expires_at"])[:3],
            "downloads": counts.get("download", 0) + counts.get("zip", 0), "uploads": counts.get("upload", 0)}


def news(conn: Connection, cfg: dict, user, limit: int = 6) -> list[dict]:
    """Lo que han hecho otras personas en las compartidas en las que entra (los últimos :data:`NEWS_DAYS` días) y
    las descargas de sus enlaces, lo más nuevo primero. Nunca lo de una ruta oculta."""
    roots = {r["name"]: r for r in _shares(cfg, user)}
    since = iso_ago(days=NEWS_DAYS)
    out = []
    if roots:
        rows = audit.by_others_in_roots(conn, roots, NEWS_ACTIONS, since, user["uid"], limit * 4)
        found = people.of_rows(conn, rows, uid="user_uid")          # quién, con su nombre de ahora
        for row in rows:
            root, sep, rel = (row["target"] or "").partition(":/")
            if not sep or root not in roots or storage.is_hidden(cfg, rel):
                continue
            folder = rel if row["action"] == "mkdir" else backends.parent_rel(rel)
            out.append({"kind": row["action"], "who": found.get(row["username"], uid=row["user_uid"]), "ts": row["ts"],
                        "root": root,
                        "root_label": str(roots[root]["label"]), "rel": rel, "folder": folder,
                        "name": backends.name_of(rel), "gone": row["action"] == "delete"})
    for row in links.downloads_by_link(conn, user["id"], since, limit):
        out.append({"kind": "link", "who": None, "ts": row["ts"], "count": row["n"], "uid": row["link_uid"],
                    "name": backends.name_of((row["target"] or "").partition(":/")[2]) or row["target"] or ""})
    out.sort(key=lambda e: e["ts"] or "", reverse=True)
    return out[:limit]


def recent_files(conn: Connection, cfg: dict, user, limit: int = 5) -> list[dict]:
    """Lo último que abrió (como «Recientes»: lo eliminado para siempre, fuera; lo de la papelera, con ``trash``)."""
    return trash.recent_states(conn, cfg, user, recent.page(conn, user, cfg, limit=limit * 2))[:limit]


def favorite_list(conn: Connection, cfg: dict, user, limit: int = 6) -> list[dict]:
    return favorites.listing(conn, user, cfg)[:limit]


def my_trash(conn: Connection, cfg: dict, user, in_home: dict | None = None) -> dict:
    """Lo suyo en la papelera: su carpeta personal y lo que borró en las compartidas (un administrador, solo lo de su
    carpeta: lo de todos está en la papelera)."""
    if is_admin(user):          # lo de su carpeta: lo mismo que *Espacio* (``in_home``, si ya se leyó)
        totals = in_home if in_home is not None else home_trash(conn, cfg, user)
    else:                       # su carpeta y lo que borró en las compartidas
        totals = _trash_totals(conn, trash.scope(cfg, user))
    return {**totals, "keep_days": int(trash.section(cfg).get("keep_days") or 0)}


def devices(conn: Connection, cfg: dict, user, limit: int = 4, tokens: list | None = None) -> dict:
    sessions = sessions_core.list_all(conn, user["id"])
    used = [t for t in (tokens_of(conn, user) if tokens is None else tokens) if t["last_used_at"]]
    used.sort(key=lambda t: t["last_used_at"], reverse=True)
    return {"sessions": sessions[:limit], "session_count": len(sessions), "tokens": used[:2]}


def vscode(conn: Connection, cfg: dict, user, tokens: list | None = None) -> dict:
    """Los tokens vigentes de la extensión de VS Code (se llaman «Visual Studio Code (equipo)»): dónde está conectada
    y cuándo se usó por última vez; y cuántos tokens tiene en total."""
    now = now_iso()
    mine = tokens_of(conn, user) if tokens is None else tokens
    max_days = cfg["security"]["api_token_max_days"]
    valid = [t for t in mine if not ((exp := token_core.effective_expiry(t, max_days)) and exp <= now)]
    connected = []
    for t in valid:
        if t["name"] == VSCODE or t["name"].startswith(VSCODE + " ("):
            device = t["name"][len(VSCODE) + 2:-1] if t["name"].endswith(")") else ""
            connected.append({"device": device, "last_used_at": t["last_used_at"]})
    return {"connected": connected, "tokens": len(valid)}
