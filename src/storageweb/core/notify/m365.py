"""Correo por Microsoft 365 con Microsoft Graph (``sendMail``), sin SMTP: lo que Microsoft recomienda ahora que retira
la autenticación básica de SMTP. Dos formas (``notifications.email.graph_auth``):

- ``app``: una aplicación de Entra ID con ``Mail.Send`` **de aplicación** y su secreto envía como el buzón
  ``notifications.email.sender`` (``/users/<buzón>/sendMail``). El token es el de la aplicación que usa también el
  directorio del inicio de sesión (``providers/entra/directory.app_token``, con su caché). La crea *Registrar la
  aplicación en Entra ID* (``providers/entra/register.register_mail_app``) o se escribe a mano.
- ``user``: alguien **inicia sesión con la cuenta** que envía (código de dispositivo, ``Mail.Send`` delegado y
  ``offline_access``) y StorageWeb guarda su *refresh token* cifrado (``settings`` → :data:`ACCOUNT_KEY`) y envía
  como ella (``/me/sendMail``). Con el cliente de la aplicación configurada o, sin ella, el cliente público de
  Microsoft Graph (el mismo del registro en un clic).

Lo de hablar con Microsoft es lo de Entra ID (``providers/entra``): las peticiones (``register._request``), los
mensajes de error (``register._message``) y la comprobación (``check.metadata_result``/``secret_result``). Aquí solo
lo propio del correo.
"""
from __future__ import annotations

import threading
import time
import urllib.parse
from datetime import datetime, timezone
from sqlite3 import Connection

from ...clock import now_iso
from ...db.repositories import settings as settings_repo
from ...i18n import _, format_datetime
from ...providers.base import SSOError
from ...providers.entra import oauth2
from ...providers.entra.check import _app_roles, _result, applying_result, metadata_result, secret_result
from ...providers.entra.common import MS_LOGIN, app_token_request
from ...providers.entra.directory import app_token as entra_app_token
from ...providers.entra.register import DEVICE_AUTHORITY, DEVICE_CLIENT_ID, GRAPH, RegisterError, _message, _request
from ...settings import secretbox
from ...settings.secretbox import MAIL_ACCOUNT_KEY as ACCOUNT_KEY
from .channels import NotifyError

USER_SCOPES = "https://graph.microsoft.com/Mail.Send offline_access openid profile"
TIMEOUT = 20.0
SECRET_WARN_DAYS = 30       # sin notifications.email.graph_secret_warn_days (el de serie)


def warn_days(mail: dict) -> int:
    """Cuántos días antes de que caduque el secreto se avisa (``graph_secret_warn_days``)."""
    return int(mail.get("graph_secret_warn_days") or SECRET_WARN_DAYS)
_tokens: dict[tuple, tuple[str, float]] = {}        # los de la cuenta conectada: (tenant, cliente, desde) → (token, caduca)
_lock = threading.Lock()


def _call(method: str, url: str, **kwargs) -> tuple[int, dict]:
    """``register._request`` con el error de las notificaciones (sin red, Microsoft caído…)."""
    try:
        return _request(method, url, timeout=TIMEOUT, **kwargs)
    except RegisterError as exc:
        raise NotifyError(str(exc)) from exc


def app_cfg(mail: dict) -> dict:
    """Los datos de la aplicación del correo como los de Entra ID (``tenant_id``, ``client_id``…): así valen las mismas
    funciones (el token de aplicación, la comprobación)."""
    return {"tenant_id": mail.get("graph_tenant", ""), "client_id": mail.get("graph_client_id", ""),
            "client_secret": mail.get("graph_client_secret", ""), "timeout_seconds": TIMEOUT}


def forget_tokens() -> None:
    with _lock:
        _tokens.clear()


# --------------------------------------------------------------------------- cuenta conectada (delegado)

def device_client(mail: dict) -> tuple[str, str]:
    """El cliente y la autoridad con que se inicia sesión con la cuenta: la aplicación propia del modo cuenta (si la
    hay: ``graph_user_client_id``, no la del modo aplicación) en su tenant; si no, el cliente público de Microsoft
    Graph en cualquier organización."""
    if mail.get("graph_user_client_id"):
        return mail["graph_user_client_id"], \
            f"{MS_LOGIN}/{mail.get('graph_user_tenant') or 'organizations'}/oauth2/v2.0"
    return DEVICE_CLIENT_ID, DEVICE_AUTHORITY


def account(conn: Connection) -> dict | None:
    """La cuenta conectada (sin el token): ``{account, name, tenant, client_id, at, by}``, o ``None``."""
    stored = settings_repo.get(conn, ACCOUNT_KEY)
    if not stored or not stored.get("refresh_token"):
        return None
    return {k: v for k, v in stored.items() if k != "refresh_token"}


def _claims(token: str) -> dict:
    try:
        return oauth2.decode_jwt_claims(token)
    except SSOError:
        return {}


def connect(conn: Connection, key: bytes | None, token_body: dict, client_id: str, authority: str, by: str) -> dict:
    """Guarda la cuenta que acaba de iniciar sesión (lo que devolvió el código de dispositivo)."""
    if not token_body.get("refresh_token"):
        raise NotifyError("Microsoft did not return a refresh token (offline_access)")
    claims = _claims(token_body.get("id_token") or token_body.get("access_token") or "")
    stored = {"refresh_token": _seal(key, token_body["refresh_token"]),
              "account": claims.get("preferred_username") or claims.get("upn") or claims.get("email") or "",
              "name": claims.get("name") or "", "tenant": claims.get("tid") or "", "client_id": client_id,
              "authority": authority, "at": now_iso(), "by": by}
    settings_repo.put(conn, ACCOUNT_KEY, stored, by)
    forget_tokens()
    return {k: v for k, v in stored.items() if k != "refresh_token"}


def disconnect(conn: Connection, by: str) -> None:
    settings_repo.put(conn, ACCOUNT_KEY, {}, by)
    forget_tokens()


def _seal(key: bytes | None, value: str) -> str:
    return secretbox.encrypt(key, value) if key else value


def user_token(conn: Connection, key: bytes | None) -> str:
    """Un token de la cuenta conectada; Microsoft va renovando el *refresh token* y el nuevo se guarda (cifrado)."""
    stored = settings_repo.get(conn, ACCOUNT_KEY) or {}
    if not stored.get("refresh_token"):
        raise NotifyError("no account signed in: use «Sign in with the account»")
    cache = (stored.get("tenant"), stored.get("client_id"), stored.get("at"))
    with _lock:
        found = _tokens.get(cache)
    if found and found[1] > time.time() + 60:
        return found[0]
    try:
        refresh = secretbox.decrypt(key, stored["refresh_token"])
    except secretbox.SecretError as exc:
        raise NotifyError(str(exc)) from exc
    status, data = _call("POST", f"{stored.get('authority') or DEVICE_AUTHORITY}/token", form={
        "grant_type": "refresh_token", "client_id": stored.get("client_id") or DEVICE_CLIENT_ID,
        "refresh_token": refresh, "scope": USER_SCOPES})
    if status != 200 or "access_token" not in data:
        raise NotifyError(f"Entra ID: {_message(data) or f'HTTP {status}'} (sign in with the account again)")
    if data.get("refresh_token") and data["refresh_token"] != refresh:
        settings_repo.put(conn, ACCOUNT_KEY, {**stored, "refresh_token": _seal(key, data["refresh_token"])}, "system")
    with _lock:
        _tokens[cache] = (data["access_token"], time.time() + int(data.get("expires_in") or 3600))
    return data["access_token"]


# --------------------------------------------------------------------------- enviar

def send(conn: Connection, key: bytes | None, cfg: dict, to: list[str], subject: str, html: str) -> str:
    """Envía el correo por Graph como el buzón (aplicación) o como la cuenta conectada. Devuelve a quién fue."""
    mail = cfg["notifications"]["email"]
    if not to:
        raise NotifyError("no recipients")
    people = [{"emailAddress": {"address": a}} for a in to]
    message = {"subject": subject, "body": {"contentType": "HTML", "content": html},
               ("toRecipients" if len(to) == 1 else "bccRecipients"): people}
    if mail.get("graph_auth") == "user":
        token, url = user_token(conn, key), f"{GRAPH}/me/sendMail"
    else:
        try:
            token = entra_app_token(app_cfg(mail))
        except RegisterError as exc:
            raise NotifyError(f"Entra ID: {exc}") from exc
        url = f"{GRAPH}/users/{urllib.parse.quote(mail['sender'])}/sendMail"
    status, data = _call("POST", url, token=token, body={"message": message, "saveToSentItems": False})
    if status not in (200, 202):
        raise NotifyError(f"Microsoft Graph: {_message(data) or f'HTTP {status}'}")
    return ", ".join(to)


# --------------------------------------------------------------------------- comprobar (con la de Entra ID)

def secret_days(mail: dict) -> int | None:
    """Días que le quedan al secreto de la aplicación (negativos: caducó), o ``None`` si no se sabe."""
    if not mail.get("graph_secret_expires"):
        return None
    try:
        end = datetime.fromisoformat(mail["graph_secret_expires"])
    except ValueError:
        return None
    return (end - datetime.now(timezone.utc)).days


def check(conn: Connection, key: bytes | None, cfg: dict, secret_is_new: bool = False) -> list[dict]:
    """Comprueba Microsoft 365 sin enviar nada: ``[{key, ok (True/False/None), message, fixable?, pending?}]``, con
    las mismas piezas que la prueba de la tarjeta de Entra ID. Lo que arregla *Reparar la aplicación* lleva
    ``fixable``."""
    mail = cfg["notifications"]["email"]
    if mail.get("graph_auth") == "user":
        return _check_user(conn, key, mail)
    return _check_app(mail, secret_is_new)


def _check_app(mail: dict, secret_is_new: bool) -> list[dict]:
    tenant, client = mail.get("graph_tenant"), mail.get("graph_client_id")
    if not (tenant and client):
        return [_result("client", False, _("Write the tenant and the client, or use «Register the application in "
                                           "Entra ID»."))]
    results = [metadata_result(f"{MS_LOGIN}/{tenant}/v2.0/.well-known/openid-configuration", TIMEOUT)]
    if not results[0]["ok"]:
        return results
    if not mail.get("graph_client_secret"):
        results.append({**_result("secret", False, _("There is no client secret.")), "fixable": True})
        return results
    try:
        body = app_token_request(app_cfg(mail), TIMEOUT)
    except SSOError as exc:
        results.append(_result("secret", None, _("The secret could not be checked: %(error)s", error=exc)))
        return results
    if "AADSTS700016" in str(body.get("error_description") or ""):
        results.append(_result("client", False, _("The Client ID does not exist in this tenant.")))
        return results
    if body.get("access_token"):
        results.append(_result("client", True, _("The application exists in the tenant.")))
    results.append(secret_result(body, secret_is_new))
    if body.get("access_token"):
        roles = _app_roles(body["access_token"])
        if "Mail.Send" in roles:
            results.append(_result("mail_send", True, _("Application permission Mail.Send granted with admin "
                                                        "consent.")))
        elif secret_is_new:
            # Recién registrada o reparada: el permiso tarda unos minutos en llegar a los tokens de Microsoft
            results.append(applying_result("mail_send", "Mail.Send"))
        else:
            results.append({**_result("mail_send", False, _("Application permission Mail.Send is not granted with "
                                                            "admin consent.")), "fixable": True})
        extra = sorted(roles - {"Mail.Send"})
        if extra:
            results.append({**_result("extra_permissions", None, _(
                "The application also has application permissions that sending email does not use: %(perms)s. "
                "Remove them in the Entra admin center if nothing else needs them (least privilege).",
                perms=", ".join(extra))), "info": True})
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
                                                     date=format_datetime(mail["graph_secret_expires"]))),
                        "fixable": True})
    else:
        results.append(_result("expiry", True if days > warn_days(mail) else None,
                               _("The client secret expires on %(date)s.",
                                 date=format_datetime(mail["graph_secret_expires"]))))
    return results


def _check_user(conn: Connection, key: bytes | None, mail: dict) -> list[dict]:
    found = account(conn)
    if not found:
        return [_result("account", False, _("No account signed in: use «Sign in with the account»."))]
    results = [_result("account", True, _("Signed in as %(account)s on %(when)s.", account=found.get("account") or "?",
                                          when=format_datetime(found.get("at"))))]
    forget_tokens()                 # que pida uno de verdad
    try:
        token = user_token(conn, key)
    except NotifyError as exc:
        results.append(_result("token", False, _("Microsoft did not renew the token: %(error)s. Sign in with the "
                                                 "account again.", error=exc)))
        return results
    results.append(_result("token", True, _("Microsoft renews the token of the account.")))
    if "Mail.Send" in str(_claims(token).get("scp") or "").split():
        results.append(_result("mail_send", True, _("The account let StorageWeb send email as it (Mail.Send).")))
    else:
        results.append(_result("mail_send", False, _("The token does not allow sending email (Mail.Send): sign in "
                                                     "with the account again and accept.")))
    if found.get("client_id") == DEVICE_CLIENT_ID:
        results.append({**_result("client", None, _("Signed in with the public client of Microsoft Graph.")),
                        "info": True})
    else:
        results.append({**_result("client", None, _("Signed in with the application %(client)s.",
                                                    client=found.get("client_id"))), "info": True})
    if mail.get("graph_user_client_id") and found.get("client_id") != mail["graph_user_client_id"]:
        results.append(_result("client_changed", False, _("The account signed in with another application than the "
                                                          "one configured now: sign in again.")))
    return results
