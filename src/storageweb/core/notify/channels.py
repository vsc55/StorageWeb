"""Los canales: correo (SMTP o Microsoft 365, ``m365.py``), Microsoft Teams (un webhook de *Workflows*), Telegram (un
bot: su API, en ``providers/telegram``) y un webhook propio. Sin dependencias.

Cada uno recibe un mensaje ya escrito (:class:`~.render.Message`) y lo entrega o lanza :class:`NotifyError` con
el motivo (lo que se enseña en el Historial). Nada de esto sigue redirecciones ni espera más de :data:`TIMEOUT`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import smtplib
import ssl
import time
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from ...httpclient import HTTPFailure, request
from ...providers import telegram
from ...tls import client_context

CHANNELS = ("email", "teams", "telegram", "webhook")
TIMEOUT = 15.0


class NotifyError(Exception):
    """No se pudo entregar: el texto es el motivo, sin secretos."""


def enabled(cfg: dict, channel: str) -> bool:
    """El canal recibe avisos: encendido y con lo necesario para enviar."""
    section = (cfg.get("notifications") or {}).get(channel) or {}
    return bool(section.get("enabled")) and configured(cfg, channel)


def configured(cfg: dict, channel: str) -> bool:
    """El canal tiene lo necesario para enviar, encendido o no: con eso ya se puede probar antes de encenderlo."""
    section = (cfg.get("notifications") or {}).get(channel) or {}
    if channel == "email":
        if section.get("method") == "graph":
            if section.get("graph_auth") == "user":
                return True             # la cuenta conectada se mira al enviar (está en la base de datos)
            return bool(section.get("graph_tenant") and section.get("graph_client_id")
                        and section.get("graph_client_secret") and section.get("sender"))
        return bool(section.get("host") and section.get("sender"))
    if channel == "telegram":
        return bool(section.get("token") and section.get("chats"))
    return bool(section.get("url"))


# Los canales que llevan avisos personales (a una persona): Teams y el webhook son solo de la administración
PERSONAL_CHANNELS = ("email", "telegram")


def personal_channels(cfg: dict) -> list[str]:
    """Por dónde pueden ir los avisos personales: el correo (encendido) y Telegram (encendido, con su token y con
    los avisos personales activados: a quien haya vinculado su Telegram)."""
    found = ["email"] if enabled(cfg, "email") else []
    bot = (cfg.get("notifications") or {}).get("telegram") or {}
    if bot.get("enabled") and bot.get("token") and bot.get("personal"):
        found.append("telegram")
    return found


def any_enabled(cfg: dict) -> bool:
    return any(enabled(cfg, c) for c in CHANNELS)


# --------------------------------------------------------------------------- correo

def send_email(cfg: dict, to: list[str], subject: str, text: str, html: str) -> str:
    """Envía un correo con texto y HTML a ``to`` (en copia oculta si son varios). Devuelve a quién fue."""
    mail = cfg["notifications"]["email"]
    if not to:
        raise NotifyError("no recipients")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((cfg.get("app_name") or "StorageWeb", mail["sender"]))
    if len(to) == 1:
        msg["To"] = to[0]
    else:
        msg["To"] = formataddr((cfg.get("app_name") or "StorageWeb", mail["sender"]))
        msg["Bcc"] = ", ".join(to)
    msg["Message-ID"] = make_msgid(domain=mail["sender"].rpartition("@")[2] or None)
    msg["Auto-Submitted"] = "auto-generated"        # RFC 3834: que nadie conteste solo (fuera de la oficina)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    context = client_context(mail.get("tls_verify", True))
    try:
        if mail["security"] == "tls":
            client = smtplib.SMTP_SSL(mail["host"], mail["port"], timeout=TIMEOUT, context=context)
        else:
            client = smtplib.SMTP(mail["host"], mail["port"], timeout=TIMEOUT)
        with client:
            if mail["security"] == "starttls":
                client.starttls(context=context)
            if mail.get("username"):
                client.login(mail["username"], mail.get("password") or "")
            refused = client.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise NotifyError(f"SMTP authentication failed ({exc.smtp_code})") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise NotifyError("SMTP refused the recipients: " + ", ".join(exc.recipients)) from exc
    except smtplib.SMTPResponseException as exc:
        raise NotifyError(f"SMTP {exc.smtp_code}: {_text(exc.smtp_error)}") from exc
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        raise NotifyError(f"SMTP {mail['host']}:{mail['port']}: {exc or type(exc).__name__}") from exc
    if refused:
        raise NotifyError("SMTP refused: " + ", ".join(refused))
    return ", ".join(to)


def _text(value) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


# --------------------------------------------------------------------------- HTTP (Teams y webhook)

def _post(url: str, body: bytes, headers: dict, verify: bool = True) -> int:
    """POST de JSON (:mod:`storageweb.httpclient`: sin redirecciones, con tiempo máximo)."""
    try:
        request(url, body=body, headers=headers, verify=verify, timeout=TIMEOUT)
    except HTTPFailure as exc:
        raise NotifyError(str(exc)) from exc
    return 200


def send_telegram(cfg: dict, texts: list[str], *, chats: list[str] | None = None, silent: bool = False,
                  thread: int | None = None) -> str:
    """A cada chat de ``telegram.chats`` (o a ``chats``: el de una persona); ``silent`` y ``thread`` (un tema), como
    :func:`storageweb.providers.telegram.send` (lo de la API de Telegram, en ``providers/telegram``)."""
    bot = cfg["notifications"]["telegram"]
    try:
        return telegram.send(bot["token"], bot["chats"] if chats is None else chats, texts, silent=silent,
                             thread=thread)
    except telegram.TelegramError as exc:
        raise NotifyError(str(exc)) from exc


def send_teams(cfg: dict, card: dict) -> str:
    """Publica una tarjeta adaptativa en el canal de Teams del flujo de *Workflows* (``teams.url``)."""
    url = cfg["notifications"]["teams"]["url"]
    payload = {"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}
    _post(url, json.dumps(payload, ensure_ascii=False).encode("utf-8"), {})
    return "Teams"


def signature(secret: str, timestamp: str, body: bytes) -> str:
    """``sha256=<hex>`` de HMAC-SHA256 sobre ``<timestamp>.<cuerpo>`` (lo que comprueba quien lo recibe)."""
    mac = hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def send_webhook(cfg: dict, payload: dict) -> str:
    """POST del JSON a ``webhook.url``; con ``webhook.secret``, firmado (``X-StorageWeb-Signature``)."""
    hook = cfg["notifications"]["webhook"]
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"X-StorageWeb-Event": payload.get("kind", "notification")}
    if hook.get("secret"):
        stamp = str(int(time.time()))
        headers.update({"X-StorageWeb-Timestamp": stamp, "X-StorageWeb-Signature": signature(hook["secret"], stamp,
                                                                                             body)})
    _post(hook["url"], body, headers, hook.get("tls_verify", True))
    return urllib.request.urlparse(hook["url"]).hostname or "webhook"
