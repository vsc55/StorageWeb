"""El correo de prueba: con la bandeja encendida, las notificaciones (correo, Teams, Telegram, webhook, Microsoft 365)
se guardan en vez de enviarse, y el panel enseña cómo quedarían (``/_dev/outbox``).
"""
from __future__ import annotations

import time
import urllib.parse

from flask import abort, current_app, jsonify, request

from .common import _ids, _installed, _lock, _outbox, _state, bp


def _outbox_add(channel: str, **message) -> str:
    """Guarda el mensaje en el correo de prueba. Devuelve lo que diría el envío de verdad (a quién iba) y que no se
    envió: «Notificación de prueba enviada a ana@example.com (desarrollo: …)»."""
    entry = {"id": next(_ids), "at": time.strftime("%H:%M:%S"), "channel": channel, **message}
    with _lock:
        _outbox.append(entry)
    to = ", ".join(str(t) for t in message.get("to") or [])
    return f"{to} (desarrollo: no se envió; en el panel, #{entry['id']})".lstrip()


def _capturing(channel: str, original, shown_of):
    """Envuelve el envío de un canal: con el correo de prueba encendido, guarda lo que se enviaría (``shown_of`` saca de
    los argumentos lo que se enseña) y no envía nada."""
    def send(*args, **kwargs):
        if not _state["capture"]:
            return original(*args, **kwargs)
        return _outbox_add(channel, **shown_of(*args, **kwargs))
    return send


def _install_outbox() -> None:
    """Cambia las funciones que envían por otras que guardan lo que se iba a mandar. Solo en desarrollo; las de
    verdad quedan en ``_installed`` para poder volver a ponerlas."""
    from ...core.notifications import channels, m365  # noqa: PLC0415
    patches = {
        (channels, "send_email"): lambda cfg, to, subject, text, html: {"to": list(to), "subject": subject,
                                                                         "text": text, "html": html},
        (m365, "send"): lambda conn, key, cfg, to, subject, html: {"to": list(to), "subject": subject, "html": html,
                                                                   "via": "Microsoft 365"},
        (channels, "send_teams"): lambda cfg, card: {"to": ["Teams"], "card": card},
        (channels, "send_telegram"): lambda cfg, texts, chats=None, silent=False, thread=None: {
            "to": list(chats or cfg["notifications"]["telegram"]["chats"]), "texts": list(texts), "silent": silent,
            "thread": thread},
        (channels, "send_webhook"): lambda cfg, payload: {
            "to": [urllib.parse.urlsplit(cfg["notifications"]["webhook"]["url"]).hostname or "webhook"],
            "payload": payload},
    }
    for (module, name), keep in patches.items():
        original = getattr(module, name)
        _installed.setdefault("patches", []).append((module, name, original))
        setattr(module, name, _capturing(name.replace("send_", "") if module is channels else "m365", original, keep))


@bp.get("/_dev/outbox")
def outbox():
    """Lo que se habría enviado (sin el HTML: ese, en ``/_dev/outbox/<id>``)."""
    with _lock:
        found = [{k: v for k, v in m.items() if k != "html"} | {"has_html": bool(m.get("html"))} for m in _outbox]
    return jsonify(capture=_state["capture"], messages=found)


@bp.get("/_dev/outbox/<int:entry_id>")
def outbox_html(entry_id: int):
    """El correo como se vería: su HTML, con una CSP propia (los correos llevan estilos en línea)."""
    with _lock:
        found = next((m for m in _outbox if m["id"] == entry_id), None)
    if found is None or not found.get("html"):
        abort(404)
    response = current_app.response_class(found["html"], mimetype="text/html")
    response.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; img-src data: https:; "
                                                   "frame-ancestors 'self'")
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response


@bp.post("/_dev/outbox/capture")
def outbox_capture():
    _state["capture"] = bool((request.get_json(silent=True) or {}).get("on"))
    return jsonify(capture=_state["capture"])


@bp.post("/_dev/outbox/clear")
def outbox_clear():
    with _lock:
        _outbox.clear()
    return jsonify(ok=True)
