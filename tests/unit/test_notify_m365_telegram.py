"""Notificaciones por Microsoft 365 (Graph, con una aplicación o con la cuenta conectada) y por Telegram."""
from __future__ import annotations

import base64
import copy
import json

import pytest

from storageweb.core.notify import channels, delivery, m365, render
from storageweb.providers import telegram
from storageweb.settings import DEFAULTS, ConfigError, load_config, secretbox
from storageweb.settings.secretbox import MAIL_ACCOUNT_KEY
from storageweb.db.repositories import settings as settings_repo

KEY = secretbox.parse_key(secretbox.generate_key())
TOKEN = "123456789:AAH" + "x" * 32


def _cfg(**notifications) -> dict:
    cfg = {"app_name": "StorageWeb", "default_locale": "es", "timezone": "UTC", "network": {"public_url": ""},
           "branding": {"primary_color": ""}, "notifications": copy.deepcopy(DEFAULTS["notifications"])}
    for key, value in notifications.items():
        cfg["notifications"][key].update(value)
    return cfg


def _jwt(claims: dict) -> str:
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{part({'alg': 'none'})}.{part(claims)}.x"


@pytest.fixture(autouse=True)
def _clean():
    m365.forget_tokens()
    yield
    m365.forget_tokens()


def _no_links(page, anchor=""):
    return None


def _test_row():
    return {"id": 0, "event": "test", "audience": "admin", "user_id": None, "tries": 0, "created_at": "",
            "payload": {"kind": "test", "by": "root", "at": "2026-12-01T10:00:00+00:00", "app": "StorageWeb"}}


# --------------------------------------------------------------------------- Telegram

def test_telegram_html_is_escaped_and_split():
    rows = [{"event": "user_created", "audience": "admin", "payload": {"kind": "audit", "event": {
        "ts": "2026-12-01T10:00:00+00:00", "level": "info", "user": "root", "action": "user_created",
        "target": f"<u{i}> & co", "ip": None, "detail": "x" * 300}}} for i in range(20)]
    with render.speaking("es", _cfg()):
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
    cfg = _cfg(telegram={"enabled": True, "token": TOKEN, "chats": ["-1001234567890", "@roto"]})
    to = delivery.test(db_conn, cfg, "telegram", _no_links, "root")
    assert to == "-1001234567890 (not to @roto: HTTP 400: chat not found)"
    url, body = sent[0]
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage" and body["parse_mode"] == "HTML"
    assert "Notificación de prueba" in body["text"]
    # Si no llega a ninguno, falla
    cfg["notifications"]["telegram"]["chats"] = ["@roto"]
    with pytest.raises(channels.NotifyError, match="chat not found"):
        delivery.test(db_conn, cfg, "telegram", _no_links, "root")


def test_telegram_chats_found(monkeypatch):
    monkeypatch.setattr(telegram, "_call", lambda token, method, payload=None: {"ok": True, "result": [
        {"message": {"chat": {"id": 42, "first_name": "Ana", "last_name": "García", "type": "private"}}},
        {"my_chat_member": {"chat": {"id": -100555, "title": "Sistemas", "type": "supergroup"}}},
        {"message": {"chat": {"id": 42, "first_name": "Ana", "type": "private"}}}]})
    assert telegram.chats(TOKEN) == [{"id": "42", "name": "Ana", "kind": "private"},
                                              {"id": "-100555", "name": "Sistemas", "kind": "supergroup"}]


# --------------------------------------------------------------------------- Microsoft 365

class FakeMicrosoft:
    """Lo que contestarían Entra ID y Graph a las peticiones de Entra ID (``register._request``)."""

    def __init__(self):
        self.calls = []
        self.refresh = "rt-2"

    def __call__(self, method, url, *, form=None, body=None, token=None, timeout=None):
        self.calls.append({"url": url, "form": form, "body": body, "token": token})
        if url.endswith("/oauth2/v2.0/token"):
            return 200, {"access_token": "user-token", "expires_in": 3600, "refresh_token": self.refresh}
        if url.endswith("/sendMail"):
            return 202, {}
        return 404, {"error": {"code": "NotFound", "message": url}}


@pytest.fixture
def microsoft(monkeypatch):
    """Entra ID y Graph simulados: las peticiones (``register._request``, las de ``providers/entra/mail``) y el token
    de aplicación (el de ``directory.app_token``, el mismo del directorio)."""
    from storageweb.providers.entra import directory, register
    fake = FakeMicrosoft()
    fake.app_tokens = []
    monkeypatch.setattr(register, "_request", fake)
    monkeypatch.setattr(directory, "app_token", lambda cfg: fake.app_tokens.append(cfg) or "app-token")
    return fake


GRAPH_APP = {"enabled": True, "method": "graph", "graph_auth": "app", "graph_tenant": "contoso.onmicrosoft.com",
             "graph_client_id": "11111111-2222-3333-4444-555555555555", "graph_client_secret": "s3cr3t",
             "sender": "avisos@contoso.com", "to": ["it@contoso.com", "jefe@contoso.com"], "admins": False}


def test_graph_as_an_application(db_conn, microsoft):
    cfg = _cfg(email=GRAPH_APP)
    assert channels.enabled(cfg, "email")
    assert delivery.test(db_conn, cfg, "email", _no_links, "root") == "it@contoso.com, jefe@contoso.com"
    [send] = microsoft.calls
    assert microsoft.app_tokens[0]["tenant_id"] == "contoso.onmicrosoft.com"
    assert microsoft.app_tokens[0]["client_secret"] == "s3cr3t"
    assert send["url"] == "https://graph.microsoft.com/v1.0/users/avisos%40contoso.com/sendMail"
    assert send["token"] == "app-token"
    message = send["body"]["message"]
    assert [r["emailAddress"]["address"] for r in message["bccRecipients"]] == ["it@contoso.com", "jefe@contoso.com"]
    assert message["body"]["contentType"] == "HTML" and message["subject"] == "[StorageWeb] Notificación de prueba"
    delivery.test(db_conn, cfg, "email", _no_links, "root")
    assert [c["url"].rsplit("/", 1)[-1] for c in microsoft.calls] == ["sendMail", "sendMail"]


def test_graph_errors_are_reasons(db_conn, monkeypatch):
    from storageweb.providers.entra.register import RegisterError

    def no_token(cfg):
        raise RegisterError("AADSTS7000215: Invalid client secret provided.")
    from storageweb.providers.entra import directory
    monkeypatch.setattr(directory, "app_token", no_token)
    with pytest.raises(channels.NotifyError, match="^Entra ID: AADSTS7000215: Invalid client secret provided.$"):
        delivery.test(db_conn, _cfg(email=GRAPH_APP), "email", _no_links, "root")


def test_graph_with_the_signed_in_account(db_conn, microsoft):
    cfg = _cfg(email={"enabled": True, "method": "graph", "graph_auth": "user", "to": ["it@contoso.com"],
                      "admins": False})
    with pytest.raises(channels.NotifyError, match="no account signed in"):
        delivery.test(db_conn, cfg, "email", _no_links, "root", key=KEY)
    client, authority = m365.device_client(cfg["notifications"]["email"])
    assert authority.endswith("/organizations/oauth2/v2.0")
    found = m365.connect(db_conn, KEY, {"access_token": "a", "refresh_token": "rt-1",
                                        "id_token": _jwt({"preferred_username": "avisos@contoso.com", "tid": "t1"})},
                         client, authority, "root")
    assert found["account"] == "avisos@contoso.com" and "refresh_token" not in found
    stored = settings_repo.get(db_conn, MAIL_ACCOUNT_KEY)
    assert secretbox.is_encrypted(stored["refresh_token"]) and "rt-1" not in json.dumps(stored)
    delivery.test(db_conn, cfg, "email", _no_links, "root", key=KEY)
    refresh, send = microsoft.calls[-2:]
    assert refresh["form"]["refresh_token"] == "rt-1" and refresh["form"]["grant_type"] == "refresh_token"
    assert send["url"] == "https://graph.microsoft.com/v1.0/me/sendMail" and send["token"] == "user-token"
    # Microsoft dio otro refresh token: se guarda (cifrado)
    stored = settings_repo.get(db_conn, MAIL_ACCOUNT_KEY)
    assert secretbox.decrypt(KEY, stored["refresh_token"]) == "rt-2"
    # Rotar la clave de los secretos también lo vuelve a cifrar
    new = secretbox.parse_key(secretbox.generate_key())
    assert secretbox.rekey(db_conn, KEY, new) >= 1
    assert secretbox.decrypt(new, settings_repo.get(db_conn, MAIL_ACCOUNT_KEY)["refresh_token"]) == "rt-2"
    m365.disconnect(db_conn, "root")
    assert m365.account(db_conn) is None


# --------------------------------------------------------------------------- ajustes

@pytest.mark.parametrize("section, field", [
    ({"email": {"enabled": True, "method": "graph", "graph_auth": "app", "graph_tenant": "contoso.onmicrosoft.com",
                "graph_client_id": "11111111-2222-3333-4444-555555555555", "sender": "a@b.es"}},
     "notifications.email.graph_client_secret"),
    ({"email": {"method": "exchange"}}, "notifications.email.method"),
    ({"email": {"graph_client_id": "no-es-un-guid"}}, "notifications.email.graph_client_id"),
    ({"telegram": {"token": "abc"}}, "notifications.telegram.token"),
    ({"telegram": {"chats": ["grupo de sistemas"]}}, "notifications.telegram.chats"),
])
def test_invalid_settings(write_config, section, field):
    with pytest.raises(ConfigError) as exc:
        load_config(write_config({"notifications": section}))
    assert exc.value.field == field


def test_the_signed_in_account_needs_nothing_else(write_config):
    cfg = load_config(write_config({"notifications": {"email": {"enabled": True, "method": "graph",
                                                                "graph_auth": "user"},
                                                      "telegram": {"chats": ["-1001", "@avisos_it", "-1001"]}}}))
    assert cfg["notifications"]["email"]["graph_auth"] == "user"
    assert cfg["notifications"]["telegram"]["chats"] == ["-1001", "@avisos_it"]
    # Encendido basta con el token (sin chats: solo los avisos personales)
    cfg = load_config(write_config({"notifications": {"telegram": {"enabled": True, "token": TOKEN}}}))
    assert cfg["notifications"]["telegram"]["enabled"] and cfg["notifications"]["telegram"]["chats"] == []


# --------------------------------------------------------------------------- reparar la aplicación de correo

def test_repair_the_mail_app_fixes_only_what_is_missing(monkeypatch):
    from storageweb.providers.entra import register
    calls = []

    def fake(method, url, *, token=None, form=None, body=None, timeout=None):
        calls.append((method, url.split("/v1.0", 1)[-1], body))
        if method == "GET" and "/applications?" in url:
            return 200, {"value": [{"id": "obj", "appId": "cid", "displayName": "Avisos", "isFallbackPublicClient": False,
                                    "requiredResourceAccess": [{"resourceAppId": register.GRAPH_APP_ID, "resourceAccess": [
                                        {"id": register.MAIL_SEND_ROLE, "type": "Role"}]}]}]}
        if method == "GET" and "/servicePrincipals?" in url:
            return 200, {"value": [{"id": "graphsp" if register.GRAPH_APP_ID in url else "sp"}]}
        if method == "GET" and "/oauth2PermissionGrants?" in url:
            return 200, {"value": [{"id": "g1", "consentType": "AllPrincipals", "scope": "Mail.Send"}]}
        if "/appRoleAssignments" in url:
            return 400, {"error": {"message": "Permission being assigned already exists on the object"}}
        return 204, {}
    monkeypatch.setattr(register, "_request", fake)
    result = register.repair_mail_app("token", "cid")
    patches = [(url, body) for method, url, body in calls if method == "PATCH"]
    resources = next(b for u, b in patches if "requiredResourceAccess" in (b or {}))["requiredResourceAccess"][0]
    assert {(a["id"], a["type"]) for a in resources["resourceAccess"]} == {
        (register.MAIL_SEND_ROLE, "Role"), (register.MAIL_SEND_SCOPE, "Scope"), (register.OFFLINE_ACCESS_SCOPE, "Scope")}
    assert any(b == {"isFallbackPublicClient": True} for u, b in patches)
    assert any("/oauth2PermissionGrants/g1" in u and b["scope"] == "Mail.Send offline_access" for u, b in patches)
    assert len(result["fixed"]) == 3 and result["warnings"] == [] and "client_secret" not in result


def test_a_mail_app_only_for_an_account_has_no_application_permission_nor_secret(monkeypatch):
    from storageweb.providers.entra import register
    from tests.sso_helpers import make_jwt
    calls = []

    def fake(method, url, *, token=None, form=None, body=None, timeout=None):
        calls.append((method, url.split("/v1.0", 1)[-1], body))
        if method == "POST" and url.endswith("/applications"):
            return 201, {"id": "obj", "appId": "cid"}
        if method == "POST" and url.endswith("/servicePrincipals"):
            return 201, {"id": "sp"}
        if method == "GET" and "/servicePrincipals?" in url:
            return 200, {"value": [{"id": "graphsp"}]}
        if method == "GET" and "/oauth2PermissionGrants?" in url:
            return 200, {"value": []}
        return 201, {}
    monkeypatch.setattr(register, "_request", fake)
    result = register.register_mail_app(make_jwt(tid="t1"), name="Avisos", delegated_only=True)
    created = calls[0][2]["requiredResourceAccess"][0]["resourceAccess"]
    assert {(a["id"], a["type"]) for a in created} == set(register.MAIL_DELEGATED)
    paths = [p for _m, p, _b in calls]
    assert not any("addPassword" in p or "appRoleAssignments" in p for p in paths)
    assert "client_secret" not in result and result["client_id"] == "cid"
    grant = next(b for m, p, b in calls if m == "POST" and p == "/oauth2PermissionGrants")
    assert grant["scope"] == "Mail.Send offline_access"


def test_the_expiry_of_a_secret_comes_from_its_hint():
    """«Reparar» lee la caducidad del secreto guardado: Graph guarda sus tres primeros caracteres (``hint``)."""
    from storageweb.providers.entra.register import secret_expiry
    app = {"passwordCredentials": [{"hint": "Abc", "endDateTime": "2027-01-01T00:00:00Z"},
                                   {"hint": "Xyz", "endDateTime": "2028-05-24T00:00:00Z"}]}
    assert secret_expiry(app, "Xyz~larguísimo") == "2028-05-24T00:00:00Z"
    assert secret_expiry(app, "otro") == "" and secret_expiry(app, "") == ""


def test_a_fresh_mail_app_without_the_permission_yet_is_pending(monkeypatch):
    from storageweb.core.notify import m365
    from storageweb.providers.entra import check as entra_check
    from storageweb.providers.entra import common as entra_common
    monkeypatch.setattr(entra_check, "_http_get", lambda url, timeout: (200, {}, "{}"))
    monkeypatch.setattr(entra_common, "app_token_request", lambda cfg, timeout: {"access_token": _jwt({"roles": []})})
    mail = _cfg(email=GRAPH_APP)
    fresh = {r["key"]: r for r in m365.check(None, None, mail, secret_is_new=True)}
    assert fresh["mail_send"]["ok"] is None and fresh["mail_send"]["pending"]
    old = {r["key"]: r for r in m365.check(None, None, mail)}
    assert old["mail_send"]["ok"] is False and old["mail_send"]["fixable"]
    assert old["metadata"]["message"] == "El tenant existe y responde."



# --------------------------------------------------------------------------- Telegram: probar, sin sonido, temas, personal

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
    telegram.forget()
    fake = FakeTelegram()
    monkeypatch.setattr(telegram, "_call", fake)
    yield fake
    telegram.forget()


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
    from storageweb.core import notify
    from storageweb.db.repositories import audit
    bot.chats = {"-1001": {"id": -1001, "type": "supergroup", "title": "Sistemas", "is_forum": True},
                 "-1002": {"id": -1002, "type": "group", "title": "Sin temas"}}
    cfg = _cfg(telegram={"enabled": True, "token": TOKEN, "chats": ["-1001", "-1002"], "topics": {"security": 12}})
    notify.configure(cfg)
    try:
        audit.log(db_conn, "user_disabled", "eva", username="root")            # info → sin sonido, al general
        audit.log(db_conn, "ip_banned", "203.0.113.9", ip="203.0.113.9")       # crítico → suena, a su tema
        delivery.deliver(db_conn, cfg, _no_links, gather=False)
    finally:
        notify.configure(None)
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
    from storageweb.core import notify
    from storageweb.db.repositories import audit, users
    from storageweb.db.repositories import notifications as repo
    ana = users.create(db_conn, username="ana", source="local", email="ana@example.com")
    eva = users.create(db_conn, username="eva", source="local")
    users.update(db_conn, eva, telegram_chat="5005")
    cfg = _cfg(telegram={"enabled": True, "token": TOKEN})                   # sin chats de la administración
    notify.configure(cfg)
    try:
        assert channels.personal_channels(cfg) == ["telegram"]
        audit.log(db_conn, "password_changed", "ana", username="ana")          # ana no lo vinculó: nada
        audit.log(db_conn, "password_changed", "eva", username="eva")
        rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user"]
        assert [(r["channel"], r["user_id"]) for r in rows] == [("telegram", eva)]
        delivery.deliver(db_conn, cfg, _no_links, gather=False)
        assert [p["chat_id"] for p in bot.sent()] == ["5005"] and "contraseña" in bot.sent()[0]["text"]
        # Por correo y Telegram: cada persona elige por dónde
        cfg = _cfg(email={"enabled": True, "host": "smtp.example.com", "sender": "sw@example.com"},
                   telegram={"enabled": True, "token": TOKEN})
        notify.configure(cfg)
        users.update(db_conn, ana, telegram_chat="4004")
        notify.save_choices(db_conn, users.get_by_id(db_conn, ana), {}, ["telegram"])
        assert notify.via(users.get_by_id(db_conn, ana)) == ["telegram"]
        audit.log(db_conn, "password_changed", "ana", username="ana")
        rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user" and r["user_id"] == ana]
        assert [r["channel"] for r in rows] == ["telegram"]
        # Aviso por aviso: la seguridad solo por correo
        notify.save_choices(db_conn, users.get_by_id(db_conn, ana), {"account_security": ["email"]},
                            ["email", "telegram"])
        audit.log(db_conn, "password_changed", "ana", username="ana")
        rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user" and r["user_id"] == ana]
        assert [r["channel"] for r in rows][-1:] == ["email"] and len(rows) == 2
        # Sin los avisos personales por Telegram, solo el correo
        cfg["notifications"]["telegram"]["personal"] = False
        assert channels.personal_channels(cfg) == ["email"]
    finally:
        notify.configure(None)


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
