"""Bloqueo de direcciones IP.

* **Automático**: cada infracción (contraseña errónea, CSRF no válido, token de API no válido) se
  anota; con ``security.ip_ban_threshold`` infracciones en ``ip_ban_window_minutes`` la IP queda
  bloqueada ``ip_ban_minutes`` (0 = hasta que un admin la desbloquee).
* **Manual**: un admin bloquea una IP o una red CIDR, con o sin caducidad.
* **Lista de permitidas**: las IPs o redes permitidas nunca se bloquean ni cuentan infracciones.

Las direcciones de loopback nunca se bloquean automáticamente: sin ``server.behind_proxy`` todas las
peticiones que pasan por un proxy local llegan como 127.0.0.1, y bloquearla dejaría fuera a todos.

Las reglas se cachean unos segundos por proceso; ``invalidate()`` fuerza la recarga. Lo que enseña la página
*Seguridad → Bloqueos* (la actividad, las estadísticas de una IP o de una cuenta) es ``page.py``.
"""
from __future__ import annotations

import ipaddress
import re
import threading
import time

from .. import audit
from ..audit.details import detail_of
from ... import changes
from ...db.types import Connection
from ...db.repositories import ip_rules as repo
from ...i18n import N_, _, _l, ngettext
from ...settings.errors import UserError
from ..maintenance import task
from ...clock import iso_ago, iso_in, now_iso
from .services import clean_services, services_of

RULES_CACHE_SECONDS = 30
list_all = repo.list_all                  # la lista de bloqueos y permitidas (la web, la API, la CLI)
count_bans_in_force = repo.count_bans_in_force   # cuántos bloqueos siguen en vigor (las métricas)
OFFENSE_KINDS = ("login_failed", "mfa_failed", "csrf", "token_invalid")

_cache: dict = {"at": 0.0, "rules": None, "changes": 0}
_lock = threading.Lock()


class IPBanError(UserError):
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
        _cache["changes"] += 1


def _rules(conn: Connection) -> list[tuple[str, object, str | None, dict]]:
    with _lock:
        if _cache["rules"] is not None and time.monotonic() - _cache["at"] < RULES_CACHE_SECONDS:
            return _cache["rules"]
        changes = _cache["changes"]
    rules = []
    for row in repo.list_all(conn):
        try:
            rules.append((row["kind"], ipaddress.ip_network(row["network"], strict=False), row["expires_at"],
                          dict(row)))
        except ValueError:
            continue
    with _lock:
        if _cache["changes"] == changes:          # si no, cambiaron mientras se leían: que las lea el siguiente
            _cache.update(at=time.monotonic(), rules=rules)
    return rules


def manual_detail(note: str, services=()) -> str | None:
    """El detalle de auditoría de un bloqueo puesto a mano (``ip_banned``): ``trigger=manual``, sus servicios y ``note=``."""
    return detail_of(trigger="manual", services=clean_services(services), note=note[:200])


def _match(conn: Connection, ip: str, kind: str, service: str | None = None, everywhere: bool = False) -> dict | None:
    """La regla de ``kind`` que cubre ``ip`` (y, si se dice, que valga en ``service``: una sin servicios vale en todos;
    con ``everywhere``, solo una que valga en todos)."""
    addr = _ip(ip)
    if addr is None:
        return None
    now = now_iso()
    for rule_kind, net, expires_at, row in _rules(conn):
        if rule_kind == kind and addr.version == net.version and addr in net and (not expires_at or expires_at > now):
            only = services_of(row)
            if not only or (not everywhere and (service is None or service in only)):
                return row
    return None


def is_allowed(conn: Connection, ip: str) -> bool:
    return _match(conn, ip, "allow") is not None


def banned(conn: Connection, ip: str, service: str | None = None) -> dict | None:
    """La regla que bloquea ``ip`` (None si no está bloqueada o está en la lista de permitidas); con ``service``, solo una que
    valga en ese servicio (las de todos, también)."""
    if is_allowed(conn, ip):
        return None
    return _match(conn, ip, "ban", service)


def banned_everywhere(conn: Connection, ip: str) -> bool:
    """Si ``ip`` ya está bloqueada en todos los servicios (una bloqueada solo en unos aún puede bloquearla el
    automático, en todos)."""
    return not is_allowed(conn, ip) and _match(conn, ip, "ban", everywhere=True) is not None


def record_offense(conn: Connection, cfg: dict, ip: str, kind: str) -> bool:
    """Anota una infracción. Devuelve True si con ella la IP queda bloqueada."""
    sec = cfg["security"]
    addr = _ip(ip)
    if not sec["ip_ban_enabled"] or addr is None or addr.is_loopback or is_allowed(conn, ip):
        return False
    repo.add_offense(conn, str(addr), kind)
    since = iso_ago(minutes=sec["ip_ban_window_minutes"])
    count = repo.count_offenses(conn, str(addr), since)
    if count < sec["ip_ban_threshold"]:
        return False
    _auto_ban(conn, cfg, str(addr), _("%(count)s offenses in %(minutes)s minutes (last one: %(kind)s)", count=count,
                                      minutes=sec["ip_ban_window_minutes"], kind=kind), kind, count=count)
    return True


# --------------------------------------------------------------------------- reincidentes, nombres y compartidas

SHARED_DAYS = 7          # una dirección compartida: desde la que entraron bien varias personas estos días
REPEAT_DAYS = 30         # reincidente: bloqueos automáticos de la misma dirección estos días


def shared_logins(conn: Connection, ips) -> dict[str, int]:
    """Cuántas personas distintas entraron bien desde cada dirección en los últimos ``SHARED_DAYS`` días."""
    return audit.logins_by_ip(conn, ips, iso_ago(days=SHARED_DAYS))


def is_shared(conn: Connection, cfg: dict, ip: str) -> bool:
    """Si una dirección es compartida (una oficina, una VPN): entraron bien desde ella al menos
    ``security.ip_ban_shared_accounts`` personas distintas en ``SHARED_DAYS`` días (0 = ninguna lo es). A ella no se le
    aplican los reincidentes, probar muchos nombres ni los nombres trampa: así no hay falsos positivos."""
    need = int(cfg["security"].get("ip_ban_shared_accounts", 3) or 0)
    return bool(need) and shared_logins(conn, [ip]).get(ip, 0) >= need


def _duration(conn: Connection, cfg: dict, ip: str) -> tuple[int, int]:
    """Cuánto dura un bloqueo automático de ``ip`` (minutos; 0 = para siempre) y cuántos tuvo antes en
    ``REPEAT_DAYS`` días: con ``security.ip_ban_escalate``, la duración de serie, luego 1 día, 1 semana y para siempre;
    a una dirección compartida, siempre la de serie."""
    sec = cfg["security"]
    base = int(sec["ip_ban_minutes"])
    if not base or not sec.get("ip_ban_escalate", True) or is_shared(conn, cfg, ip):
        return base, 0
    before = audit.auto_bans_of(conn, ip, iso_ago(days=REPEAT_DAYS))
    return [base, max(base, 1440), max(base, 10080), 0][min(before, 3)], before


def _auto_ban(conn: Connection, cfg: dict, ip: str, note: str, reason: str, **figures) -> None:
    """Bloquea ``ip`` sola (``note``: el motivo, en palabras; en la auditoría, ``trigger=auto``, ``reason=`` —una de
    :data:`OFFENSE_KINDS`, ``trap`` o ``names``— y ``figures``), lo que dure según :func:`_duration`; a un reincidente,
    lo dice en el motivo y en el detalle (``repeat_count=``: cuántos tuvo antes)."""
    minutes, before = _duration(conn, cfg, ip)
    if before:
        note += " · " + ngettext("repeat offender: %(num)s earlier block in 30 days",
                                 "repeat offender: %(num)s earlier blocks in 30 days", before)

    repo.add(conn, "ban", ip, note=note, automatic=True, expires_at=iso_in(minutes=minutes) if minutes else None)
    repo.clear_offenses(conn, ip=ip)
    invalidate()
    audit.log(conn, "ip_banned", ip, ip=ip, detail=detail_of(trigger="auto", reason=reason, **figures, repeat_count=before or None))


_config: dict | None = None      # los ajustes efectivos del proceso (configure): lo que usa el oyente de abajo


def configure(cfg: dict | None) -> None:
    """Toma de los ajustes efectivos lo que necesita el oyente de los intentos fallidos (en cada petición, barato:
    ``web/background.apply_process_settings``, como las notificaciones)."""
    global _config  # ajuste del proceso, como notify.configure
    _config = {"security": dict(cfg["security"])} if cfg else None


# Lo que cambia Seguridad → Bloqueos: los intentos fallidos, lo de las reglas de IP y las cuentas que se frenan
LIVE_ACTIONS = frozenset(audit.FAILED_ACTIONS) | {"login_blocked", "login_throttled"}


@audit.listen
def _live(conn: Connection, event: dict) -> None:
    """La página de Bloqueos, abierta, se pone al día sola (static/js/live.js) con lo que la cambia."""
    if event["action"] in LIVE_ACTIONS or event["action"].startswith("ip_"):
        changes.bump(changes.BLOCKING)


@audit.listen
def _on_failed_login(conn: Connection, event: dict) -> None:
    """Cada intento fallido con un nombre **que no existe** (contraseña o código): si es un nombre trampa
    (``security.ip_ban_trap_names``), la dirección queda bloqueada al momento; si con él ya van
    ``security.ip_ban_names_threshold`` nombres que no existen en la ventana, también. Nunca a una dirección compartida
    (:func:`is_shared`), permitida, ya bloqueada ni de este equipo; los nombres que existen nunca cuentan."""
    if _config is None or event.get("action") not in ("login_failed", "mfa_failed"):
        return
    sec = _config["security"]
    name, addr = (event.get("username") or "").strip(), _ip(event.get("ip") or "")
    if (not sec.get("ip_ban_enabled") or not name or addr is None or addr.is_loopback
            or event.get("detail") == audit.ACCOUNT_DISABLED):
        return
    trap = name.lower() in (sec.get("ip_ban_trap_names") or ())
    threshold = int(sec.get("ip_ban_names_threshold") or 0)
    ip = str(addr)
    if not (trap or threshold) or is_allowed(conn, ip) or banned_everywhere(conn, ip):
        return
    from .. import people  # noqa: PLC0415 (people no hace falta para bloquear: solo aquí)
    if people.get_by_username(conn, name) is not None or is_shared(conn, _config, ip):
        return
    if trap:
        _auto_ban(conn, _config, ip, _("Tried the trap name «%(name)s»", name=name), "trap", name=name.lower())
        return
    window = int(sec.get("ip_ban_names_window_minutes") or 60)
    tried = audit.names_tried_from(conn, ip, iso_ago(minutes=window))
    known = people.by_usernames(conn, tried)
    unknown = [n for n in tried if n not in known]
    if len(unknown) >= threshold:
        _auto_ban(conn, _config, ip, _("%(num)s different names that do not exist in %(minutes)s minutes",
                                       num=len(unknown), minutes=window), "names", count=len(unknown))


def ban(conn: Connection, network: str, *, by: str, note: str = "", minutes: int = 0,
        current_ip: str | None = None, services=()) -> str:
    """Bloquea una dirección o red, en todos los servicios o solo en ``services`` (:data:`SERVICES`). La tuya, solo si
    no te deja sin la web (en otro servicio, sí: p. ej. probar la unidad de red bloqueada)."""
    net = normalize_network(network)
    chosen = clean_services(services)
    addr = _ip(current_ip or "")
    if addr is not None and addr.version == ipaddress.ip_network(net, strict=False).version \
            and addr in ipaddress.ip_network(net, strict=False) and (not chosen or "web" in chosen):
        raise IPBanError(_("You cannot block the address you are using (%(ip)s).", ip=current_ip))
    expires = iso_in(minutes=minutes) if minutes else None
    repo.add(conn, "ban", net, note=note.strip(), created_by=by, expires_at=expires, services=",".join(chosen))
    invalidate()
    return net


def allow(conn: Connection, network: str, *, by: str, note: str = "") -> str:
    net = normalize_network(network)
    repo.add(conn, "allow", net, note=note.strip(), created_by=by)
    invalidate()
    return net


def unban(conn: Connection, network: str | None) -> int:
    """Quita el bloqueo de una dirección o red (y sus infracciones), o todos con ``None``: el rescate de la CLI
    (``ip-unban``). Devuelve cuántos se quitaron. :class:`IPBanError` si ``network`` no es una dirección ni una red."""
    if network is None:
        removed = repo.delete_all(conn, "ban")
        repo.clear_offenses(conn, before="9999")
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
    """Quita una regla y la devuelve (``None`` si no existe). Si era un bloqueo, también se olvidan los fallos de esa
    IP: si no, volvería a bloquearse al siguiente."""
    rule = repo.get(conn, rule_id)
    if rule is not None:
        repo.delete(conn, rule_id)
        if rule["kind"] == "ban":
            repo.clear_offenses(conn, ip=rule["network"])
        invalidate()
    return dict(rule) if rule else None


@task("ip_ban_cleanup", minutes=60, order=15, icon="ban", topic="access", details_page="blocking",
      label=_l("Expired IP blocks"),
      hint=_l("Removes the IP blocks that already expired."))
def cleanup(conn: Connection, cfg: dict, run=None) -> None:
    """Quita los bloqueos caducados y las infracciones fuera de la ventana."""
    removed = repo.delete_expired(conn)
    window = cfg["security"]["ip_ban_window_minutes"]
    repo.clear_offenses(conn, before=iso_ago(minutes=window))
    invalidate()
    if run is not None:
        run.figure("removed", removed, N_("Expired IP blocks removed"), "fixed")
