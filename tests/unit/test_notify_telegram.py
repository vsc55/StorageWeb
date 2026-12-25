"""Notificaciones por Telegram: el mensaje (HTML escapado, partido), a cada chat, buscar chats, probar el bot sin
mandar nada, sin sonido salvo lo urgente, cada grupo a su tema, los avisos personales y el código de ``/start``; y sus
ajustes."""
from __future__ import annotations

import pytest

from storageweb.core.notifications import channels, delivery, render
from storageweb.providers import telegram
from storageweb.settings import ConfigError, load_config
from tests.helpers import no_links, notify_cfg

TOKEN = "123456789:AAH" + "x" * 32


# --------------------------------------------------------------------------- Telegram

def test_telegram_html_is_escaped_and_split():
    rows = [{"event": "user_created", "audience": "admin", "payload": {"kind": "audit", "audit_row": {
        "at": "2026-12-01T10:00:00+00:00", "level": "info", "username": "root", "action": "user_created",
        "target": f"<u{i}> & co", "ip": None, "detail": "x" * 300}}} for i in range(20)]
    with render.speaking("es", notify_cfg()):
        texts = render.message(rows, "Mi <app>", "pie", lambda p, a="": "https://x/?a=1&b=2").telegram(1500)
    assert len(texts) > 1 and all(len(t) <= 1500 for t in texts)
    assert all(t.startswith("<b>Mi &lt;app&gt;</b>") for t in texts)
    joined = "".join(texts)
    assert "&lt;u0&gt; &amp; co" in joined and "<u0>" not in joined and 'href="https://x/?a=1&amp;b=2"' in joined


def test_telegram_goes_to_every_chat(db_conn, monkeypatch):
    sent = []

    def fake_call(token, method, payload=None):         # la API de Telegram (providers/telegram)
        if payload["chat_id"] == "@roto":
            raise telegram.TelegramError("HTTP 400: chat not found")
        sent.append((f"{telegram.API}/bot{token}/{method}", payload))
        return {"ok": True}
    monkeypatch.setattr(telegram, "_call", fake_call)
    cfg = notify_cfg(telegram={"enabled": True, "token": TOKEN, "chats": ["-1001234567890", "@roto"]})
    to = delivery.test(db_conn, cfg, "telegram", no_links, "root")
    assert to == "-1001234567890 (not to @roto: HTTP 400: chat not found)"
    url, body = sent[0]
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage" and body["parse_mode"] == "HTML"
    assert "Notificación de prueba" in body["text"]
    # Si no llega a ninguno, falla
    cfg["notifications"]["telegram"]["chats"] = ["@roto"]
    with pytest.raises(channels.NotifyError, match="chat not found"):
        delivery.test(db_conn, cfg, "telegram", no_links, "root")


def test_telegram_chats_found(monkeypatch):
    monkeypatch.setattr(telegram, "_call", lambda token, method, payload=None: {"ok": True, "result": [
        {"message": {"chat": {"id": 42, "first_name": "Ana", "last_name": "García", "type": "private"}}},
        {"my_chat_member": {"chat": {"id": -100555, "title": "Sistemas", "type": "supergroup"}}},
        {"message": {"chat": {"id": 42, "first_name": "Ana", "type": "private"}}}]})
    assert telegram.chats(TOKEN) == [{"id": "42", "name": "Ana", "kind": "private"},
                                              {"id": "-100555", "name": "Sistemas", "kind": "supergroup"}]


# --------------------------------------------------------------------------- probar, sin sonido, temas, personal

class FakeTelegram:
    """Lo que contestaría la API del bot a ``telegram._call``: chats por número con su ``type`` y el estado del bot."""

    def __init__(self):
        self.chats = {}
        self.members = {}
        self.updates = []
        self.calls = []

    def __call__(self, token, method, payload=None):
        self.calls.append((method, payload))
        if method == "getMe":
            if token != TOKEN:
                raise telegram.TelegramError("Unauthorized")
            return {"ok": True, "result": {"id": 7, "username": "sw_avisos_bot", "first_name": "Avisos"}}
        if method == "getChat":
            if payload["chat_id"] not in self.chats:
                raise telegram.TelegramError("Bad Request: chat not found")
            return {"ok": True, "result": self.chats[payload["chat_id"]]}
        if method == "getChatMember":
            return {"ok": True, "result": self.members.get(payload["chat_id"], {"status": "member"})}
        if method.startswith("getUpdates"):
            return {"ok": True, "result": self.updates}
        return {"ok": True, "result": {}}

    def sent(self):
        return [p for m, p in self.calls if m == "sendMessage"]


@pytest.fixture
def bot(monkeypatch):
    telegram.clear_cache()
    fake = FakeTelegram()
    monkeypatch.setattr(telegram, "_call", fake)
    yield fake
    telegram.clear_cache()


def test_telegram_check_says_what_the_bot_can_do_without_sending(bot):
    bot.chats = {"42": {"id": 42, "type": "private", "first_name": "Ana"},
                 "-1001": {"id": -1001, "type": "supergroup", "title": "Sistemas", "is_forum": True},
                 "@canal": {"id": -1002, "type": "channel", "title": "Avisos", "username": "canal"},
                 "@otro": {"id": -1003, "type": "channel", "title": "Otro"},
                 "-1004": {"id": -1004, "type": "group", "title": "Viejo"}}
    bot.members = {"@canal": {"status": "administrator", "can_post_messages": True},
                   "@otro": {"status": "member"}, "-1004": {"status": "left"}}
    results = telegram.check(TOKEN, ["42", "-1001", "@canal", "@otro", "-1004", "-999"])
    assert [r["ok"] for r in results] == [True, True, True, True, False, False, False]
    text = " | ".join(r["message"] for r in results)
    assert "El bot @sw_avisos_bot (Avisos) responde" in text and "Ana (persona)" in text
    assert "Sistemas (grupo con temas)" in text and "Avisos (@canal) (canal): el bot puede publicar" in text
    assert "tiene que ser administrador" in text and "Viejo: el bot no está" in text and "no lo encuentra" in text
    assert bot.sent() == []                                            # no envía nada
    # Un token que no vale: solo eso; sin chats, se dice (los personales sí llegan)
    assert [r["ok"] for r in telegram.check("1:otro", ["42"])] == [False]
    assert [r["ok"] for r in telegram.check(TOKEN, [])] == [True, None]


def test_telegram_quiet_unless_urgent_and_each_group_to_its_topic(db_conn, bot):
    from storageweb.core import notifications
    from storageweb.db.repositories import audit
    bot.chats = {"-1001": {"id": -1001, "type": "supergroup", "title": "Sistemas", "is_forum": True},
                 "-1002": {"id": -1002, "type": "group", "title": "Sin temas"}}
    cfg = notify_cfg(telegram={"enabled": True, "token": TOKEN, "chats": ["-1001", "-1002"], "topics": {"security": 12}})
    notifications.configure(cfg)
    try:
        audit.log(db_conn, "user_disabled", "eva", username="root")            # info → sin sonido, al general
        audit.log(db_conn, "ip_banned", "203.0.113.9", ip="203.0.113.9")       # crítico → suena, a su tema
        delivery.deliver(db_conn, cfg, no_links, gather=False)
    finally:
        notifications.configure(None)
    sent = {(p["chat_id"], p.get("message_thread_id"), p["disable_notification"]) for p in bot.sent()}
    assert sent == {("-1001", None, True), ("-1001", 12, False), ("-1002", None, True), ("-1002", None, False)}
    ip = [p for p in bot.sent() if "203.0.113.9" in p["text"]]
    assert ip and all("eva" not in p["text"] for p in ip)                    # cada tema, solo lo suyo
    # Sin «quiet», todo suena
    bot.calls.clear()
    cfg["notifications"]["telegram"].update(quiet=False, topics={})
    channels.send_telegram(cfg, ["hola"], silent=False)
    assert {p["disable_notification"] for p in bot.sent()} == {False}


def test_personal_notices_by_telegram_to_whoever_linked_it(db_conn, bot):
    from storageweb.core import notifications
    from storageweb.db.repositories import audit, users
    from storageweb.db.repositories import notifications as repo
    ana = users.create(db_conn, username="ana", source="local", email="ana@example.com")
    eva = users.create(db_conn, username="eva", source="local")
    users.update(db_conn, eva, telegram_chat_id="5005")
    cfg = notify_cfg(telegram={"enabled": True, "token": TOKEN})                   # sin chats de la administración
    notifications.configure(cfg)
    try:
        assert channels.personal_channels(cfg) == ["telegram"]
        audit.log(db_conn, "password_changed", "ana", username="ana")          # ana no lo vinculó: nada
        audit.log(db_conn, "password_changed", "eva", username="eva")
        rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user"]
        assert [(r["channel"], r["user_id"]) for r in rows] == [("telegram", eva)]
        delivery.deliver(db_conn, cfg, no_links, gather=False)
        assert [p["chat_id"] for p in bot.sent()] == ["5005"] and "contraseña" in bot.sent()[0]["text"]
        # Por correo y Telegram: cada persona elige por dónde
        cfg = notify_cfg(email={"enabled": True, "host": "smtp.example.com", "sender": "sw@example.com"},
                   telegram={"enabled": True, "token": TOKEN})
        notifications.configure(cfg)
        users.update(db_conn, ana, telegram_chat_id="4004")
        notifications.save_choices(db_conn, users.get_by_id(db_conn, ana), {}, ["telegram"])
        assert notifications.via(users.get_by_id(db_conn, ana)) == ["telegram"]
        audit.log(db_conn, "password_changed", "ana", username="ana")
        rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user" and r["user_id"] == ana]
        assert [r["channel"] for r in rows] == ["telegram"]
        # Aviso por aviso: la seguridad solo por correo
        notifications.save_choices(db_conn, users.get_by_id(db_conn, ana), {"account_security": ["email"]},
                            ["email", "telegram"])
        audit.log(db_conn, "password_changed", "ana", username="ana")
        rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user" and r["user_id"] == ana]
        assert [r["channel"] for r in rows][-1:] == ["email"] and len(rows) == 2
        # Sin los avisos personales por Telegram, solo el correo
        cfg["notifications"]["telegram"]["personal_enabled"] = False
        assert channels.personal_channels(cfg) == ["email"]
    finally:
        notifications.configure(None)


def test_start_code_finds_who_pressed_start(bot):
    bot.updates = [{"message": {"chat": {"id": 9, "type": "group", "title": "G"}, "text": "/start abc"}},
                   {"message": {"chat": {"id": 5005, "type": "private", "first_name": "Eva"}, "text": "/start abc"}},
                   {"message": {"chat": {"id": 6006, "type": "private", "first_name": "Otro"}, "text": "/start xyz"}}]
    assert telegram.start_code(TOKEN, "abc") == {"id": "5005", "name": "Eva"}
    assert telegram.start_code(TOKEN, "nada") is None
    assert all(m == telegram.UPDATES for m, _ in bot.calls)                  # las últimas novedades


def test_telegram_topics_settings(write_config):
    cfg = load_config(write_config({"notifications": {"telegram": {"topics": {"security": "12", "system": ""}}}}))
    assert cfg["notifications"]["telegram"]["topics"] == {"security": 12}
    for wrong in ({"otra": 1}, {"security": 0.5}, {"security": -3}, ["security"]):
        with pytest.raises(ConfigError) as exc:
            load_config(write_config({"notifications": {"telegram": {"topics": wrong}}}))
        assert exc.value.field == "notifications.telegram.topics"


# --------------------------------------------------------------------------- ajustes

@pytest.mark.parametrize("section, field", [
    ({"telegram": {"token": "abc"}}, "notifications.telegram.token"),
    ({"telegram": {"chats": ["grupo de sistemas"]}}, "notifications.telegram.chats"),
])
def test_invalid_settings(write_config, section, field):
    with pytest.raises(ConfigError) as exc:
        load_config(write_config({"notifications": section}))
    assert exc.value.field == field


def test_chats_without_repeats_and_the_token_is_enough(write_config):
    cfg = load_config(write_config({"notifications": {"telegram": {"chats": ["-1001", "@avisos_it", "-1001"]}}}))
    assert cfg["notifications"]["telegram"]["chats"] == ["-1001", "@avisos_it"]
    # Encendido basta con el token (sin chats: solo los avisos personales)
    cfg = load_config(write_config({"notifications": {"telegram": {"enabled": True, "token": TOKEN}}}))
    assert cfg["notifications"]["telegram"]["enabled"] and cfg["notifications"]["telegram"]["chats"] == []
