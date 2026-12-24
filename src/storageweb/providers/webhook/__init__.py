"""Un webhook propio: un POST de JSON a la dirección que diga la administración (un SIEM, un bot, un script…).

* :func:`post` envía el JSON con ``X-StorageWeb-Event`` y, con un secreto, firmado: ``X-StorageWeb-Timestamp`` y
  ``X-StorageWeb-Signature`` = :func:`signature` (HMAC-SHA256 sobre ``<timestamp>.<cuerpo>``, lo que comprueba quien
  lo recibe; la guía, en *Administración → Sistema → Notificaciones*). Si no se pudo, :class:`WebhookError`.

Lo usan las notificaciones (``core/notifications/channels.py``, canal *Webhook*). HTTP con :mod:`storageweb.httpclient`
(sin redirecciones, con tiempo máximo).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.parse

from ...httpclient import HTTPFailure, request

TIMEOUT = 15.0


class WebhookError(Exception):
    """El destino no lo aceptó o no contestó: el texto es el motivo, sin el secreto."""


def signature(secret: str, timestamp: str, body: bytes) -> str:
    """``sha256=<hex>`` de HMAC-SHA256 sobre ``<timestamp>.<cuerpo>`` (lo que comprueba quien lo recibe)."""
    mac = hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def post(url: str, payload: dict, *, event: str, secret: str = "", verify: bool = True) -> str:
    """POST de ``payload`` a ``url``; con ``secret``, firmado. Devuelve el servidor (a dónde fue, para el
    historial)."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"X-StorageWeb-Event": event}
    if secret:
        stamp = str(int(time.time()))
        headers.update({"X-StorageWeb-Timestamp": stamp, "X-StorageWeb-Signature": signature(secret, stamp, body)})
    try:
        request(url, body=body, headers=headers, verify=verify, timeout=TIMEOUT,
                answer_needed=False)            # su respuesta no se usa: un 2xx, aunque sea enorme, es entregado
    except HTTPFailure as exc:
        raise WebhookError(str(exc)) from exc
    return urllib.parse.urlsplit(url).hostname or "webhook"
