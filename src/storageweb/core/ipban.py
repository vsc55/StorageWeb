"""Bloqueo de direcciones IP.

* **Automático**: cada infracción (contraseña errónea, CSRF no válido, token de API no válido) se
  anota; con ``security.ipban_threshold`` infracciones en ``ipban_window_minutes`` la IP queda
  bloqueada ``ipban_minutes`` (0 = hasta que un admin la desbloquee).
* **Manual**: un admin bloquea una IP o una red CIDR, con o sin caducidad.
* **Lista blanca**: las IPs o redes permitidas nunca se bloquean ni cuentan infracciones.

Las direcciones de loopback nunca se bloquean automáticamente: sin ``server.behind_proxy`` todas las
peticiones que pasan por un proxy local llegan como 127.0.0.1, y bloquearla dejaría fuera a todos.

Las reglas se cachean unos segundos por proceso; ``invalidate()`` fuerza la recarga.
"""
from __future__ import annotations

import ipaddress
import re
import threading
import time
from datetime import datetime, timedelta
from sqlite3 import Connection

from . import audit
from .. import changes
from ..db.repositories import ip_rules as repo
from ..i18n import N_, _, _l, format_duration, format_number, ngettext
from .maintenance import task
from ..clock import iso_ago, iso_in, now_iso, utcnow, zone_of

CACHE_SECONDS = 30
list_rules = repo.list_rules              # la lista de bloqueos y permitidas (la web, la API, la CLI)
count_bans_in_force = repo.count_bans_in_force   # cuántos bloqueos siguen en vigor (las métricas)
OFFENSE_KINDS = ("login_failed", "csrf", "bad_token")

_cache: dict = {"at": 0.0, "rules": None}
_lock = threading.Lock()


class IPBanError(Exception):
    pass


def normalize_network(text: str) -> str:
    """``192.168.1.7`` → ``192.168.1.7``; ``10.0.0.0/8`` → ``10.0.0.0/8``. Lanza IPBanError si no es válida."""
    try:
        net = ipaddress.ip_network((text or "").strip(), strict=False)
    except ValueError as exc:
        raise IPBanError(_("%(value)s is not a valid IP address or network.", value=repr(text))) from exc
    single = net.num_addresses == 1
    return str(net.network_address) if single else str(net)


def _ip(value: str):
    try:
        addr = ipaddress.ip_address((value or "").split("%")[0])
    except ValueError:
        return None
    # «::ffff:203.0.113.7» (un servidor que escucha en «::» con doble pila) es la IPv4 203.0.113.7: si no, ni sus
    # bloqueos ni sus reglas la reconocerían, y sus intentos fallidos contarían aparte
    return addr.ipv4_mapped if addr.version == 6 and addr.ipv4_mapped else addr


def canonical_ip(value: str | None) -> str | None:
    """La dirección tal como se guarda y se compara: una IPv4 vista como IPv6 (``::ffff:a.b.c.d``), como IPv4; una
    IPv6, en su forma corta. Lo que no es una dirección, tal cual."""
    addr = _ip(value or "")
    return str(addr) if addr is not None else value


def invalidate() -> None:
    with _lock:
        _cache["rules"] = None


def _rules(conn: Connection) -> list[tuple[str, object, str | None, dict]]:
    with _lock:
        if _cache["rules"] is not None and time.monotonic() - _cache["at"] < CACHE_SECONDS:
            return _cache["rules"]
    rules = []
    for row in repo.list_rules(conn):
        try:
            rules.append((row["kind"], ipaddress.ip_network(row["network"], strict=False), row["expires_at"],
                          dict(row)))
        except ValueError:
            continue
    with _lock:
        _cache.update(at=time.monotonic(), rules=rules)
    return rules


def _match(conn: Connection, ip: str, kind: str) -> dict | None:
    addr = _ip(ip)
    if addr is None:
        return None
    now = now_iso()
    for rule_kind, net, expires_at, row in _rules(conn):
        if rule_kind == kind and addr.version == net.version and addr in net and (not expires_at or expires_at > now):
            return row
    return None


def is_allowed(conn: Connection, ip: str) -> bool:
    return _match(conn, ip, "allow") is not None


def banned(conn: Connection, ip: str) -> dict | None:
    """La regla que bloquea ``ip`` (None si no está bloqueada o está en la lista blanca)."""
    if is_allowed(conn, ip):
        return None
    return _match(conn, ip, "ban")


def offense(conn: Connection, cfg: dict, ip: str, kind: str) -> bool:
    """Anota una infracción. Devuelve True si con ella la IP queda bloqueada."""
    sec = cfg["security"]
    addr = _ip(ip)
    if not sec["ipban_enabled"] or addr is None or addr.is_loopback or is_allowed(conn, ip):
        return False
    repo.add_offense(conn, str(addr), kind)
    since = iso_ago(minutes=sec["ipban_window_minutes"])
    count = repo.count_offenses(conn, str(addr), since)
    if count < sec["ipban_threshold"]:
        return False
    _auto_ban(conn, cfg, str(addr), _("%(count)s offenses in %(minutes)s minutes (last one: %(kind)s)", count=count,
                                      minutes=sec["ipban_window_minutes"], kind=kind), f"auto:{kind}:{count}")
    return True


# --------------------------------------------------------------------------- reincidentes, nombres y compartidas

SHARED_DAYS = 7          # una dirección compartida: desde la que entraron bien varias personas estos días
REPEAT_DAYS = 30         # reincidente: bloqueos automáticos de la misma dirección estos días


def shared_logins(conn: Connection, ips) -> dict[str, int]:
    """Cuántas personas distintas entraron bien desde cada dirección en los últimos ``SHARED_DAYS`` días."""
    return audit.logins_by_ip(conn, ips, iso_ago(days=SHARED_DAYS))


def is_shared(conn: Connection, cfg: dict, ip: str) -> bool:
    """Si una dirección es compartida (una oficina, una VPN): entraron bien desde ella al menos
    ``security.ipban_shared_accounts`` personas distintas en ``SHARED_DAYS`` días (0 = ninguna lo es). A ella no se le
    aplican los reincidentes, probar muchos nombres ni los nombres trampa: así no hay falsos positivos."""
    need = int(cfg["security"].get("ipban_shared_accounts", 3) or 0)
    return bool(need) and shared_logins(conn, [ip]).get(ip, 0) >= need


def _duration(conn: Connection, cfg: dict, ip: str) -> tuple[int, int]:
    """Cuánto dura un bloqueo automático de ``ip`` (minutos; 0 = para siempre) y cuántos tuvo antes en
    ``REPEAT_DAYS`` días: con ``security.ipban_escalate``, la duración de serie, luego 1 día, 1 semana y para siempre;
    a una dirección compartida, siempre la de serie."""
    sec = cfg["security"]
    base = int(sec["ipban_minutes"])
    if not base or not sec.get("ipban_escalate", True) or is_shared(conn, cfg, ip):
        return base, 0
    before = audit.auto_bans_of(conn, ip, iso_ago(days=REPEAT_DAYS))
    return [base, max(base, 1440), max(base, 10080), 0][min(before, 3)], before


def _auto_ban(conn: Connection, cfg: dict, ip: str, reason: str, detail: str) -> None:
    """Bloquea ``ip`` sola (el motivo, el detalle de la auditoría ``auto:<tipo>:<cifra>``), lo que dure según
    :func:`_duration`; a un reincidente, lo dice en el motivo y en el detalle (``:repeat<n>``)."""
    minutes, before = _duration(conn, cfg, ip)
    if before:
        reason += " · " + ngettext("repeat offender: %(num)s earlier block in 30 days",
                                   "repeat offender: %(num)s earlier blocks in 30 days", before)
        detail += f":repeat{before}"
    repo.add(conn, "ban", ip, reason=reason, automatic=True, expires_at=iso_in(minutes=minutes) if minutes else None)
    repo.clear_offenses(conn, ip=ip)
    invalidate()
    audit.log(conn, "ip_banned", ip, ip=ip, detail=detail)


_config: dict | None = None      # los ajustes efectivos del proceso (configure): lo que usa el oyente de abajo


def configure(cfg: dict | None) -> None:
    """Toma de los ajustes efectivos lo que necesita el oyente de los intentos fallidos (en cada petición, barato:
    ``web/background.apply_process_settings``, como las notificaciones)."""
    global _config  # noqa: PLW0603 (ajuste del proceso, como notify.configure)
    _config = {"security": dict(cfg["security"])} if cfg else None


# Lo que cambia Seguridad → Bloqueos: los intentos fallidos, lo de las reglas de IP y las cuentas que se frenan
LIVE_ACTIONS = frozenset(audit.FAILED_ACTIONS) | {"login_blocked", "login_wait"}


@audit.listen
def _live(conn: Connection, event: dict) -> None:
    """La página de Bloqueos, abierta, se pone al día sola (static/js/live.js) con lo que la cambia."""
    if event["action"] in LIVE_ACTIONS or event["action"].startswith("ip_"):
        changes.bump(changes.BLOCKING)


@audit.listen
def _on_failed_sign_in(conn: Connection, event: dict) -> None:
    """Cada intento fallido con un nombre **que no existe** (contraseña o código): si es un nombre trampa
    (``security.ipban_trap_names``), la dirección queda bloqueada al momento; si con él ya van
    ``security.ipban_names_threshold`` nombres que no existen en la ventana, también. Nunca a una dirección compartida
    (:func:`is_shared`), permitida, ya bloqueada ni de este equipo; los nombres que existen nunca cuentan."""
    if _config is None or event.get("action") not in ("login_failed", "mfa_failed"):
        return
    sec = _config["security"]
    name, addr = (event.get("user") or "").strip(), _ip(event.get("ip") or "")
    if (not sec.get("ipban_enabled") or not name or addr is None or addr.is_loopback
            or (event.get("detail") or "") == "account_disabled"):
        return
    trap = name.lower() in (sec.get("ipban_trap_names") or ())
    threshold = int(sec.get("ipban_names_threshold") or 0)
    ip = str(addr)
    if not (trap or threshold) or is_allowed(conn, ip) or banned(conn, ip):
        return
    from . import people  # noqa: PLC0415 (people no hace falta para bloquear: solo aquí)
    if people.get_by_username(conn, name) is not None or is_shared(conn, _config, ip):
        return
    if trap:
        _auto_ban(conn, _config, ip, _("Tried the trap name «%(name)s»", name=name), f"auto:trap:{name.lower()}")
        return
    window = int(sec.get("ipban_names_window_minutes") or 60)
    tried = audit.names_tried_from(conn, ip, iso_ago(minutes=window))
    known = people.by_usernames(conn, tried)
    unknown = [n for n in tried if n not in known]
    if len(unknown) >= threshold:
        _auto_ban(conn, _config, ip, _("%(num)s different names that do not exist in %(minutes)s minutes",
                                       num=len(unknown), minutes=window), f"auto:names:{len(unknown)}")


def ban(conn: Connection, network: str, *, by: str, reason: str = "", minutes: int = 0,
        current_ip: str | None = None) -> str:
    net = normalize_network(network)
    addr = _ip(current_ip or "")
    if addr is not None and addr.version == ipaddress.ip_network(net, strict=False).version \
            and addr in ipaddress.ip_network(net, strict=False):
        raise IPBanError(_("You cannot block the address you are using (%(ip)s).", ip=current_ip))
    expires = iso_in(minutes=minutes) if minutes else None
    repo.add(conn, "ban", net, reason=reason.strip(), created_by=by, expires_at=expires)
    invalidate()
    return net


def allow(conn: Connection, network: str, *, by: str, reason: str = "") -> str:
    net = normalize_network(network)
    repo.add(conn, "allow", net, reason=reason.strip(), created_by=by)
    invalidate()
    return net


def unban(conn: Connection, network: str | None) -> int:
    """Quita el bloqueo de una dirección o red (y sus infracciones), o todos con ``None``: el rescate de la CLI
    (``ip-unban``). Devuelve cuántos se quitaron. :class:`IPBanError` si ``network`` no es una dirección ni una red."""
    if network is None:
        removed = repo.delete_all(conn, "ban")
        repo.clear_offenses(conn, before_iso="9999")
    else:
        network = normalize_network(network)
        removed = repo.delete_network(conn, "ban", network)
        repo.clear_offenses(conn, ip=network)
    invalidate()
    return removed


def pending_review(rule) -> bool:
    """Si un bloqueo está «por revisar»: automático y sin ver (los puestos a mano nunca: son una decisión de quien los
    puso). Solo cuenta mientras está activo (:func:`activity` deja fuera los caducados)."""
    return bool(rule["kind"] == "ban" and rule["automatic"] and not rule["reviewed_at"])


def review(conn: Connection, rule_id: int, *, by: str) -> dict | None:
    """Marca un bloqueo automático como visto (sigue bloqueado; deja de estar por revisar). La regla, o None si no
    existe o no estaba por revisar."""
    rule = repo.get(conn, rule_id)
    if rule is None or not pending_review(rule) or not repo.mark_reviewed(conn, rule_id, by):
        return None
    invalidate()
    return dict(rule)


def set_duration(conn: Connection, rule_id: int, minutes: int) -> dict | None:
    """Cambia cuánto dura un bloqueo, desde ahora (``minutes``; 0 = para siempre). La regla de antes, o None si no
    existe o no es un bloqueo."""
    rule = repo.get(conn, rule_id)
    if rule is None or rule["kind"] != "ban":
        return None
    repo.set_expires(conn, rule_id, iso_in(minutes=minutes) if minutes else None)
    invalidate()
    return dict(rule)


def split_networks(text: str) -> list[str]:
    """Lo escrito en la caja de añadir: una o varias direcciones o redes, separadas por comas, espacios o líneas."""
    return [part for part in re.split(r"[\s,;]+", text or "") if part][:200]


def remove(conn: Connection, rule_id: int) -> dict | None:
    rule = repo.get(conn, rule_id)
    if rule is not None:
        repo.delete(conn, rule_id)
        if rule["kind"] == "ban":
            repo.clear_offenses(conn, ip=rule["network"])
        invalidate()
    return dict(rule) if rule else None


# --------------------------------------------------------------------------- Seguridad → Bloqueos → Ahora

# Cada tipo de intento fallido (la acción de la auditoría; ``webdav``: una contraseña de la unidad de red), en el
# orden de la leyenda; y los periodos de la pestaña: horas que abarca y horas de cada columna del gráfico
FAILURE_KINDS = {"login_failed": "password", "webdav": "webdav", "mfa_failed": "code",
                 "link_password_failed": "link", "csrf_rejected": "csrf"}
PERIODS = {"24h": (24, 1), "7d": (168, 6), "30d": (720, 24)}
ORIGINS = ("internet", "private", "allowed", "local")      # de dónde vienen, de lo más a lo menos preocupante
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


def activity(conn: Connection, cfg: dict, period: str = "24h") -> dict:
    """Lo que ha pasado en el periodo (``PERIODS``: 24 h por horas, 7 días de 6 en 6 horas, 30 días por días), solo
    datos: los intentos fallidos por columna y por tipo (``FAILURE_KINDS``; ``blocks``: direcciones bloqueadas en esa
    columna), las direcciones con más fallos (si ahora están bloqueadas o permitidas) y de dónde vienen
    (``ORIGINS``), los nombres con que más se intentó entrar (si la cuenta existe), los fallos de las últimas 24 horas
    (la banda) y las reglas de ahora: cuántas (bloqueadas, automáticas, por revisar —las automáticas sin ver:
    :func:`pending_review`—, permitidas) y sus filas (``ban_rules``, ``allow_rules``: las listas de la página)."""
    from . import people  # noqa: PLC0415 (people no hace falta para bloquear: solo para esta página)
    from .overview import tz_offset  # noqa: PLC0415 (overview importa medio core)
    hours, step = PERIODS.get(period, PERIODS["24h"])
    zone = zone_of(cfg)
    first = (utcnow() - timedelta(hours=hours - 1)).replace(minute=0, second=0, microsecond=0)
    starts = [first + timedelta(hours=n) for n in range(hours)]
    keys = [t.astimezone(zone).strftime("%Y-%m-%dT%H") for t in starts]
    kinds = dict.fromkeys(FAILURE_KINDS.values(), 0)
    per = {k: dict(kinds) for k in keys}
    blocks = dict.fromkeys(keys, 0)
    offset = tz_offset(cfg)
    for row in audit.failures_per_hour(conn, offset, first.isoformat()):
        if row["h"] in per:
            per[row["h"]][FAILURE_KINDS.get(row["kind"], "password")] += row["n"]
    for row in audit.per_hour(conn, offset, first.isoformat(), ("ip_banned",)):
        if row["h"] in blocks:
            blocks[row["h"]] += row["n"]
    columns = []
    for i in range(0, hours, step):
        part = keys[i:i + step]
        counts = {kind: sum(per[k][kind] for k in part) for kind in kinds}
        columns.append({"start": starts[i].isoformat(), "total": sum(counts.values()),
                        "blocks": sum(blocks[k] for k in part), "parts": counts})
    top = max((c["total"] for c in columns), default=0)
    for c in columns:
        c["h"] = round(c["total"] * 100 / top) if top else 0
    totals = {kind: sum(c["parts"][kind] for c in columns) for kind in kinds}
    since = first.isoformat()
    ips = audit.failures_by_ip(conn, since)
    origins = dict.fromkeys(ORIGINS, 0)
    for row in ips:
        origins[_origin(conn, row["ip"])] += row["n"]
    top_ips = []
    need = int(cfg["security"].get("ipban_shared_accounts", 3) or 0)
    people_in = shared_logins(conn, [row["ip"] for row in ips[:8]]) if need else {}
    for row in ips[:8]:
        rule = banned(conn, row["ip"])
        top_ips.append({"ip": row["ip"], "n": row["n"], "last": row["last"],
                        "state": "allowed" if is_allowed(conn, row["ip"]) else ("blocked" if rule else ""),
                        "automatic": bool(rule and rule["automatic"]),
                        "shared": people_in.get(row["ip"], 0) if people_in.get(row["ip"], 0) >= need else 0})
    # ¿Un proxy sin configurar? Casi todos los fallos (con bastantes) desde una sola dirección de este equipo o de una
    # red privada: StorageWeb ve la del proxy, no la de quien entra (Red y HTTPS: proxies de confianza)
    total = sum(row["n"] for row in ips)
    proxy = (ips[0]["ip"] if ips and total >= 20 and ips[0]["n"] >= total * 0.8
             and _origin(conn, ips[0]["ip"]) in ("local", "private") else None)
    accounts = []
    names = audit.failures_by_account(conn, since)
    known = people.by_usernames(conn, [row["username"] for row in names])     # una consulta para todos
    for row in names:
        person = known.get(row["username"])
        accounts.append({"username": row["username"], "n": row["n"], "ips": row["ips"], "last": row["last"],
                         "exists": person is not None, "uid": person["uid"] if person else None,
                         "id": person["id"] if person else None})
    now = now_iso()
    ban_rules, allow_rules = repo.list_rules(conn, "ban"), repo.list_rules(conn, "allow")
    bans = [r for r in ban_rules if not r["expires_at"] or r["expires_at"] > now]
    return {"period": period, "step": step, "columns": columns, "kinds": totals,
            "failed": sum(totals.values()), "failed_day": sum(sum(per[k].values()) for k in keys[-24:]),
            "addresses": len(ips), "blocked_columns": sum(1 for c in columns if c["blocks"]),
            "top": top_ips, "origins": origins, "accounts": accounts, "suspect_proxy": proxy,
            "names": audit.failed_names_since(conn, since),           # con cuántos nombres en total (2 000: se ve)
            "bans": len(bans), "automatic": sum(1 for r in bans if r["automatic"]),
            "pending": sum(1 for r in bans if pending_review(r)),
            "allows": len(allow_rules), "ban_rules": ban_rules, "allow_rules": allow_rules}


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


_SEVERITY = {"bad": 3, "warn": 2, "info": 1, "ok": 0}


def check_many(conn: Connection, text: str, kind: str, current_ip: str | None) -> list[tuple[str, str]]:
    """El aviso de la caja de añadir: con una, :func:`check`; con varias, lo más importante de cada una («203.0.113.7:
    …»), hasta 10."""
    items = split_networks(text)
    if len(items) <= 1:
        return check(conn, items[0] if items else "", kind, current_ip)
    lines = []
    for item in items[:10]:
        level, line = max(check(conn, item, kind, current_ip), key=lambda pair: _SEVERITY.get(pair[0], 0))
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
    ``OFFENSE_KINDS``, ``trap`` o ``names``), ``count`` (cuántas faltas o nombres), ``name`` (el nombre trampa) y
    ``repeat`` (bloqueos automáticos antes en 30 días); a mano, ``reason``. El historial de una dirección y la pestaña
    Avisos lo cuentan con esto."""
    parts = (detail or "").split(":")
    if parts[0] != "auto":
        return {"auto": False, "reason": (detail or "").partition(":")[2]}
    offense = parts[1] if len(parts) > 1 else ""
    return {"auto": True, "offense": offense,
            "count": int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None,
            "name": parts[2] if offense == "trap" and len(parts) > 2 else "",
            "repeat": next((int(p[6:]) for p in parts[3:] if p.startswith("repeat") and p[6:].isdigit()), 0)}


def _story(rows, cfg: dict, banned_now: bool, labels: list[str]) -> tuple[list[dict], dict[str, str]]:
    """La historia de bloqueos de una dirección (``rows``: sus sucesos de la auditoría, el más reciente primero): cada
    suceso con lo que hace falta para contarlo (``auto``, por qué —``count`` faltas, la última ``offense``, de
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
            open_ban.update(state="ended", end=e["ts"], seconds=_seconds(open_ban["ts"], e["ts"]),
                            by=e["username"], by_uid=e["user_uid"])
            open_ban = None
    if open_ban is not None:
        if banned_now:
            open_ban.update(state="now", end=None, seconds=_seconds(open_ban["ts"], now_iso()))
        else:
            open_ban["state"] = "expired"
    for e in events:
        if e.get("seconds") is not None:
            e["duration"] = format_duration(e["seconds"])
    days: dict[str, str] = {}
    for e in events:
        if e["action"] != "ip_banned":
            continue
        start = datetime.fromisoformat(e["ts"]).astimezone(zone).date().isoformat()
        end = (datetime.fromisoformat(e["end"]).astimezone(zone).date().isoformat() if e.get("end")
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
        columns.append({"day": chunk[0], "end": chunk[-1], "total": sum(parts.values()), "parts": parts,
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
        c["h"] = round(c["total"] * 100 / top) if top else 0
    return columns, chunks, top


STATS_PERIODS = {"30d": 30, "6m": 182, "1y": 365, "all": None}   # días (None: desde la primera vez que aparece)


def stats(conn: Connection, cfg: dict, network: str, period: str = "30d") -> dict:
    """Las estadísticas de una dirección o red en el periodo (``STATS_PERIODS``: 30 días, 6 meses, 1 año o todo lo que
    guarda la auditoría; el botón de las listas y de Ahora): los intentos fallidos por tipo (``FAILURE_KINDS``) en
    columnas de un día, una semana o un mes según lo largo que sea (nunca más de unas 50) y las entradas buenas, la
    primera y la última vez que aparece en la auditoría (de siempre, haga lo que haga), con qué nombres (fallos y
    entradas de cada uno), sus direcciones (en una red), las reglas que la tocan ahora y su historia de bloqueos, con
    los días que estuvo bloqueada (la auditoría).
    :class:`IPBanError` si no es una dirección ni una red."""
    from .overview import local_days, tz_offset  # noqa: PLC0415 (overview importa medio core)
    shown = normalize_network(network)               # una dirección sola, sin «/32»: como en las listas
    net = ipaddress.ip_network(shown, strict=False)
    period = period if period in STATS_PERIODS else "30d"
    span = STATS_PERIODS[period]
    since = (utcnow() - timedelta(days=span)).isoformat() if span else ""
    ips = [ip for ip in audit.ips_seen(conn, since)
           if (addr := _ip(ip)) is not None and addr.version == net.version and addr in net]
    rows = audit.activity_of_ips(conn, tz_offset(cfg), since, ips) if ips else []
    # La primera y la última vez que se vio (cualquier suceso, de siempre: no cambian con el periodo)
    ever = ips if not since else [ip for ip in audit.ips_seen(conn, "")
                                  if (addr := _ip(ip)) is not None and addr.version == net.version and addr in net]
    seen_first, seen_last = audit.seen_span(conn, ever) if ever else (None, None)
    if span is None:                                 # todo: desde el primer día que aparece (al menos 30)
        today = utcnow().astimezone(zone_of(cfg)).date()
        first_day = min((datetime.fromisoformat(r["d"]).date() for r in rows), default=today)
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
            logins += row["n"]
            who["logins"] += row["n"]
            continue
        kind = FAILURE_KINDS.get(row["kind"], "password")
        if row["d"] in per_day:
            per_day[row["d"]][kind] += row["n"]
        who["failed"] += row["n"]
        addresses[row["ip"]] = addresses.get(row["ip"], 0) + row["n"]
        if row["username"]:
            days_of = by_account.setdefault(row["username"], {})
            days_of[row["d"]] = days_of.get(row["d"], 0) + row["n"]
    rules = [{"kind": kind, "network": row["network"], "automatic": bool(row["automatic"]), "expires_at": expires_at,
              "reason": row["reason"], "pending": pending_review(row)}
             for kind, other, expires_at, row in _rules(conn)
             if other.version == net.version and other.overlaps(net) and (not expires_at or expires_at > now_iso())]
    history, blocked_days = _story(audit.on_targets(conn, list(dict.fromkeys([shown, str(net), *ips[:200]])),
                                                    RULE_ACTIONS, limit=50),
                                   cfg, any(r["kind"] == "ban" for r in rules), labels)
    columns, chunks, top = _chart(labels, step, per_day, kinds, blocked_days)
    return {"network": shown, "single": net.num_addresses == 1, "period": period, "days": span, "step": step,
            "columns": columns, "kinds": {k: sum(c["parts"][k] for c in columns) for k in kinds},
            "failed": sum(c["total"] for c in columns), "logins": logins,
            "first": seen_first, "last": seen_last,
            # Los 10 nombres con más fallos y, de cada uno, sus fallos por columna (``cols``: resaltarlo en el gráfico)
            "accounts": [{**a, "cols": [sum(by_account.get(a["username"], {}).get(d, 0) for d in chunk) for chunk in chunks]}
                         for a in sorted(({"username": name, **v} for name, v in accounts.items() if name),
                                         key=lambda a: (-a["failed"], -a["logins"]))[:10]],
            "top": top,
            "names": sum(1 for name in accounts if name),          # con cuántos nombres en total (los 10 primeros, arriba)
            "addresses": sorted(addresses.items(), key=lambda kv: -kv[1])[:10], "seen": len(ips), "rules": rules,
            "history": history[:20], "blocked_days": len(blocked_days)}


# Lo que afecta a la seguridad de una cuenta (su historial en sus estadísticas)
ACCOUNT_ACTIONS = ("login_blocked", "password_changed", "password_reset_by_admin", "mfa_enrolled", "mfa_disabled",
                   "mfa_reset_by_admin", "mfa_recovery_used", "passkey_added", "passkey_removed", "user_disabled",
                   "user_enabled", "sessions_closed")


def account_stats(conn: Connection, cfg: dict, username: str, period: str = "30d", waiting: dict | None = None) -> dict:
    """Las estadísticas de una cuenta (por su nombre; puede no existir: alguien probando nombres) en el periodo
    (``STATS_PERIODS``), como las de una dirección: los intentos fallidos con ese nombre por tipo, en columnas, con
    los días en que la cuenta quedó bloqueada (``login_blocked``; ``waiting``: lo que dice ahora el limitador de
    intentos, ``blocked`` = bloqueada ahora); las entradas buenas; la primera y la última vez que aparece en la
    auditoría; desde qué direcciones (bloqueadas o permitidas) y de dónde vienen; y su historial
    (``ACCOUNT_ACTIONS``; los bloqueos seguidos, juntos). ``ValueError`` sin nombre."""
    from . import people  # noqa: PLC0415 (people no hace falta para bloquear: solo para esta página)
    from .overview import local_days, tz_offset  # noqa: PLC0415 (overview importa medio core)
    username = (username or "").strip()[:200]
    if not username:
        raise ValueError(username)
    period = period if period in STATS_PERIODS else "30d"
    span = STATS_PERIODS[period]
    since = (utcnow() - timedelta(days=span)).isoformat() if span else ""
    offset = tz_offset(cfg)
    rows = audit.activity_of_username(conn, offset, since, username)
    if span is None:
        today = utcnow().astimezone(zone_of(cfg)).date()
        first_day = min((datetime.fromisoformat(r["d"]).date() for r in rows), default=today)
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
            logins += row["n"]
            place["logins"] += row["n"]
            continue
        if row["d"] in per_day:
            per_day[row["d"]][FAILURE_KINDS.get(row["kind"], "password")] += row["n"]
        place["failed"] += row["n"]
    blocked_days = {d: "past" for d in audit.days_of_username(conn, offset, since, username, "login_blocked")
                    if d in per_day}
    blocked_now = bool(waiting and waiting.get("blocked"))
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
                and _seconds(item["ts"], history[-1]["first"]) <= 3600):
            history[-1].update(first=item["ts"], count=history[-1]["count"] + 1)
            continue
        item.update(first=item["ts"], count=1)
        history.append(item)
        if len(history) >= 20:
            break
    person = people.get_by_username(conn, username)
    seen_first, seen_last = audit.seen_span_of_username(conn, username)
    return {"username": username, "exists": person is not None, "uid": person["uid"] if person else None,
            "id": person["id"] if person else None, "enabled": bool(person["enabled"]) if person else None,
            "waiting": waiting, "period": period, "days": span, "step": step, "columns": columns, "top": top,
            "kinds": {k: sum(c["parts"][k] for c in columns) for k in kinds},
            "failed": sum(c["total"] for c in columns), "logins": logins, "first": seen_first, "last": seen_last,
            "addresses": places[:10], "seen": len(places), "origins": origins, "history": history,
            "blocked_days": len(blocked_days)}


@task("ipban_prune", minutes=60, order=15, icon="ban", group="access", details="security",
      label=_l("Expired IP blocks"),
      hint=_l("Removes the IP blocks that already expired."))
def prune(conn: Connection, cfg: dict, run=None) -> None:
    """Quita los bloqueos caducados y las infracciones fuera de la ventana."""
    removed = repo.delete_expired(conn)
    window = cfg["security"]["ipban_window_minutes"]
    repo.clear_offenses(conn, before_iso=iso_ago(minutes=window))
    invalidate()
    if run is not None:
        run.figure("removed", removed, N_("Expired IP blocks removed"), "fixed")
