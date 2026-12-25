"""Seguridad → Inicio de sesión: los datos de la página (la banda, *Ahora*, *Métodos de inicio de sesión*, la verificación en
dos pasos y las pestañas de cada método). Solo lee: las entradas de la auditoría (``login``, ``login_failed``,
``login_blocked``), las cuentas y la verificación en dos pasos de cada una."""
from __future__ import annotations

from datetime import datetime, timedelta
from sqlite3 import Connection

from ... import providers
from ...clock import iso, utcnow, zone_of
from ...i18n import _, _l
from .. import audit, mfa, people, periods, vias
from ..audit.details import detail_pairs, value_of

METHOD_DAYS = 7                          # las cifras de cada método de inicio de sesión (el periodo de *Ahora*: core/periods)
LATEST_SHOWN = 8                         # *Ahora*: las últimas entradas
SIGNED_IN = "login"
FAILED = ("login_failed", "login_blocked", "mfa_failed")
RUN_GAP_MINUTES = 30  # *Últimos inicios de sesión*: fallos de la misma cuenta y dirección así de seguidos, una línea
OUTCOME_WITHIN = timedelta(hours=2)   # … y cómo acabó: si entró o se bloqueó su dirección en este rato
PEOPLE_SHOWN = 50                   # la verificación en dos pasos, por persona: como mucho
# *Métodos de inicio de sesión*: los grupos, en el orden de la página de inicio de sesión (primero los botones de los proveedores)
WAY_GROUPS = (("sso", _l("With a provider (SSO)")), ("password", _l("With a user name and password")))


def method_of(detail: str | None) -> str:
    """Por dónde entró: el ``method=`` del detalle de ``login`` (``local``, ``oidc-…``, ``pam``)."""
    return value_of(detail, "method") or "local"


def passkey_only(detail: str | None) -> bool:
    """Si entró solo con una passkey, sin contraseña (``mfa=passkey-only``)."""
    return value_of(detail, "mfa") == "passkey-only"


def overview(conn: Connection, cfg: dict, period: str = periods.DEFAULT_PERIOD) -> dict:
    """*Ahora* (del periodo elegido, :mod:`periods`: entradas y fallidas, por hora, día o semana y método — las
    columnas —, cuántas personas por método y las últimas entradas) y las cifras de cada método de inicio de sesión, que no
    dependen de él (24 h y :data:`METHOD_DAYS` días, el último inicio de sesión de cada método)."""
    zone = zone_of(cfg)
    now = utcnow()
    frame = periods.frame(period, zone, now=now)
    since_30 = iso(now - timedelta(days=max(30, METHOD_DAYS)))
    since = None if frame.since is None else min(frame.since, since_30)
    rows = audit.recent(conn, limit=100000, actions=(SIGNED_IN, *FAILED), since=since)
    if frame.period == "all" and rows:
        frame = periods.frame(period, zone, oldest=rows[-1]["at"], now=now)
    keys = [m.key for m in providers.methods()]
    counts = [{**{k: 0 for k in keys}, "failed": 0} for _ in frame.starts]
    since_24h, since_days = iso(now - timedelta(hours=24)), iso(now - timedelta(days=METHOD_DAYS))
    found = {"logins_24h": 0, "failed_24h": 0, "logins_days": 0, "failed_days": 0, "logins_period": 0, "failed_period": 0}
    by_method = {k: {"login_count": 0, "failed": 0, "users": set(), "passkey_only": set(), "last": None,
                     "period_users": set()} for k in keys}
    latest, in_period = [], []
    for row in rows:                                    # lo más reciente primero
        at, ok = row["at"], row["action"] == SIGNED_IN
        method = method_of(row["detail"]) if ok else ""
        column = frame.place(at)
        if column is not None:
            if ok:
                counts[column][method] = counts[column].get(method, 0) + 1
            else:
                counts[column]["failed"] += 1
        if frame.since is None or at >= frame.since:
            in_period.append(row)
            found["logins_period" if ok else "failed_period"] += 1
            if ok and method in by_method:
                by_method[method]["period_users"].add(row["username"])
        if at >= since_24h:
            found["logins_24h" if ok else "failed_24h"] += 1
        if at >= since_days:
            found["logins_days" if ok else "failed_days"] += 1
        if ok and method in by_method and at >= since_30:     # (Métodos de inicio de sesión: 30 días, sea cual sea el periodo)
            item = by_method[method]
            item["users"].add(row["username"])
            if passkey_only(row["detail"]):
                item["passkey_only"].add(row["username"])
            if at >= since_days:
                item["login_count"] += 1
            if item["last"] is None:
                item["last"] = row
        if len(latest) < LATEST_SHOWN:
            latest.append(row)
    bans = audit.recent(conn, limit=500, actions=("ip_banned",), since=since)
    timeline = _timeline(in_period, bans, zone, now)
    columns = frame.columns(counts)
    totals = {k: sum(c["parts"].get(k, 0) for c in columns) for k in (*keys, "failed")}
    return {"period": frame.period, "step": frame.step, "columns": columns, "totals": totals, "latest": latest,
            "timeline": timeline, **found,
            "methods": {k: {"login_count": v["login_count"], "failed": v["failed"], "last": v["last"],
                            "user_count": len(v["users"]), "passkey_only_count": len(v["passkey_only"]),
                            "period_user_count": len(v["period_users"])} for k, v in by_method.items()}}


def _timeline(rows, bans, zone, now) -> list[dict]:
    """*Últimos inicios de sesión* por día (lo más reciente primero, :func:`periods.by_day`): ``[{"day", "items"}]``. Cada elemento, una entrada o
    varios fallos seguidos (misma cuenta y dirección, cada uno a menos de :data:`RUN_GAP_MINUTES` minutos del siguiente) juntos:
    ``kind`` (``ok``, ``passkey``, ``failed``), ``first``/``last`` (ISO), ``count``, ``row`` (el último) y, de los
    fallos, cómo acabó: ``banned_at`` (la fecha en que se bloqueó su dirección), ``throttled`` (la cuenta quedó frenada) y
    ``then_in`` (entró después). De las entradas, ``mfa``: ``"yes"`` con la verificación en dos pasos, ``"no"``
    sin ella por un método de contraseña (local, PAM), ``"sso"`` cuando la hace el proveedor (Entra ID: StorageWeb no
    sabe si la pidió) y ``None`` con una passkey sin contraseña (ya es la verificación)."""
    password_methods = {m.key for m in providers.methods() if m.password and not m.sso}
    sso_methods = {m.key for m in providers.methods() if m.sso}
    items: list[dict] = []
    for row in rows:                                    # lo más reciente primero
        ok = row["action"] == SIGNED_IN
        kind = ("passkey" if passkey_only(row["detail"]) else "ok") if ok else "failed"
        last = items[-1] if items else None
        if (not ok and last and last["kind"] == "failed" and last["username"] == row["username"]
                and last["ip"] == row["ip"]
                and datetime.fromisoformat(last["first_at"]) - datetime.fromisoformat(row["at"])
                <= timedelta(minutes=RUN_GAP_MINUTES)):
            last["first_at"] = row["at"]
            last["count"] += 1
            last["throttled"] = last["throttled"] or row["action"] == "login_blocked"
            last["code_failed"] = last["code_failed"] or row["action"] == "mfa_failed"
            continue
        if len(items) >= LATEST_SHOWN:
            break
        items.append({"kind": kind, "first_at": row["at"], "last_at": row["at"], "count": 1, "row": row,
                      "username": row["username"], "ip": row["ip"], "throttled": row["action"] == "login_blocked",
                      "code_failed": row["action"] == "mfa_failed", "banned_at": None, "then_in": False,
                      "mfa": _mfa_of(row["detail"], password_methods, sso_methods) if kind == "ok" else None})
    for i, item in enumerate(items):
        if item["kind"] != "failed":
            continue
        end = datetime.fromisoformat(item["last_at"])
        # Entró después (una entrada más reciente de la misma cuenta, poco después)
        item["then_in"] = any(o["kind"] != "failed" and o["username"] == item["username"]
                              and timedelta(0) <= datetime.fromisoformat(o["first_at"]) - end <= OUTCOME_WITHIN
                              for o in items[:i])
        # Su dirección terminó bloqueada (ip_banned de esa IP durante o poco después de los fallos)
        start = datetime.fromisoformat(item["first_at"])
        for ban in bans:
            when = datetime.fromisoformat(ban["at"])
            if item["ip"] and ban["target"] == item["ip"] and start <= when <= end + OUTCOME_WITHIN:
                item["banned_at"] = ban["at"]
                break
    return periods.by_day(items, zone, now)


def _mfa_of(detail: str | None, password_methods: set[str], sso_methods: set[str]) -> str | None:
    """Si una entrada (``login``) pasó la verificación en dos pasos: ``"yes"`` si el detalle dice cómo (``mfa=totp``,
    ``mfa=yes``), ``"no"`` con ``mfa=no`` (el proveedor dice que no la pidió) o por un método de contraseña sin ella,
    ``"sso"`` si la hace el proveedor y no dijo nada (``method=oidc-…``)."""
    method, how = method_of(detail), value_of(detail, "mfa")
    if how:
        return "no" if how == "no" else "yes"
    if method in password_methods:
        return "no"
    return "sso" if method in sso_methods else None


# Por qué falló un intento (el ``reason=`` de su detalle, :func:`failure_reason`), en palabras: las cronologías de
# *Inicio de sesión → Ahora* y de *Bloqueos → Ahora*; y por dónde, cuando no es un método de entrar
FAILURE_REASONS = {"bad_password": _l("wrong password"), "token_invalid": _l("invalid API token"),
                   "account_disabled": _l("disabled account"),
                   "network_not_allowed": _l("from a network that is not allowed"),
                   "password_not_allowed": _l("account password not allowed (API tokens only)"),
                   "mfa_requires_token": _l("with two-step verification only API tokens work"), "": _l("wrong password")}
FAILURE_VIAS = {"webdav": vias.VIA_LABELS["webdav"]}


def failure_reason(detail: str | None) -> tuple[str, str]:
    """De un fallo, ``(por dónde, por qué)`` con las claves tal cual: ``reason=bad_password via=webdav`` → (``webdav``,
    ``bad_password``); ``method=oidc-contoso reason=not_allowed`` → (``oidc-contoso``, ``not_allowed``); vacío →
    (``""``, ``""``: el formulario)."""
    found = detail_pairs(detail)
    return found.get("via") or found.get("method", ""), found.get("reason", "")


def ways(cfg: dict, data: dict, accounts_of: dict) -> list[dict]:
    """*Métodos de inicio de sesión*: una fila por método, con las mismas columnas para todos, en dos grupos (con un proveedor,
    con usuario y contraseña) y en su orden; al final de cada grupo los que llegarán (``providers.upcoming``).
    Cada fila: ``key``, ``label``, ``description``, ``icon``, ``on``, ``unavailable`` (por qué no puede funcionar
    aquí), ``soon``, ``account_count``, ``login_count`` (7 días), ``last`` (el último inicio de sesión) y su estado ``tone``
    (ok, warn, bad, off) y ``state_label`` (su texto)."""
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
                             "unavailable": None, "soon": True, "account_count": None, "login_count": None, "last": None,
                             "tone": "off", "state_label": _("Coming soon")})
                continue
            section = m.section(cfg)
            on, why_not = bool(section.get("enabled")), m.unavailable()
            item = data["methods"].get(m.key, {})
            if why_not:
                tone, state_label = ("bad" if on else "off"), _("Not available here")
            elif not on:
                tone, state_label = "off", _("Disabled")
            else:
                tone, state_label = m.status(section) or ("ok", _("In order"))
            rows.append({"key": m.key, "label": m.label, "description": m.description, "icon": m.icon, "on": on,
                         "unavailable": why_not, "soon": False, "account_count": accounts_of.get(m.key, {}).get("total", 0),
                         "login_count": item.get("login_count", 0), "last": item.get("last"), "tone": tone, "state_label": state_label})
        if rows:
            out.append({"key": kind, "label": label, "rows": rows})
    return out


def accounts(conn: Connection) -> dict:
    """Las cuentas de cada método: cuántas, cuántas administradoras y cuántas deshabilitadas."""
    out: dict = {}
    for user in people.list_all(conn):
        item = out.setdefault(user["source"], {"total": 0, "admin_count": 0, "disabled_count": 0})
        item["total"] += 1
        item["admin_count"] += user["role"] == "admin" and bool(user["enabled"])
        item["disabled_count"] += not user["enabled"]
    return out


def mfa_overview(conn: Connection, cfg: dict) -> dict:
    """La verificación en dos pasos de las cuentas con contraseña (las de los métodos de contraseña: locales, PAM):
    cuántas la tienen, con la app y con llaves, quién la debe y aún no la tiene, y una fila por persona."""
    password_methods = [m.key for m in providers.methods() if m.password and not m.sso]
    users = [u for u in people.list_all(conn, enabled=True) if u["source"] in password_methods]
    rows, totp, keys, key_people, owed = [], 0, 0, 0, []
    for user in users:
        factors = mfa.status(conn, user)
        must = mfa.required(cfg, user)
        totp += factors["totp"]
        keys += len(factors["passkeys"])
        key_people += bool(factors["passkeys"])
        if must and not factors["enrolled"]:
            owed.append(user)
        rows.append({"user": user, "mfa": factors, "must": must})
    rows.sort(key=lambda r: (not (r["must"] and not r["mfa"]["enrolled"]), not r["mfa"]["enrolled"],
                             people.shown_name(r["user"]).lower()))
    return {"total": len(users), "enrolled_count": sum(1 for r in rows if r["mfa"]["enrolled"]), "totp": totp,
            "passkey_count": keys, "passkey_user_count": key_people, "owed": owed, "rows": rows[:PEOPLE_SHOWN],
            "more_count": max(0, len(rows) - PEOPLE_SHOWN)}


def band(cfg: dict, data: dict, factors: dict, secret_days: int | None) -> dict:
    """La banda: cuántos métodos de inicio de sesión hay encendidos, inicios de sesión e intentos fallidos de 24 h, la
    verificación en dos pasos y, si un secreto de Entra ID está cerca de caducar (``secret_days``: el de menos días entre los encendidos que ya
    avisan, o ``None``), cuántos días le quedan (entonces, naranja)."""
    on = [m for m in providers.methods() if m.enabled(cfg) and not m.unavailable()]
    secret_warn = secret_days is not None
    return {"on_count": len(on), "secret_warn": bool(secret_warn), "secret_days": secret_days,
            "tone": "warn" if secret_warn or not on else "ok"}
