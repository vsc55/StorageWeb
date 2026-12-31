"""Conectar una aplicación (la extensión de VS Code) iniciando sesión en el navegador.

Así la aplicación consigue un token de API sin que el usuario lo copie a mano, y con el inicio de sesión
de la web (también Entra ID, sin escribir nada en un equipo unido). Es el flujo de OAuth con PKCE:

1. La aplicación inventa un ``verifier`` secreto, abre en el navegador ``/connect/<cliente>`` con su
   SHA-256 (``challenge``), un ``state`` y la dirección de vuelta (``redirect_uri``).
2. El usuario, con su sesión, acepta. StorageWeb apunta un **código** de un solo uso (unos minutos) y
   manda el navegador a ``redirect_uri?code=…&state=…`` (la aplicación lo recibe).
3. La aplicación canjea el código **con el verifier** en ``/connect/token`` y recibe el token. Otro
   programa que capture la vuelta no tiene el verifier y no puede canjearlo.

Las direcciones de vuelta están fijadas por cliente (``CLIENTS``): nunca se manda un código a una web
cualquiera. El token se crea al canjear (si no se canjea, no hay token) y se ve en *Mi perfil*.
Los códigos pendientes están en la base de datos (``one_time.py``): se canjean en cualquier proceso.
"""
from __future__ import annotations

import hmac
import re
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

from ..db.types import Connection
from . import people
from ..clock import now_iso
from ..i18n import _
from ..settings.errors import UserError
from . import one_time, tokens
from ..text import pkce_challenge

# Los de una misma persona, como mucho cinco: más allá, el más antiguo se descarta (nadie aprueba tantos a la vez)
CODE = one_time.Kind("connect_code", 300)

_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")          # base64url de un SHA-256, sin «=»
_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")      # RFC 7636
_STATE = re.compile(r"[A-Za-z0-9._~-]{16,128}")


class ConnectError(UserError):
    pass


@dataclass(frozen=True)
class Client:
    key: str
    label: str
    redirect: re.Pattern[str]


# VS Code añade a su dirección de vuelta la ventana que la pidió (``?windowId=1``, para volver a ella), a veces
# codificada una vez de más por el camino (``%3FwindowId=1``): se acepta solo eso, solo con dígitos, y se devuelve
# como un parámetro más de la dirección fija (back_url)
_WINDOW = r"(?:(?:\?|%3[Ff])windowId=(?P<window>\d{1,9}))?"

CLIENTS = {
    "vscode": Client("vscode", "Visual Studio Code",
                     re.compile(r"(?P<base>(vscode|vscode-insiders|vscodium)://storageweb\.storageweb-sync/auth)" + _WINDOW)),
}


def device_of(label: str, client: str = "vscode") -> str | None:
    """El equipo de un token de la aplicación ``client`` por su nombre («Visual Studio Code (PC-ANA)» → «PC-ANA»; sin
    equipo, «»), o ``None`` si no es de esa aplicación (los nombres los pone :func:`_token_for`)."""
    app_label = CLIENTS[client].label
    if label == app_label:
        return ""
    if label.startswith(app_label + " ("):
        return label[len(app_label) + 2:-1] if label.endswith(")") else ""
    return None


def clean_device(value: str | None) -> str:
    """El nombre del equipo que manda la aplicación (para el nombre del token): sin caracteres raros."""
    text = re.sub(r"\s+", " ", (value or "").strip())
    return re.sub(r" +", " ", re.sub(r"[^\w .@-]", "", text))[:40].strip()


def check_request(client: str, redirect_uri: str | None, challenge: str | None, state: str | None) -> Client:
    """Valida lo que pide la aplicación. Lanza ConnectError si algo no cuadra (no se redirige a ningún sitio)."""
    found = CLIENTS.get(client)
    if found is None:
        raise ConnectError(_("Unknown application."))
    if not redirect_uri or not found.redirect.fullmatch(redirect_uri):
        raise ConnectError(_("The return address is not allowed for this application."))
    if not challenge or not _CHALLENGE.fullmatch(challenge) or not state or not _STATE.fullmatch(state):
        raise ConnectError(_("Incomplete request: start again from the application."))
    return found


def reusable(conn: Connection, user, max_days: int = 0, max_scope: str = "write") -> list:
    """Los tokens de ``user`` que una aplicación puede reutilizar al conectarse (rotándolos: mismo nombre, alcance e
    historia, otro valor): vigentes y de los que da una aplicación (lectura o escritura, nunca administración) que
    permite la política ``max_scope``; lo último usado, primero."""
    now = now_iso()
    allowed = set(tokens.APP_SCOPES) & set(tokens.scopes_for(max_scope))
    found = [t for t in tokens.list_for_user(conn, user["id"]) if t["scope"] in allowed and tokens.working(t, max_days, now)]
    return sorted(found, key=lambda t: t["last_used_at"] or "", reverse=True)


def issue(conn: Connection, encryption_key: bytes, user_id: int, client: Client, device: str, challenge: str, *,
          scope: str, days: int, max_days: int = 0, reuse: int = 0) -> str:
    """El usuario aceptó: devuelve el código de un solo uso para la vuelta. ``reuse``: el id de uno de sus tokens
    (:func:`reusable`, comprobado por quien llama) que se rotará al canjearlo, en vez de crear otro; entonces
    ``scope`` y ``days`` no cuentan (son los del token)."""
    if not reuse and (scope not in tokens.APP_SCOPES or days not in tokens.allowed_days(max_days)):
        raise ConnectError(_("Invalid scope or expiry."))
    code = secrets.token_urlsafe(32)
    one_time.keep(conn, encryption_key, CODE, code, {"client": client.key, "device": device, "challenge": challenge,
                                                     "scope": scope, "days": days, "reuse": reuse}, user_id=user_id)
    return code


def back_url(client: Client, redirect_uri: str, **params: str) -> str:
    """La vuelta a la aplicación con ``params``: su dirección fija y, si la pidió, su ventana (``windowId``).
    ``redirect_uri`` ya pasó :func:`check_request`."""
    found = client.redirect.fullmatch(redirect_uri)
    if found is None:
        raise ConnectError(_("The return address is not allowed for this application."))
    if found.group("window"):
        params = {"windowId": found.group("window"), **params}
    return f"{found.group('base')}?{urlencode(params)}"


challenge_of = pkce_challenge


def redeem(conn: Connection, encryption_key: bytes, code: str | None, verifier: str | None, max_days: int = 0, *,
           max_scope: str = "write", per_user: int = 0):
    """Canjea el código (una sola vez, se acierte o no). Devuelve (usuario, token en claro, nombre, días,
    el prefijo del reutilizado o vacío). ``max_scope``/``per_user``: la política de tokens (``tokens.policy``); si la persona ya tiene los que
    puede, ``tokens.TokenError``. Si eligió reutilizar uno suyo, se rota ese (otra vez comprobado: puede haberse
    revocado o haber caducado entre medias) y no cuenta para ``per_user``."""
    found = one_time.take(conn, encryption_key, CODE, code if isinstance(code, str) else "")
    if found is None:
        raise ConnectError(_("The code is not valid or has expired."))
    grant = found.value
    if not verifier or not _VERIFIER.fullmatch(verifier) \
            or not hmac.compare_digest(challenge_of(verifier), grant["challenge"]):
        raise ConnectError(_("The code is not valid or has expired."))
    user = people.get_by_id(conn, found.user_id)
    if user is None or not user["enabled"]:
        raise ConnectError(_("The code is not valid or has expired."))
    if grant["reuse"]:
        token = next((t for t in reusable(conn, user, max_days, max_scope) if t["id"] == grant["reuse"]), None)
        if token is None:
            raise ConnectError(_("The code is not valid or has expired."))
        plain, token_id = tokens.rotate(conn, user, token, max_days)
        return user, plain, token["label"], tokens.days_left(conn, token_id, max_days), token["prefix"]
    plain, label, days, _token_id = _token_for(conn, user, CLIENTS[grant["client"]], grant["device"],
                                              grant["scope"], grant["days"], max_days, max_scope, per_user)
    return user, plain, label, days, ""


# Entrar con la cuenta del sistema (sin la página de permitir): más corto que el de serie de esa página, porque
# volver a entrar no pregunta nada (Windows ya sabe la cuenta) y un token de Microsoft robado o pedido con engaños
# (código de dispositivo con el client id de VS Code) da menos tiempo
DESKTOP_DAYS = 90


# Los tokens de API que dio /connect/desktop, por la huella del token de Microsoft con el que se pidieron: canjear
# otra vez el mismo (vale ~1 h) sustituye al anterior en vez de sumar otro de 90 días. Se recuerdan algo más de lo
# que vive un token de acceso de Microsoft (60–90 min).
DESKTOP_TOKEN = one_time.Kind("desktop_token", 2 * 3600, each=50)


def _given_before(conn: Connection, user, found: one_time.Found | None):
    """El token de API que se dio entonces, si sigue ahí y es de la misma persona."""
    old = tokens.get_by_id(conn, found.value["token_id"]) if found else None
    return old if old is not None and old["user_id"] == user["id"] and old["prefix"] == found.value["prefix"] else None


def desktop_token(conn: Connection, encryption_key: bytes, user, client: str, device: str, max_days: int = 0, *,
                  proof: str = "", max_scope: str = "write", per_user: int = 0) -> tuple[str, str, int, str | None]:
    """El token de API de una aplicación que entró con la cuenta del sistema (``/connect/desktop``): de lectura y
    escritura, para el equipo ``device``. ``proof``: el token del proveedor que se canjea; si ya se canjeó antes, el
    token de API que dio entonces se revoca (uno vivo por cada uno del proveedor, aunque alguien lo repita). Devuelve
    (token en claro, nombre, días, el detalle del revocado para la auditoría o ``None``). :class:`ConnectError` si ``client`` no es una
    aplicación conocida."""
    app = CLIENTS.get(client)
    if app is None:
        raise ConnectError(_("Unknown application."))
    old = _given_before(conn, user, one_time.take(conn, encryption_key, DESKTOP_TOKEN, proof))
    replaced = tokens.revoke(conn, old, reason="reconnected", flow="connect-desktop") if old is not None else None
    plain, label, days, token_id = _token_for(conn, user, app, clean_device(device), "write", DESKTOP_DAYS, max_days,
                                             max_scope, per_user)
    if replaced:                                  # el que sustituye conserva la caducidad que fijó un administrador
        tokens.keep_locked_expiry(conn, old, token_id, max_days)
        days = tokens.days_left(conn, token_id, max_days)
    if proof:
        given = {"token_id": token_id, "prefix": tokens.prefix_of(plain)}
        # Otra petición con el mismo, a la vez: el que dio ella tampoco se queda
        other = _given_before(conn, user, one_time.keep(conn, encryption_key, DESKTOP_TOKEN, proof, given,
                                                        user_id=user["id"]))
        if other is not None:
            replaced = tokens.revoke(conn, other, reason="reconnected", flow="connect-desktop")
    return plain, label, days, replaced


def _token_for(conn: Connection, user, client: Client, device: str, scope: str, days: int, max_days: int,
               max_scope: str = "write", per_user: int = 0):
    """El token de API de una aplicación conectada, con su nombre («Visual Studio Code (PC-ANA)»). Con la política
    de solo lectura (``max_scope``), uno de lectura aunque pida escribir."""
    label = (f"{client.label} ({device})" if device else client.label)[:80]
    days = tokens.clamp_days(days, max_days)   # la política pudo cambiar entre medias
    if scope not in tokens.scopes_for(max_scope):
        scope = "read"
    plain, token_id = tokens.create(conn, user, label=label, scope=scope, days=days, max_days=max_days,
                                    max_scope=max_scope, per_user=per_user)
    return plain, label, days, token_id
