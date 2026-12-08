"""Notificaciones (core/notify/): qué se apunta en la cola, cómo se escribe cada mensaje y cómo se envía."""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from storageweb.clock import utcnow
from storageweb.core import notify
from storageweb.core.notify import channels, delivery, render
from storageweb.db.repositories import audit
from storageweb.db.repositories import notifications as repo
from storageweb.db.repositories import users
from storageweb.settings import DEFAULTS, ConfigError, load_config


def _cfg(**notifications) -> dict:
    cfg = {"app_name": "StorageWeb", "default_locale": "es", "timezone": "UTC", "network": {"public_url": ""},
           "branding": {"primary_color": ""}, "notifications": copy.deepcopy(DEFAULTS["notifications"])}
    for key, value in notifications.items():
        if isinstance(value, dict):
            cfg["notifications"][key].update(value)
        else:
            cfg["notifications"][key] = value
    return cfg


WEBHOOK = {"enabled": True, "url": "https://hooks.example.com/sw"}
EMAIL = {"enabled": True, "host": "smtp.example.com", "sender": "sw@example.com", "to": ["it@example.com"]}


@pytest.fixture(autouse=True)
def _reset():
    yield
    notify.configure(None)


def _no_links(page, anchor=""):
    return None


# --------------------------------------------------------------------------- apuntar

def test_nothing_is_queued_without_channels(db_conn):
    notify.configure(_cfg())
    audit.log(db_conn, "ip_banned", "203.0.113.7", ip="203.0.113.7", detail="auto:login_failed:20")
    assert repo.ready(db_conn, "9999") == []


def test_an_audit_event_goes_to_each_enabled_channel_that_wants_it(db_conn):
    notify.configure(_cfg(webhook=WEBHOOK, email=EMAIL))
    audit.log(db_conn, "ip_banned", "203.0.113.7", ip="203.0.113.7", detail="auto:login_failed:20")
    rows = repo.ready(db_conn, "9999")
    assert sorted(r["channel"] for r in rows) == ["email", "webhook"]
    assert rows[0]["payload"]["event"]["action"] == "ip_banned"
    # Algo que no escucha ningún aviso no se apunta
    audit.log(db_conn, "upload", "home:/a.txt", username="ana")
    assert len(repo.ready(db_conn, "9999")) == 2


def test_the_matrix_chooses_the_channels(db_conn):
    notify.configure(_cfg(webhook=WEBHOOK, email=EMAIL, events={"ip_banned": ["webhook"], "user_created": ["email"]}))
    audit.log(db_conn, "ip_banned", "203.0.113.7")
    audit.log(db_conn, "user_created", "eva", username="root")
    assert {(r["event"], r["channel"]) for r in repo.ready(db_conn, "9999")} == {("ip_banned", "webhook"),
                                                                                ("user_created", "email")}


def test_admin_sign_in_only_for_administrators(db_conn):
    users.create(db_conn, username="root", source="local", role="admin")
    users.create(db_conn, username="ana", source="local", role="user")
    notify.configure(_cfg(webhook=WEBHOOK, events={"admin_sign_in": ["webhook"]}))
    audit.log(db_conn, "login", username="ana", ip="10.0.0.1")
    audit.log(db_conn, "login", username="root", ip="10.0.0.2")
    rows = repo.ready(db_conn, "9999")
    assert [r["payload"]["event"]["user"] for r in rows] == ["root"]


def test_a_notice_names_who_did_it_by_their_name_now(db_conn):
    """«Por: …» dice el nombre visible de quien lo hizo (no su UPN) y los datos del webhook llevan las cuentas."""
    users.create(db_conn, username="root@corp.example", source="entraid", role="admin", display_name="Rosa Ortiz")
    eva = users.get_by_id(db_conn, users.create(db_conn, username="eva", source="local"))
    notify.configure(_cfg(webhook=WEBHOOK, events={"user_created": ["webhook"]}))
    audit.log(db_conn, "user_created", "eva", username="root@corp.example")
    row = repo.ready(db_conn, "9999")[0]
    assert row["payload"]["event"]["user_name"] == "Rosa Ortiz"
    item = render.message([row], "StorageWeb", "pie", _no_links).items[0]
    assert ("Por", "Rosa Ortiz") in [(str(n), v) for n, v in item.facts]
    assert item.data["user"] == "root@corp.example" and item.data["target_uid"] == eva["uid"]
    assert item.data["user_uid"] == users.get_by_username(db_conn, "root@corp.example")["uid"]


def test_personal_notifications_follow_the_owner_and_their_choice(db_conn):
    uid = users.create(db_conn, username="ana", source="local", email="ana@example.com")
    users.create(db_conn, username="eva", source="local")         # sin correo
    notify.configure(_cfg(email=EMAIL))
    audit.log(db_conn, "link_upload", "home:/buzon/a.pdf", username=None, detail="link=abcd1234 owner=ana 2048")
    audit.log(db_conn, "password_changed", "eva", username="eva")
    rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user"]
    assert [(r["event"], r["user_id"]) for r in rows] == [("link_upload", uid)]
    # Ya no lo quiere: no se apunta
    notify.save_choices(db_conn, users.get_by_id(db_conn, uid), {"link_upload": False})
    audit.log(db_conn, "link_upload", "home:/buzon/b.pdf", detail="link=abcd1234 owner=ana 10")
    assert len([r for r in repo.ready(db_conn, "9999") if r["audience"] == "user"]) == 1
    # Y lo que el administrador no ofrece, tampoco
    notify.configure(_cfg(email=EMAIL, personal_off=["account_security"]))
    audit.log(db_conn, "password_changed", "ana", username="ana")
    assert len([r for r in repo.ready(db_conn, "9999") if r["audience"] == "user"]) == 1


def test_sign_in_from_a_new_address(db_conn):
    users.create(db_conn, username="ana", source="local", email="ana@example.com")
    notify.configure(_cfg(email=EMAIL))

    def personal_rows():
        return [r for r in repo.ready(db_conn, "9999") if r["event"] == "new_sign_in"]
    audit.log(db_conn, "login", username="ana", ip="10.0.0.1")     # la primera: no hay con qué comparar
    audit.log(db_conn, "login", username="ana", ip="10.0.0.1")     # la de siempre
    assert personal_rows() == []
    audit.log(db_conn, "login", username="ana", ip="198.51.100.9")
    assert [r["payload"]["event"]["ip"] for r in personal_rows()] == ["198.51.100.9"]


def test_by_admin_actions_go_to_the_account_acted_upon(db_conn):
    uid = users.create(db_conn, username="ana", source="local", email="ana@example.com")
    notify.configure(_cfg(email=EMAIL))
    audit.log(db_conn, "password_reset_by_admin", "ana", username="root")
    rows = [r for r in repo.ready(db_conn, "9999") if r["audience"] == "user"]
    assert [r["user_id"] for r in rows] == [uid]


# --------------------------------------------------------------------------- escribir

def test_a_message_in_the_recipient_language():
    row = {"event": "ip_banned", "audience": "admin", "payload": {"kind": "audit", "event": {
        "ts": "2026-12-01T10:00:00+00:00", "level": "critical", "user": None, "action": "ip_banned",
        "target": "203.0.113.7", "ip": "203.0.113.7", "detail": "auto:login_failed:20"}}}
    with render.speaking("es", _cfg()):
        msg = render.message([row], "StorageWeb", "pie", lambda page, anchor="": f"https://x/{page}")
        assert msg.subject == "[StorageWeb] IP 203.0.113.7 bloqueada"
        assert "Detalle: auto:login_failed:20" in msg.text()
    with render.speaking("en", _cfg()):
        msg = render.message([row], "StorageWeb", "foot", _no_links)
        assert msg.subject == "[StorageWeb] IP address 203.0.113.7 blocked"
        assert msg.items[0].tone == "danger" and msg.items[0].link is None


def test_several_notifications_make_one_digest_and_the_html_is_escaped():
    rows = [{"event": "user_created", "audience": "admin", "payload": {"kind": "audit", "event": {
        "ts": "2026-12-01T10:00:00+00:00", "level": "info", "user": "root", "action": "user_created",
        "target": f"<b>u{i}</b>", "ip": None, "detail": None}}} for i in range(render.MAX_ITEMS + 3)]
    with render.speaking("es", _cfg()):
        msg = render.message(rows, "Mi <app>", "pie", _no_links)
        assert msg.subject == f"[Mi <app>] {render.MAX_ITEMS + 3} notificaciones"
        html = msg.html()
        assert "<b>u0</b>" not in html and "&lt;b&gt;u0&lt;/b&gt;" in html and "Mi &lt;app&gt;" in html
        assert "…y 3 más." in msg.text()
        card = msg.card()
        assert card["type"] == "AdaptiveCard" and len([b for b in card["body"] if b["type"] == "Container"]) == 25
        assert msg.payload()["more"] == 3


def test_alert_states():
    base = {"kind": "alert", "key": "backup_stale", "title": "Copias antiguas", "detail": "", "level": "warn",
            "page": "backups", "anchor": ""}
    with render.speaking("es", _cfg()):
        titles = [render.item_of({"event": "alert", "audience": "admin", "payload": {**base, "state": s}},
                                 _no_links).title for s in ("new", "worse", "reminder", "resolved")]
    assert titles == ["Copias antiguas", "Ahora es urgente: Copias antiguas", "Sigue pendiente: Copias antiguas",
                      "Resuelto: Copias antiguas"]


# --------------------------------------------------------------------------- enviar

class _Hook(BaseHTTPRequestHandler):
    got: list = []
    status = 202

    def do_POST(self):  # noqa: N802 (http.server)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).got.append((self.headers, body))       # sin distinguir mayúsculas en los nombres
        self.send_response(type(self).status)
        if type(self).status in (301, 302, 307):
            self.send_header("Location", "https://elsewhere.example.com/")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def hook():
    _Hook.got, _Hook.status = [], 202
    server = HTTPServer(("127.0.0.1", 0), _Hook)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/hook", _Hook
    server.shutdown()


def test_webhook_signed(hook):
    url, handler = hook
    cfg = _cfg(webhook={"enabled": True, "url": url, "secret": "s3cr3t"})
    channels.send_webhook(cfg, {"kind": "test", "items": []})
    headers, body = handler.got[0]
    expected = hmac.new(b"s3cr3t", headers["X-StorageWeb-Timestamp"].encode() + b"." + body, hashlib.sha256)
    assert headers["X-StorageWeb-Signature"] == "sha256=" + expected.hexdigest()
    assert headers["X-StorageWeb-Event"] == "test" and json.loads(body)["kind"] == "test"


def test_webhook_never_follows_redirects(hook):
    url, handler = hook
    handler.status = 302
    with pytest.raises(channels.NotifyError, match="HTTP 302"):
        channels.send_webhook(_cfg(webhook={"enabled": True, "url": url}), {"kind": "test", "items": []})
    assert len(handler.got) == 1


def test_deliver_gathers_retries_and_gives_up(db_conn, hook, monkeypatch):
    url, handler = hook
    cfg = _cfg(webhook={"enabled": True, "url": url})
    notify.configure(cfg)
    for ip in ("203.0.113.1", "203.0.113.2"):
        audit.log(db_conn, "ip_banned", ip, ip=ip)
    assert delivery.deliver(db_conn, cfg, _no_links)["waiting"] == 2        # se espera a que se junten
    done = delivery.deliver(db_conn, cfg, _no_links, gather=False)
    assert done["sent"] == 2 and len(handler.got) == 1                     # un solo mensaje con los dos
    assert len(json.loads(handler.got[0][1])["items"]) == 2
    # Un fallo se reintenta más tarde y, tras el último, queda «failed»
    handler.status = 500
    audit.log(db_conn, "ip_banned", "203.0.113.3")
    now = utcnow()
    for tries in range(len(delivery.BACKOFF) + 1):
        done = delivery.deliver(db_conn, cfg, _no_links, now=now, gather=False)
        now += timedelta(hours=4)
    assert done["failed"] == 1
    last = repo.history(db_conn, 1)[0]
    assert last["state"] == "failed" and last["error"].startswith("HTTP 500")
    assert delivery.health(__import__("storageweb.core.maintenance", fromlist=["state"]).state(db_conn))[
        "webhook"]["ok"] is False


def test_personal_skipped_when_the_person_no_longer_has_an_email(db_conn, monkeypatch):
    uid = users.create(db_conn, username="ana", source="local", email="ana@example.com")
    cfg = _cfg(email=EMAIL)
    notify.configure(cfg)
    audit.log(db_conn, "password_changed", "ana", username="ana")
    users.update(db_conn, uid, email=None)
    sent = []
    monkeypatch.setattr(channels, "send_email", lambda *a, **k: sent.append(a) or "x")
    done = delivery.deliver(db_conn, cfg, _no_links, gather=False)
    personal = [r for r in repo.history(db_conn) if r["audience"] == "user"]
    assert personal[0]["state"] == "skipped" and personal[0]["error"] == "no email address"
    assert done == {**done, "sent": 0, "skipped": 1} and sent == []


def test_email_goes_to_the_list_and_the_administrators(db_conn, monkeypatch):
    users.create(db_conn, username="root", source="local", role="admin", email="Root@example.com")
    users.create(db_conn, username="otro", source="local", role="admin", email="it@example.com")   # repetida
    cfg = _cfg(email=EMAIL)
    assert delivery.admin_recipients(db_conn, cfg) == ["it@example.com", "Root@example.com"]
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent["where"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context):
            sent["tls"] = True

        def login(self, user, password):
            sent["login"] = user

        def send_message(self, msg):
            sent["msg"] = msg
            return {}
    from storageweb.providers import smtp
    monkeypatch.setattr(smtp.smtplib, "SMTP", FakeSMTP)
    to = delivery.test(db_conn, cfg, "email", _no_links, "root")
    assert to == "it@example.com, Root@example.com" and sent["where"] == ("smtp.example.com", 587) and sent["tls"]
    msg = sent["msg"]
    assert msg["Bcc"] == "it@example.com, Root@example.com" and msg["Auto-Submitted"] == "auto-generated"
    assert msg["Subject"] == "[StorageWeb] Notificación de prueba"


def test_a_disabled_channel_cannot_be_tested(db_conn):
    with pytest.raises(channels.NotifyError):
        delivery.test(db_conn, _cfg(), "teams", _no_links, "root")


# --------------------------------------------------------------------------- ajustes

@pytest.mark.parametrize("section, field", [
    ({"email": {"enabled": True, "host": "", "sender": "a@b.es"}}, "notifications.email.host"),
    ({"email": {"sender": "no-es-un-correo"}}, "notifications.email.sender"),
    ({"email": {"to": ["bien@example.com", "mal"]}}, "notifications.email.to"),
    ({"teams": {"enabled": True, "url": "http://prod.example.com/x"}}, "notifications.teams.url"),
    ({"webhook": {"enabled": True, "url": ""}}, "notifications.webhook.url"),
    ({"events": {"ip_banned": ["sms"]}}, "notifications.events"),
    ({"language": "fr"}, "notifications.language"),
])
def test_invalid_settings(write_config, section, field):
    path = write_config({"notifications": section})
    with pytest.raises(ConfigError) as exc:
        load_config(path)
    assert exc.value.field == field


def test_valid_settings_are_normalized(write_config):
    path = write_config({"notifications": {"email": {**EMAIL, "security": "TLS", "port": None,
                                                     "to": ["a@example.com", "a@example.com"]},
                                           "events": {"ip_banned": ["webhook", "email"]}}})
    cfg = load_config(path)["notifications"]
    assert cfg["email"]["security"] == "tls" and cfg["email"]["port"] == 465 and cfg["email"]["to"] == ["a@example.com"]
    assert cfg["events"] == {"ip_banned": ["email", "webhook"]}
