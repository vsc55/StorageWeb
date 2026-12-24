"""Microsoft Teams: un canal recibe tarjetas por un flujo de *Workflows* («Publicar en un canal cuando se recibe una
solicitud de webhook»).

* :func:`post` publica una tarjeta adaptativa (``AdaptiveCard``, la escribe ``core/notifications/render``) en la dirección
  del flujo; si no se pudo, :class:`TeamsError` con lo que dijo.

Lo usan las notificaciones (``core/notifications/channels.py``, canal *Teams*). HTTP con :mod:`storageweb.httpclient` (sin
redirecciones, con tiempo máximo).
"""
from __future__ import annotations

import json

from ...httpclient import HTTPFailure, request

TIMEOUT = 15.0
CARD = "application/vnd.microsoft.card.adaptive"


class TeamsError(Exception):
    """Teams (el flujo) no lo aceptó o no contestó: el texto es el motivo."""


def payload(card: dict) -> dict:
    """Lo que espera el flujo: un mensaje con la tarjeta como adjunto."""
    return {"type": "message", "attachments": [{"contentType": CARD, "contentUrl": None, "content": card}]}


def post(url: str, card: dict) -> str:
    """Publica ``card`` en el canal del flujo de ``url``. Devuelve ``"Teams"`` (a dónde fue, para el historial)."""
    try:
        request(url, body=json.dumps(payload(card), ensure_ascii=False).encode("utf-8"), timeout=TIMEOUT,
                answer_needed=False)            # su respuesta no se usa: un 2xx, aunque sea enorme, es entregado
    except HTTPFailure as exc:
        raise TeamsError(str(exc)) from exc
    return "Teams"
