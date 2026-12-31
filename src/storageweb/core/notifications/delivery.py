"""El envío de la cola: lo llama el hilo del servicio (``web/background._notifier_loop``) y el botón *Enviar prueba*.

Lo pendiente se junta por destino (canal y, en los personales, la persona): un destino sale cuando su aviso más
antiguo lleva :data:`GATHER_SECONDS` esperando, con todos los que tenga (un solo mensaje para una ráfaga de
bloqueos). Lo que falla se reintenta tras :data:`BACKOFF_SECONDS`; tras el último, queda ``failed``. El estado de cada canal
(si el último envío llegó) se guarda en ``state:maintenance['notify_health']``: lo enseñan la página y un aviso del
Resumen.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta

from ...clock import iso, now_iso, utcnow
from ...db.types import Connection
from ...db.repositories import notifications as repo
from .. import people
from ...i18n import _
from ...providers import telegram
from . import channels, m365, render
from .channels import NotifyError
from .events import BY_KEY

GATHER_SECONDS = 30
BACKOFF_SECONDS = (60, 300, 900, 3600, 3 * 3600)      # segundos hasta cada reintento; tras el último, «failed»
HEALTH_KEY = "notify_health"
_log = logging.getLogger(__name__)


def language(cfg: dict, user=None) -> str:
    """El idioma de un aviso: el de la persona (los personales) o ``notifications.language`` (o el del servidor)."""
    if user is not None and user["locale"]:
        return user["locale"]
    return (cfg.get("notifications") or {}).get("language") or cfg.get("default_locale") or "es"


def admin_recipients(conn: Connection, cfg: dict) -> list[str]:
    """Las direcciones de los avisos de administración: las escritas y, si se pide, las de los administradores."""
    mail = cfg["notifications"]["email"]
    found = [a.strip() for a in mail.get("to") or [] if a.strip()]
    if mail.get("to_admins"):
        for user in people.list_all(conn, enabled=True):
            if user["role"] == "admin" and (user["email"] or "").strip():
                found.append(user["email"].strip())
    seen, out = set(), []
    for address in found:
        if address.lower() not in seen:
            seen.add(address.lower())
            out.append(address)
    return out


def _footer(cfg: dict, user=None) -> str:
    app = cfg.get("app_name") or "StorageWeb"
    if user is not None:
        return _("You get this because of your account %(user)s in %(app)s. Choose what you get in My profile → "
                 "Notifications.", user=user["username"], app=app)
    return _("Sent by %(app)s. What is notified, and where, is chosen in System → Notifications.", app=app)


def _home(cfg: dict) -> str | None:
    return (cfg.get("network") or {}).get("public_url") or None


def send(conn: Connection, cfg: dict, channel: str, rows: list[dict], link_for, user=None,
         to: list[str] | None = None, kind: str = "notification", encryption_key: bytes | None = None) -> str:
    """Escribe ``rows`` en un mensaje y lo entrega por ``channel``. Devuelve a quién fue; :class:`NotifyError`.
    ``encryption_key``: la clave de cifrado (la cuenta de Microsoft 365 conectada guarda su token cifrado)."""
    with render.speaking(language(cfg, user), cfg):
        msg = render.message(rows, cfg.get("app_name") or "StorageWeb", _footer(cfg, user), link_for, _home(cfg))
        if channel == "email":
            if to is None:
                to = [user["email"].strip()] if user is not None else admin_recipients(conn, cfg)
            if not to:
                raise NotifyError(_("No one to send it to: write an address or turn on «Also to the "
                                    "administrators» (with an email in their account)."))
            color = (cfg.get("branding") or {}).get("primary_color") or ""
            if cfg["notifications"]["email"].get("method") == "graph":
                return m365.send(conn, encryption_key, cfg, to, msg.subject, msg.html(color))
            return channels.send_email(cfg, to, msg.subject, msg.text(), msg.html(color))
        if channel == "teams":
            return channels.send_teams(cfg, msg.card())
        if channel == "telegram":
            return _send_telegram(cfg, msg, user)
        return channels.send_webhook(cfg, msg.payload(kind))


def _send_telegram(cfg: dict, msg: render.Message, user=None) -> str:
    """Por Telegram: a la persona (su chat) o a los chats de la administración. Sin sonido si no es urgente
    (``quiet``) y, con ``topics``, cada grupo de avisos a su tema (en los chats que son grupos con temas)."""
    bot = cfg["notifications"]["telegram"]

    def silent(items) -> bool:
        return bool(bot.get("quiet", True)) and not any(item.tone == "bad" for item in items)
    if user is not None:
        return channels.send_telegram(cfg, msg.telegram(telegram.MAX_MESSAGE_CHARS), chats=[user["telegram_chat_id"]],
                                      silent=silent(msg.items))
    topics = bot.get("topics") or {}
    if not topics:
        return channels.send_telegram(cfg, msg.telegram(telegram.MAX_MESSAGE_CHARS), silent=silent(msg.items))
    parts: dict[str, list] = {}
    for item in msg.items:
        event = BY_KEY.get(item.event)
        parts.setdefault(event.group if event else "", []).append(item)
    sent = []
    for n, (group, items) in enumerate(parts.items()):
        part = replace(msg, items=items, more_count=msg.more_count if n == 0 else 0)
        sent.append(channels.send_telegram(cfg, part.telegram(telegram.MAX_MESSAGE_CHARS), silent=silent(items),
                                           thread=topics.get(group)))
    return "; ".join(dict.fromkeys(sent))


def deliver(conn: Connection, cfg: dict, link_for, *, now: datetime | None = None, gather: bool = True,
            encryption_key: bytes | None = None) -> dict:
    """Envía lo pendiente que ya toca. Devuelve cuántas filas quedaron enviadas, por reintentar, fallidas u
    omitidas, y si queda algo esperando (``waiting``: el hilo vuelve pronto)."""
    now = now or utcnow()
    stamp = iso(now)
    summary = {"sent": 0, "retry": 0, "failed": 0, "skipped": 0, "waiting": 0}
    groups: dict[tuple, list[dict]] = {}
    for row in repo.ready(conn, stamp):
        groups.setdefault((row["channel"], row["audience"], row["user_id"]), []).append(row)
    health: dict[str, dict] = {}
    for (channel, audience, user_id), rows in groups.items():
        oldest = min(datetime.fromisoformat(r["created_at"]) for r in rows)
        if gather and not any(r["tries"] for r in rows) and now - oldest < timedelta(seconds=GATHER_SECONDS):
            summary["waiting"] += len(rows)
            continue
        ids = [r["id"] for r in rows]
        if not (channels.enabled(cfg, channel) if audience != "user" else channel in channels.personal_channels(cfg)):
            repo.mark(conn, ids, "skipped", error="channel off", tried=False)
            summary["skipped"] += len(ids)
            continue
        user = None
        if audience == "user":
            user = people.get_by_id(conn, user_id) if user_id else None
            reason = _skip_reason(cfg, user, rows)
            if reason:
                repo.mark(conn, ids, "skipped", error=reason, tried=False)
                summary["skipped"] += len(ids)
                continue
        try:
            recipient = send(conn, cfg, channel, rows, link_for, user, encryption_key=encryption_key)
        except NotifyError as exc:
            _failed(conn, rows, exc.message, now, summary)
            health[channel] = {"ok": False, "error": exc.message[:300], "at": stamp}
            continue
        except Exception as exc:  # noqa: BLE001 (un fallo inesperado de un canal no para los demás)
            _log.exception("Notification channel %s failed", channel)
            _failed(conn, rows, f"{type(exc).__name__}: {exc}"[:300], now, summary)
            health[channel] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300], "at": stamp}
            continue
        repo.mark(conn, ids, "sent", recipient=recipient[:500])
        summary["sent"] += len(ids)
        health[channel] = {"ok": True, "error": None, "at": stamp}
    if health:
        _note_health(conn, health)
    return summary


def _skip_reason(cfg: dict, user, rows: list[dict]) -> str | None:
    """Por qué un aviso personal ya no se envía (la persona cambió desde que se apuntó)."""
    from . import offered, reachable, via, wants  # noqa: PLC0415 (el paquete importa este módulo de forma perezosa)
    if user is None or not user["enabled"]:
        return "account gone or disabled"
    channel = rows[0]["channel"]
    if not reachable(user, channel):
        return "no email address" if channel == "email" else "Telegram not linked"
    if channel not in via(user):
        return "not wanted"
    keys = {e.key for e in offered(cfg)}
    if not all(r["event"] in keys and wants(user, r["event"], channel) for r in rows):
        return "not wanted"
    return None


def _failed(conn: Connection, rows: list[dict], error: str, now: datetime, summary: dict) -> None:
    for row in rows:
        tries = row["tries"] + 1
        if tries > len(BACKOFF_SECONDS):
            repo.mark(conn, [row["id"]], "failed", error=error)
            summary["failed"] += 1
        else:
            repo.mark(conn, [row["id"]], "pending", error=error,
                      next_try_at=iso(now + timedelta(seconds=BACKOFF_SECONDS[tries - 1])))
            summary["retry"] += 1


def _note_health(conn: Connection, health: dict[str, dict]) -> None:
    from .. import maintenance  # noqa: PLC0415 (maintenance importa medio core)

    def with_health(before: dict | None) -> dict:
        current = before or {}
        changed = any((current.get(c) or {}).get("ok") != h["ok"] or (current.get(c) or {}).get("error") != h["error"]
                      for c, h in health.items())
        return {**current, **health} if changed else current
    maintenance.change_state(conn, HEALTH_KEY, with_health)


def health(maint_state: dict) -> dict[str, dict]:
    return dict(maint_state.get(HEALTH_KEY) or {})


def failing(cfg: dict, maint_state: dict) -> list[str]:
    """Los canales encendidos cuyo último envío falló (sus avisos y el Resumen)."""
    return [c for c, last in health(maint_state).items() if channels.enabled(cfg, c) and not last.get("ok", True)]


def arriving(cfg: dict, maint_state: dict) -> str:
    """Si las notificaciones llegan, en una palabra: ``off`` (ningún canal encendido), ``failing`` (el último envío de alguno
    falló), ``ok`` (llegaron) o ``unknown`` (aún no se ha enviado ninguna)."""
    if not channels.any_enabled(cfg):
        return "off"
    if failing(cfg, maint_state):
        return "failing"
    return "ok" if any(channels.enabled(cfg, c) for c in health(maint_state)) else "unknown"


def test_personal(conn: Connection, cfg: dict, user, link_for, encryption_key: bytes | None = None,
                  only: str | None = None) -> list[tuple[str, str, bool]]:
    """*Enviar una prueba* desde *Mi perfil → Notificaciones*: un aviso de prueba a la persona por ``only`` (la ficha
    de un canal: aunque esté apagado, para probarlo antes) o por cada canal de los personales que tenga encendido
    (lo guardado: :func:`~storageweb.core.notifications.via`), sin la cola. Devuelve ``[(canal, a quién o el motivo,
    bien)]``; :class:`NotifyError` si no hay por dónde."""
    from . import reachable, via  # noqa: PLC0415 (el paquete importa este módulo de forma perezosa)
    targets = [c for c in channels.personal_channels(cfg)
               if (c == only if only else c in via(user)) and reachable(user, c)]
    if not targets:
        raise NotifyError(_("There is nowhere to send it: choose where your notifications arrive and save."))
    row = {"id": 0, "event": "test", "audience": "user", "user_id": user["id"], "tries": 0, "created_at": now_iso(),
           "payload": {"kind": "test", "sent_by": user["username"], "at": now_iso(),
                       "app": cfg.get("app_name") or "StorageWeb"}}
    done = []
    for channel in targets:
        try:
            done.append((channel,
                         send(conn, cfg, channel, [row], link_for, user=user, kind="test", encryption_key=encryption_key), True))
        except NotifyError as exc:
            done.append((channel, exc.message, False))
    return done


def test(conn: Connection, cfg: dict, channel: str, link_for, by: str, fallback: str | None = None,
         encryption_key: bytes | None = None) -> str:
    """Envía un aviso de prueba por ``channel`` con los ajustes guardados (sin pasar por la cola), aunque el canal esté
    apagado: así se prueba antes de encenderlo. Por correo va a
    los destinatarios de los avisos o, si no hay, a ``fallback`` (la dirección de quien prueba). Devuelve a quién
    fue; :class:`NotifyError` con el motivo."""
    if channel not in channels.NOTIFY_CHANNELS:
        raise NotifyError(channel)
    if not channels.configured(cfg, channel):       # apagado se puede probar: antes de encenderlo
        raise NotifyError(_("The channel is not set up yet: fill it in and save first."))
    row = {"id": 0, "event": "test", "audience": "admin", "user_id": None, "tries": 0, "created_at": now_iso(),
           "payload": {"kind": "test", "sent_by": by, "at": now_iso(), "app": cfg.get("app_name") or "StorageWeb"}}
    to = None
    if channel == "email":
        to = admin_recipients(conn, cfg) or ([fallback] if fallback else [])
    try:
        recipient = send(conn, cfg, channel, [row], link_for, to=to, kind="test", encryption_key=encryption_key)
    except NotifyError as exc:
        _note_health(conn, {channel: {"ok": False, "error": exc.message[:300], "at": now_iso()}})
        raise
    _note_health(conn, {channel: {"ok": True, "error": None, "at": now_iso()}})
    return recipient
