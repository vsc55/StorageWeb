"""*Sistema → Notificaciones*, el canal de Telegram: *Probar la conexión* sin enviar nada (``getMe``, ``getChat``,
``getChatMember``; se guarda en ``session['telegram_check']`` y se esconde), las sugerencias de chats y *Buscar
chats* (los que han escrito al bot). Lo que habla con Telegram está en ``providers/telegram``.
"""
from __future__ import annotations

from flask import jsonify, request, session

from ....clock import now_iso
from ....core.audit.details import detail_of
from ....i18n import _
from ....providers import telegram
from ....providers.entraid import check as entraid_check
from ....text import fold
from ...context import settings
from ...guards import admin_required, audit_event
from . import bp
from .common import action_done


@bp.route("/notifications/telegram/test", methods=["POST"])
@admin_required
def notifications_telegram_test():
    """*Probar conexión*, sin enviar nada: el bot y si puede escribir en cada chat (``providers/telegram``)."""
    bot = settings()["notifications"]["telegram"]
    if not bot["token"]:
        return action_done("notifications", "notify-telegram", _("Save the token of the bot first."), False)
    results = telegram.check(bot["token"], bot["chats"])
    session["telegram_check"] = {"results": results, "at": now_iso()}
    ok = entraid_check.summary(results)
    audit_event("notification_tested", "telegram", detail_of(kind="connection", result="ok" if ok else "failed", error="; ".join(
        str(r["message"]) for r in results if r["ok"] is False)[:280]))
    return action_done("notifications", "notify-telegram", checks=results)


@bp.route("/notifications/telegram/test/hide", methods=["POST"])
@admin_required
def notifications_telegram_test_hide():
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
    return jsonify(items=[{"value": c["id"], "label": c["name"] or c["id"], "source": telegram.kind_label(c["kind"])}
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
