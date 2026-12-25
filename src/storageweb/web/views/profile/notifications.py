"""*Mi perfil → Notificaciones*: qué avisos llegan a cada persona y por qué canal, mandarse una prueba, y vincular su
Telegram (un código de un solo uso que el bot recibe con ``/start``)."""
from __future__ import annotations

import secrets
import time

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for

from ....core import notifications, people
from ....core.audit.details import detail_of
from ....core.notifications import delivery
from ....core.notifications.channels import PERSONAL_CHANNELS, personal_channels
from ....i18n import _
from ....providers import telegram
from ...context import get_db, runtime, settings
from ...guards import audit_event, login_required, wants_json
from .common import bp


@bp.route("/profile/notifications", methods=["POST"])
@login_required
def notifications_save():
    """Los avisos personales que la persona quiere (de los que se ofrecen; lo demás no cambia) y por dónde."""
    cfg = settings()
    offered = notifications.offered(cfg)
    if not offered:
        abort(404)
    # Solo cambian los canales que la página enseña marcables (ofrecidos y con dirección / vinculado); los demás
    # quedan como estaban (sin dirección todavía, o con Telegram apagado por el administrador, no llegan)
    shown = [c for c in personal_channels(cfg) if notifications.reachable(g.user, c)]

    def picked(key: str) -> list[str]:
        kept = [c for c in notifications.channels_of(g.user, key) if c not in shown]
        found = kept + [c for c in shown if request.form.get(f"notify_{key}_{c}") == "on"]
        return [c for c in PERSONAL_CHANNELS if c in found]
    chosen = {**notifications.choices(g.user), **{e.key: picked(e.key) for e in offered}}
    channels = [c for c in notifications.via(g.user) if c not in shown]
    channels += [c for c in shown if request.form.get(f"via_{c}") == "on"]
    notifications.save_choices(get_db(), g.user, chosen, channels)
    # Por canal, los avisos que llegan por él (y los canales encendidos): pares con espacios, que se leen en la
    # tabla de la auditoría y su modal los enseña uno por línea
    by_channel = {c: [k for k, v in sorted(chosen.items()) if c in v] for c in PERSONAL_CHANNELS}
    audit_event("preferences_updated", None, detail_of(channels=channels or "none", **{
        c: keys or "none" for c, keys in by_channel.items()}))
    flash(_("Notifications saved."), "info")
    return redirect(url_for("profile.page", page_key="notifications"))


TEST_EVERY_SECONDS = 15             # segundos entre dos pruebas de la misma persona (no es para llenar su buzón)


@bp.route("/profile/notifications/test", methods=["POST"])
@login_required
def notifications_test():
    """*Enviar una prueba*: un aviso de prueba a la persona por donde le llegan los suyos (lo guardado), sin la
    cola, y dice cómo fue sin recargar la página (JSON para ``form[data-quiet]``)."""
    from ...background import notify_links  # noqa: PLC0415 (background importa las vistas)
    cfg = settings()
    if not notifications.offered(cfg):
        abort(404)
    if time.time() - session.get("notify_test_at", 0) < TEST_EVERY_SECONDS:
        return _answer(_("Wait a few seconds before sending another one."), False)
    session["notify_test_at"] = time.time()
    only = request.form.get("channel") or None          # la prueba de una ficha: solo ese canal
    if only is not None and only not in personal_channels(cfg):
        abort(404)
    try:
        done = delivery.test_personal(get_db(), cfg, g.user, notify_links(current_app, cfg),
                                      encryption_key=runtime().encryption_key, only=only)
    except notifications.NotifyError as exc:
        return _answer(exc.message, False)
    labels = {"email": _("By email"), "telegram": _("By Telegram")}
    for channel, text, ok in done:
        audit_event("notification_tested", "profile", detail_of(
            channel=channel, result="ok" if ok else "failed", error=None if ok else str(text)[:300]))
    # Una línea por canal: adónde fue (por Telegram, «tu Telegram»: el número de su chat no le dice nada) o el motivo
    points = [{"label": labels[c] + ":", "ok": ok,
               "text": (_("your Telegram") if c == "telegram" else text) if ok else text} for c, text, ok in done]
    headline = (_("Test notification sent.") if all(ok for _c, _t, ok in done) else
                _("The test notification could not be sent everywhere."))
    return _answer(headline, any(ok for _c, _t, ok in done), points)


def _answer(message: str, ok: bool, points: list[dict] | None = None):
    """La respuesta de una acción de la página (no se recarga): JSON para ``form[data-quiet]`` (``points``, una línea
    por canal bajo el titular); sin JavaScript, el aviso y vuelta a la sección."""
    if wants_json():
        return jsonify(ok=ok, message=message, points=points or [])
    flash(" ".join([message] + [f"{p['label']} {p['text']}." for p in points or []]), "info" if ok else "error")
    return redirect(url_for("profile.page", page_key="notifications"))


LINK_SECONDS = 600          # el código de «Vincular Telegram» vale diez minutos


LINK_KEY = "telegram_link"


def _bot_token() -> str | None:
    """El token del bot si los avisos personales pueden ir por Telegram; si no, ``None``."""
    cfg = settings()
    return cfg["notifications"]["telegram"]["token"] if "telegram" in personal_channels(cfg) else None


def telegram_pending() -> dict | None:
    """El vínculo que se está haciendo (en la sesión): ``{code, url, until}``; ``None`` si no hay o caducó."""
    found = session.get(LINK_KEY)
    if not found or found.get("user_id") != g.user["id"] or time.time() > found.get("until", 0):
        return None
    return found


@bp.route("/profile/telegram/connect", methods=["POST"])
@login_required
def telegram_connect():
    """Empieza a vincular el Telegram de la persona: un código de un solo uso (diez minutos) y el enlace al bot,
    ``t.me/<bot>?start=<código>``; al pulsar *Iniciar* allí, :func:`telegram_poll` lo encuentra."""
    token = _bot_token()
    if not token:
        abort(404)
    back = url_for("profile.page", page_key="notifications")
    try:
        bot = telegram.me(token)
    except telegram.TelegramError as exc:
        flash(_("Telegram did not answer: %(error)s", error=exc), "error")
        return redirect(back)
    code = secrets.token_urlsafe(16)
    session[LINK_KEY] = {"user_id": g.user["id"], "code": code, "until": time.time() + LINK_SECONDS,
                         "url": telegram.start_link(bot["username"], code), "bot": bot["username"]}
    return redirect(back)


@bp.route("/profile/telegram/poll", methods=["POST"])
@login_required
def telegram_poll():
    """¿Ya pulsó *Iniciar* en el bot? Busca su ``/start <código>`` y, si está, guarda su chat (y el bot se lo
    confirma). JSON para la página (que pregunta sola); sin JavaScript, el botón «Ya lo he pulsado»."""
    token, pending = _bot_token(), telegram_pending()
    back = url_for("profile.page", page_key="notifications")

    def answer(state: str, message: str = "", ok: bool = True):
        if wants_json():
            return jsonify(state=state, message=message)
        if message:
            flash(message, "info" if ok else "error")
        return redirect(back)
    if not token or not pending:
        session.pop(LINK_KEY, None)
        return answer("expired", _("The link expired: start again with «Link Telegram»."), False)
    try:
        found = telegram.start_code(token, pending["code"])
    except telegram.TelegramError as exc:
        return answer("error", _("Telegram did not answer: %(error)s", error=exc), False)
    if not found:
        return answer("pending", "" if wants_json() else _("Telegram has not told yet that you pressed Start: "
                                                           "press it in the bot and try again."))
    session.pop(LINK_KEY, None)
    people.update(get_db(), g.user["id"], telegram_chat_id=found["id"])
    audit_event("telegram_connected", None, detail_of(name=found["name"][:100]))
    try:
        telegram.send(token, [found["id"]], [_("This Telegram is linked to %(app)s (%(user)s): your personal notifications "
                                               "will arrive here.", app=settings()["app_name"],
                                               user=g.user["username"])])
    except telegram.TelegramError:
        pass                                    # vinculado igual: la confirmación es un detalle
    return answer("done", _("Telegram linked: %(name)s.", name=found["name"] or found["id"]))


@bp.route("/profile/telegram/cancel", methods=["POST"])
@login_required
def telegram_cancel():
    session.pop(LINK_KEY, None)
    return redirect(url_for("profile.page", page_key="notifications"))


@bp.route("/profile/telegram/disconnect", methods=["POST"])
@login_required
def telegram_disconnect():
    """Desvincula el Telegram de la persona: sus avisos personales dejan de ir allí."""
    if g.user["telegram_chat_id"]:
        people.update(get_db(), g.user["id"], telegram_chat_id=None)
        audit_event("telegram_disconnected")
        flash(_("Telegram unlinked: your personal notifications no longer go there."), "info")
    return redirect(url_for("profile.page", page_key="notifications"))
