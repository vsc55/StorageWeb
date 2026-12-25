"""Los canales: correo (SMTP, ``providers/smtp``, o Microsoft 365, ``m365.py``), Microsoft Teams (un flujo de
*Workflows*, ``providers/msteams``), Telegram (un bot, ``providers/telegram``) y un webhook propio
(``providers/webhook``).

Aquí solo se decide qué canal está listo y se pasa a su proveedor lo que dicen los ajustes; lo que habla con cada
servicio está en el suyo. Cada uno recibe un mensaje ya escrito (:class:`~.render.Message`) y lo entrega o lanza
:class:`NotifyError` con el motivo (lo que se enseña en el Historial).
"""
from __future__ import annotations

from ...providers import msteams, smtp, telegram, webhook
from ...settings import credentials
from ...settings.defaults import NOTIFY_CHANNELS
from ...settings.errors import UserError


class NotifyError(UserError):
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
            return bool(section.get("graph_tenant_id") and section.get("graph_client_id")
                        and (section.get("graph_client_secret") or section.get("graph_credential"))
                        and section.get("sender"))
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
    if bot.get("enabled") and bot.get("token") and bot.get("personal_enabled"):
        found.append("telegram")
    return found


def any_enabled(cfg: dict) -> bool:
    return any(enabled(cfg, c) for c in NOTIFY_CHANNELS)


# --------------------------------------------------------------------------- correo

def send_email(cfg: dict, to: list[str], subject: str, text: str, html: str) -> str:
    """Envía un correo con texto y HTML a ``to`` (en copia oculta si son varios) por el SMTP de los ajustes
    (:func:`storageweb.providers.smtp.send`). Devuelve a quién fue."""
    try:
        server = credentials.with_login(cfg, cfg["notifications"]["email"], "credential", "username", "password")
        return smtp.send(server, cfg.get("app_name") or "StorageWeb", to, subject, text, html)
    except smtp.SMTPError as exc:
        raise NotifyError(str(exc)) from exc


# --------------------------------------------------------------------------- Teams, Telegram y el webhook

def send_teams(cfg: dict, card: dict) -> str:
    """Publica una tarjeta adaptativa en el canal de Teams del flujo de *Workflows* (``teams.url``)."""
    try:
        return msteams.post(cfg["notifications"]["teams"]["url"], card)
    except msteams.TeamsError as exc:
        raise NotifyError(str(exc)) from exc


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


def send_webhook(cfg: dict, payload: dict) -> str:
    """POST del JSON a ``webhook.url``; con ``webhook.secret``, firmado (``X-StorageWeb-Signature``,
    :func:`storageweb.providers.webhook.signature`)."""
    hook = cfg["notifications"]["webhook"]
    try:
        return webhook.post(hook["url"], payload, kind=payload.get("kind", "notification"),
                            secret=hook.get("secret") or "", verify=hook.get("tls_verify", True))
    except webhook.WebhookError as exc:
        raise NotifyError(str(exc)) from exc
