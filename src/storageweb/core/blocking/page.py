"""*Seguridad → Bloqueos*: lo que la página necesita además de las reglas (``ipban.py``). *Ahora* (los intentos
fallidos por hora y tipo, las direcciones con más fallos, de dónde llegan, si están bloqueadas o permitidas:
:func:`activity`), comprobar una dirección (:func:`check`, :func:`check_many`), la historia de un bloqueo
(:func:`ban_detail`) y las estadísticas de una IP (:func:`stats`) o de una cuenta (:func:`account_stats`)."""
from __future__ import annotations

import ipaddress
from datetime import datetime, timedelta
from sqlite3 import Connection

from .. import alerts, audit, periods
from ..audit.details import detail_pairs, number_of, value_of
from ...i18n import _, _l, format_duration, format_number, ngettext
from ...clock import iso_ago, local_days, local_today, now_iso, parse_iso, tz_offset, utcnow, zone_of

from .ipban import (IPBanError, _ip, _rules, banned, is_allowed, list_all, normalize_network,
                    pending_review, shared_logins, split_networks)
from .services import SERVICES, services_of


# Cada tipo de intento fallido (la acción de la auditoría; ``webdav``: una contraseña de la unidad de red), en el
# orden de la leyenda; y los periodos de la pestaña: horas que abarca y horas de cada columna del gráfico
FAILURE_KINDS = {"login_failed": "password", "webdav": "webdav", "mfa_failed": "code",
                 "link_password_failed": "link", "csrf_rejected": "csrf"}
PERIOD_SPANS = {"24h": (24, 1), "7d": (168, 6), "30d": (720, 24), "all": (None, None)}
# *Ahora → Últimos bloqueos*: lo que pone o quita un bloqueo (direcciones, cuentas, servicios, frenos), y de qué tipo es
# cada uno (su icono y su color en la cronología)
BLOCK_ACTIONS = {"ip_banned": "block", "account_blocked": "block", "service_closed": "block",
                 "ip_unbanned": "unblock", "account_unblocked": "unblock", "service_opened": "unblock",
                 "login_throttle_removed": "unblock", "ip_allowed": "change", "ip_allow_removed": "change",
                 "ip_ban_updated": "change", "ip_ban_reviewed": "change"}
RECENT_BLOCKS_SHOWN = 25          # cuántos enseña
# *Ahora → Lo que ha pasado*: los intentos fallidos (y los rechazados por un freno) que se juntan en una línea cuando son
# de la misma cuenta y dirección y seguidos, y cuánto después cuenta un bloqueo de su dirección como lo que provocaron
STORY_FAILED = ("login_failed", "mfa_failed", "link_password_failed", "csrf_rejected", "login_blocked", "login_throttled")
STORY_REFUSED = ("login_blocked", "login_throttled")
RUN_GAP_MINUTES = 30
STORY_OUTCOME = timedelta(minutes=15)
STORY_SHOWN = 30
# A qué servicio va cada tipo de intento fallido (*Ahora → Por servicio*; la API no apunta sus tokens no válidos uno a
# uno: solo cuentan como infracción de su dirección)
KIND_SERVICE = {"password": "web", "code": "web", "csrf": "web", "webdav": "webdav", "link": "links"}
ORIGINS = ("internet", "private", "allowed", "local")      # de dónde vienen, de lo más a lo menos preocupante
# Los nombres de lo que enseña la página Bloqueos (periodos, orígenes, tipos de intento, sucesos), para sus plantillas
# (``blk_labels``): aquí, junto a las claves que nombran, y no repetidos en cada plantilla
PAGE_LABELS = {
    "event_icons": {"ip_banned": "ban", "login_blocked": "lock"},
    "event_notes": {"ip_banned": _l("When an address is blocked, by hand or on its own"), "login_blocked": _l("When an account or an address reaches the limit of attempts")},
    "failure": {
        "password": _l("Password"),
        "webdav": _l("WebDAV"),
        "code": _l("Two-step code"),
        "link": _l("Link password"),
        "csrf": _l("Refused form (CSRF)"),
    },
    "periods": periods.PERIOD_LABELS,
    # *Ahora → Por qué se bloquea*: cada motivo (why_blocked), en este orden
    "why": {"offenses": _l("Offenses (automatic)"), "trap": _l("Trap name"), "names": _l("Many names"),
            "manual": _l("By hand"), "throttled": _l("Slowdowns after failures")},
    # … y el color de su barra (--series-N: automático, a mano, frenos)
    "why_series": {"offenses": "series-1", "trap": "series-1", "names": "series-1", "manual": "series-2", "throttled": "series-4"},
    # Dónde se frenó una dirección (core/throttle: el scope de cada contador)
    "throttle_scopes": {"": _l("web sign-in"), "webdav": _l("WebDAV"), "links": _l("link passwords")},
    "origins": {
        "internet": _l("Internet"),
        "private": _l("Private networks"),
        "allowed": _l("Allow list"),
        "local": _l("This computer"),
    },
    "history": {"30d": _l("30 days"), "6m": _l("6 months"), "1y": _l("1 year"), "all": _l("The whole history")},
    "offenses": {
        "login_failed": _l("a wrong password"),
        "mfa_failed": _l("a wrong two-step code"),
        "csrf": _l("a refused form"),
        "token_invalid": _l("an invalid token"),
    },
    "account_events": {
        "login_blocked": _l("The account was blocked"),
        "password_changed": _l("Changed its password"),
        "password_reset_by_admin": _l("An administrator changed its password"),
        "mfa_enrolled": _l("Turned on two-step verification"),
        "mfa_disabled": _l("Turned off two-step verification"),
        "mfa_reset_by_admin": _l("An administrator reset its two-step verification"),
        "mfa_recovery_used": _l("Used a recovery code"),
        "passkey_added": _l("Added a passkey"),
        "passkey_removed": _l("Removed a passkey"),
        "user_disabled": _l("The account was disabled"),
        "user_enabled": _l("The account was enabled"),
        "sessions_closed": _l("Its sessions were closed"),
    },
    "rule_actions": {
        "ip_banned": _l("It was blocked"),
        "ip_unbanned": _l("It was unblocked"),
        "ip_ban_reviewed": _l("Marked as reviewed"),
        "ip_allowed": _l("Added to the allow list"),
        "ip_allow_removed": _l("Removed from the allow list"),
    },
}
# Las redes privadas de verdad (las de una oficina o una casa, la de los operadores, las de enlace local): las de
# documentación (203.0.113.0/24…), que ``ipaddress`` también da por privadas, cuentan como de internet
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16", "fc00::/7", "fe80::/10"))


def _origin(conn: Connection, ip: str) -> str:
    """De dónde viene una dirección: este equipo, la lista de permitidas, una red privada o internet."""
    addr = _ip(ip)
    if addr is None:
        return "internet"
    if addr.is_loopback:
        return "local"
    if is_allowed(conn, ip):
        return "allowed"
    return "private" if any(addr.version == n.version and addr in n for n in PRIVATE_NETWORKS) else "internet"


def _since(period: str) -> str:
    """Desde cuándo cuenta un periodo (:data:`PERIOD_SPANS`), en ISO; con todo, vacío (desde siempre)."""
    hours = PERIOD_SPANS.get(period, PERIOD_SPANS["24h"])[0]
    return iso_ago(hours=hours) if hours else ""


def recent_blocks(conn: Connection, period: str = "24h") -> list:
    """Los últimos sucesos que pusieron o quitaron un bloqueo en el periodo (:data:`BLOCK_ACTIONS`), lo más reciente
    primero, como mucho :data:`RECENT_BLOCKS_SHOWN`."""
    since = _since(period)
    return [r for r in audit.recent_of(conn, BLOCK_ACTIONS, RECENT_BLOCKS_SHOWN) if r["at"] >= since]


def failed_rows(conn: Connection, period: str = "24h") -> list:
    """Los intentos fallidos y los rechazados por un freno del periodo (:data:`STORY_FAILED`), lo más reciente primero:
    una lectura para :func:`story` y :func:`why_blocked`."""
    since = _since(period)
    return audit.recent(conn, limit=5000, actions=STORY_FAILED, since=since)


def story(conn: Connection, period: str = "24h", failed: list | None = None) -> list[dict]:
    """*Ahora → Lo que ha pasado*, lo más reciente primero (como mucho :data:`STORY_SHOWN`): los intentos fallidos de la
    misma cuenta y dirección seguidos (a menos de :data:`RUN_GAP_MINUTES` minutos), juntos en una línea (``kind`` ``failed``:
    ``failed``/``refused`` cuántos fallaron y cuántos rechazó un freno, ``first``/``last``, ``row`` el último,
    ``banned_at`` si su dirección acabó bloqueada), y lo que puso o quitó un bloqueo (``kind`` de :data:`BLOCK_ACTIONS`,
    con su ``row``)."""
    since = _since(period)
    runs: list[dict] = []
    for row in (failed_rows(conn, period) if failed is None else failed):     # lo más reciente primero
        refused = row["action"] in STORY_REFUSED
        last = runs[-1] if runs else None
        if (last and last["username"] == row["username"] and last["ip"] == row["ip"]
                and datetime.fromisoformat(last["first_at"]) - datetime.fromisoformat(row["at"])
                <= timedelta(minutes=RUN_GAP_MINUTES)):
            last["first_at"] = row["at"]
            last["refused" if refused else "failed"] += 1
            if not refused and last["row"]["action"] in STORY_REFUSED:
                last["row"] = row                       # el detalle que enseña: el de un fallo, no el de un rechazo
            continue
        runs.append({"kind": "failed", "first_at": row["at"], "last_at": row["at"], "row": row, "username": row["username"],
                     "ip": row["ip"], "failed": 0 if refused else 1, "refused": 1 if refused else 0, "banned_at": None})
    bans = audit.recent(conn, limit=500, actions=("ip_banned",), since=since)
    for run in runs:
        start, end = datetime.fromisoformat(run["first_at"]), datetime.fromisoformat(run["last_at"])
        run["banned_at"] = next((b["at"] for b in bans if run["ip"] and b["target"] == run["ip"]
                              and start <= datetime.fromisoformat(b["at"]) <= end + STORY_OUTCOME), None)
    blocks = [{"kind": BLOCK_ACTIONS[r["action"]], "first_at": r["at"], "last_at": r["at"], "row": r}
              for r in recent_blocks(conn, period)]
    return sorted(runs + blocks, key=lambda it: it["last_at"], reverse=True)[:STORY_SHOWN]


def why_blocked(conn: Connection, period: str = "24h", failed: list | None = None) -> dict:
    """*Ahora → Por qué se bloquea*: lo que se bloqueó en el periodo, por motivo (``rows``: clave → cuántos, en el orden
    de :data:`PAGE_LABELS` ``why``: los bloqueos de IP por su motivo y los frenos —cada cuenta o dirección rechazada por el
    limitador de intentos—) y cuántos bloqueos automáticos fueron de reincidentes (``repeat``)."""
    since = _since(period)
    rows = dict.fromkeys(PAGE_LABELS["why"], 0)
    repeat = 0
    for detail, n in audit.count_by_detail_since(conn, "ip_banned", since):
        found = ban_detail(detail)
        key = "manual" if not found["auto"] else found["offense"] if found["offense"] in ("trap", "names") else "offenses"
        rows[key] += n
        repeat += n if found["auto"] and found.get("repeat") else 0
    # Los frenos: cada cuenta o dirección que el limitador de intentos rechazó en el periodo, una vez
    rows["throttled"] = len({(r["username"], r["ip"]) for r in (failed_rows(conn, period) if failed is None else failed)
                          if r["action"] == "login_blocked"})
    return {"rows": rows, "repeat": repeat, "most": max(rows.values()) or 1}


def by_service(kinds: dict, throttled_addresses: list[dict], rules: list, closures: dict) -> dict:
    """*Ahora → Por servicio*: de cada servicio (core/blocking/services.SERVICES), los intentos fallidos del periodo
    (``failed``; la API no los apunta: ``None``) y lo que lo bloquea ahora (``blocked``: las reglas de IP en vigor que
    valen en él, las direcciones frenadas en esa entrada y, si está cerrado, ``closed``)."""
    now = now_iso()
    out = {s: {"failed": 0, "blocked": 0, "closed": s in closures} for s in SERVICES}
    out["api"]["failed"] = None
    for kind, n in kinds.items():
        out[KIND_SERVICE.get(kind, "web")]["failed"] += n
    for rule in rules:
        if rule["kind"] == "ban" and not (rule["expires_at"] and rule["expires_at"] <= now):
            for s in services_of(rule) or SERVICES:
                out[s]["blocked"] += 1
    for f in throttled_addresses:
        out[f["scope"] or "web"]["blocked"] += 1
    most = max([v["failed"] or 0 for v in out.values()] + [1])
    return {"rows": out, "most": most}


def activity(conn: Connection, cfg: dict, period: str = "24h") -> dict:
    """Lo que ha pasado en el periodo (``PERIOD_SPANS``: 24 h por horas, 7 días de 6 en 6 horas, 30 días por días; todo, por
    días o, si son muchos, por semanas), solo
    datos: los intentos fallidos por columna y por tipo (``FAILURE_KINDS``; ``blocks``: direcciones bloqueadas en esa
    columna), las direcciones con más fallos (si ahora están bloqueadas o permitidas) y de dónde vienen
    (``ORIGINS``), los nombres con que más se intentó entrar (si la cuenta existe), los fallos de las últimas 24 horas
    (la banda) y las reglas de ahora: cuántas (bloqueadas, automáticas, por revisar —las automáticas sin ver:
    :func:`pending_review`—, permitidas) y sus filas (``ban_rules``, ``allow_rules``: las listas de la página)."""
    from .. import people  # noqa: PLC0415 (people no hace falta para bloquear: solo para esta página)
    hours, step = PERIOD_SPANS.get(period, PERIOD_SPANS["24h"])
    if hours is None:
        # Todo: desde el primer intento fallido o bloqueo apuntado, por días (o por semanas si son muchos)
        oldest = audit.recent(conn, limit=1, actions=(*audit.FAILED_ACTIONS, "ip_banned"), descending=False)
        span = (utcnow() - parse_iso(oldest[0]["at"])).total_seconds() // 3600 + 1 if oldest else 24
        step = 24 if span <= periods.WEEKLY_AFTER_DAYS * 24 else 168
        hours = max(24, int(-(-span // step)) * step)
    zone = zone_of(cfg)
    first = (utcnow() - timedelta(hours=hours - 1)).replace(minute=0, second=0, microsecond=0)
    starts = [first + timedelta(hours=n) for n in range(hours)]
    keys = [t.astimezone(zone).strftime("%Y-%m-%dT%H") for t in starts]
    kinds = dict.fromkeys(FAILURE_KINDS.values(), 0)
    per = {k: dict(kinds) for k in keys}
    blocks = dict.fromkeys(keys, 0)
    offset = tz_offset(cfg)
    for row in audit.failures_per_hour(conn, offset, first.isoformat()):
        if row["hour"] in per:
            per[row["hour"]][FAILURE_KINDS.get(row["kind"], "password")] += row["count"]
    for row in audit.per_hour(conn, offset, first.isoformat(), ("ip_banned",)):
        if row["hour"] in blocks:
            blocks[row["hour"]] += row["count"]
    columns = []
    for i in range(0, hours, step):
        part = keys[i:i + step]
        counts = {kind: sum(per[k][kind] for k in part) for kind in kinds}
        columns.append({"start": starts[i].isoformat(), "total": sum(counts.values()),
                        "blocks": sum(blocks[k] for k in part), "parts": counts})
    top = max((c["total"] for c in columns), default=0)
    for c in columns:
        c["percent"] = round(c["total"] * 100 / top) if top else 0
    totals = {kind: sum(c["parts"][kind] for c in columns) for kind in kinds}
    since = first.isoformat()
    ips = audit.failures_by_ip(conn, since)
    origins = dict.fromkeys(ORIGINS, 0)
    origin_of = {row["ip"]: _origin(conn, row["ip"]) for row in ips}
    for row in ips:
        origins[origin_of[row["ip"]]] += row["count"]
    top_ips = []
    need = int(cfg["security"].get("ip_ban_shared_accounts", 3) or 0)
    people_in = shared_logins(conn, [row["ip"] for row in ips[:8]]) if need else {}
    for row in ips[:8]:
        rule = banned(conn, row["ip"])
        top_ips.append({"ip": row["ip"], "count": row["count"], "last_at": row["last_at"], "origin": origin_of[row["ip"]],
                        "state": "allowed" if is_allowed(conn, row["ip"]) else ("blocked" if rule else ""),
                        "automatic": bool(rule and rule["automatic"]),
                        "shared": people_in.get(row["ip"], 0) if people_in.get(row["ip"], 0) >= need else 0})
    # ¿Un proxy sin configurar? Casi todos los fallos (con bastantes) desde una sola dirección de este equipo o de una
    # red privada: StorageWeb ve la del proxy, no la de quien entra (Red y HTTPS: proxies de confianza)
    proxy = suspect_proxy(conn, ips)
    accounts = []
    names = audit.failures_by_account(conn, since)
    known = people.by_usernames(conn, [row["username"] for row in names])     # una consulta para todos
    for row in names:
        person = known.get(row["username"])
        accounts.append({"username": row["username"], "count": row["count"], "ips": row["ips"], "last_at": row["last_at"],
                         "exists": person is not None, "user_uid": person["uid"] if person else None,
                         "id": person["id"] if person else None})
    now = now_iso()
    rules = list_all(conn)                                            # una consulta: las dos listas
    ban_rules, allow_rules = [r for r in rules if r["kind"] == "ban"], [r for r in rules if r["kind"] == "allow"]
    bans = [r for r in ban_rules if not r["expires_at"] or r["expires_at"] > now]
    return {"period": period, "step": step, "columns": columns, "kinds": totals,
            "failed": sum(totals.values()), "failed_24h": sum(sum(per[k].values()) for k in keys[-24:]),
            "address_count": len(ips), "blocked_columns": sum(1 for c in columns if c["blocks"]),
            "top": top_ips, "origins": origins, "accounts": accounts, "suspect_proxy": proxy,
            "name_count": audit.failed_names_since(conn, since),           # con cuántos nombres en total (2 000: se ve)
            "ban_count": len(bans), "automatic": sum(1 for r in bans if r["automatic"]),
            "pending_count": sum(1 for r in bans if pending_review(r)),
            "allow_count": len(allow_rules), "ban_rules": ban_rules, "allow_rules": allow_rules}


def suspect_proxy(conn: Connection, ips: list) -> str | None:
    """La dirección de un proxy sin configurar, si lo parece: casi todos los fallos (con bastantes) de ``ips`` (los de
    ``audit.failures_by_ip``, el que más primero) desde una sola dirección de este equipo o de una red privada."""
    total = sum(row["count"] for row in ips)
    return (ips[0]["ip"] if ips and total >= 20 and ips[0]["count"] >= total * 0.8
            and _origin(conn, ips[0]["ip"]) in ("local", "private") else None)


NOTIFY_EVENTS = ("ip_banned", "login_blocked")   # los avisos de la página (su pestaña Avisos)


@alerts.source("blocking", order=63)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Lo que pone en naranja *Seguridad → Bloqueos* (su banda o una pestaña), cada cosa en un aviso informativo con
    punto: el bloqueo automático apagado, un proxy que parece sin configurar (los fallos de 24 horas), bloqueos
    automáticos por revisar, cuentas bloqueadas o frenadas ahora y que sus avisos no le lleguen a nadie. Solo lee la
    base de datos y los ajustes."""
    import sqlite3  # noqa: PLC0415

    from .. import notifications, people  # noqa: PLC0415 (solo para los avisos: no hacen falta para bloquear)
    from ..throttle import LoginThrottle  # noqa: PLC0415
    sec = (ctx.cfg or {}).get("security")
    if not sec or not ctx.cfg.get("database"):
        return []
    out = []
    if not sec.get("ip_ban_enabled"):
        out.append(alerts.alert("info", "blocking_off", _("Automatic IP blocking is off"),
                                _("An address that keeps failing is only slowed down, never blocked."), "blocking",
                                _("Turn it on"), "f-security-ip_ban_enabled", mark=True))
    try:
        with ctx.database() as conn:
            proxy = suspect_proxy(conn, audit.failures_by_ip(conn, iso_ago(hours=24)))
            now = now_iso()
            pending = sum(1 for r in list_all(conn) if pending_review(r) and (not r["expires_at"] or r["expires_at"] > now))
            blocked = len(people.blocked(conn))
            throttled = len(LoginThrottle(conn, sec["ip_max_failures"], sec["block_minutes"] * 60,
                                        sec["account_max_failures"], sec["account_free_failures"],
                                        sec["account_max_wait_seconds"]).throttled()[1])
    except (sqlite3.Error, KeyError):
        return out
    if proxy:
        out.append(alerts.alert("info", "blocking_proxy", _("The failed sign-ins look like they come from a proxy"),
                                _("Almost all of them come from %(ip)s: StorageWeb sees the proxy, not who signs in. "
                                  "Trust it in Network and HTTPS.", ip=proxy), "blocking", _("See it"), mark=True))
    if pending:
        out.append(alerts.alert("info", "blocking_review",
                                ngettext("%(num)s automatic block to review", "%(num)s automatic blocks to review", pending),
                                _("Look at why each address was blocked and mark it as seen, or remove it."), "blocking",
                                _("Review them"), mark=True))
    if blocked or throttled:
        parts = []
        if blocked:
            parts.append(ngettext("%(num)s account blocked", "%(num)s accounts blocked", blocked))
        if throttled:
            parts.append(ngettext("%(num)s account slowed down now", "%(num)s accounts slowed down now", throttled))
        out.append(alerts.alert("info", "blocking_accounts", _("Accounts that cannot sign in now"), " · ".join(parts),
                                "blocking", _("See them"), mark=True))
    if not any(r["on"] for key in NOTIFY_EVENTS for r in notifications.routes(ctx.cfg, key)):
        out.append(alerts.alert("info", "blocking_unheard", _("Nobody gets the notifications about blocks"),
                                _("Choose a channel for them in System → Notifications."), "blocking",
                                _("See them"), mark=True))
    return out


def bans_over(conn: Connection, network: str) -> list[str]:
    """Los bloqueos en vigor que tocan ``network`` (lo que se aplicaría al quitarla de las permitidas)."""
    try:
        net = ipaddress.ip_network(normalize_network(network), strict=False)
    except IPBanError:
        return []
    now = now_iso()
    return [row["network"] for kind, other, expires_at, row in _rules(conn)
            if kind == "ban" and other.version == net.version and other.overlaps(net)
            and (not expires_at or expires_at > now)]


_TONE_RANK = {"bad": 3, "warn": 2, "info": 1, "ok": 0}


def check_many(conn: Connection, text: str, kind: str, current_ip: str | None) -> list[tuple[str, str]]:
    """El aviso de la caja de añadir: con una, :func:`check`; con varias, lo más importante de cada una («203.0.113.7:
    …»), hasta 10."""
    items = split_networks(text)
    if len(items) <= 1:
        return check(conn, items[0] if items else "", kind, current_ip)
    lines = []
    for item in items[:10]:
        level, line = max(check(conn, item, kind, current_ip), key=lambda pair: _TONE_RANK.get(pair[0], 0))
        lines.append((level, f"{item}: {line}"))
    if len(items) > 10:
        lines.append(("info", ngettext("and %(num)s more", "and %(num)s more", len(items) - 10)))
    return lines


def check(conn: Connection, network: str, kind: str, current_ip: str | None) -> list[tuple[str, str]]:
    """Qué pasaría al bloquear (``kind`` ban) o permitir (allow) ``network``, antes de hacerlo: ``(nivel, texto)``
    con nivel ok / info / warn / bad (bad = no se puede). Si es válida, cuántas direcciones son (y si es una red
    enorme), si la dirección de quien lo hace está dentro (bloquearla no se puede), si choca con las permitidas o ya
    está, y al permitir, qué bloqueos deja sin efecto."""
    try:
        net = ipaddress.ip_network(normalize_network(network), strict=False)
    except IPBanError:
        return [("bad", _("It is not an IP address or a network."))]
    lines: list[tuple[str, str]] = []
    if net.num_addresses > 1:
        huge = net.prefixlen < (16 if net.version == 4 else 48)
        lines.append(("warn" if huge else "info",
                      (_("A very large network: %(num)s addresses.") if huge else _("A network of %(num)s addresses."))
                      % {"num": format_number(net.num_addresses)}))
    me = _ip(current_ip or "")
    inside = me is not None and me.version == net.version and me in net
    if kind == "ban":
        lines.append(("bad", _("Your address (%(ip)s) is inside: it cannot be blocked.", ip=me)) if inside
                     else ("ok", _("Your address (%(ip)s) is not in it.", ip=me or "?")))
    elif inside:
        lines.append(("info", _("Your address (%(ip)s) is in it.", ip=me)))
    now = now_iso()
    for rule_kind, other, expires_at, row in _rules(conn):
        if other.version != net.version or not other.overlaps(net) or (expires_at and expires_at <= now):
            continue
        if rule_kind == kind and str(other) == str(net):
            lines.append(("warn", _("It is already blocked: it is renewed with this duration and reason.") if kind == "ban"
                          else _("It is already in the allow list: its note is replaced.")))
        elif kind == "ban" and rule_kind == "allow":
            lines.append(("warn", _("It overlaps the allow list (%(network)s): those addresses will not be blocked.",
                                    network=row["network"])))
        elif kind == "allow" and rule_kind == "ban":
            lines.append(("warn", _("It undoes a block that is in force: %(network)s.", network=row["network"])))
    return lines


RULE_ACTIONS = ("ip_banned", "ip_unbanned", "ip_ban_reviewed", "ip_allowed", "ip_allow_removed")


def ban_detail(detail: str | None) -> dict:
    """Lo que dice el detalle de un ``ip_banned`` de la auditoría: ``auto`` (solo) y, entonces, ``offense`` (de
    ``OFFENSE_KINDS``, ``trap`` o ``names``), ``count`` (cuántas infracciones o nombres), ``name`` (el nombre trampa) y
    ``repeat`` (bloqueos automáticos antes en 30 días); a mano, ``note``. El historial de una dirección y la pestaña
    Avisos lo cuentan con esto."""
    found = detail_pairs(detail)
    if found.get("trigger") != "auto":
        return {"auto": False, "note": found.get("note", "")}
    return {"auto": True, "offense": found.get("reason", ""), "count": number_of(detail, "count") or None,
            "name": found.get("name", ""), "repeat": number_of(detail, "repeat_count")}


def _story(rows, cfg: dict, banned_now: bool, labels: list[str]) -> tuple[list[dict], dict[str, str]]:
    """La historia de bloqueos de una dirección (``rows``: sus sucesos de la auditoría, el más reciente primero): cada
    suceso con lo que hace falta para contarlo (``auto``, por qué —``count`` infracciones, la última ``offense``, de
    ``OFFENSE_KINDS``— o el motivo
    puesto a mano) y, en los bloqueos, cuánto duró (``seconds``; ``state``: ``ended`` desbloqueada, ``now`` sigue,
    ``expired`` caducó sola —la auditoría no apunta cuándo—). Y qué días de ``labels`` estuvo bloqueada (``now`` si
    es el bloqueo de ahora)."""
    zone = zone_of(cfg)
    events = [dict(r) for r in reversed(rows)]                 # del primero al último
    open_ban = None
    for e in events:
        if e["action"] == "ip_banned":
            if open_ban is not None:                           # otro bloqueo sin desbloquear el anterior: caducó
                open_ban["state"] = "expired"
            e.update(ban_detail(e["detail"]))                  # por qué (la plantilla lo cuenta)
            e["state"], open_ban = None, e
        elif e["action"] == "ip_unbanned" and open_ban is not None:
            open_ban.update(state="ended", ended_at=e["at"], duration_seconds=_seconds(open_ban["at"], e["at"]),
                            ended_by=e["username"], ended_by_uid=e["user_uid"])
            open_ban = None
        if e["action"] == "ip_unbanned":
            e["note"] = value_of(e["detail"], "note")          # por qué se desbloqueó
    if open_ban is not None:
        if banned_now:
            open_ban.update(state="now", ended_at=None, duration_seconds=_seconds(open_ban["at"], now_iso()))
        else:
            open_ban["state"] = "expired"
    for e in events:
        if e.get("duration_seconds") is not None:
            e["duration_text"] = format_duration(e["duration_seconds"])
    days: dict[str, str] = {}
    for e in events:
        if e["action"] != "ip_banned":
            continue
        start = datetime.fromisoformat(e["at"]).astimezone(zone).date().isoformat()
        end = (datetime.fromisoformat(e["ended_at"]).astimezone(zone).date().isoformat() if e.get("ended_at")
               else (labels[-1] if e["state"] == "now" else start))
        for day in labels:
            if start <= day <= end:
                days[day] = "now" if e["state"] == "now" else days.get(day, "past")
    return list(reversed(events)), days


def _seconds(start: str, end: str) -> int:
    return max(0, int((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()))


def _chart(labels: list[str], step: int, per_day: dict, kinds: dict, blocked_days: dict) -> tuple[list[dict], list, int]:
    """El gráfico de las estadísticas (de una dirección o de una cuenta): de ``per_day`` (cada día, sus fallos por
    tipo) y ``blocked_days`` (cada día bloqueada: ``past`` o ``now``), las columnas de ``step`` días (por meses, meses
    de calendario), con su franja (``run``, ``label_end``) y sus fechas (``tick``); y los grupos de días de cada
    columna y la columna más alta."""
    # Las columnas: de ``step`` en ``step`` días (por meses, cada mes), la última acabando hoy (la primera puede tener
    # menos); bloqueada si
    # lo estuvo algún día de ella (``now`` si es el bloqueo de ahora)
    if step == 30:                                   # por meses: meses de calendario (el primero y este, a medias)
        chunks: list[list[str]] = []
        for d in labels:
            if chunks and chunks[-1][0][:7] == d[:7]:
                chunks[-1].append(d)
            else:
                chunks.append([d])
    else:
        chunks = [labels[max(0, end - step):end] for end in range(len(labels), 0, -step)][::-1]
    columns = []
    for chunk in chunks:
        parts = {k: sum(per_day[d][k] for d in chunk) for k in kinds}
        states = {blocked_days.get(d) for d in chunk}
        columns.append({"date": chunk[0], "end": chunk[-1], "total": sum(parts.values()), "parts": parts,
                        "blocked": "now" if "now" in states else ("past" if "past" in states else None)})
    # La franja de los bloqueos, bajo cada columna: la primera de cada tramo bloqueado lleva cuántas columnas dura
    # (``run``), para su etiqueta
    for i, c in enumerate(columns):
        c["run"] = 0
        if c["blocked"] and (i == 0 or columns[i - 1]["blocked"] != c["blocked"]):
            c["run"] = next((j for j, other in enumerate(columns[i:]) if other["blocked"] != c["blocked"]),
                            len(columns) - i)
        # Un tramo corto al final de la franja: su etiqueta, hacia dentro (si no, se saldría por la derecha)
        c["label_end"] = bool(c["run"]) and c["run"] <= 3 and i + c["run"] >= len(columns) - 1
    # Las fechas bajo las columnas (``tick``): cada mes en «todo», cada 4 semanas en 6 meses y 1 año, cada 5 días en
    # 30 días; contadas desde el final, para que la de hoy siempre la lleve
    every = {1: 5, 7: 4}.get(step, 1)
    for i, c in enumerate(columns):
        c["tick"] = (len(columns) - 1 - i) % every == 0
    top = max((c["total"] for c in columns), default=0)
    for c in columns:
        c["percent"] = round(c["total"] * 100 / top) if top else 0
    return columns, chunks, top


STATS_PERIOD_DAYS = {"30d": 30, "6m": 182, "1y": 365, "all": None}   # días (None: desde la primera vez que aparece)


def stats(conn: Connection, cfg: dict, network: str, period: str = "30d") -> dict:
    """Las estadísticas de una dirección o red en el periodo (``STATS_PERIOD_DAYS``: 30 días, 6 meses, 1 año o todo lo que
    guarda la auditoría; el botón de las listas y de Ahora): los intentos fallidos por tipo (``FAILURE_KINDS``) en
    columnas de un día, una semana o un mes según lo largo que sea (nunca más de unas 50) y las entradas buenas, la
    primera y la última vez que aparece en la auditoría (de siempre, haga lo que haga), con qué nombres (fallos y
    entradas de cada uno), sus direcciones (en una red), las reglas que la tocan ahora y su historia de bloqueos, con
    los días que estuvo bloqueada (la auditoría).
    :class:`IPBanError` si no es una dirección ni una red."""
    shown = normalize_network(network)               # una dirección sola, sin «/32»: como en las listas
    net = ipaddress.ip_network(shown, strict=False)
    period = period if period in STATS_PERIOD_DAYS else "30d"
    span = STATS_PERIOD_DAYS[period]
    since = (utcnow() - timedelta(days=span)).isoformat() if span else ""
    ips = [ip for ip in audit.ips_seen(conn, since)
           if (addr := _ip(ip)) is not None and addr.version == net.version and addr in net]
    rows = audit.activity_of_ips(conn, tz_offset(cfg), since, ips) if ips else []
    # La primera y la última vez que se vio (cualquier suceso, de siempre: no cambian con el periodo)
    ever = ips if not since else [ip for ip in audit.ips_seen(conn, "")
                                  if (addr := _ip(ip)) is not None and addr.version == net.version and addr in net]
    seen_first, seen_last = audit.seen_span(conn, ever) if ever else (None, None)
    if span is None:                                 # todo: desde el primer día que aparece (al menos 30)
        today = local_today(cfg)
        first_day = min((datetime.fromisoformat(r["date"]).date() for r in rows), default=today)
        span = max((today - first_day).days + 1, 30)
    labels = local_days(cfg, span)
    step = 1 if span <= 31 else (7 if span <= 400 else 30)
    kinds = dict.fromkeys(FAILURE_KINDS.values(), 0)
    per_day = {d: dict(kinds) for d in labels}
    logins = 0
    accounts: dict[str, dict] = {}
    addresses: dict[str, int] = {}
    by_account: dict[str, dict[str, int]] = {}         # los fallos de cada nombre, por día (para resaltarlo)
    for row in rows:
        who = accounts.setdefault(row["username"] or "", {"failed": 0, "logins": 0})
        if row["kind"] == "login":
            logins += row["count"]
            who["logins"] += row["count"]
            continue
        kind = FAILURE_KINDS.get(row["kind"], "password")
        if row["date"] in per_day:
            per_day[row["date"]][kind] += row["count"]
        who["failed"] += row["count"]
        addresses[row["ip"]] = addresses.get(row["ip"], 0) + row["count"]
        if row["username"]:
            days_of = by_account.setdefault(row["username"], {})
            days_of[row["date"]] = days_of.get(row["date"], 0) + row["count"]
    rules = [{"kind": kind, "network": row["network"], "automatic": bool(row["automatic"]), "expires_at": expires_at,
              "note": row["note"] or "", "pending": pending_review(row)}
             for kind, other, expires_at, row in _rules(conn)
             if other.version == net.version and other.overlaps(net) and (not expires_at or expires_at > now_iso())]
    history, blocked_days = _story(audit.on_targets(conn, list(dict.fromkeys([shown, str(net), *ips[:200]])),
                                                    RULE_ACTIONS, limit=50),
                                   cfg, any(r["kind"] == "ban" for r in rules), labels)
    columns, chunks, top = _chart(labels, step, per_day, kinds, blocked_days)
    return {"network": shown, "single": net.num_addresses == 1, "period": period, "days": span, "step": step,
            "columns": columns, "kinds": {k: sum(c["parts"][k] for c in columns) for k in kinds},
            "failed": sum(c["total"] for c in columns), "logins": logins,
            "first_at": seen_first, "last_at": seen_last,
            # Los 10 nombres con más fallos y, de cada uno, sus fallos por columna (``cols``: resaltarlo en el gráfico)
            "accounts": [{**a, "cols": [sum(by_account.get(a["username"], {}).get(d, 0) for d in chunk) for chunk in chunks]}
                         for a in sorted(({"username": name, **v} for name, v in accounts.items() if name),
                                         key=lambda a: (-a["failed"], -a["logins"]))[:10]],
            "top": top,
            "name_count": sum(1 for name in accounts if name),          # con cuántos nombres en total (los 10 primeros, arriba)
            "addresses": sorted(addresses.items(), key=lambda kv: -kv[1])[:10], "seen": len(ips), "rules": rules,
            "history": history[:20], "blocked_day_count": len(blocked_days)}


# Lo que afecta a la seguridad de una cuenta (su historial en sus estadísticas)
ACCOUNT_ACTIONS = ("login_blocked", "password_changed", "password_reset_by_admin", "mfa_enrolled", "mfa_disabled",
                   "mfa_reset_by_admin", "mfa_recovery_used", "passkey_added", "passkey_removed", "user_disabled",
                   "user_enabled", "sessions_closed")


def account_stats(conn: Connection, cfg: dict, username: str, period: str = "30d", throttled: dict | None = None) -> dict:
    """Las estadísticas de una cuenta (por su nombre; puede no existir: alguien probando nombres) en el periodo
    (``STATS_PERIOD_DAYS``), como las de una dirección: los intentos fallidos con ese nombre por tipo, en columnas, con
    los días en que la cuenta quedó bloqueada (``login_blocked``; ``throttled``: lo que dice ahora el limitador de
    intentos, ``blocked`` = bloqueada ahora); las entradas buenas; la primera y la última vez que aparece en la
    auditoría; desde qué direcciones (bloqueadas o permitidas) y de dónde vienen; y su historial
    (``ACCOUNT_ACTIONS``; los bloqueos seguidos, juntos). ``ValueError`` sin nombre."""
    from .. import people  # noqa: PLC0415 (people no hace falta para bloquear: solo para esta página)
    username = (username or "").strip()[:200]
    if not username:
        raise ValueError(username)
    period = period if period in STATS_PERIOD_DAYS else "30d"
    span = STATS_PERIOD_DAYS[period]
    since = (utcnow() - timedelta(days=span)).isoformat() if span else ""
    offset = tz_offset(cfg)
    rows = audit.activity_of_username(conn, offset, since, username)
    if span is None:
        today = local_today(cfg)
        first_day = min((datetime.fromisoformat(r["date"]).date() for r in rows), default=today)
        span = max((today - first_day).days + 1, 30)
    labels = local_days(cfg, span)
    step = 1 if span <= 31 else (7 if span <= 400 else 30)
    kinds = dict.fromkeys(FAILURE_KINDS.values(), 0)
    per_day = {d: dict(kinds) for d in labels}
    logins = 0
    addresses: dict[str, dict] = {}
    for row in rows:
        place = addresses.setdefault(row["ip"] or "", {"failed": 0, "logins": 0})
        if row["kind"] == "login":
            logins += row["count"]
            place["logins"] += row["count"]
            continue
        if row["date"] in per_day:
            per_day[row["date"]][FAILURE_KINDS.get(row["kind"], "password")] += row["count"]
        place["failed"] += row["count"]
    blocked_days = {d: "past" for d in audit.days_of_username(conn, offset, since, username, "login_blocked")
                    if d in per_day}
    blocked_now = bool(throttled and throttled.get("blocked"))
    if blocked_now:
        blocked_days[labels[-1]] = "now"
    columns, _chunks, top = _chart(labels, step, per_day, kinds, blocked_days)
    origins = dict.fromkeys(ORIGINS, 0)
    places = []
    for ip, n in sorted(addresses.items(), key=lambda kv: (-kv[1]["failed"], -kv[1]["logins"])):
        if not ip:
            continue
        origins[_origin(conn, ip)] += n["failed"]
        rule = banned(conn, ip)
        places.append({"ip": ip, **n, "state": "allowed" if is_allowed(conn, ip) else ("blocked" if rule else ""),
                       "automatic": bool(rule and rule["automatic"])})
    # El historial: los bloqueos seguidos (cada intento mientras estaba bloqueada deja uno) juntos en uno, con cuántos
    history: list[dict] = []
    for row in audit.account_events(conn, username, ACCOUNT_ACTIONS):
        item = dict(row)
        if (item["action"] == "login_blocked" and history and history[-1]["action"] == "login_blocked"
                and _seconds(item["at"], history[-1]["first_at"]) <= 3600):
            history[-1].update(first_at=item["at"], count=history[-1]["count"] + 1)
            continue
        item.update(first_at=item["at"], count=1)
        history.append(item)
        if len(history) >= 20:
            break
    person = people.get_by_username(conn, username)
    seen_first, seen_last = audit.seen_span_of_username(conn, username)
    return {"username": username, "exists": person is not None, "user_uid": person["uid"] if person else None,
            "id": person["id"] if person else None, "enabled": bool(person["enabled"]) if person else None,
            "throttled": throttled, "period": period, "days": span, "step": step, "columns": columns, "top": top,
            "kinds": {k: sum(c["parts"][k] for c in columns) for k in kinds},
            "failed": sum(c["total"] for c in columns), "logins": logins, "first_at": seen_first, "last_at": seen_last,
            "addresses": places[:10], "seen": len(places), "origins": origins, "history": history,
            "blocked_day_count": len(blocked_days)}
