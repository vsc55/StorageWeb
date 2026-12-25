"""Lo que las notificaciones miran solas: los avisos del Resumen (nuevos, que empeoran, que siguen pendientes o que
se resuelven), los enlaces que caducan pronto, la cuota casi llena y el historial viejo; y el aviso del Resumen
cuando un canal no entrega."""
from __future__ import annotations

from datetime import datetime, timedelta
from posixpath import basename
from sqlite3 import Connection

from ...clock import iso_ago, iso_in, now_iso, utcnow
from ...i18n import N_, _, _l, ngettext
from .. import alerts, links, maintenance
from ..alerts import alert, source
from . import already, channels, delivery, notify_admins, notify_user, render
from .events import CHANNEL_LABELS

# En state:maintenance: los avisos del Resumen vistos (tono, desde, último envío). No el nombre de la tarea: con ese
# apunta el mantenimiento cuándo corrió
ALERTS_SEEN_KEY = "notify_alerts_seen"
KEEP_DAYS = 30                      # el historial de las notificaciones, de serie (notifications.history_keep_days)
LINK_DAYS = 2                       # se avisa de un enlace que caduca en menos de tantos días
QUOTA_DAYS = 7                      # la cuota casi llena se vuelve a avisar, como mucho, cada tantos días
TONE_RANK = {"bad": 2, "warn": 1}


@maintenance.task("notify_alerts", minutes=5, needs=channels.any_enabled, page="notifications", order=58, icon="bell",
                  topic="monitoring", details_page="notifications",
                  label=_l("Notifications"),
                  hint=_l("Notifies the new alerts of the Overview (and reminds the pending ones) and the share links "
                          "about to expire, and deletes the old notification history (Notifications → history days)."))
def _watch(conn: Connection, cfg: dict, run) -> None:
    new, worse, reminders, resolved = watch_alerts(conn, cfg)
    expiring = expiring_links(conn)
    deleted = cleanup_history(conn, int((cfg.get("notifications") or {}).get("history_keep_days", KEEP_DAYS)))
    run.figure("new", new, N_("New alerts notified"))
    run.figure("worse", worse, N_("Alerts that became urgent"))
    run.figure("reminders", reminders, N_("Reminders of pending alerts"))
    run.figure("resolved", resolved, N_("Alerts resolved"))
    run.figure("links", expiring, N_("Owners told that a link expires soon"))
    run.figure("purged", deleted, N_("Old notifications deleted"), "fixed")


def watch_alerts(conn: Connection, cfg: dict) -> tuple[int, int, int, int]:
    """Compara los avisos del Resumen (los que piden atención: ``bad`` y ``warn``) con los de la vez anterior y
    apunta los nuevos, los que pasan a urgentes, los recordatorios (``notifications.remind_hours``) y los resueltos.
    Se escriben en el idioma de las notificaciones (llegan ya escritos a la cola)."""
    with render.speaking(delivery.language(cfg), cfg):
        found = alerts.collect(cfg, cfg, maintenance.state(conn), {}, None, conn)
    current: dict[str, dict] = {}
    for item in found:
        if item["tone"] in TONE_RANK and TONE_RANK[item["tone"]] > TONE_RANK.get((current.get(item["key"]) or {})
                                                                                .get("tone"), 0):
            current[item["key"]] = item
    previous = dict(maintenance.state(conn).get(ALERTS_SEEN_KEY) or {})
    remind = int((cfg.get("notifications") or {}).get("remind_hours") or 0)
    now, seen = now_iso(), {}
    counts = {"new": 0, "worse": 0, "reminder": 0, "resolved": 0}
    for key, item in current.items():
        before = previous.get(key)
        note = {"tone": item["tone"], "title": item["title"], "alert_since": (before or {}).get("alert_since") or now,
                "sent_at": (before or {}).get("sent_at")}
        state = None
        if before is None:
            state = "new"
        elif TONE_RANK[item["tone"]] > TONE_RANK.get(before.get("tone"), 0):
            state = "worse"
        elif remind and before.get("sent_at") and datetime.fromisoformat(before["sent_at"]) <= utcnow() - timedelta(
                hours=remind):
            state = "reminder"
        if state:
            notify_admins(conn, "alert", {"kind": "alert", "state": state, "key": key, "title": item["title"],
                                         "detail": item["detail"], "tone": item["tone"], "page": item["page"],
                                         "anchor": item["anchor"], "alert_since": note["alert_since"], "at": now}, dedupe_key=key)
            note["sent_at"] = now
            counts[state] += 1
        seen[key] = note
    for key, before in previous.items():
        if key not in current:
            notify_admins(conn, "alert_resolved", {"kind": "alert", "state": "resolved", "key": key,
                                                  "title": before.get("title") or key, "tone": before.get("tone"),
                                                  "alert_since": before.get("alert_since"), "at": now}, dedupe_key=key)
            counts["resolved"] += 1
    if seen != previous:
        maintenance.put_state(conn, ALERTS_SEEN_KEY, seen)
    return counts["new"], counts["worse"], counts["reminder"], counts["resolved"]


def expiring_links(conn: Connection) -> int:
    """A cada dueño, una vez, el enlace suyo que deja de funcionar en menos de :data:`LINK_DAYS` días."""
    rows = links.expiring(conn, now_iso(), iso_in(days=LINK_DAYS))
    told = 0
    for link in rows:
        dedupe_key = f"link:{link['uid']}"
        if links.state(link) != "ok" or already(conn, "link_expiring", dedupe_key,  LINK_DAYS + 1, link["owner_id"]):
            continue
        name = basename(link["rel"].rstrip("/")) or link["rel"] or "/"
        told += notify_user(conn, link["owner_id"], "link_expiring",
                         {"kind": "link_expiring", "name": name, "expires_at": link["expires_at"], "link_uid": link["uid"],
                          "at": now_iso()}, dedupe_key=dedupe_key)
    return told


def quota_near(conn: Connection, username: str, used: int, limit: int) -> bool:
    """La carpeta personal de ``username`` llegó al aviso de su cuota (lo mide la tarea ``quota_measure``): se le
    dice, como mucho, cada :data:`QUOTA_DAYS` días."""
    from .. import people  # noqa: PLC0415 (solo para este aviso)
    user = people.get_by_username(conn, username)
    if user is None or not limit:
        return False
    dedupe_key = f"quota:{user['uid']}"
    if already(conn, "quota_near", dedupe_key,  QUOTA_DAYS, user["id"]):
        return False
    return notify_user(conn, user, "quota_near", {"kind": "quota_near", "used": used, "limit": limit,
                                              "percent": min(int(used * 100 / limit), 999), "at": now_iso()}, dedupe_key=dedupe_key)


def cleanup_history(conn: Connection, days: int = KEEP_DAYS) -> int:
    from ...db.repositories import notifications as repo  # noqa: PLC0415
    return repo.delete_before(conn, iso_ago(days=days)) if days else 0


@source("notify_failing", order=36)
def _not_arriving(ctx):
    """Un canal encendido cuyo último envío falló."""
    found = []
    for channel, state in delivery.health(ctx.maint_state).items():
        if channels.enabled(ctx.cfg, channel) and not state.get("ok", True):
            found.append(alert("warn", f"notify_failing:{channel}", _("Notifications are not arriving by %(channel)s",
                                                              channel=CHANNEL_LABELS[channel]),
                               state.get("error") or "", "notifications", _("See the notifications"),
                               "notify-history"))
    return found


@source("notify_mail_secret", order=37)
def _mail_secret(ctx):
    """El secreto de la aplicación de Microsoft 365 que envía el correo caduca pronto (o caducó): como el del SSO."""
    from ...i18n import format_datetime  # noqa: PLC0415
    from . import m365  # noqa: PLC0415
    mail = ((ctx.cfg.get("notifications") or {}).get("email") or {})
    if not mail.get("enabled") or mail.get("method") != "graph" or mail.get("graph_auth") == "user":
        return []
    days = m365.secret_days(mail)
    if days is None or days > m365.warn_days(mail):
        return []
    when = format_datetime(mail["graph_secret_expires_at"])
    if days < 0:
        return [alert("bad", "notify_mail_secret", _("The secret of the email application expired on %(date)s",
                                                        date=when),
                      _("No notification is sent by email until it is renewed."), "notifications",
                      _("Renew the secret"), "notify-email")]
    return [alert("warn", "notify_mail_secret",
                  ngettext("The secret of the email application expires in %(num)s day",
                           "The secret of the email application expires in %(num)s days", days),
                  _("On %(date)s. Renew it from System → Notifications → Email.", date=when), "notifications",
                  _("Renew the secret"), "notify-email")]
