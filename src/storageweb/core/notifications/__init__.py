"""Notificaciones por correo, Microsoft Teams o un webhook (*Sistema → Notificaciones*, ajustes ``notifications.*``).

Cómo va un aviso:

1. **Algo pasa.** Casi todo es una acción de la auditoría: :func:`_on_audit` la escucha (``audit.listen``) y, si
   algún tipo de notificación (:mod:`.events`) la quiere, deja una fila en la cola (tabla ``notifications``) por cada canal
   que la recibe; los avisos del Resumen, los enlaces que caducan y la cuota los apuntan sus tareas con
   :func:`admin` y :func:`personal`. Apuntar es una escritura en SQLite, nunca una conexión a fuera.
2. **Se envía.** El hilo del servicio (``web/background._notifier_loop``) llama a :func:`.delivery.deliver`: lo que
   va al mismo destino y llegó junto sale en un solo mensaje, en su idioma; lo que falla se reintenta más tarde y
   todo queda en el historial. Lo que apunta la CLI lo envía el servicio.

Qué escuchar lo decide la configuración del proceso (:func:`configure`, como el reenvío al SIEM): se aplica en cada
petición, en cada vuelta del programador y en la CLI.
"""
from __future__ import annotations

import json
import logging
import threading

from ...clock import iso_ago
from .. import audit
from ...db.types import Connection
from ...db.repositories import notifications as repo
from .. import people as people_core
from .channels import NOTIFY_CHANNELS, PERSONAL_CHANNELS, NotifyError, enabled, personal_channels
from .events import ADMIN, BY_ACTION, BY_KEY, EVENTS, PERSONAL, Event

__all__ = ["NOTIFY_CHANNELS", "EVENTS", "NotifyError", "admin", "configure", "personal", "wanted", "wants", "wake"]
_log = logging.getLogger(__name__)

_config: dict | None = None             # los ajustes efectivos que hacen falta para decidir (no los secretos)
_wake = threading.Event()               # algo nuevo en la cola: el hilo que envía no espera a su siguiente vuelta
NEW_ADDRESS_DAYS = 120                  # «inicio de sesión desde una dirección nueva»: no vista en tantos días

# La puerta al historial de avisos (db/repositories/notifications): nada fuera de core/notifications lo importa
history = repo.history                  # lo enviado, por páginas (Sistema → Notificaciones)
counts = repo.counts                    # cuántos por estado desde una fecha
queue_counts = repo.queue_counts        # las que esperan y las fallidas, por canal (métricas)
watch = repo.watch                      # quien quiere saber de cada aviso encolado (las herramientas de desarrollo)


def unwatch(fn) -> None:
    """Deja de avisar a ``fn`` (lo contrario de :func:`watch`)."""
    if fn in repo.WATCHERS:
        repo.WATCHERS.remove(fn)


def configure(cfg: dict | None) -> None:
    """Toma de los ajustes efectivos lo que hace falta para decidir qué se apunta (barato: en cada petición)."""
    global _config  # ajuste del proceso, como siem.FORWARDER
    if not cfg:
        _config = None
        return
    section = cfg.get("notifications") or {}
    _config = {
        "channels": [c for c in NOTIFY_CHANNELS if enabled(cfg, c)],
        "events": dict(section.get("events") or {}),
        "personal_enabled": bool(section.get("personal_enabled")) and bool(personal_channels(cfg)),
        "personal_channels": personal_channels(cfg),
        "personal_not_offered": set(section.get("personal_not_offered") or []),
    }


def wake() -> None:
    _wake.set()


def wait(seconds: float) -> None:
    """Para el hilo que envía: duerme hasta ``seconds`` o hasta que se apunte algo."""
    _wake.wait(seconds)
    _wake.clear()


# --------------------------------------------------------------------------- qué canales quieren cada aviso

def channels_for(cfg_or_section: dict, event: Event) -> list[str]:
    """Los canales que de serie o por la matriz (``notifications.events``) reciben ``event`` (encendidos o no)."""
    events = cfg_or_section.get("events") or {}
    if event.key in events:
        return [c for c in events[event.key] if c in NOTIFY_CHANNELS]
    return list(NOTIFY_CHANNELS) if event.default else []


def routes(cfg: dict, key: str) -> list[dict]:
    """A qué canales llega el aviso ``key`` y si cada uno está encendido (la tarjeta Avisos de otras páginas, como
    Seguridad → Bloqueos): ``[{"channel", "on"}]``; ninguno, si no le llega a ninguno."""
    event = BY_KEY.get(key)
    if event is None:
        return []
    return [{"channel": c, "on": enabled(cfg, c)} for c in channels_for(cfg.get("notifications") or {}, event)]


HISTORY_SCAN = 2000     # cuántos envíos lee la pestaña Avisos (una vez: sent_of y figures_of los comparten)


def history_of(conn: Connection, keys: tuple[str, ...], scan: int = HISTORY_SCAN) -> list:
    """Los últimos envíos de los avisos ``keys``, el más nuevo primero: una lectura para :func:`sent_of` y
    :func:`figures_of`."""
    return repo.history(conn, scan, events=keys)


def sent_of(conn: Connection, keys: tuple[str, ...], limit: int = 10, scan: int = 500, rows: list | None = None) -> list[dict]:
    """Lo último que salió de los avisos ``keys``, **un suceso por línea** (lo mismo que salió por varios canales:
    misma clave y mismo contenido), el más nuevo primero: ``{event, created_at, payload, channels: [fila…]}``, cada
    fila con su ``channel``, ``state``, ``error`` y ``tries`` (la pestaña Avisos de Seguridad → Bloqueos). ``rows``: los
    de :func:`history_of`, si ya se leyeron."""
    found: dict[tuple, dict] = {}
    for row in (repo.history(conn, scan, events=keys) if rows is None else rows[:scan]):
        key = (row["event"], json.dumps(row["payload"], sort_keys=True, default=str))
        item = found.get(key)
        if item is None:
            if len(found) >= limit:
                continue
            item = found[key] = {"event": row["event"], "created_at": row["created_at"], "payload": row["payload"],
                                 "channels": []}
        item["channels"].append(row)
    for item in found.values():
        item["channels"].sort(key=lambda r: NOTIFY_CHANNELS.index(r["channel"]) if r["channel"] in NOTIFY_CHANNELS else 99)
    return list(found.values())


def figures_of(conn: Connection, keys: tuple[str, ...], days: int = 7, rows: list | None = None) -> dict:
    """Las tres cifras de unos avisos en los últimos ``days`` días: ``sent_count`` (envíos que salieron) de ``event_count``
    sucesos, ``failed_count`` (y ``last_failed``, la fila del último que falló) y ``last`` (el último que salió, de
    cuando sea)."""
    since = iso_ago(days=days)
    rows = history_of(conn, keys) if rows is None else rows
    recent = [r for r in rows if r["created_at"] >= since]
    failed = [r for r in recent if r["state"] == "failed"]
    sent = [r for r in rows if r["state"] == "sent"]
    events = {(r["event"], json.dumps(r["payload"], sort_keys=True, default=str)) for r in recent}
    return {"days": days, "sent_count": sum(r["state"] == "sent" for r in recent), "event_count": len(events),
            "failed_count": len(failed), "last_failed": failed[0] if failed else None, "last": sent[0] if sent else None}


def _targets(event: Event) -> list[str]:
    """Los canales encendidos que reciben ``event`` (con la configuración del proceso)."""
    if _config is None:
        return []
    return [c for c in channels_for(_config, event) if c in _config["channels"]]


def offered(cfg: dict) -> list[Event]:
    """Los avisos personales que se ofrecen ahora: con algún canal para ellos (el correo, Telegram) y lo personal
    activado, los que el administrador no apagó."""
    section = cfg.get("notifications") or {}
    if not section.get("personal_enabled") or not personal_channels(cfg):
        return []
    off = set(section.get("personal_not_offered") or [])
    return [e for e in PERSONAL if e.key not in off]


def channels_of(user, key: str) -> list[str]:
    """Por qué canales quiere la persona el aviso personal ``key`` (lo suyo en ``users.notification_choices``; si no lo eligió, el
    de serie: todos o ninguno)."""
    chosen = choices(user)
    if key in chosen:
        return chosen[key]
    event = BY_KEY.get(key)
    return list(PERSONAL_CHANNELS) if event and event.default else []


def wants(user, key: str, channel: str | None = None) -> bool:
    """Si la persona quiere el aviso personal ``key`` por ``channel`` (sin canal: por alguno)."""
    found = channels_of(user, key)
    return bool(found) if channel is None else channel in found


def _stored(user) -> dict:
    raw = user["notification_choices"] if user is not None and "notification_choices" in user.keys() else None
    try:
        found = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _channels(value) -> list[str]:
    """Una elección guardada o recibida → los canales: una lista, o sí/no (todos / ninguno)."""
    if isinstance(value, list):
        return [c for c in PERSONAL_CHANNELS if c in value]
    return list(PERSONAL_CHANNELS) if value else []


def choices(user) -> dict[str, list[str]]:
    """Lo que la persona eligió (solo lo que cambia respecto a lo de serie): aviso → sus canales."""
    return {k: _channels(v) for k, v in _stored(user).items() if k in BY_KEY}


def via(user) -> list[str]:
    """Por dónde quiere la persona sus avisos personales (``_via`` en ``users.notification_choices``); de serie, por todos los
    que tenga (el correo si tiene dirección, Telegram si lo vinculó)."""
    chosen = _stored(user).get("_via")
    return [c for c in chosen if c in PERSONAL_CHANNELS] if isinstance(chosen, list) else list(PERSONAL_CHANNELS)


def save_choices(conn: Connection, user, chosen: dict, channels: list[str] | None = None) -> None:
    """Guarda lo que la persona cambió respecto a lo de serie (``None`` si es todo lo de serie): ``chosen`` = aviso →
    sus canales (o sí/no: todos / ninguno); con ``channels``, los canales que tiene encendidos (``_via``)."""
    clean: dict = {}
    for event in PERSONAL:
        if event.key in chosen:
            found = _channels(chosen[event.key])
            if found != (list(PERSONAL_CHANNELS) if event.default else []):
                clean[event.key] = found
    kept = _stored(user).get("_via") if channels is None else channels
    if isinstance(kept, list):
        clean["_via"] = [c for c in kept if c in PERSONAL_CHANNELS]
    people_core.update(conn, user["id"], notification_choices=json.dumps(clean) if clean else None)


def reachable(user, channel: str) -> bool:
    """Si a la persona le puede llegar algo por ``channel``: el correo, con dirección; Telegram, vinculado."""
    if channel == "email":
        return bool((user["email"] or "").strip())
    if channel == "telegram":
        return bool("telegram_chat_id" in user.keys() and (user["telegram_chat_id"] or "").strip())
    return False


def recipients(conn: Connection, cfg: dict, limit: int = 100) -> dict:
    """A quién pueden llegar los avisos personales (el panel de la pestaña Personales): de las cuentas habilitadas,
    cuántas tienen correo y cuántas Telegram vinculado, y las que no tienen ninguno de los canales que se ofrecen
    (``none``: las primeras ``limit``, ``none_count``: todas)."""
    offered = personal_channels(cfg)
    rows = sorted(people_core.list_all(conn, enabled=True), key=lambda r: r["username"].casefold())
    none = [r for r in rows if not any(reachable(r, c) for c in offered)]
    keys = ("uid", "username", "display_name", "role", "enabled")
    return {"total": len(rows), "email": sum(1 for r in rows if reachable(r, "email")),
            "telegram": sum(1 for r in rows if reachable(r, "telegram")),
            "none": [{k: r[k] for k in keys} for r in none[:limit]], "none_count": len(none)}


def routing(cfg: dict) -> dict[str, list[str]]:
    """La matriz efectiva: cada aviso de la administración → los canales que lo reciben (encendidos o no)."""
    section = cfg.get("notifications") or {}
    return {e.key: channels_for(section, e) for e in ADMIN}


# --------------------------------------------------------------------------- apuntar

def notify_admins(conn: Connection, key: str, payload: dict, *, dedupe_key: str | None = None, commit: bool = True) -> int:
    """Apunta el aviso de administración ``key`` en cada canal encendido que lo recibe. Devuelve cuántas filas."""
    event = BY_KEY[key]
    targets = _targets(event)
    for channel in targets:
        repo.add(conn, key, channel, "admin", payload, dedupe_key=dedupe_key, commit=False)
    if targets:
        if commit:
            conn.commit()
        wake()
    return len(targets)


def notify_user(conn: Connection, user, key: str, payload: dict, *, dedupe_key: str | None = None) -> bool:
    """Apunta el aviso personal ``key`` para ``user`` (fila o id) si se ofrece y lo quiere: por cada canal de los
    personales que tenga (correo con dirección, Telegram vinculado) y quiera (:func:`via`). La dirección o el chat se
    leen al enviarlo."""
    if _config is None or not _config["personal_enabled"] or key in _config["personal_not_offered"]:
        return False
    if isinstance(user, int):
        user = people_core.get_by_id(conn, user)
    if user is None or not user["enabled"]:
        return False
    on, wanted_here = via(user), channels_of(user, key)
    targets = [c for c in _config["personal_channels"] if c in on and c in wanted_here and reachable(user, c)]
    for channel in targets:
        repo.add(conn, key, channel, "user", payload, user_id=user["id"], dedupe_key=dedupe_key, commit=False)
    if targets:
        conn.commit()
        wake()
    return bool(targets)


def already(conn: Connection, key: str, dedupe_key: str, days: float, user_id: int | None = None) -> bool:
    """Si ya se avisó de ``key`` sobre ``dedupe_key`` en los últimos ``days`` días (para no repetir)."""
    return repo.sent_since(conn, key, dedupe_key, iso_ago(days=days), user_id)


# --------------------------------------------------------------------------- la auditoría

@audit.listen
def _on_audit(conn: Connection, entry: dict) -> None:
    """Cada evento guardado en la auditoría: si algún aviso lo escucha, a la cola."""
    if _config is None:
        return
    events = BY_ACTION.get(entry["action"], ())
    if events and entry.get("username"):
        # Quién lo hizo, con el nombre que se enseña (el visible de su cuenta, no el UPN): el aviso lo dice así
        who = people_core.one(conn, entry["username"], uid=entry.get("user_uid"))
        entry = {**entry, "shown_name": who.name if who else entry["username"]}
    for event in events:
        if event.personal:
            _personal_audit(conn, event, entry)
        elif _targets(event) and _admin_matches(conn, event, entry):
            notify_admins(conn, event.key, {"kind": "audit", "audit_row": entry})


def _admin_matches(conn: Connection, event: Event, entry: dict) -> bool:
    if event.key == "admin_login":         # solo las cuentas de administrador
        user = people_core.get_by_uid(conn, entry["user_uid"]) if entry.get("user_uid") else None
        return user is not None and user["role"] == "admin"
    return True


def _owner_of(entry: dict) -> str | None:
    """A quién le pasa, por su cuenta (uid, lo guardó la auditoría al escribir): el dueño del enlace o la cuenta sobre
    la que actuó un administrador (``target_uid``), o quien lo hizo (``user_uid``)."""
    action = entry["action"]
    if action in ("link_uploaded", "link_downloaded", "api_token_offered") or action.endswith("_by_admin"):
        return entry.get("target_uid")
    if action == "api_token_created" and entry.get("target_uid"):      # lo creó un administrador para una cuenta de servicio
        return entry["target_uid"]
    return entry.get("user_uid")


def _personal_audit(conn: Connection, event: Event, entry: dict) -> None:
    if not _config["personal_enabled"] or event.key in _config["personal_not_offered"]:
        return
    uid = _owner_of(entry)
    user = people_core.get_by_uid(conn, uid) if uid else None
    if user is None:
        return
    if event.key == "new_login" and not _new_address(conn, user["username"], entry.get("ip")):
        return
    notify_user(conn, user, event.key, {"kind": "audit", "audit_row": entry})


def _new_address(conn: Connection, username: str, ip: str | None) -> bool:
    """Si ``ip`` no aparece en sus inicios de sesión de los últimos :data:`NEW_ADDRESS_DAYS` días (sin contar el que
    se acaba de apuntar). El primero de todos no cuenta: no hay con qué comparar."""
    if not ip:
        return False
    since = iso_ago(days=NEW_ADDRESS_DAYS)
    previous = audit.recent_ips(conn, username, "login", since)[1:]
    return bool(previous) and ip not in previous
