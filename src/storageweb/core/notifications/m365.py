"""Correo por Microsoft 365 con Microsoft Graph (``sendMail``), sin SMTP: lo que Microsoft recomienda ahora que retira
la autenticación básica de SMTP. Dos formas (``notifications.email.graph_auth``):

- ``app``: una aplicación de Entra ID con ``Mail.Send`` **de aplicación** y su secreto envía como el buzón
  ``notifications.email.sender`` (``/users/<buzón>/sendMail``). El token es el de la aplicación que usa también el
  directorio del inicio de sesión (``providers/entraid/directory.app_token``, con su caché). La crea *Registrar la
  aplicación en Entra ID* (``providers/entraid/register.register_mail_app``) o se escribe a mano.
- ``user``: alguien **inicia sesión con la cuenta** que envía (código de dispositivo, ``Mail.Send`` delegado y
  ``offline_access``) y StorageWeb guarda su *refresh token* cifrado (tabla ``state`` → :data:`ACCOUNT_KEY`) y envía
  como ella (``/me/sendMail``). Con el cliente de la aplicación configurada o, sin ella, el cliente público de
  Microsoft Graph (el mismo del registro en un clic).

Lo de hablar con Microsoft (enviar, renovar el token, el cliente del código de dispositivo, la comprobación de la
aplicación) es del proveedor de Entra ID (``providers/entraid/mail``). Aquí, lo de las notificaciones: la cuenta
conectada (guardada y cifrada), la caché de sus tokens, lo que dicen los ajustes y los errores como
:class:`~storageweb.core.notifications.channels.NotifyError`.
"""
from __future__ import annotations

import threading
import time

from ...clock import days_until, now_iso
from ...db.types import Connection
from ...db.connection import write_lock
from .. import state
from .. import people
from ...i18n import _, format_datetime
from ...providers.entraid import mail as graph_mail
from ...providers.entraid.check import _result
from ...providers.entraid.oauth2 import unverified_claims
from ...settings import credentials, secretbox
from ...settings.secretbox import MAIL_ACCOUNT_KEY as ACCOUNT_KEY
from .channels import NotifyError

TIMEOUT = graph_mail.TIMEOUT
SECRET_WARN_DAYS = 30       # sin notifications.email.graph_secret_warn_days (el de serie)


def warn_days(mail: dict) -> int:
    """Cuántos días antes de que caduque el secreto se avisa (``graph_secret_warn_days``)."""
    return int(mail.get("graph_secret_warn_days") or SECRET_WARN_DAYS)
_tokens: dict[tuple, tuple[str, float]] = {}  # los de la cuenta conectada: (tenant_id, client_id, connected_at) → (token, caduca)
_lock = threading.Lock()


def app_cfg(mail: dict) -> dict:
    """Los datos de la aplicación del correo como los de Entra ID (``tenant_id``, ``client_id``…): así valen las mismas
    funciones (el token de aplicación, la comprobación)."""
    return {"tenant_id": mail.get("graph_tenant_id", ""), "client_id": mail.get("graph_client_id", ""),
            "client_secret": mail.get("graph_client_secret", ""), "timeout_seconds": TIMEOUT}


def clear_cache() -> None:
    with _lock:
        _tokens.clear()


# --------------------------------------------------------------------------- cuenta conectada (delegado)

def device_client(mail: dict) -> tuple[str, str]:
    """El cliente y la autoridad con que se inicia sesión con la cuenta: la aplicación propia del modo cuenta (si la
    hay: ``graph_user_client_id``, no la del modo aplicación) en su tenant; si no, el cliente público de Microsoft
    Graph en cualquier organización."""
    return graph_mail.device_client(mail.get("graph_user_client_id") or "", mail.get("graph_user_tenant_id") or "")


def account(conn: Connection) -> dict | None:
    """La cuenta conectada (sin el token): ``{account, name, tenant_id, client_id, connected_at, connected_by}``, o ``None``."""
    stored = state.get(conn, ACCOUNT_KEY)
    if not stored or not stored.get("refresh_token"):
        return None
    return {k: v for k, v in stored.items() if k != "refresh_token"}


def connect(conn: Connection, encryption_key: bytes | None, token_body: dict, client_id: str, authority: str, by: str) -> dict:
    """Guarda la cuenta que acaba de iniciar sesión (lo que devolvió el código de dispositivo)."""
    if not token_body.get("refresh_token"):
        raise NotifyError("Microsoft did not return a refresh token (offline_access)")
    claims = unverified_claims(token_body.get("id_token") or token_body.get("access_token") or "")
    stored = {"refresh_token": _seal(encryption_key, token_body["refresh_token"]),
              "account": claims.get("preferred_username") or claims.get("upn") or claims.get("email") or "",
              "name": claims.get("name") or "", "tenant_id": claims.get("tid") or "", "client_id": client_id,
              "authority": authority, "connected_at": now_iso(), "connected_by": by, "connected_by_id": people.id_of(conn, by)}
    state.put(conn, ACCOUNT_KEY, stored, by)
    clear_cache()
    return {k: v for k, v in stored.items() if k != "refresh_token"}


def disconnect(conn: Connection, by: str) -> None:
    state.put(conn, ACCOUNT_KEY, {}, by)
    clear_cache()


def _seal(encryption_key: bytes | None, value: str) -> str:
    return secretbox.encrypt(encryption_key, value) if encryption_key else value


def user_token(conn: Connection, encryption_key: bytes | None) -> str:
    """Un token de la cuenta conectada; Microsoft va renovando el *refresh token* y el nuevo se guarda (cifrado)."""
    stored = state.get(conn, ACCOUNT_KEY) or {}
    if not stored.get("refresh_token"):
        raise NotifyError("no account signed in: use «Sign in with the account»")
    cache = (stored.get("tenant_id"), stored.get("client_id"), stored.get("connected_at"))
    with _lock:
        found = _tokens.get(cache)
    if found and found[1] > time.time() + 60:
        return found[0]
    try:
        refresh = secretbox.decrypt(encryption_key, stored["refresh_token"])
    except secretbox.SecretError as exc:
        raise NotifyError(exc.message) from exc
    try:
        data = graph_mail.refresh(stored.get("authority") or "", stored.get("client_id") or "", refresh)
    except graph_mail.MailError as exc:
        raise NotifyError(str(exc)) from exc
    if data.get("refresh_token") and data["refresh_token"] != refresh:
        with write_lock(conn, "m365"):
            now = state.get(conn, ACCOUNT_KEY) or {}
            if now.get("connected_at") == stored.get("connected_at"):       # nadie ha puesto otra cuenta mientras tanto
                state.put(conn, ACCOUNT_KEY, {**now, "refresh_token": _seal(encryption_key, data["refresh_token"])},
                          "system")
    with _lock:
        _tokens[cache] = (data["access_token"], time.time() + int(data.get("expires_in") or 3600))
    return data["access_token"]


# --------------------------------------------------------------------------- enviar

def send(conn: Connection, encryption_key: bytes | None, cfg: dict, to: list[str], subject: str, html: str) -> str:
    """Envía el correo por Graph como el buzón (aplicación) o como la cuenta conectada. Devuelve a quién fue."""
    mail = credentials.with_secret(cfg, cfg["notifications"]["email"], "graph_credential", "graph_client_secret")
    if not to:
        raise NotifyError("no recipients")
    try:
        if mail.get("graph_auth") == "user":
            graph_mail.send(user_token(conn, encryption_key), to, subject, html)
        else:
            graph_mail.send(graph_mail.app_token(app_cfg(mail)), to, subject, html, sender=mail["sender"])
    except graph_mail.MailError as exc:
        raise NotifyError(str(exc)) from exc
    return ", ".join(to)


# --------------------------------------------------------------------------- comprobar (con la de Entra ID)

def secret_days(mail: dict) -> int | None:
    """Días que le quedan al secreto de la aplicación (negativos: caducó), o ``None`` si no se sabe."""
    return days_until(mail.get("graph_secret_expires_at"))


def check(conn: Connection, encryption_key: bytes | None, cfg: dict, secret_is_new: bool = False) -> list[dict]:
    """Comprueba Microsoft 365 sin enviar nada: ``[{key, ok (True/False/None), message, fixable?, pending?}]``, con
    las mismas piezas que la prueba de la tarjeta de Entra ID. Lo que arregla *Reparar la aplicación* lleva
    ``fixable``."""
    mail = credentials.with_secret(cfg, cfg["notifications"]["email"], "graph_credential", "graph_client_secret")
    if mail.get("graph_auth") == "user":
        return _check_user(conn, encryption_key, mail)
    return _check_app(mail, secret_is_new)


def _check_app(mail: dict, secret_is_new: bool) -> list[dict]:
    """Comprueba el envío con la aplicación (modo ``app``) sin mandar nada: que está, sus permisos, el buzón y cuándo
    caduca el secreto. Una fila por comprobación. ``secret_is_new``: está recién creado y puede tardar en valer."""
    tenant, client = mail.get("graph_tenant_id"), mail.get("graph_client_id")
    if not (tenant and client):
        return [_result("client", False, _("Write the tenant and the client, or use «Register the application in "
                                           "Entra ID»."))]
    results, done = graph_mail.app_checks(app_cfg(mail), secret_is_new)
    if done:
        return results
    if not mail.get("sender"):
        results.append(_result("sender", False, _("Write the mailbox it sends as in «Sender address».")))
    else:
        results.append({**_result("sender", None, _("It sends as %(sender)s: the test notification checks that the "
                                                    "mailbox exists and that the application may use it.",
                                                    sender=mail["sender"])), "info": True})
    days = secret_days(mail)
    if days is None:
        results.append({**_result("expiry", None, _("The expiry date of the secret is not known: write it, or renew "
                                                     "the secret from here, to be warned in time.")), "info": True})
    elif days < 0:
        results.append({**_result("expiry", False, _("The client secret expired on %(date)s.",
                                                     date=format_datetime(mail["graph_secret_expires_at"]))),
                        "fixable": True})
    else:
        results.append(_result("expiry", True if days > warn_days(mail) else None,
                               _("The client secret expires on %(date)s.",
                                 date=format_datetime(mail["graph_secret_expires_at"]))))
    return results


def _check_user(conn: Connection, encryption_key: bytes | None, mail: dict) -> list[dict]:
    """Comprueba el envío con la cuenta (modo ``user``): que se ha iniciado sesión, que Microsoft renueva el token y
    que este deja enviar. Pide uno de verdad, sin mirar el que hubiera en memoria. Una fila por comprobación."""
    found = account(conn)
    if not found:
        return [_result("account", False, _("No account signed in: use «Sign in with the account»."))]
    results = [_result("account", True, _("Signed in as %(account)s on %(when)s.", account=found.get("account") or "?",
                                          when=format_datetime(found.get("at"))))]
    clear_cache()                 # que pida uno de verdad
    try:
        token = user_token(conn, encryption_key)
    except NotifyError as exc:
        results.append(_result("token", False, _("Microsoft did not renew the token: %(error)s. Sign in with the "
                                                 "account again.", error=exc)))
        return results
    results.append(_result("token", True, _("Microsoft renews the token of the account.")))
    if graph_mail.can_send(token):
        results.append(_result("mail_send", True, _("The account let StorageWeb send email as it (Mail.Send).")))
    else:
        results.append(_result("mail_send", False, _("The token does not allow sending email (Mail.Send): sign in "
                                                     "with the account again and accept.")))
    if graph_mail.is_public_client(found.get("client_id")):
        results.append({**_result("client", None, _("Signed in with the public client of Microsoft Graph.")),
                        "info": True})
    else:
        results.append({**_result("client", None, _("Signed in with the application %(client)s.",
                                                    client=found.get("client_id"))), "info": True})
    if mail.get("graph_user_client_id") and found.get("client_id") != mail["graph_user_client_id"]:
        results.append(_result("client_changed", False, _("The account signed in with another application than the "
                                                          "one configured now: sign in again.")))
    return results
