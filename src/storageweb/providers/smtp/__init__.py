"""Correo por SMTP: un servidor de correo propio (o el de un servicio), con ``smtplib``.

* :func:`send` escribe el mensaje (texto y HTML, en copia oculta si son varios, ``Auto-Submitted``) y lo entrega;
  si no se pudo, :class:`SMTPError` con el motivo, sin contraseñas.

Lo usan las notificaciones (``core/notifications/channels.py``, canal *Correo*, método SMTP); el correo por Microsoft 365 es
otro proveedor (``providers/entraid/mail.py``). SMTP no es HTTP: por eso no pasa por :mod:`storageweb.httpclient`,
pero el TLS es el de siempre (:func:`storageweb.tls.client_context`). Las pruebas sustituyen ``smtplib.SMTP`` de
este módulo.
"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from ...tls import client_context

TIMEOUT = 15.0
SECURITY = ("tls", "starttls", "none")      # TLS desde el principio, STARTTLS o sin cifrar


class SMTPError(Exception):
    """El servidor no lo aceptó o no contestó: el texto es el motivo, sin secretos."""


def message(sender: str, name: str, to: list[str], subject: str, text: str, html: str) -> EmailMessage:
    """El correo: ``From`` con ``name``; a uno, ``To``; a varios, en copia oculta (y ``To`` el remitente)."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((name, sender))
    if len(to) == 1:
        msg["To"] = to[0]
    else:
        msg["To"] = formataddr((name, sender))
        msg["Bcc"] = ", ".join(to)
    msg["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2] or None)
    msg["Auto-Submitted"] = "auto-generated"        # RFC 3834: que nadie conteste solo (fuera de la oficina)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return msg


def send(server: dict, name: str, to: list[str], subject: str, text: str, html: str) -> str:
    """Envía un correo con texto y HTML a ``to`` por ``server`` (``host``, ``port``, ``security``, ``username``,
    ``password``, ``tls_verify``, ``sender``: la sección ``notifications.email``). Devuelve a quién fue."""
    if not to:
        raise SMTPError("no recipients")
    msg = message(server["sender"], name, to, subject, text, html)
    host, port = server["host"], server["port"]
    context = client_context(server.get("tls_verify", True))
    try:
        if server["security"] == "tls":
            client = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)
        else:
            client = smtplib.SMTP(host, port, timeout=TIMEOUT)
        with client:
            if server["security"] == "starttls":
                client.starttls(context=context)
            if server.get("username"):
                client.login(server["username"], server.get("password") or "")
            refused = client.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise SMTPError(f"SMTP authentication failed ({exc.smtp_code})") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise SMTPError("SMTP refused the recipients: " + ", ".join(exc.recipients)) from exc
    except smtplib.SMTPResponseException as exc:
        raise SMTPError(f"SMTP {exc.smtp_code}: {_text(exc.smtp_error)}") from exc
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        raise SMTPError(f"SMTP {host}:{port}: {exc or type(exc).__name__}") from exc
    if refused:
        raise SMTPError("SMTP refused: " + ", ".join(refused))
    return ", ".join(to)


def check_login(server: dict) -> None:
    """Entra en el servidor (cifrado como diga ``security``) y sale, sin enviar nada: para probar un usuario y su
    contraseña (*Seguridad → Credenciales*). :class:`SMTPError` si no puede."""
    host, port = server["host"], server["port"]
    context = client_context(server.get("tls_verify", True))
    try:
        if server["security"] == "tls":
            client = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=context)
        else:
            client = smtplib.SMTP(host, port, timeout=TIMEOUT)
        with client:
            if server["security"] == "starttls":
                client.starttls(context=context)
            if server.get("username"):
                client.login(server["username"], server.get("password") or "")
    except smtplib.SMTPAuthenticationError as exc:
        raise SMTPError(f"SMTP authentication failed ({exc.smtp_code})") from exc
    except smtplib.SMTPResponseException as exc:
        raise SMTPError(f"SMTP {exc.smtp_code}: {_text(exc.smtp_error)}") from exc
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        raise SMTPError(f"SMTP {host}:{port}: {exc or type(exc).__name__}") from exc


def _text(value) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
