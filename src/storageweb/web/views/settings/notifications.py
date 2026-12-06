"""*Sistema → Notificaciones*: los canales (correo por SMTP o Microsoft 365, Teams, Telegram, webhook) con su prueba,
qué se avisa y a dónde (la matriz), los avisos personales que se ofrecen y el historial de envíos. Las reglas, en
``core/notify/``.

Microsoft 365 se prepara desde aquí con el código de dispositivo, como el registro de Entra ID del inicio de sesión:
*Registrar la aplicación en Entra ID* (un administrador; crea la aplicación con ``Mail.Send`` y guarda tenant, cliente
y secreto) o *Iniciar sesión con la cuenta* (la cuenta que enviará; se guarda su token cifrado). Los flujos a medias
viven en la memoria del proceso; la sesión solo lleva una clave aleatoria.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urlsplit

from flask import abort, current_app, flash, g, jsonify, request, session, url_for

from ....clock import iso_ago, iso_from_ts
from ....core import directory, notify
from ....core.notify import channels, delivery, m365
from ....core.notify.channels import personal_channels
from ....core.notify.events import ADMIN, CHANNEL_LABELS, GROUPS, PERSONAL, THEIR_TOPICS
from ....i18n import LOCALES, _, _l, format_datetime, locale_display_name
from ....providers.entra import check as entra_check
from ....providers.entra import mail as graph_mail
from ....providers.entra import register as entra_register
from ....providers import telegram
from ....settings import ConfigError
from ....text import fold
from ....settings.defaults import SMTP_SECURITY, TELEGRAM_TOPIC_GROUPS
from ...context import get_db, invalidate_settings, maintenance_state, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from . import bp, device_flow
from .common import action_done, checked, form_int, save_partial, to_section

HISTORY_ROWS = 100
STATE_LABELS = {"pending": _l("Pending"), "sent": _l("Sent"), "failed": _l("Failed"), "skipped": _l("Not sent")}
# Por qué no se envió (``core/notify/delivery``: lo guarda como un código)
SKIP_LABELS = {"channel off": _l("The channel was turned off."), "no email address": _l("The account has no email."),
               "not wanted": _l("The person no longer wants it, or it is no longer offered."),
               "account gone or disabled": _l("The account no longer exists or is disabled."),
               "Telegram not linked": _l("The person unlinked their Telegram.")}
# Lo que guarda cada inicio de sesión con Microsoft al terminar: si algo está fijado en config.json o el entorno, ni
# se empieza (no se podría guardar)
SECRET_WRITES = ("notifications.email.graph_client_secret", "notifications.email.graph_secret_expires")
FLOW_WRITES = {
    "register": ("notifications.email.method", "notifications.email.graph_auth", "notifications.email.graph_tenant",
                 "notifications.email.graph_client_id"),     # y el secreto
    # La aplicación propia del modo cuenta («solo para iniciar sesión»): sus propios campos
    "register_user": ("notifications.email.method", "notifications.email.graph_auth",
                      "notifications.email.graph_user_tenant", "notifications.email.graph_user_client_id"),
    "connect": ("notifications.email.method", "notifications.email.graph_auth"),
    "rotate": SECRET_WRITES,
    "repair": (),               # el secreto, solo si hace falta uno nuevo (se mira al empezar)
}


def history_labels() -> dict:
    """Lo que necesita una fila del historial (``admin/settings/_notify_history.html``): los nombres de los avisos
    (los personales, «sus», no «tus»), de los canales, de los estados y de por qué no se envió."""
    return {"notify_event_labels": {e.key: e.admin_label for e in (*ADMIN, *PERSONAL)},
            "notify_channel_labels": CHANNEL_LABELS, "notify_state_labels": STATE_LABELS,
            "notify_skip_labels": SKIP_LABELS}


def parse() -> dict:
    """Los campos de la página (solo los suyos). Los secretos vacíos conservan el que hay (``RuntimeSettings.save``)."""
    matrix = {}
    for event in ADMIN:
        chosen = [c for c in channels.CHANNELS if c in request.form.getlist(f"ev_{event.key}")]
        if chosen != notify.channels_for({}, event):
            matrix[event.key] = chosen
    offered = set(request.form.getlist("personal_offer"))
    email_extra = {}
    # Modo cuenta: con qué aplicación se inicia sesión. El cliente público = sin graph_user_client_id (y su tenant);
    # la propia hay que registrarla antes (su botón), no se escribe aquí. La del modo aplicación no se toca
    if request.form.get("email_graph_auth") == "user" and request.form.get("email_method") == "graph":
        choice = request.form.get("email_signin_app")
        if choice == "public":
            email_extra.update(graph_user_client_id="", graph_user_tenant="", graph_user_app_name="")
        elif choice == "own" and not settings()["notifications"]["email"]["graph_user_client_id"]:
            raise ConfigError(_("To use an own application, register it first («Register it in Entra ID»), or choose "
                                "the public client of Microsoft."), "notifications.email.signin_app")
    if request.form.get("email_graph_client_secret", "").strip():
        email_extra["graph_secret_expires"] = ""     # otro secreto: su caducidad la lee «Reparar» de Entra ID
    return {"notifications": {
        "language": request.form.get("notify_language", "").strip(),
        "remind_hours": form_int("notify_remind_hours", "notifications.remind_hours",
                                 _("Remind pending warnings every (hours)")),
        "email": {
            "enabled": checked("email_enabled"),
            "method": request.form.get("email_method", "smtp"),
            "graph_auth": request.form.get("email_graph_auth", "app"),
            "graph_tenant": request.form.get("email_graph_tenant", "").strip(),
            "graph_client_id": request.form.get("email_graph_client_id", "").strip(),
            "graph_client_secret": request.form.get("email_graph_client_secret", "").strip(),
            "graph_secret_warn_days": form_int("email_graph_secret_warn_days",
                                               "notifications.email.graph_secret_warn_days",
                                               _("Warn before the secret expires (days)")),
            "graph_secret_months": form_int("email_graph_secret_months", "notifications.email.graph_secret_months",
                                            _("Months a new secret lasts")),
            "host": request.form.get("email_host", "").strip(),
            "port": form_int("email_port", "notifications.email.port", _("Port")),
            "security": request.form.get("email_security", "starttls"),
            "username": request.form.get("email_username", "").strip(),
            "password": request.form.get("email_password", ""),
            "sender": request.form.get("email_sender", "").strip(),
            "to": items_of("email_to"),
            "admins": checked("email_admins"),
            "tls_verify": checked("email_tls_verify"),
            **email_extra,
        },
        "teams": {"enabled": checked("teams_enabled"), "url": request.form.get("teams_url", "").strip()},
        "telegram": {"enabled": checked("telegram_enabled"), "token": request.form.get("telegram_token", "").strip(),
                     "chats": items_of("telegram_chats"), "quiet": checked("telegram_quiet"),
                     "personal": checked("telegram_personal"), "topics": _topics()},
        "webhook": {"enabled": checked("webhook_enabled"), "url": request.form.get("webhook_url", "").strip(),
                    "secret": request.form.get("webhook_secret", "").strip(),
                    "tls_verify": checked("webhook_tls_verify")},
        "events": matrix,
        "personal": checked("personal"),
        "personal_off": [e.key for e in PERSONAL if e.key not in offered],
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
    audit_event("mail_account_disconnected", found.get("account"), "client changed")
    if old and not new:
        audit_event("mail_app_unlinked", old)
    flash(_("The application that signs in changed: the connected account was disconnected. Sign in with the account "
            "again."), "info")


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def context(cfg: dict) -> dict:
    """Lo que enseña la página: los canales, la matriz por grupos, la cuenta de Microsoft 365 y el historial."""
    section = cfg["notifications"]
    saved = settings()["notifications"]          # lo guardado (tras un error, ``cfg`` es lo escrito)
    wanted = notify.wanted(cfg)
    groups = []
    for key, label in GROUPS.items():
        rows = [e for e in ADMIN if e.group == key]
        if rows:
            groups.append({"key": key, "label": label, "events": rows})
    return {
        "notify_groups": groups, "notify_wanted": wanted, "notify_personal": PERSONAL,
        "notify_channels": [(c, CHANNEL_LABELS[c], channels.enabled(settings(), c)) for c in channels.CHANNELS],
        # Con lo guardado se puede enviar (aunque esté apagado): solo entonces sale su «Enviar una notificación de prueba»
        "notify_ready": {c: channels.configured(settings(), c) for c in channels.CHANNELS},
        "notify_health": delivery.health(maintenance_state()), "smtp_security": list(SMTP_SECURITY.items()),
        "notify_locales": [(code, locale_display_name(code)) for code in LOCALES],
        "notify_secret_set": {"email_password": bool(saved["email"]["password"]),
                              "graph_client_secret": bool(saved["email"]["graph_client_secret"]),
                              "teams_url": bool(saved["teams"]["url"]),
                              "telegram_token": bool(saved["telegram"]["token"]),
                              "webhook_url": bool(saved["webhook"]["url"]),
                              "webhook_secret": bool(saved["webhook"]["secret"])},
        "notify_hosts": {"teams": _host(saved["teams"]["url"]), "webhook": _host(saved["webhook"]["url"])},
        "notify_history": notify.history(get_db(), HISTORY_ROWS),
        "notify_counts": notify.counts(get_db(), iso_ago(days=7)),
        "notify_recipients": delivery.admin_recipients(get_db(), settings()) if section["email"]["enabled"] else [],
        "notify_offered": [e.key for e in PERSONAL if e.key not in set(section["personal_off"])],
        # La pestaña Personales (diseño G): los avisos por tema y el panel de estado (canales, personas, lo enviado)
        "notify_personal_topics": [(label, [e for e in PERSONAL if e.topic == key]) for key, label in THEIR_TOPICS.items()],
        "notify_people": notify.people(get_db(), settings()),
        "notify_personal_channels": personal_channels(settings()),
        "notify_personal_counts": notify.counts(get_db(), iso_ago(days=7), audience="user"),
        **history_labels(),
        "m365_account": m365.account(get_db()), **_m365_card(saved["email"]),
        "m365_app_name": default_app_name(), "m365_months": saved["email"]["graph_secret_months"],
        "telegram_found": session.pop("telegram_chats", None), "telegram_kinds": telegram.KINDS,
        "telegram_topic_groups": [(g, GROUPS[g]) for g in TELEGRAM_TOPIC_GROUPS],
        **_telegram_card(),
    }


def _m365_card(mail: dict) -> dict:
    """Lo de la tarjeta de Microsoft 365, como la de Entra ID del inicio de sesión: la última comprobación (y si se
    vuelve a comprobar sola: un secreto recién creado), qué arreglaría *Reparar*, el portal y la caducidad."""
    checked_now = session.get("m365_check")
    results = checked_now["results"] if checked_now else None
    repairable = entra_check.repairs(results) if results and mail.get("graph_auth") != "user" else None
    return {"m365_check": results, "m365_check_ok": entra_check.summary(results) if results else None,
            "m365_check_at": iso_from_ts(checked_now["at"]) if checked_now and checked_now.get("at") else "",
            "m365_recheck": bool(results and any(r.get("pending") for r in results)),
            "m365_repairable": repairable,
            "m365_portal": entra_register.portal_url(mail["graph_client_id"]) if mail.get("graph_client_id") else "",
            "m365_user_portal": (entra_register.portal_url(mail["graph_user_client_id"])
                                 if mail.get("graph_user_client_id") else ""),
            "m365_secret_days": m365.secret_days(mail), "m365_warn_days": m365.warn_days(mail)}


def _run_check() -> list[dict]:
    new = device_flow.secret_is_new("notifications")
    try:
        results = m365.check(get_db(), runtime().secrets_key, settings(), secret_is_new=new)
    except notify.NotifyError as exc:
        results = [{"key": "connection", "ok": False, "message": str(exc)}]
    session["m365_check"] = {"results": results, "at": time.time()}
    return results


@bp.route("/notifications/m365/check", methods=["POST"])
@admin_required
def notifications_m365_check():
    """Comprueba Microsoft 365 con los ajustes guardados (sin enviar nada) y enseña el resultado en la tarjeta."""
    results = _run_check()
    ok = entra_check.summary(results)
    audit_event("notification_test", "email:m365-check", "ok" if ok else "error: " + "; ".join(
        r["message"] for r in results if r["ok"] is False)[:280])
    # El resultado, en el estado (data-quiet-swap); y en ``checks``, para el modal que la repite (device-flow.js)
    return action_done("notifications", "notify-email", checks=results)


@bp.route("/notifications/m365/check/hide", methods=["POST"])
@admin_required
def notifications_m365_check_hide():
    session.pop("m365_check", None)
    return action_done("notifications", "notify-email")


@bp.route("/notifications/test/<channel>", methods=["POST"])
@admin_required
def notifications_test(channel: str):
    """Envía un aviso de prueba por ``channel`` con los ajustes guardados, sin la cola, y dice cómo fue. El canal se
    mira dentro (no con ``any()`` en la ruta): quien no es administrador recibe 403, no 404."""
    if channel not in channels.CHANNELS:
        abort(404)
    from ...background import notify_links  # noqa: PLC0415 (background importa las vistas)
    cfg = settings()
    try:
        to = delivery.test(get_db(), cfg, channel, notify_links(current_app, cfg), g.user["username"],
                           fallback=(g.user["email"] or "").strip() or None, key=runtime().secrets_key)
    except notify.NotifyError as exc:
        audit_event("notification_test", channel, f"error: {exc}"[:300])
        ok, message = False, _("The test notification could not be sent: %(error)s", error=exc)
    else:
        audit_event("notification_test", channel, "ok")
        ok, message = True, _("Test notification sent to %(to)s.", to=to)
    return action_done("notifications", f"notify-{channel}", message, ok)


# --------------------------------------------------------------------------- direcciones

@bp.route("/notifications/addresses", methods=["POST"])
@admin_required
def notifications_addresses():
    """Las direcciones que coinciden con ``q`` (cuentas de StorageWeb y directorios como Entra ID), para el remitente
    y «Enviar a» (``admin/suggest.js``): ``{items: [{value, name, source}]}``. Un POST con ``q`` en el cuerpo (JSON),
    nunca en la URL: lo que se busca no queda en los registros del proxy ni del servidor; y con el token CSRF, como
    todo POST (pregunta a Entra ID: otra web no puede provocarlo)."""
    body = request.get_json(silent=True) or {}
    text = str(body.get("q") or "")[:100]
    found = directory.addresses(get_db(), settings(), text)
    return jsonify(items=[{"value": a["email"], "name": a["name"], "source": a["source"]} for a in found])


# --------------------------------------------------------------------------- Telegram

def _telegram_card() -> dict:
    """La última prueba de conexión de Telegram (en la sesión), como la de Microsoft 365."""
    found = session.get("telegram_check")
    return {"telegram_check": found, "telegram_check_ok": entra_check.summary(found["results"]) if found else None}


@bp.route("/notifications/telegram/check", methods=["POST"])
@admin_required
def notifications_telegram_check():
    """*Probar conexión*, sin enviar nada: el bot y si puede escribir en cada chat (``providers/telegram``)."""
    bot = settings()["notifications"]["telegram"]
    if not bot["token"]:
        return action_done("notifications", "notify-telegram", _("Save the token of the bot first."), False)
    results = telegram.check(bot["token"], bot["chats"])
    session["telegram_check"] = {"results": results, "at": iso_from_ts(time.time())}
    ok = entra_check.summary(results)
    audit_event("notification_test", "telegram:check", "ok" if ok else "error: " + "; ".join(
        r["message"] for r in results if r["ok"] is False)[:280])
    return action_done("notifications", "notify-telegram", checks=results)


@bp.route("/notifications/telegram/check/hide", methods=["POST"])
@admin_required
def notifications_telegram_check_hide():
    session.pop("telegram_check", None)
    return action_done("notifications", "notify-telegram")


@bp.route("/notifications/telegram/suggest", methods=["POST"])
@admin_required
def notifications_telegram_suggest():
    """Sugerencias para «Chats» mientras se escribe (``admin/suggest.js``): los chats que han escrito al bot hace poco
    cuyo nombre o número coincide con ``q`` (en el cuerpo, nunca en la URL). Sin token guardado o si Telegram no
    contesta, ninguna: se puede escribir a mano."""
    text = fold(str((request.get_json(silent=True) or {}).get("q") or "")[:100])
    token = settings()["notifications"]["telegram"]["token"]
    if not token or not text:
        return jsonify(items=[])
    try:
        found = telegram.recent_chats(token)
    except telegram.TelegramError:
        return jsonify(items=[])
    return jsonify(items=[{"value": c["id"], "name": c["name"] or c["id"], "source": telegram.kind_label(c["kind"])}
                          for c in found if text in fold(c["name"] or "") or text in c["id"]])


@bp.route("/notifications/telegram/chats", methods=["POST"])
@admin_required
def notifications_telegram_chats():
    """Los chats que han escrito al bot hace poco (con el token guardado), para copiar su número."""
    token = settings()["notifications"]["telegram"]["token"]
    if not token:
        return action_done("notifications", "notify-telegram", _("Save the token of the bot first."), False)
    try:
        found = telegram.chats(token)
    except telegram.TelegramError as exc:
        return action_done("notifications", "notify-telegram", _("Telegram did not answer: %(error)s", error=exc),
                           False)
    session["telegram_chats"] = found
    return action_done("notifications", "notify-telegram", "" if found else _(
        "No one has written to the bot yet: send it a message (or add it to the group and write there) and look "
        "again."))


# --------------------------------------------------------------------------- Microsoft 365

# Los inicios de sesión con código de dispositivo, con los de Entra ID del inicio de sesión: device_flow.py (y su modal)
FLOW_TITLES = {"register": _l("Register the application in Entra ID"), "rotate": _l("Renew the client secret"),
               "repair": _l("Repair the application in Entra ID"), "connect": _l("Sign in with the account that sends")}
ADMIN_WHO = _l("Sign in with an account that can register applications and grant admin consent (Application "
               "Administrator or Global Administrator), and accept.")
ACCOUNT_WHO = _l("Sign in with the account (or shared mailbox with a password) the notifications will be sent as, and "
                 "accept.")
BACK = ("notifications", "notify-email")
SWAP_STATE = "#notify-email-state, #m365-check-slot, #m365-account, #m365-sender"    # lo que cambia al renovar, reparar o conectar


def _flow() -> tuple[str | None, dict | None]:
    return device_flow.current("notifications")


def _start(kind: str, options: dict | None = None, **client):
    """Pide un código de dispositivo: el modal sale en la pestaña Correo, adonde se vuelve. ``client``: el cliente,
    la autoridad y los permisos de iniciar sesión con la cuenta (si no, los de un administrador)."""
    options = options or {}
    needs_secret = options.get("new_secret") or (kind == "register" and not options.get("delegated_only"))
    writes = (FLOW_WRITES["register_user"] if kind == "register" and options.get("delegated_only") else
              FLOW_WRITES[kind]) + (SECRET_WRITES if needs_secret else ())
    back = url_for("settings.section", name=BACK[0]) + "#" + BACK[1]
    for path in writes:
        if runtime().lock_of(path):
            return device_flow.refused(runtime().lock_message(path), back)
    try:
        flow = device_flow.start("notifications", kind, options, title=FLOW_TITLES[kind],
                                 who=ACCOUNT_WHO if kind == "connect" else ADMIN_WHO,
                                 poll="settings.notifications_m365_poll", cancel="settings.notifications_m365_cancel",
                                 **client)
    except entra_register.RegisterError as exc:
        return device_flow.refused(_("Could not start the sign-in with Microsoft: %(error)s", error=exc), back)
    audit_event("entra_flow_started", options.get("app") or (flow["client_id"] if kind == "connect" else None),
                f"notifications-{kind}")
    return device_flow.opened(back)


@bp.route("/notifications/m365/register", methods=["POST"])
@admin_required
def notifications_m365_register():
    """Un administrador inicia sesión y StorageWeb crea la aplicación de Entra ID que envía el correo, con el nombre y
    los permisos elegidos en el primer paso del modal: los de enviar como un buzón (y los de una cuenta) o, con
    «solo con una cuenta», solo los delegados y sin secreto."""
    name = request.form.get("app_name", "").strip()[:120] or default_app_name()
    # De la entrada oculta del primer paso o, sin JavaScript, del botón que lo envía (de «Aplicación» o de «Cuenta»)
    delegated = "on" in request.form.getlist("delegated_only")
    months, keep = device_flow.secret_months("notifications.email.graph_secret_months")
    return _start("register", {"name": name, "delegated_only": delegated, "secret_months": months,
                               "keep_months": keep and not delegated})


def _topics() -> dict:
    """Los temas de Telegram del formulario: ``{grupo: número}`` (los vacíos, al general)."""
    found = {}
    for group in TELEGRAM_TOPIC_GROUPS:
        value = request.form.get(f"telegram_topic_{group}", "").strip()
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


def _admin_flow(kind: str, options: dict):
    """Renovar o reparar: un administrador inicia sesión (como al registrar) sobre la aplicación configurada."""
    client = settings()["notifications"]["email"]["graph_client_id"]
    if not client:
        return device_flow.refused(_("Write the Application (client) ID first, or register the application."),
                                   url_for("settings.section", name=BACK[0]) + "#" + BACK[1])
    return _start(kind, {**options, "app": client})


@bp.route("/notifications/m365/rotate", methods=["POST"])
@admin_required
def notifications_m365_rotate():
    """Crea un secreto nuevo en la aplicación de correo y lo guarda (el anterior vale hasta que caduque)."""
    return _admin_flow("rotate", {})


@bp.route("/notifications/m365/repair", methods=["POST"])
@admin_required
def notifications_m365_repair():
    """Revisa la aplicación de correo y arregla lo que falte (permisos, consentimiento, cliente público y, si la
    comprobación dijo que el secreto no vale, uno nuevo)."""
    results = (session.get("m365_check") or {}).get("results") or []
    wanted = entra_check.repairs(results) or {}
    return _admin_flow("repair", {"new_secret": bool(wanted.get("new_secret") or request.form.get("new_secret"))})


@bp.route("/notifications/m365/connect", methods=["POST"])
@admin_required
def notifications_m365_connect():
    """Inicia sesión la cuenta que enviará el correo (con la aplicación configurada, si la hay)."""
    client_id, authority = m365.device_client(settings()["notifications"]["email"])
    return _start("connect", scopes=graph_mail.USER_SCOPES, client_id=client_id, authority=authority)


@bp.route("/notifications/m365/cancel", methods=["POST"])
@admin_required
def notifications_m365_cancel():
    key, flow = _flow()
    device_flow.drop(key)
    if flow:
        audit_event("entra_flow_cancelled", None, f"notifications-{flow['kind']}")
    return device_flow.cancelled(url_for("settings.section", name=BACK[0]) + "#" + BACK[1])


@bp.route("/notifications/m365/disconnect", methods=["POST"])
@admin_required
def notifications_m365_disconnect():
    found = m365.account(get_db())
    m365.disconnect(get_db(), g.user["username"])
    audit_event("mail_account_disconnected", (found or {}).get("account"))
    return action_done("notifications", "notify-email", _(
        "The account was disconnected: StorageWeb no longer keeps its token. Email by Microsoft 365 with the account "
        "stops until someone signs in again."))


@bp.route("/notifications/m365/unlink", methods=["POST"])
@admin_required
def notifications_m365_unlink():
    """Deja de usar una aplicación de Entra ID del correo; sigue en Entra ID (se borra allí, si ya no se quiere).

    * ``which=app`` (modo aplicación): borra tenant, cliente y secreto; si el correo estaba encendido con ese modo, se
      apaga (no podría enviar).
    * si no (modo cuenta): la aplicación propia de iniciar sesión (``graph_user_client_id``); vuelve el cliente
      público de Microsoft y la cuenta conectada se desconecta (su token es de esa aplicación)."""
    if request.form.get("which") == "app":
        return _unlink_app()
    client = settings()["notifications"]["email"]["graph_user_client_id"]
    if runtime().lock_of("notifications.email.graph_user_client_id"):
        return action_done("notifications", "notify-email",
                           runtime().lock_message("notifications.email.graph_user_client_id"), False)
    found = m365.account(get_db())
    if found:
        m365.disconnect(get_db(), g.user["username"])
        audit_event("mail_account_disconnected", found.get("account"))
    _draft, error = save_partial(lambda: {"notifications": {"email": {"graph_user_client_id": "",
                                                                      "graph_user_tenant": "",
                                                                      "graph_user_app_name": ""}}}, strict=True)
    if error:
        return action_done("notifications", "notify-email", str(error), False)
    m365.forget_tokens()
    audit_event("mail_app_unlinked", client or None)
    return action_done("notifications", "notify-email", _(
        "It signs in with the public client of Microsoft again. The application is still in Entra ID: delete it there "
        "if you no longer need it."))


APP_FIELDS = ("graph_tenant", "graph_client_id", "graph_client_secret", "graph_secret_expires")


def _unlink_app():
    mail = settings()["notifications"]["email"]
    client = mail["graph_client_id"]
    for key in APP_FIELDS:
        if runtime().lock_of(f"notifications.email.{key}"):
            return action_done("notifications", "notify-email",
                               runtime().lock_message(f"notifications.email.{key}"), False)
    turn_off = mail["enabled"] and mail["method"] == "graph" and mail["graph_auth"] != "user"
    fields = {"graph_tenant": "", "graph_client_id": "", "graph_secret_expires": "",
              **({"enabled": False} if turn_off else {})}
    _draft, error = save_partial(lambda: {"notifications": {"email": fields}}, strict=True)
    if error:
        return action_done("notifications", "notify-email", str(error), False)
    # Un secreto en blanco es «conservar»: se quita como su «Eliminar» (vuelve al de serie, vacío)
    runtime().reset_path(get_db(), "notifications.email.graph_client_secret", g.user["username"])
    invalidate_settings()
    m365.forget_tokens()
    session.pop("m365_check", None)
    audit_event("mail_app_unlinked", client or None, "app")
    return action_done("notifications", "notify-email", _(
        "The application was unlinked: StorageWeb no longer uses it to send email.") + (
        " " + _("Email was on with it: it is off now.") if turn_off else "") + " " + _(
        "It is still in Entra ID: delete it there if you no longer need it."))


@bp.route("/notifications/m365/poll", methods=["POST"])
@admin_required
def notifications_m365_poll():
    """Si ya se inició sesión, termina: registra la aplicación o guarda la cuenta. JSON para el JavaScript de la
    página; sin él (el botón «Ya he iniciado sesión»), vuelve a la página."""
    as_json = wants_json()
    back = url_for("settings.section", name=BACK[0]) + "#" + BACK[1]

    def answer(status: str, message: str = "", interval: int | None = None, steps: list[dict] | None = None):
        # La comprobación de después, también en el modal; no tras registrar la aplicación de solo iniciar sesión:
        # aún no hay cuenta conectada (es el paso siguiente), y la prueba solo diría eso
        only_sign_in = flow and flow.get("kind") == "register" and (flow.get("options") or {}).get("delegated_only")
        checks = _run_check() if steps and not only_sign_in else None
        # Renovar, reparar o conectar la cuenta: al cerrar, solo el estado y la prueba (registrar cambia los campos)
        swap = None if flow and flow.get("kind") == "register" else SWAP_STATE
        return device_flow.answer(as_json, status, message, back, interval, steps, checks, swap,
                                  url_for("settings.notifications_m365_check"))

    key, flow = _flow()
    if not flow:
        return answer("expired", device_flow.missing_message())
    got = device_flow.poll(key, flow)
    if got["state"] == "pending":
        return answer("pending", got.get("message") or ("" if as_json else _("Microsoft has not confirmed the sign-in "
                                                                              "yet.")), flow["interval"])
    if got["state"] == "error":
        audit_event("entra_app_register_failed", None, f"notifications-{flow['kind']}:{got['error']}"[:200])
        return answer("error", _("Microsoft refused the sign-in: %(error)s", error=got["message"]))
    body = got["body"]
    if flow["kind"] == "register":
        status, message, steps = _finish_register(body["access_token"], flow["options"])
        return answer(status, message, steps=steps)
    if flow["kind"] in ("rotate", "repair"):
        status, message, steps = _finish_app(flow["kind"], body["access_token"], flow["options"])
        return answer(status, message, steps=steps)
    status, message, steps = _finish_connect(body, flow)
    return answer(status, message, steps=steps)


def _months() -> int:
    return int(settings()["notifications"]["email"].get("graph_secret_months") or 24)


def _save_secret(secret: dict):
    error = device_flow.save_secret("notifications", "notifications.email.graph_client_secret",
                                    "notifications.email.graph_secret_expires", secret)
    if error is None:
        m365.forget_tokens()
    return error


def _finish_app(kind: str, token: str, options: dict) -> tuple[str, str, list[dict] | None]:
    """Renovar o reparar: lo hecho, para el modal (``(estado, aviso, pasos)``); la comprobación la añade ``answer``."""
    client = options["app"]
    mail = settings()["notifications"]["email"]
    try:
        if kind == "rotate":
            result = entra_register.rotate_secret(token, client, secret_months=_months())
            result.update(fixed=[_("New client secret created")], warnings=[],
                          steps=[{"key": "secret", "ok": True, "message": _("New client secret created")}])
        else:
            result = entra_register.repair_mail_app(token, client, new_secret=bool(options.get("new_secret")),
                                                    delegated_only=mail["graph_auth"] == "user",
                                                    current_secret=mail.get("graph_client_secret", ""),
                                                    secret_months=_months())
    except entra_register.RegisterError as exc:
        audit_event("entra_app_register_failed", client, f"notifications-{kind}:{exc}"[:200])
        return "error", (_("The secret could not be renewed: %(error)s", error=exc) if kind == "rotate"
                         else _("The application could not be repaired: %(error)s", error=exc)), None
    steps = list(result.get("steps") or [])
    if result.get("client_secret"):
        error = _save_secret(result)
        if error:
            return "error", str(error), None
        steps.append(device_flow.saved_step())
    elif result.get("secret_expires"):
        steps += device_flow.save_expiry("notifications.email.graph_secret_expires", result["secret_expires"])
    device_flow.mark_new_secret("notifications")      # los permisos tardan unos minutos en llegar a los tokens
    m365.forget_tokens()
    audit_event("entra_secret_rotated" if kind == "rotate" else "entra_app_repaired", client,
                ("notifications " + "; ".join(result["fixed"]))[:200])
    if kind == "rotate":
        text = _("New secret saved; it expires on %(date)s. The previous one keeps working until it expires: delete "
                 "it in Entra ID when you no longer need it.", date=format_datetime(result["secret_expires"]))
    elif result["fixed"]:
        text = _("Application repaired: %(list)s.", list="; ".join(result["fixed"]))
    else:
        text = _("The application was already right: nothing to repair.")
    if result["warnings"]:
        text += " " + " ".join(result["warnings"])
    return "complete", text, steps


def _finish_register(token: str, options: dict) -> tuple[str, str, list[dict] | None]:
    name, delegated = options.get("name") or default_app_name(), bool(options.get("delegated_only"))
    try:
        result = entra_register.register_mail_app(token, name=name, delegated_only=delegated,
                                                  secret_months=options.get("secret_months") or _months())
    except entra_register.RegisterError as exc:
        audit_event("entra_app_register_failed", None, f"notifications:{exc}"[:200])
        return "error", _("The application could not be registered: %(error)s", error=exc), None
    # Cada modo, la suya: la de solo iniciar sesión (modo cuenta) no pisa la del modo aplicación, ni al revés
    fields = ({"method": "graph", "graph_auth": "user", "graph_user_tenant": result["tenant_id"],
               "graph_user_client_id": result["client_id"], "graph_user_app_name": name[:120]} if delegated else
              {"method": "graph", "graph_auth": "app", "graph_tenant": result["tenant_id"],
               "graph_client_id": result["client_id"]})
    if not delegated:
        fields.update(graph_client_secret=result["client_secret"], graph_secret_expires=result["secret_expires"])
    if options.get("keep_months"):           # la duración elegida en el primer paso, para los secretos de después
        fields["graph_secret_months"] = options["secret_months"]
    _draft, error = save_partial(lambda: {"notifications": {"email": fields}}, strict=True)
    if error:
        return "error", str(error), None
    device_flow.mark_new_secret("notifications")      # el secreto y el permiso tardan en llegar a los tokens
    m365.forget_tokens()
    audit_event("entra_app_registered", result["client_id"], "notifications delegated" if delegated else "notifications")
    if delegated:
        text = _("Application «%(name)s» registered in Entra ID and saved. Now sign in with the account that sends "
                 "(«Sign in with the account»), turn the channel on and send a test.", name=name)
    else:
        text = _("Application «%(name)s» registered in Entra ID and saved. Write the mailbox it sends as in «Sender "
                 "address», turn the channel on and send a test (a new secret can take a minute to work).", name=name)
    if result["warnings"]:
        text += " " + " ".join(result["warnings"])
    return "complete", text, [*(result.get("steps") or []), device_flow.saved_step()]


def _finish_connect(body: dict, flow: dict) -> tuple[str, str, list[dict] | None]:
    try:
        found = m365.connect(get_db(), runtime().secrets_key, body, flow["client_id"], flow["authority"],
                             g.user["username"])
    except notify.NotifyError as exc:
        return "error", str(exc), None
    _draft, error = save_partial(lambda: {"notifications": {"email": {"method": "graph", "graph_auth": "user"}}},
                                 strict=True)
    if error:
        return "error", str(error), None
    audit_event("mail_account_connected", found["account"] or None, flow["client_id"])
    return "complete", _("Signed in as %(account)s: the notifications are sent as this account. Turn the channel on "
                         "and send a test.", account=found["account"] or "?"), [
        {"key": "account", "ok": True, "message": _("Signed in as %(account)s", account=found["account"] or "?")},
        {"key": "token", "ok": True, "message": _("Its token, saved encrypted")}, device_flow.saved_step()]
