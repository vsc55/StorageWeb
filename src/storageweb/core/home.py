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
from . import backends, favorites, links, mfa, people, quota, recent, storage, trash, uploads
from . import groups as group_core
from . import integrity
from .finder import duplicates as finder_dups
from .finder import index as finder_index
from . import tokens as token_core
from .permissions import is_admin, permissions_for


@dataclass(frozen=True)
class Widget:
    key: str
    title: object       # texto perezoso (_l)
    note: object        # lo que es, en la bandeja de «Añadir»
    span: int           # columnas que ocupa (de 3)
    icon: str           # el de _icons.html
    modes: tuple = ()   # qué puede enseñar (la primera, la de serie): se puede tener una copia de cada una


WIDGETS = {w.key: w for w in (
    Widget("account", _l("Protect your account"), _l("only shown when something is missing"), 3, "shield"),
    Widget("dev", _l("For developers: VS Code and the API"), _l("the extension and your tokens"), 3, "code"),
    Widget("space", _l("My folder"), _l("your space and your quota"), 1, "home"),
    Widget("shares", _l("Shared folders"), _l("the ones you can open"), 1, "share"),
    Widget("links", _l("My links"), _l("downloads and drop boxes"), 1, "link"),
    Widget("news", _l("What is new"), _l("changes in the folders you share"), 2, "bell"),
    Widget("recent", _l("Recent"), _l("the last things you opened"), 2, "clock"),
    Widget("activity", _l("My activity"), _l("what you did this week"), 2, "audit", ("full", "chart", "list")),
    Widget("fav", _l("Favorites"), _l("your folders at hand"), 1, "star"),
    Widget("trash", _l("Trash"), _l("what you deleted"), 1, "delete"),
    Widget("devices", _l("Where you are signed in"), _l("sessions and tokens"), 1, "monitor"),
    Widget("connect", _l("Your files, also outside the browser"), _l("network drive, VS Code, API"), 3, "globe"),
    Widget("searches", _l("My searches"), _l("the pinned ones and the last ones"), 1, "search", ("all", "pinned")),
    Widget("tidy", _l("Tidy up your space"), _l("what takes most and where to make room"), 2, "gauge"),
    Widget("uploads", _l("Unfinished uploads"), _l("large uploads that were cut"), 1, "upload"),
    Widget("new_shares", _l("Shared with you"), _l("folders you were given lately"), 1, "share"),
    Widget("review", _l("In review"), _l("files in quarantine (Integrity)"), 1, "lock"),
)}
# Los modos de una pieza (Widget.modes): su nombre y las columnas que ocupa (``None``: las de la pieza)
MODES = {"full": (_l("Complete"), None), "chart": (_l("Only the chart"), 1), "list": (_l("Only the list"), 2),
         "all": (_l("All of them"), None), "pinned": (_l("Only the pinned ones"), None)}


FIXED = ("account", "dev", "connect")   # piezas de tres columnas por dentro: su ancho no se cambia
SIZES = {1: _l("Narrow"), 2: _l("Medium"), 3: _l("Wide")}


def split_key(key: str) -> tuple[str, str, int]:
    """``activity:list@1`` → ``(activity, list, 1)``: la pieza, su modo (sin él, el de serie de la pieza, o «») y las
    columnas que ocupa (0: las de serie de la pieza o de su modo)."""
    rest, _sep, size = str(key).partition("@")
    base, _sep, mode = rest.partition(":")
    widget = WIDGETS.get(base)
    return (base, mode or (widget.modes[0] if widget and widget.modes else ""),
            int(size) if size.isdigit() else 0)


def default_span(base: str, mode: str = "") -> int:
    """Las columnas de una pieza (o de su modo) si la persona no ha cambiado el ancho."""
    widget = WIDGETS[base]
    return (MODES[mode][1] if widget.modes and mode in MODES else None) or widget.span


def key_of(base: str, mode: str = "", size: int = 0) -> str:
    """La clave que se guarda: sin el modo de serie ni el ancho de serie (``activity``, ``activity:list``,
    ``news@1``, ``activity:list@1``)."""
    widget = WIDGETS[base]
    key = base if not widget.modes or mode == widget.modes[0] else f"{base}:{mode}"
    return f"{key}@{size}" if size and size != default_span(base, mode) else key


def _valid(key: str, available: list[str]) -> str | None:
    """La clave limpia si la persona puede tener esa pieza (con un modo y un ancho que existen); ``None`` si no."""
    base, mode, size = split_key(key)
    if base not in available:
        return None
    widget = WIDGETS[base]
    if (widget.modes and mode not in widget.modes) or (size and (size not in SIZES or base in FIXED)):
        return None
    return key_of(base, mode, size)


def _unique(keys) -> list[str]:
    """Una copia por pieza y modo (el ancho no cuenta): la primera."""
    out, seen = [], set()
    for key in keys:
        if key:
            base, mode, _size = split_key(key)
            if (base, mode) not in seen:
                seen.add((base, mode))
                out.append(key)
    return out


def instances(chosen: list[str], available: list[str]) -> list[dict]:
    """Lo que pinta la página: las piezas elegidas en su orden y, ocultas, las demás que puede tener (de una con
    modos, una copia por cada modo que no tiene), para que «Personalizar» las añada sin ir al servidor."""
    out, taken = [], set()

    def add(key: str, shown: bool) -> None:
        base, mode, size = split_key(key)
        widget = WIDGETS[base]
        mode = mode if widget.modes else ""
        taken.add((base, mode))
        out.append({"key": key, "base": base, "mode": mode, "id": key.replace(":", "-").replace("@", "-"),
                    "title": widget.title, "note": widget.note, "icon": widget.icon,
                    "span": size or default_span(base, mode), "default_span": default_span(base, mode),
                    "sizes": [] if base in FIXED else list(SIZES.items()),
                    "modes": [(m, MODES[m][0], default_span(base, m)) for m in widget.modes], "shown": shown})

    for key in chosen:
        add(key, True)
    for base in available:
        widget = WIDGETS[base]
        for mode in widget.modes or ("",):
            if (base, mode) not in taken:
                add(key_of(base, mode), False)
    return out


# Lo que también se enseña sin su pieza (y deja de enseñarse si la persona la pone): las búsquedas bajo la caja, lo que
# más ocupa dentro de «Mi carpeta» cuando aprieta la cuota y las subidas a medias en una franja
INLINE = ("searches", "tidy", "uploads", "review")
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
    has |= {"searches", "uploads"}
    if _shares(cfg, user):
        has.add("new_shares")
    if finder_index.enabled(cfg) and finder_index.searchable(cfg, storage.available_roots(user, cfg)[0]):
        has.add("tidy")
    if is_admin(user) and integrity.active(cfg):        # de momento, solo los administradores
        has.add("review")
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
    return _unique(_valid(k, available) for k in mine)


def save(conn: Connection, cfg: dict, user, keys: list[str] | None) -> list[str]:
    """Guarda las piezas y su orden (``None``: volver a las de serie). Lo que no puede tener se descarta; de una pieza
    con modos, una copia por modo (``activity``, ``activity:chart``, ``activity:list``)."""
    if keys is None:
        people.update(conn, user["id"], home_widgets=None)
        return defaults(offered(conn, cfg, user))
    available = offered(conn, cfg, user)
    clean = _unique(_valid(str(k), available) for k in keys)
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


# --------------------------------------------------------------------------- ordenar el espacio, subidas, compartidas

TIDY_AT = 70                        # % de la cuota desde el que «Mi carpeta» enseña lo que más ocupa (sin la pieza)
NEW_SHARE_DAYS = 14                 # una compartida es «nueva» estos días (o hasta que se abre)
SEEN_KEY = "shares_seen"            # users.ui: compartida → cuándo la vio por primera vez («»: de antes, o ya abierta)


def tidy(conn: Connection, cfg: dict, user, in_trash: dict | None = None) -> dict | None:
    """Para ordenar su carpeta personal (del índice de búsqueda, sin recorrer el almacenamiento): lo que más ocupa,
    lo que no cambia desde hace un año, lo repetido (duplicados) y su papelera. ``None`` sin el índice;
    ``ready`` falso mientras su carpeta no se ha listado entera."""
    home = storage.available_roots(user, cfg)[0]
    found = finder_index.tidy(conn, cfg, home)
    if found is None or not found["ready"]:
        return found
    dups = finder_dups.summary(finder_dups.groups(conn, cfg, [home]))
    in_trash = in_trash if in_trash is not None else home_trash(conn, cfg, user)
    return {**found, "dups": dups, "trash": dict(in_trash), "trash_counts": trash.counts_quota(cfg)}


def pending_uploads(conn: Connection, cfg: dict, user) -> dict:
    """Sus subidas grandes a medias (se cortó la red, cerró el navegador…), con dónde iban y cuánto llevan; y cuántas
    horas se guardan antes de borrarse solas."""
    labels = {r["name"]: str(r["label"]) for r in storage.available_roots(user, cfg)}
    items = [{**u, "root_label": labels.get(u["root"], u["root"])} for u in uploads.pending(conn, user["id"])
             if u["root"] in labels]
    return {"items": items, "hours": int(cfg["storage"].get("upload_stale_hours") or 0)}


def _seen(user) -> dict | None:
    value = people.ui(user, SEEN_KEY)
    return value if isinstance(value, dict) else None


def new_shares(conn: Connection, cfg: dict, user) -> list[dict]:
    """Las compartidas en las que entra desde hace poco (:data:`NEW_SHARE_DAYS`, hasta que la abre), la más nueva
    primero: cuándo, por qué vía entra, con qué permiso y quién la cambió por última vez antes de eso. Apunta las que
    ve por primera vez; la primera vez de todas, las que ya tenía cuentan como de antes (no todo es nuevo)."""
    roots = _shares(cfg, user)
    names = [r["name"] for r in roots]
    seen, now = _seen(user), now_iso()
    if seen is None:
        people.set_ui(conn, user, SEEN_KEY, {n: "" for n in names})
        return []
    if set(names) != set(seen):
        seen = people.update_ui(conn, user, SEEN_KEY, lambda old: {
            n: (old.get(n, now) if isinstance(old, dict) else "") for n in names})
    cutoff = iso_ago(days=NEW_SHARE_DAYS)
    fresh = [r for r in roots if (seen.get(r["name"]) or "") >= cutoff]
    if not fresh:
        return []
    shares_cfg = {s["name"]: s for s in cfg["storage"]["shares"]}
    groups = set(storage.effective_groups(user))
    refs = sorted(groups)
    labels = dict(zip(refs, group_core.names_of(conn, refs)))
    changes = audit.last_on_targets(conn, [r["name"] for r in fresh], ("share_created", "share_updated"))
    found = people.of_rows(conn, changes, uid="user_uid")
    out = []
    for r in fresh:
        since = seen[r["name"]]
        before = [c for c in changes if c["target"] == r["name"] and c["ts"] <= since]
        last = max(before, key=lambda c: c["ts"], default=None)
        share = shares_cfg.get(r["name"])
        ways = storage.share_reasons(share, user["username"].lower(), groups, labels) if share else []
        out.append({"name": r["name"], "label": str(r["label"]), "read_only": bool(r["read_only"]), "since": since,
                    "way": ways[0] if ways else "",
                    "by": found.get(last["username"], uid=last["user_uid"]) if last else None})
    return sorted(out, key=lambda x: x["since"], reverse=True)


def share_opened(conn: Connection, user, root_name: str) -> None:
    """La persona abrió una compartida: deja de ser «nueva» (lo llama el explorador; solo escribe si lo era)."""
    seen = _seen(user)
    if seen and seen.get(root_name):
        people.update_ui(conn, user, SEEN_KEY, lambda old: {**(old if isinstance(old, dict) else {}), root_name: ""})


REVIEW_SHOWN = 5                    # archivos en cuarentena que enseña (el resto, en Seguridad → Integridad)


def in_review(conn: Connection, cfg: dict, user, limit: int = REVIEW_SHOWN) -> dict | None:
    """Lo que está en cuarentena por Integridad (solo para administradores y con el índice de búsqueda): cuántos
    archivos, si hay un aviso de cambio masivo abierto y los últimos casos. ``None`` si no le toca."""
    if not is_admin(user) or not integrity.active(cfg):
        return None
    found = integrity.counts_by_kind(conn)
    blocked = sum(n for kind, n in found.items() if kind in integrity.BLOCKING)
    mass = integrity.page(conn, state="open", kind="mass", limit=1)
    items = []
    for row in integrity.page(conn, state="open", limit=limit * 4):
        if row["kind"] in integrity.BLOCKING and row["rel"]:
            folder, _sep, name = row["rel"].rpartition("/")
            items.append({"name": name, "folder": folder, "root": row["root"], "label": row["label"],
                          "kind": row["kind"], "why": integrity.SHORT.get(row["kind"], row["kind"]),
                          "seen_at": row["seen_at"]})
            if len(items) >= limit:
                break
    return {"blocked": blocked, "items": items, "severe": bool(found.get("mismatch") or mass),
            "quarantine": integrity.blocking(cfg),
            "mass": {"label": mass[0]["label"], "count": mass[0]["count"]} if mass else None}
