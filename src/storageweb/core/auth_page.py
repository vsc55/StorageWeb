"""Seguridad → Inicio de sesión: los datos de la página (la banda, *Ahora*, *Formas de entrar*, la verificación en
dos pasos y las pestañas de cada método). Solo lee: las entradas de la auditoría (``login``, ``login_failed``,
``login_blocked``), las cuentas y la verificación en dos pasos de cada una."""
from __future__ import annotations

from datetime import datetime, timedelta
from sqlite3 import Connection

from .. import providers
from ..clock import iso, utcnow, zone_of
from ..i18n import _, _l
from . import audit, mfa, people

PERIODS = (7, 14, 30)              # *Ahora*: entradas por día de los últimos 7, 14 o 30 días
DAYS = 14                          # las cifras de cada forma de entrar
LATEST = 8                         # *Ahora*: las últimas entradas
SIGNED_IN = "login"
FAILED = ("login_failed", "login_blocked", "mfa_failed")
RUN_GAP = timedelta(minutes=30)    # *Últimas entradas*: fallos de la misma cuenta y dirección así de seguidos, una línea
OUTCOME_WITHIN = timedelta(hours=2)   # … y cómo acabó: si entró o se bloqueó su dirección en este rato
PEOPLE_ROWS = 50                   # la verificación en dos pasos, por persona: como mucho
# *Formas de entrar*: los grupos, en el orden de la página de entrada (primero los botones de los proveedores)
WAY_GROUPS = (("sso", _l("With a provider (SSO)")), ("password", _l("With a user name and password")))


def method_of(detail: str | None) -> str:
    """Por dónde entró: el detalle de ``login`` es el método (``local``, ``entra``, ``pam``) y, tras «+», cómo
    (``local+totp``, ``local+passkey-only``)."""
    return (detail or "").split("+")[0] or "local"


def passkey_only(detail: str | None) -> bool:
    return "passkey-only" in (detail or "")


def overview(conn: Connection, cfg: dict, days: int = DAYS) -> dict:
    """*Ahora* y las cifras de cada forma de entrar: entradas y fallidas (24 h y ``days``), por día y método
    (columnas), cuántas personas por método (30 días), la última entrada de cada método y las últimas entradas."""
    days = days if days in PERIODS else DAYS
    zone = zone_of(cfg)
    now = utcnow()
    span = max(days, 30, DAYS)
    rows = audit.recent(conn, limit=100000, actions=(SIGNED_IN, *FAILED), since=iso(now - timedelta(days=span)))
    keys = [m.key for m in providers.methods()]
    first = now.astimezone(zone).date() - timedelta(days=days - 1)
    per_day = {first + timedelta(days=n): {**{k: 0 for k in keys}, "failed": 0} for n in range(days)}
    since_24h, since_days = iso(now - timedelta(hours=24)), iso(now - timedelta(days=DAYS))
    found = {"in_24h": 0, "failed_24h": 0, "in_days": 0, "failed_days": 0}
    by_method = {k: {"entries": 0, "failed": 0, "people": set(), "passkey_only": set(), "last": None} for k in keys}
    latest = []
    for row in rows:                                    # lo más reciente primero
        ts, ok = row["ts"], row["action"] == SIGNED_IN
        day = datetime.fromisoformat(ts).astimezone(zone).date()
        method = method_of(row["detail"]) if ok else ""
        if day in per_day:
            if ok:
                per_day[day][method] = per_day[day].get(method, 0) + 1
            else:
                per_day[day]["failed"] += 1
        if ts >= since_24h:
            found["in_24h" if ok else "failed_24h"] += 1
        if ts >= since_days:
            found["in_days" if ok else "failed_days"] += 1
        if ok and method in by_method:
            item = by_method[method]
            item["people"].add(row["username"])
            if passkey_only(row["detail"]):
                item["passkey_only"].add(row["username"])
            if ts >= since_days:
                item["entries"] += 1
            if item["last"] is None:
                item["last"] = row
        if len(latest) < LATEST:
            latest.append(row)
    bans = audit.recent(conn, limit=500, actions=("ip_banned",), since=iso(now - timedelta(days=span)))
    timeline = _timeline(rows, bans, zone, now)
    top = max((sum(v.values()) for v in per_day.values()), default=0) or 1
    columns = [{"day": d, "parts": v, "total": sum(v.values()), "h": round(sum(v.values()) * 100 / top)}
               for d, v in per_day.items()]
    totals = {k: sum(c["parts"].get(k, 0) for c in columns) for k in (*keys, "failed")}
    return {"days": days, "columns": columns, "totals": totals, "latest": latest, "timeline": timeline, **found,
            "methods": {k: {**v, "people": len(v["people"]), "passkey_only": len(v["passkey_only"])}
                        for k, v in by_method.items()}}


def _timeline(rows, bans, zone, now) -> list[dict]:
    """*Últimas entradas* por día (lo más reciente primero): ``[{"day", "items"}]``. Cada elemento, una entrada o
    varios fallos seguidos (misma cuenta y dirección, cada uno a menos de :data:`RUN_GAP` del siguiente) juntos:
    ``kind`` (``ok``, ``passkey``, ``failed``), ``first``/``last`` (ISO), ``count``, ``row`` (el último) y, de los
    fallos, cómo acabó: ``banned`` (la fecha en que se bloqueó su dirección), ``locked`` (la cuenta quedó frenada) y
    ``then_in`` (entró después). De las entradas, ``two_step``: ``"yes"`` con la verificación en dos pasos, ``"no"``
    sin ella por un método de contraseña (local, PAM), ``"sso"`` cuando la hace el proveedor (Entra ID: StorageWeb no
    sabe si la pidió) y ``None`` con una passkey sin contraseña (ya es la verificación)."""
    password_methods = {m.key for m in providers.methods() if m.password and not m.sso}
    sso_methods = {m.key for m in providers.methods() if m.sso}
    items: list[dict] = []
    for row in rows:                                    # lo más reciente primero
        ok = row["action"] == SIGNED_IN
        kind = ("passkey" if passkey_only(row["detail"]) else "ok") if ok else "failed"
        last = items[-1] if items else None
        if (not ok and last and last["kind"] == "failed" and last["user"] == row["username"]
                and last["ip"] == row["ip"]
                and datetime.fromisoformat(last["first"]) - datetime.fromisoformat(row["ts"]) <= RUN_GAP):
            last["first"] = row["ts"]
            last["count"] += 1
            last["locked"] = last["locked"] or row["action"] == "login_blocked"
            last["code"] = last["code"] or row["action"] == "mfa_failed"
            continue
        if len(items) >= LATEST:
            break
        items.append({"kind": kind, "first": row["ts"], "last": row["ts"], "count": 1, "row": row,
                      "user": row["username"], "ip": row["ip"], "locked": row["action"] == "login_blocked",
                      "code": row["action"] == "mfa_failed", "banned": None, "then_in": False,
                      "two_step": _two_step(row["detail"], password_methods, sso_methods) if kind == "ok" else None})
    for i, item in enumerate(items):
        if item["kind"] != "failed":
            continue
        end = datetime.fromisoformat(item["last"])
        # Entró después (una entrada más reciente de la misma cuenta, poco después)
        item["then_in"] = any(o["kind"] != "failed" and o["user"] == item["user"]
                              and timedelta(0) <= datetime.fromisoformat(o["first"]) - end <= OUTCOME_WITHIN
                              for o in items[:i])
        # Su dirección terminó bloqueada (ip_banned de esa IP durante o poco después de los fallos)
        start = datetime.fromisoformat(item["first"])
        for ban in bans:
            when = datetime.fromisoformat(ban["ts"])
            if item["ip"] and ban["target"] == item["ip"] and start <= when <= end + OUTCOME_WITHIN:
                item["banned"] = ban["ts"]
                break
    today = now.astimezone(zone).date()
    days: list[dict] = []
    for item in items:
        day = datetime.fromisoformat(item["last"]).astimezone(zone).date()
        if not days or days[-1]["day"] != day:
            days.append({"day": day, "today": day == today, "yesterday": day == today - timedelta(days=1), "items": []})
        days[-1]["items"].append(item)
    return days


def _two_step(detail: str | None, password_methods: set[str], sso_methods: set[str]) -> str | None:
    """Si una entrada (``login``) pasó la verificación en dos pasos: ``"yes"`` si el detalle lleva «+» y cómo
    (``local+totp``, ``entraid+mfa``), ``"no"`` con ``+no-mfa`` (el proveedor dice que no la pidió) o por un método de
    contraseña sin ella, ``"sso"`` si la hace el proveedor y no dijo nada (``entra``)."""
    method, _sep, how = (detail or "").partition("+")
    method = method or "local"
    if how:
        return "no" if how == "no-mfa" else "yes"
    if method in password_methods:
        return "no"
    return "sso" if method in sso_methods else None


def failure_reason(detail: str | None) -> tuple[str, str]:
    """De un fallo, ``(por dónde, por qué)`` con las claves tal cual: ``webdav:bad_password`` → (``webdav``,
    ``bad_password``); ``entraid:no_groups`` → (``entra``, ``no_groups``); vacío → (``""``, ``""``: el formulario)."""
    text = detail or ""
    if ":" not in text:
        return "", text
    via, _sep, why = text.partition(":")
    return via, why


def ways(cfg: dict, data: dict, accounts_of: dict) -> list[dict]:
    """*Formas de entrar*: una fila por método, con las mismas columnas para todos, en dos grupos (con un proveedor,
    con usuario y contraseña) y en su orden; al final de cada grupo los que llegarán (``providers.upcoming``).
    Cada fila: ``key``, ``label``, ``description``, ``icon``, ``on``, ``unavailable`` (por qué no puede funcionar
    aquí), ``soon``, ``accounts``, ``entries`` (14 días), ``last`` (la última entrada) y su estado ``tone``
    (ok, warn, bad, off) y ``state`` (el texto)."""
    out = []
    order = cfg["security"].get("login_order") or []
    for kind, label in WAY_GROUPS:
        rows = []
        # Los métodos y los que llegarán, juntos en el orden elegido (los que llegarán, de serie, detrás)
        for m in providers.in_order([*providers.methods(), *providers.upcoming()], order):
            if m.sso != (kind == "sso"):
                continue
            if isinstance(m, providers.Upcoming):
                rows.append({"key": m.key, "label": m.label, "description": m.description, "icon": m.icon, "on": False,
                             "unavailable": None, "soon": True, "accounts": None, "entries": None, "last": None,
                             "tone": "off", "state": _("Coming soon")})
                continue
            section = cfg["auth"].get(m.key, {})
            on, why_not = bool(section.get("enabled")), m.unavailable()
            item = data["methods"].get(m.key, {})
            if why_not:
                tone, state = ("bad" if on else "off"), _("Not available here")
            elif not on:
                tone, state = "off", _("Off")
            else:
                tone, state = m.status(section) or ("ok", _("In order"))
            rows.append({"key": m.key, "label": m.label, "description": m.description, "icon": m.icon, "on": on,
                         "unavailable": why_not, "soon": False, "accounts": accounts_of.get(m.key, {}).get("total", 0),
                         "entries": item.get("entries", 0), "last": item.get("last"), "tone": tone, "state": state})
        if rows:
            out.append({"key": kind, "label": label, "rows": rows})
    return out


def accounts(conn: Connection) -> dict:
    """Las cuentas de cada método: cuántas, cuántas administradoras y cuántas deshabilitadas."""
    out: dict = {}
    for user in people.list_all(conn):
        item = out.setdefault(user["source"], {"total": 0, "admins": 0, "disabled": 0})
        item["total"] += 1
        item["admins"] += user["role"] == "admin" and bool(user["enabled"])
        item["disabled"] += not user["enabled"]
    return out


def two_step(conn: Connection, cfg: dict) -> dict:
    """La verificación en dos pasos de las cuentas con contraseña (las de los métodos de contraseña: locales, PAM):
    cuántas la tienen, con la app y con llaves, quién la debe y aún no la tiene, y una fila por persona."""
    password_methods = [m.key for m in providers.methods() if m.password and not m.sso]
    users = [u for u in people.list_all(conn, status="active") if u["source"] in password_methods]
    rows, totp, keys, key_people, owed = [], 0, 0, 0, []
    for user in users:
        state = mfa.status(conn, user)
        must = mfa.required(cfg, user)
        totp += state["totp"]
        keys += len(state["passkeys"])
        key_people += bool(state["passkeys"])
        if must and not state["enrolled"]:
            owed.append(user)
        rows.append({"user": user, "status": state, "must": must})
    rows.sort(key=lambda r: (not (r["must"] and not r["status"]["enrolled"]), not r["status"]["enrolled"],
                             people.shown_name(r["user"]).lower()))
    return {"total": len(users), "enrolled": sum(1 for r in rows if r["status"]["enrolled"]), "totp": totp,
            "passkeys": keys, "passkey_people": key_people, "owed": owed, "rows": rows[:PEOPLE_ROWS],
            "more": max(0, len(rows) - PEOPLE_ROWS)}


def band(cfg: dict, data: dict, factors: dict, secret_days: int | None) -> dict:
    """La banda: cuántas formas de entrar hay encendidas, entradas y fallidas de 24 h, la verificación en dos pasos
    y el secreto de Entra ID si está cerca de caducar (entonces, naranja)."""
    on = [m for m in providers.methods() if cfg["auth"].get(m.key, {}).get("enabled") and not m.unavailable()]
    warn_days = cfg["auth"].get("entraid", {}).get("secret_warn_days", 30)
    secret_warn = secret_days is not None and secret_days <= warn_days and cfg["auth"].get("entraid", {}).get("enabled")
    return {"on": len(on), "secret_warn": bool(secret_warn), "secret_days": secret_days,
            "tone": "warn" if secret_warn or not on else "ok"}
