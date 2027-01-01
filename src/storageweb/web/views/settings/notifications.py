"""*Sistema → Notificaciones*: lo enviado en un periodo (*Ahora*), los canales (correo por SMTP o
Microsoft 365, Teams, Telegram, webhook) con su prueba, qué se avisa y a dónde (la matriz), los avisos personales que se ofrecen y el historial de envíos. Las reglas, en
``core/notifications/``.

Las rutas de Microsoft 365 (registrar, renovar, reparar, conectar la cuenta…) están en ``notifications_m365.py`` y
las de Telegram (probar, buscar chats) en ``notifications_telegram.py``; aquí, la página, su contexto y las direcciones.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from flask import abort, current_app, flash, g, jsonify, request, session

from ....clock import iso_ago, now_iso
from ....core import credentials as saved_credentials, notifications, periods
from ....core.accounts import directory
from ....core.audit.details import detail_of
from ....core.notifications import channels, delivery, m365
from ....core.notifications.channels import personal_channels
from ....core.notifications import page as notifications_page
from ....core.notifications.events import ADMIN, CHANNEL_ICONS, CHANNEL_LABELS, GROUPS, PERSONAL, THEIR_TOPICS
from ....i18n import LOCALES, _, _l, locale_display_name
from ....providers.entraid import check as entraid_check
from ....providers.entraid import register as entraid_register
from ....providers import telegram
from ....settings import ConfigError
from ....settings.defaults import SMTP_SECURITY, TELEGRAM_TOPIC_GROUPS
from ...context import get_db, maintenance_state, runtime, settings
from ...forms import remembered
from ...guards import admin_required, audit_event
from . import bp, device_flow
from .common import action_done, checked, form_int

HISTORY_SHOWN = 100
STATE_LABELS = {"pending": _l("Pending"), "sent": _l("Sent"), "failed": _l("Failed"), "skipped": _l("Not sent")}
# Por qué no se envió (``core/notifications/delivery``: lo guarda como un código)
SKIP_LABELS = {"channel off": _l("The channel was turned off."), "no email address": _l("The account has no email."),
               "not wanted": _l("The person no longer wants it, or it is no longer offered."),
               "account gone or disabled": _l("The account no longer exists or is disabled."),
               "Telegram not linked": _l("The person unlinked their Telegram.")}
# Lo que guarda cada inicio de sesión con Microsoft al terminar: si algo está fijado en config.json o el entorno, ni
# se empieza (no se podría guardar)
SECRET_WRITES = ("notifications.email.graph_client_secret", "notifications.email.graph_secret_expires_at")
FLOW_WRITES = {
    "register": ("notifications.email.method", "notifications.email.graph_auth", "notifications.email.graph_tenant_id",
                 "notifications.email.graph_client_id"),     # y el secreto
    # La aplicación propia del modo cuenta («solo para iniciar sesión»): sus propios campos
    "register_user": ("notifications.email.method", "notifications.email.graph_auth",
                      "notifications.email.graph_user_tenant_id", "notifications.email.graph_user_client_id"),
    "connect": ("notifications.email.method", "notifications.email.graph_auth"),
    "rotate": SECRET_WRITES,
    "repair": (),               # el secreto, solo si hace falta uno nuevo (se mira al empezar)
}


def history_labels() -> dict:
    """Lo que necesita una fila del historial (``admin/settings/notifications/_history.html``): los nombres de los avisos
    (los personales, «sus», no «tus»), de los canales, de los estados y de por qué no se envió."""
    return {"notify_event_labels": {e.key: e.admin_label for e in (*ADMIN, *PERSONAL)},
            "notify_channel_labels": CHANNEL_LABELS, "notify_state_labels": STATE_LABELS,
            "notify_skip_labels": SKIP_LABELS}


def parse() -> dict:
    """Los campos de la página (solo los suyos). Los secretos vacíos conservan el que hay (``RuntimeSettings.save``)."""
    matrix = {}
    for event in ADMIN:
        chosen = [c for c in channels.NOTIFY_CHANNELS if checked(f"notify_{event.key}_{c}")]
        if chosen != notifications.channels_for({}, event):
            matrix[event.key] = chosen
    offered = set(request.form.getlist("notifications_personal_offered"))
    email_extra = {}
    # Modo cuenta: con qué aplicación se inicia sesión. El cliente público = sin graph_user_client_id (y su tenant);
    # la propia hay que registrarla antes (su botón), no se escribe aquí. La del modo aplicación no se toca
    if request.form.get("notifications_email_graph_auth") == "user" and request.form.get("notifications_email_method") == "graph":
        choice = request.form.get("notifications_email_login_app")
        if choice == "public":
            email_extra.update(graph_user_client_id="", graph_user_tenant_id="", graph_user_app_name="")
        elif choice == "own" and not settings()["notifications"]["email"]["graph_user_client_id"]:
            raise ConfigError(_("To use an own application, register it first («Register it in Entra ID»), or choose "
                                "the public client of Microsoft."), "notifications.email.login_app")
    if request.form.get("notifications_email_graph_client_secret", "").strip():
        email_extra["graph_secret_expires_at"] = ""     # otro secreto: su caducidad la lee «Reparar» de Entra ID
    return {"notifications": {
        "language": request.form.get("notifications_language", "").strip(),
        "remind_hours": form_int("notifications_remind_hours", "notifications.remind_hours",
                                 _("Remind pending alerts every (hours)")),
        "email": {
            "enabled": checked("notifications_email_enabled"),
            "method": request.form.get("notifications_email_method", "smtp"),
            "graph_auth": request.form.get("notifications_email_graph_auth", "app"),
            "graph_tenant_id": request.form.get("notifications_email_graph_tenant_id", "").strip(),
            "graph_client_id": request.form.get("notifications_email_graph_client_id", "").strip(),
            "graph_client_secret": request.form.get("notifications_email_graph_client_secret", "").strip(),
            # El secreto: una credencial guardada de aplicación (su uid) o el escrito aquí
            "graph_credential": (request.form.get("notifications_email_graph_credential", "").strip().lower()
                                 if request.form.get("notifications_email_graph_credential_mode") == "saved" else ""),
            "graph_secret_warn_days": form_int("notifications_email_graph_secret_warn_days",
                                               "notifications.email.graph_secret_warn_days",
                                               _("Warn before the secret expires (days)")),
            "graph_secret_months": form_int("notifications_email_graph_secret_months", "notifications.email.graph_secret_months",
                                            _("Months a new secret lasts")),
            "host": request.form.get("notifications_email_host", "").strip(),
            "port": form_int("notifications_email_port", "notifications.email.port", _("Port")),
            "security": request.form.get("notifications_email_security", "starttls"),
            "username": request.form.get("notifications_email_username", "").strip(),
            # Con qué entra: una credencial guardada (su uid) o lo escrito aquí
            "credential": (request.form.get("notifications_email_credential", "").strip().lower()
                           if request.form.get("notifications_email_credential_mode") == "saved" else ""),
            "password": request.form.get("notifications_email_password", ""),
            "sender": request.form.get("notifications_email_sender", "").strip(),
            "to": items_of("notifications_email_to"),
            "to_admins": checked("notifications_email_to_admins"),
            "tls_verify": checked("notifications_email_tls_verify"),
            **email_extra,
        },
        "teams": {"enabled": checked("notifications_teams_enabled"), "url": request.form.get("notifications_teams_url", "").strip()},
        "telegram": {"enabled": checked("notifications_telegram_enabled"), "token": request.form.get("notifications_telegram_token", "").strip(),
                     "chats": items_of("notifications_telegram_chats"), "quiet": checked("notifications_telegram_quiet"),
                     "personal_enabled": checked("notifications_telegram_personal_enabled"), "topics": _topics()},
        "webhook": {"enabled": checked("notifications_webhook_enabled"), "url": request.form.get("notifications_webhook_url", "").strip(),
                    "secret": request.form.get("notifications_webhook_secret", "").strip(),
                    "tls_verify": checked("notifications_webhook_tls_verify")},
        "events": matrix,
        "personal_enabled": checked("notifications_personal_enabled"),
        "personal_not_offered": [e.key for e in PERSONAL if e.key not in offered],
    }}


def after_save(before: dict, after: dict) -> None:
    """Tras guardar la página: si cambió la aplicación con la que inicia sesión la cuenta del correo (elegir el cliente
    público y guardar, o otro id. de aplicación), la cuenta conectada se desconecta, como con «Desvincular la
    aplicación»: su sesión es de la otra aplicación, y alguien tiene que volver a iniciarla."""
    old = before["notifications"]["email"]["graph_user_client_id"]
    new = after["notifications"]["email"]["graph_user_client_id"]
    found = m365.account(get_db())
    if old == new or not found:
        return
    m365.disconnect(get_db(), g.user["username"])
    audit_event("mail_account_disconnected", found.get("account"), detail_of(reason="client_changed"))
    if old and not new:
        audit_event("mail_app_unregistered", old)
    flash(_("The application that signs in changed: the connected account was disconnected. Sign in with the account "
            "again."), "warn")


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def band(counts: dict) -> dict:
    """La franja: por qué canales se avisa ahora (lo guardado), los que no llegan (su último envío falló: el mismo
    aviso que el Resumen), el secreto del correo si caduca pronto y lo enviado en 7 días; gris sin ningún canal."""
    cfg, health = settings(), delivery.health(maintenance_state())
    working = [c for c in channels.NOTIFY_CHANNELS if channels.enabled(cfg, c)]
    failing = [c for c in working if not (health.get(c) or {}).get("ok", True)]
    mail = cfg["notifications"]["email"]
    days = (m365.secret_days(mail) if "email" in working and mail["method"] == "graph" and mail["graph_auth"] != "user"
            else None)
    if days is not None and days > m365.warn_days(mail):
        days = None
    tone = "off" if not working else "bad" if days is not None and days < 0 else "warn" if failing or days is not None else "ok"
    return {"tone": tone, "channels": [str(CHANNEL_LABELS[c]) for c in working],
            "failing": [str(CHANNEL_LABELS[c]) for c in failing], "secret_days": days,
            "sent_count": counts["sent"], "failed_count": counts["failed"], "pending_count": counts["pending"]}


def context(cfg: dict) -> dict:
    """Lo que enseña la página: los canales, la matriz por grupos, la cuenta de Microsoft 365 y el historial."""
    section = cfg["notifications"]
    saved = settings()["notifications"]          # lo guardado (tras un error, ``cfg`` es lo escrito)
    routing = notifications.routing(cfg)
    counts = notifications.counts(get_db(), iso_ago(days=7))
    kept_days = int(section.get("history_keep_days") or 0)
    offered = notifications_page.offered_periods(kept_days)
    period = remembered("period", "notifications_period", offered, periods.DEFAULT_PERIOD)
    groups = []
    for key, label in GROUPS.items():
        rows = [e for e in ADMIN if e.group == key]
        if rows:
            groups.append({"key": key, "label": label, "events": rows})
    return {
        "notify_now": notifications_page.overview(get_db(), settings(), period, maintenance_state()),
        "period_labels": periods.labels(offered), "notify_series": notifications_page.SERIES,
        "notify_series_labels": notifications_page.SERIES_LABELS, "notify_story_icons": notifications_page.ICONS,
        "notify_story_tones": notifications_page.TONES, "channel_icons": CHANNEL_ICONS,
        "notify_groups": groups, "notify_routing": routing, "notify_personal": PERSONAL,
        "notify_channels": [(c, CHANNEL_LABELS[c], channels.enabled(settings(), c)) for c in channels.NOTIFY_CHANNELS],
        # Con lo guardado se puede enviar (aunque esté apagado): solo entonces sale su «Enviar una notificación de prueba»
        "notify_ready": {c: channels.configured(settings(), c) for c in channels.NOTIFY_CHANNELS},
        "notify_health": delivery.health(maintenance_state()), "smtp_security": list(SMTP_SECURITY.items()),
        "smtp_credentials": saved_credentials.offered(settings(), ("password",)),
        "m365_credentials": saved_credentials.offered(settings(), ("app_secret",),
                                                      settings()["notifications"]["email"].get("graph_client_id") or ""),
        "notify_locales": [(code, locale_display_name(code)) for code in LOCALES],
        "notify_secret_set": {"email_password": bool(saved["email"]["password"]),
                              "graph_client_secret": bool(saved["email"]["graph_client_secret"]
                                                          or saved["email"].get("graph_credential")),
                              "teams_url": bool(saved["teams"]["url"]),
                              "telegram_token": bool(saved["telegram"]["token"]),
                              "webhook_url": bool(saved["webhook"]["url"]),
                              "webhook_secret": bool(saved["webhook"]["secret"])},
        "notify_hosts": {"teams": _host(saved["teams"]["url"]), "webhook": _host(saved["webhook"]["url"])},
        "notify_history": notifications.history(get_db(), HISTORY_SHOWN),
        "notify_band": band(counts),
        # Cuánto se guarda el historial (notifications.history_keep_days, en Mantenimiento → Cuánto se guarda; 0 = siempre)
        "notify_kept_days": kept_days,
        "notify_recipients": delivery.admin_recipients(get_db(), settings()) if section["email"]["enabled"] else [],
        "notify_offered": [e.key for e in PERSONAL if e.key not in set(section["personal_not_offered"])],
        # La pestaña Personales (diseño G): los avisos por tema y el panel de estado (canales, personas, lo enviado)
        "notify_personal_topics": [(label, [e for e in PERSONAL if e.topic == key]) for key, label in THEIR_TOPICS.items()],
        "notify_people": notifications.recipients(get_db(), settings()),
        "notify_personal_channels": personal_channels(settings()),
        "notify_personal_counts": notifications.counts(get_db(), iso_ago(days=7), audience="user"),
        **history_labels(),
        "m365_account": m365.account(get_db()), **_m365_card(saved["email"]),
        "m365_app_name": default_app_name(), "m365_months": saved["email"]["graph_secret_months"],
        "telegram_found": session.pop("telegram_chats", None), "telegram_kind": telegram.kind_label,
        "telegram_topic_groups": [(g, GROUPS[g]) for g in TELEGRAM_TOPIC_GROUPS],
        **_telegram_card(),
    }


def _m365_card(mail: dict) -> dict:
    """Lo de la tarjeta de Microsoft 365, como la de Entra ID del inicio de sesión: la última comprobación (y si se
    vuelve a comprobar sola: un secreto recién creado), qué arreglaría *Reparar*, el portal y la caducidad."""
    checked_now = session.get("m365_check")
    results = checked_now["results"] if checked_now else None
    repairable = entraid_check.repairs(results) if results and mail.get("graph_auth") != "user" else None
    return {"m365_check": results, "m365_check_ok": entraid_check.summary(results) if results else None,
            "m365_check_at": checked_now["at"] if checked_now else "",
            "m365_recheck": bool(results and any(r.get("pending") for r in results)),
            "m365_repairable": repairable,
            "m365_portal": entraid_register.portal_url(mail["graph_client_id"]) if mail.get("graph_client_id") else "",
            "m365_user_portal": (entraid_register.portal_url(mail["graph_user_client_id"])
                                 if mail.get("graph_user_client_id") else ""),
            "m365_secret_days": m365.secret_days(mail), "m365_warn_days": m365.warn_days(mail)}


def _run_check() -> list[dict]:
    new = device_flow.secret_is_new("notifications")
    try:
        results = m365.check(get_db(), runtime().encryption_key, settings(), secret_is_new=new)
    except notifications.NotifyError as exc:
        results = [{"key": "connection", "ok": False, "message": exc.message}]
    session["m365_check"] = {"results": results, "at": now_iso()}
    return results


@bp.route("/notifications/m365/test", methods=["POST"])
@admin_required
def notifications_m365_test():
    """Comprueba Microsoft 365 con los ajustes guardados (sin enviar nada) y enseña el resultado en la tarjeta."""
    results = _run_check()
    ok = entraid_check.summary(results)
    audit_event("notification_tested", "email", detail_of(kind="connection", result="ok" if ok else "failed", error="; ".join(
        str(r["message"]) for r in results if r["ok"] is False)[:280]))
    # El resultado, en el estado (data-quiet-swap); y en ``checks``, para el modal que la repite (device-flow.js)
    return action_done("notifications", "notify-email", checks=results)


@bp.route("/notifications/m365/test/hide", methods=["POST"])
@admin_required
def notifications_m365_test_hide():
    session.pop("m365_check", None)
    return action_done("notifications", "notify-email")


@bp.route("/notifications/test/<channel>", methods=["POST"])
@admin_required
def notifications_test(channel: str):
    """Envía un aviso de prueba por ``channel`` con los ajustes guardados, sin la cola, y dice cómo fue. El canal se
    mira dentro (no con ``any()`` en la ruta): quien no es administrador recibe 403, no 404."""
    if channel not in channels.NOTIFY_CHANNELS:
        abort(404)
    from ...background import notify_links  # noqa: PLC0415 (background importa las vistas)
    cfg = settings()
    try:
        to = delivery.test(get_db(), cfg, channel, notify_links(current_app, cfg), g.user["username"],
                           fallback=(g.user["email"] or "").strip() or None, encryption_key=runtime().encryption_key)
    except notifications.NotifyError as exc:
        audit_event("notification_tested", channel, detail_of(result="failed", error=exc.message[:300]))
        ok, message = False, _("The test notification could not be sent: %(error)s", error=exc.message)
    else:
        audit_event("notification_tested", channel, detail_of(result="ok"))
        ok, message = True, _("Test notification sent to %(to)s.", to=to)
    return action_done("notifications", f"notify-{channel}", message, ok)


# --------------------------------------------------------------------------- direcciones

@bp.route("/notifications/addresses", methods=["POST"])
@admin_required
def notifications_addresses():
    """Las direcciones que coinciden con ``q`` (cuentas de StorageWeb y directorios como Entra ID), para el remitente
    y «Enviar a» (``admin/suggest.js``): ``{items: [{value, label, source}]}``. Un POST con ``q`` en el cuerpo (JSON),
    nunca en la URL: lo que se busca no queda en los registros del proxy ni del servidor; y con el token CSRF, como
    todo POST (pregunta a Entra ID: otra web no puede provocarlo)."""
    body = request.get_json(silent=True) or {}
    text = str(body.get("q") or "")[:100]
    found = directory.addresses(get_db(), settings(), text)
    return jsonify(items=[{"value": a["email"], "label": a["label"], "source": a["source"]} for a in found])


# --------------------------------------------------------------------------- Telegram (sus rutas: notifications_telegram.py)

def _telegram_card() -> dict:
    """La última prueba de conexión de Telegram (en la sesión), como la de Microsoft 365."""
    found = session.get("telegram_check")
    return {"telegram_check": found, "telegram_check_ok": entraid_check.summary(found["results"]) if found else None}


# --------------------------------------------------------------------------- Microsoft 365 (sus rutas: notifications_m365.py)

BACK = ("notifications", "notify-email")


def _topics() -> dict:
    """Los temas de Telegram del formulario: ``{grupo: número}`` (los vacíos, al general)."""
    found = {}
    for group in TELEGRAM_TOPIC_GROUPS:
        value = request.form.get(f"notifications_telegram_topic_{group}", "").strip()
        if value:
            try:
                found[group] = int(value)
            except ValueError as exc:
                raise ConfigError(_("%(field)s must be a number", field=_("Topics")),
                                  "notifications.telegram.topics") from exc
    return found


def items_of(name: str) -> list[str]:
    """Una lista del formulario (direcciones, chats): separados por comas, puntos y comas, espacios o líneas (las
    etiquetas de ``admin/tag-list.js`` o, sin JavaScript, uno por línea); sin repetir."""
    found: list[str] = []
    for item in re.split(r"[\s,;]+", request.form.get(name, "")):
        if item and item.casefold() not in {x.casefold() for x in found}:
            found.append(item)
    return found


def default_app_name() -> str:
    return _("%(app)s notifications", app=settings()["app_name"])


