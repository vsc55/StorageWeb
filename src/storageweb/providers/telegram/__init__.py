"""Telegram: todo lo que habla con su API (``api.telegram.org``).

* El bot envía las notificaciones (``sendMessage``; sin sonido o a un tema si se pide).
* Dice qué chats le han escrito hace poco (``getUpdates``): *Buscar chats*, las sugerencias de «Chats» y el
  ``/start <código>`` con que una persona vincula su Telegram en *Mi perfil → Notificaciones*.
* *Probar conexión*: que el bot responde y si puede escribir en cada chat (``getMe``, ``getChat``,
  ``getChatMember``).

Las notificaciones (``core/notifications``) y sus páginas solo lo llaman. Sin dependencias; HTTP con
:mod:`storageweb.httpclient`. No es un método de inicio de sesión (no define ningún ``AuthMethod``): está aquí, como
``entraid/``, porque es el código de un servicio de fuera.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time

from ...httpclient import HTTPFailure, request
from ...i18n import _, _l, ngettext

API = "https://api.telegram.org"
LINKS = "https://t.me"        # los enlaces a un bot o un chat
MAX_MESSAGE_CHARS = 4096                  # caracteres de un mensaje
RECENT_CACHE_SECONDS = 60         # los chats recientes, guardados este tiempo (las sugerencias preguntan al escribir)
INFO_CACHE_SECONDS = 3600         # el bot (getMe) y si un chat es un grupo con temas (getChat), guardados este tiempo
# Las últimas 100 novedades del bot: ``getUpdates`` da las más antiguas que no se han confirmado; con un desplazamiento
# negativo, las del final (y olvida las anteriores, que nada más lee)
UPDATES = "getUpdates?offset=-100&limit=100"
# Qué es cada chat (``type`` de la API)
# («person» es también el singular de «person/people»: una sola entrada en el catálogo, la de plural, que solo encuentra
# ngettext; por eso se traduce al enseñarlo, en kind_label)
KIND_LABELS = {"private": "person", "group": _l("group"), "supergroup": _l("group"), "channel": _l("channel")}

_recent: dict[str, tuple[float, list[dict]]] = {}
_info: dict[tuple[str, str], tuple[float, dict]] = {}       # (huella del token, qué) → (cuándo, lo que dijo)
_lock = threading.Lock()


class TelegramError(Exception):
    """Telegram no lo hizo: el texto es el motivo (lo que dijo su API), sin el token."""


def _call(token: str, method: str, payload: dict | None = None) -> dict:
    """Un método de la API del bot: su respuesta; si no, :class:`TelegramError` con su ``description``. La única
    puerta a Telegram (la que sustituyen las pruebas)."""
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    try:
        raw = request(f"{API}/bot{token}/{method}", body=body)
    except HTTPFailure as exc:
        raise TelegramError(str(exc)) from exc
    try:
        data = json.loads(raw or b"{}")
    except ValueError as exc:
        raise TelegramError("Telegram did not answer with JSON") from exc
    if not data.get("ok"):
        raise TelegramError(str(data.get("description") or "Telegram"))
    return data


def clear_cache() -> None:
    """Olvida lo guardado (el bot, los chats): para las pruebas."""
    with _lock:
        _recent.clear()
        _info.clear()


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _cached(token: str, what: str, fetch) -> dict:
    """Lo que dijo Telegram de ``what`` (el bot, un chat) hace menos de :data:`INFO_CACHE_SECONDS`; si no, se pregunta."""
    key = (_key(token), what)
    with _lock:
        found = _info.get(key)
    if found and time.time() - found[0] < INFO_CACHE_SECONDS:
        return found[1]
    value = fetch()
    with _lock:
        _info[key] = (time.time(), value)
    return value


def _name(chat: dict) -> str:
    """El nombre de un chat para enseñarlo: su título o el de la persona, con su @nombre si lo tiene."""
    name = chat.get("title") or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
    if chat.get("username"):
        name = f"{name} (@{chat['username']})" if name else f"@{chat['username']}"
    return name


def kind_label(kind: str) -> str:
    """Qué es un chat, para enseñarlo (persona, grupo, canal)."""
    if kind == "private":
        return ngettext("person", "people", 1)
    return str(KIND_LABELS[kind]) if kind in KIND_LABELS else kind


# --------------------------------------------------------------------------- enviar

def me(token: str) -> dict:
    """El bot: ``{id, username, name}`` (``getMe``, guardado una hora)."""
    def fetch() -> dict:
        bot = _call(token, "getMe").get("result") or {}
        return {"id": bot.get("id"), "username": bot.get("username") or "", "name": bot.get("first_name") or ""}
    return _cached(token, "me", fetch)


def is_forum(token: str, chat: str) -> bool:
    """Si ``chat`` es un grupo con temas (``getChat``, guardado una hora). Si no se puede saber, no."""
    try:
        info = _cached(token, f"chat:{chat}", lambda: _call(token, "getChat", {"chat_id": chat}).get("result") or {})
    except TelegramError:
        return False
    return bool(info.get("is_forum"))


def send(token: str, chats: list[str], texts: list[str], *, silent: bool = False, thread: int | None = None) -> str:
    """Envía ``texts`` (HTML de Telegram, cada uno de hasta :data:`MAX_MESSAGE_CHARS`) a cada chat: ``silent``, sin sonido;
    ``thread``, al tema con ese número en los chats que son grupos con temas (en los demás, como siempre). Falla
    solo si no llega a ninguno; si falla en alguno, lo dice en lo que devuelve (a quién se envió)."""
    sent, failed = [], []
    for chat in chats:
        try:
            extra = {"message_thread_id": thread} if thread and is_forum(token, chat) else {}
            for text in texts:
                _call(token, "sendMessage", {"chat_id": chat, "text": text, "parse_mode": "HTML",
                                             "link_preview_options": {"is_disabled": True},
                                             "disable_notification": bool(silent), **extra})
            sent.append(chat)
        except TelegramError as exc:
            failed.append(f"{chat}: {exc}")
    if not sent:
        raise TelegramError("; ".join(failed)[:500])
    return ", ".join(sent) + (f" (not to {'; '.join(failed)})" if failed else "")


# --------------------------------------------------------------------------- quién le ha escrito

def chats(token: str) -> list[dict]:
    """Los chats que han escrito al bot (o a los que lo han añadido) hace poco: ``{id, name, kind}``. Para dar con el
    número de un grupo o de una persona sin herramientas aparte (Telegram guarda solo las últimas horas)."""
    data = _call(token, UPDATES)
    found: dict = {}
    for update in data.get("result") or []:
        for part in ("message", "channel_post", "my_chat_member", "edited_message"):
            chat = (update.get(part) or {}).get("chat")
            if chat and "id" in chat:
                found[chat["id"]] = {"id": str(chat["id"]), "name": _name(chat), "kind": chat.get("type") or ""}
    with _lock:
        _recent.clear()                       # uno solo: el del token de ahora
        _recent[_key(token)] = (time.time(), list(found.values()))
    return list(found.values())


def recent_chats(token: str) -> list[dict]:
    """:func:`chats`, guardados :data:`RECENT_CACHE_SECONDS` (las sugerencias no preguntan a Telegram en cada tecla)."""
    with _lock:
        cached = _recent.get(_key(token))
    if cached and time.time() - cached[0] < RECENT_CACHE_SECONDS:
        return cached[1]
    return chats(token)


def start_link(bot: str, code: str) -> str:
    """El enlace que abre el bot ``bot`` (su @nombre) con *Iniciar* = ``/start <code>`` (lo que busca
    :func:`start_code`)."""
    return f"{LINKS}/{bot}?start={code}"


def start_code(token: str, code: str) -> dict | None:
    """El chat de quien envió ``/start <code>`` al bot hace poco (el enlace ``t.me/<bot>?start=<code>`` de *Mi
    perfil → Notificaciones*): ``{id, name}``, solo si es un chat privado; si no, ``None``."""
    data = _call(token, UPDATES)
    for update in reversed(data.get("result") or []):
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") == "private" and (message.get("text") or "").strip() == f"/start {code}":
            return {"id": str(chat["id"]), "name": _name(chat)}
    return None


# --------------------------------------------------------------------------- probar la conexión

def _result(key: str, ok: bool | None, message: str) -> dict:
    return {"key": key, "ok": ok, "message": message}


def check(token: str, chats_: list[str]) -> list[dict]:
    """*Probar conexión*, sin enviar nada: que el token vale (el bot) y, por cada chat, que existe y que el bot puede
    escribir en él (en un canal, administrador con permiso de publicar). Como las pruebas de Entra ID:
    ``[{key, ok (True/False/None), message}]``."""
    try:
        bot = me(token)
    except TelegramError as exc:
        return [_result("bot", False, _("The token of the bot does not work: %(error)s", error=exc))]
    results = [_result("bot", True, _("The bot @%(username)s (%(name)s) answers.", username=bot["username"],
                                      name=bot["name"] or bot["username"]))]
    if not chats_:
        results.append(_result("chats", None, _("There are no chats yet: the notifications for the administration "
                                                "go nowhere (the personal ones do).")))
    results += [_chat_result(token, chat, bot["id"]) for chat in chats_]
    return results


def _chat_result(token: str, chat: str, bot_id) -> dict:
    """Si el bot puede escribir en ``chat``, como una fila de la comprobación. No envía nada: pregunta qué es el chat
    y qué puede hacer en él el bot (``bot_id``). ``None`` en el resultado: no se pudo saber."""
    key = f"chat:{chat}"
    try:
        info = _call(token, "getChat", {"chat_id": chat}).get("result") or {}
    except TelegramError as exc:
        return _result(key, False, _("%(chat)s: Telegram does not find it (%(error)s). Is the bot in it?", chat=chat,
                                     error=exc))
    name = _name(info) or chat
    kind = info.get("type") or ""
    if kind == "private":
        return _result(key, True, _("%(name)s (person): can receive them.", name=name))
    try:
        member = _call(token, "getChatMember", {"chat_id": chat, "user_id": bot_id}).get("result") or {}
    except TelegramError as exc:
        return _result(key, None, _("%(name)s: whether the bot can write could not be checked (%(error)s).",
                                    name=name, error=exc))
    status = member.get("status") or ""
    if status in ("left", "kicked"):
        return _result(key, False, _("%(name)s: the bot is not in it; add it.", name=name))
    if kind == "channel":
        if status == "creator" or (status == "administrator" and member.get("can_post_messages")):
            return _result(key, True, _("%(name)s (channel): the bot can post.", name=name))
        return _result(key, False, _("%(name)s (channel): the bot must be an administrator allowed to post messages.",
                                     name=name))
    if status == "restricted" and not member.get("can_send_messages", True):
        return _result(key, False, _("%(name)s: the bot is not allowed to write.", name=name))
    if info.get("is_forum"):
        return _result(key, True, _("%(name)s (group with topics): the bot can write; «Topics» says where each kind "
                                    "of notification goes.", name=name))
    return _result(key, True, _("%(name)s (group): the bot can write.", name=name))
