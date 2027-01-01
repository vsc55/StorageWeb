"""Notificaciones desde la web: la página de Sistema → Notificaciones (guardar, probar un canal, historial), los
avisos personales de Mi perfil y un envío de punta a punta con el enlace a la página donde se resuelve."""
from __future__ import annotations

from datetime import timedelta

import pytest

from storageweb.clock import iso, utcnow
from storageweb.core import notifications
from storageweb.core.notifications import channels, delivery, page as notifications_page, tasks
from storageweb.db.repositories import audit, users
from storageweb.db.repositories import notifications as repo
from storageweb.web.background import notify_links
from storageweb.web.context import get_db, settings
from tests.helpers import (add_user, get_user, last_audit, settings_form, signed_in, stored_settings, update_settings,
                           visible)
from tests.sso_helpers import ENTRAID_KEY

WEBHOOK = {"enabled": True, "url": "https://hooks.example.com/sw?token=abc"}


@pytest.fixture(autouse=True)
def _reset():
    yield
    notifications.configure(None)


@pytest.fixture
def posted(monkeypatch):
    """Lo que se habría enviado por HTTP (Teams y webhook), en el punto único de la red (``httpclient.transport``); de
    las cabeceras, las propias (``X-StorageWeb-*``)."""
    from storageweb import httpclient
    sent = []

    def transport(method, url, headers, data, timeout, verify, max_bytes):
        sent.append({"url": url, "body": data,
                     "headers": {k: v for k, v in headers.items() if k.startswith("X-StorageWeb-")}})
        return httpclient.Response(202, b"", {})
    monkeypatch.setattr(httpclient, "transport", transport)
    return sent


def _noted(conn, event, channel, state, *, minutes=5, error=None, title="Copia", audience="admin", user_id=None):
    """Un envío ya terminado (o en espera) hace ``minutes``."""
    row = repo.add(conn, event, channel, audience, {"kind": "alert", "title": title}, user_id=user_id)
    conn.execute("UPDATE notifications SET created_at = ?, state = ?, error = ? WHERE id = ?",
                 (iso(utcnow() - timedelta(minutes=minutes)), state, error, row))
    conn.commit()


def test_now_counts_what_was_sent_and_tells_each_notice_once(app, admin):
    client, _ = admin
    add_user(app, "ana")
    with app.app_context():
        conn = get_db()
        _noted(conn, "alert", "email", "sent", minutes=60 * 24 * 3, title="Vieja")              # fuera de las 24 horas
        for minutes in (30, 20):                                                    # seguidas e iguales: una línea
            _noted(conn, "ip_banned", "email", "sent", minutes=minutes, title=f"IP {minutes}")
        _noted(conn, "alert", "email", "sent", minutes=8)                                       # un aviso, dos canales
        _noted(conn, "alert", "webhook", "failed", minutes=8, error="HTTP 502")
        _noted(conn, "new_login", "email", "skipped", minutes=6, error="not wanted", audience="user",
               user_id=get_user(app, "ana")["id"])
        _noted(conn, "alert", "email", "pending", minutes=1, title="Nueva")
        cfg = {**settings(), "notifications": {**settings()["notifications"], "webhook": WEBHOOK}}
        found = notifications_page.overview(conn, cfg, "24h",
                                            {delivery.HEALTH_KEY: {"webhook": {"ok": False, "error": "HTTP 502"}}})
    assert found["totals"] == {"sent": 3, "skipped": 1, "failed": 1} and found["pending_count"] == 1
    assert sum(c["total"] for c in found["columns"]) == found["total"] == 5
    lines = [(it["kind"], it["event"], it["count"], [w["channel"] for w in it["ways"]])
             for day in found["story"] for it in day["items"]]
    assert lines == [("pending", "alert", 1, ["email"]), ("skipped", "new_login", 1, ["email"]),
                     ("failed", "alert", 1, ["email", "webhook"]), ("sent", "ip_banned", 2, ["email"])]
    assert [(c["channel"], c["enabled"], c["sent_count"], c["failed_count"]) for c in found["channels"]["items"]] == \
        [("email", False, 3, 0), ("webhook", True, 0, 1)]
    html = visible(client.get("/admin/settings/notifications?period=24h").get_data(as_text=True))
    assert 'id="notify-now"' in html and "HTTP 502" in html and "para ana" in html
    assert "La persona ya no lo quiere" in html and "not wanted" not in html                     # ningún código
    assert "Vieja" in visible(client.get("/admin/settings/notifications?period=7d").get_data(as_text=True))


def test_now_offers_only_the_periods_the_history_can_fill(app):
    offered = notifications_page.offered_periods
    assert offered(0) == offered(90) == ["24h", "7d", "30d", "all"]
    assert offered(30) == ["24h", "7d", "30d"] and offered(10) == ["24h", "7d"]


def test_page_renders_and_saves_unchanged(admin):
    client, csrf = admin
    page = client.get("/admin/settings/notifications")
    assert page.status_code == 200
    html = visible(page.get_data(as_text=True))
    assert "Qué se avisa, y a dónde" in html and "IP bloqueada" in html and "Todavía no se ha enviado nada" in html
    # Sin nada con qué enviar, ningún canal ofrece su prueba (el correo, tampoco: ni SMTP, ni aplicación, ni cuenta)
    assert 'form="notify-test-' not in html.split("<button")[0] + "".join(
        b.split(">")[0] for b in html.split("<button")[1:]) and "Rellénalo y guarda para poder enviar" in html
    form = settings_form(client, "notifications")
    assert client.post("/admin/settings/notifications", data=form).status_code == 302
    assert "notifications" not in stored_settings(client.application)


def test_save_a_channel_keeps_its_secret_and_the_matrix_stores_only_changes(app, admin):
    client, csrf = admin
    form = settings_form(client, "notifications")
    form.update({"notifications_webhook_enabled": "on", "notifications_webhook_url": WEBHOOK["url"], "notifications_webhook_secret": "firma-secreta"})
    form["notify_user_created_webhook"] = "on"           # de serie, ninguno
    assert client.post("/admin/settings/notifications", data=form).status_code == 302
    with app.app_context():
        saved = settings()["notifications"]
    assert saved["webhook"]["url"] == WEBHOOK["url"] and saved["webhook"]["secret"] == "firma-secreta"
    assert saved["events"] == {"user_created": ["webhook"]}
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "token=abc" not in html and "firma-secreta" not in html and "hooks.example.com" in html
    # Guardar otra vez sin escribirlos: se conservan
    form = settings_form(client, "notifications")
    assert client.post("/admin/settings/notifications", data=form).status_code == 302
    with app.app_context():
        assert settings()["notifications"]["webhook"]["secret"] == "firma-secreta"


def test_enabled_channel_must_be_complete(admin):
    client, csrf = admin
    form = settings_form(client, "notifications")
    form["notifications_email_enabled"] = "on"
    page = client.post("/admin/settings/notifications", data=form)
    assert page.status_code == 400
    assert "«Servidor SMTP» hace falta para enviar correo" in page.get_data(as_text=True)


def test_test_button(app, admin, posted):
    client, csrf = admin
    update_settings(app, notifications={"webhook": WEBHOOK})
    page = client.post("/admin/settings/notifications/test/webhook", data={"_csrf": csrf}, follow_redirects=True)
    assert "Notificación de prueba enviada a hooks.example.com" in page.get_data(as_text=True)
    assert posted[0]["headers"] == {"X-StorageWeb-Kind": "test"}
    assert last_audit(app, "notification_tested")["detail"] == "result=ok"
    # Uno sin configurar no se prueba
    page = client.post("/admin/settings/notifications/test/teams", data={"_csrf": csrf}, follow_redirects=True)
    assert "El canal todavía no está configurado" in page.get_data(as_text=True)
    # Desde la página (admin/forms.js): el aviso en JSON, sin recargar
    answer = client.post("/admin/settings/notifications/test/teams", data={"_csrf": csrf},
                         headers={"Accept": "application/json"}).get_json()
    assert answer["ok"] is False and "todavía no está configurado" in answer["message"]
    assert last_audit(app, "notification_tested")["level"] == "warning"
    # Configurado pero apagado, sí: se prueba antes de encenderlo (y sigue sin recibir avisos); su botón ya sale
    update_settings(app, notifications={"webhook": {**WEBHOOK, "enabled": False}})
    assert 'form="notify-test-webhook"><svg' in client.get("/admin/settings/notifications").get_data(as_text=True)
    page = client.post("/admin/settings/notifications/test/webhook", data={"_csrf": csrf}, follow_redirects=True)
    assert "Notificación de prueba enviada a hooks.example.com" in page.get_data(as_text=True) and len(posted) == 2
    with app.app_context():
        assert not channels.enabled(settings(), "webhook") and channels.configured(settings(), "webhook")


def test_from_the_event_to_the_webhook_with_its_link(app, admin, posted):
    client, csrf = admin
    update_settings(app, network={"public_url": "files.example.com"}, notifications={"webhook": WEBHOOK})
    client.get("/admin/settings/notifications")          # cada petición aplica la configuración del proceso
    with app.app_context():
        audit.log(get_db(), "ip_banned", "203.0.113.7", ip="203.0.113.7", detail="trigger=auto reason=login_failed count=20")
        cfg = settings()
        done = delivery.deliver(get_db(), cfg, notify_links(app, cfg), gather=False)
    assert done["sent"] == 1
    import json
    item = json.loads(posted[0]["body"])["items"][0]
    assert item["title"] == "IP 203.0.113.7 bloqueada" and item["link"] == "https://files.example.com/admin/settings/blocking"
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "Enviada" in html and "Funciona" in html


def test_overview_warnings_are_notified_once_and_resolved(app, admin, posted, monkeypatch):
    client, csrf = admin
    update_settings(app, notifications={"webhook": WEBHOOK, "events": {"alert_resolved": ["webhook"]}})
    client.get("/admin")
    found = [{"tone": "warn", "key": "backup_stale", "title": "Copias antiguas", "detail": "", "page": "backups",
              "action": "", "anchor": ""}]
    monkeypatch.setattr(tasks.alerts, "collect", lambda *a, **k: list(found))
    with app.app_context():
        cfg = settings()
        assert tasks.watch_alerts(get_db(), cfg) == (1, 0, 0, 0)
        assert tasks.watch_alerts(get_db(), cfg) == (0, 0, 0, 0)        # sigue igual: nada
        found[0]["tone"] = "bad"
        assert tasks.watch_alerts(get_db(), cfg) == (0, 1, 0, 0)
        found.clear()
        assert tasks.watch_alerts(get_db(), cfg) == (0, 0, 0, 1)
        rows = repo.history(get_db())
    assert [r["payload"]["state"] for r in reversed(rows)] == ["new", "worse", "resolved"]


def test_the_task_runs_again_and_again(app, admin, posted, monkeypatch):
    """La tarea de verdad (``run_task``), varias veces: lo suyo no pisa lo que apunta el mantenimiento."""
    from storageweb.core import maintenance
    client, csrf = admin
    update_settings(app, notifications={"webhook": WEBHOOK})
    client.get("/admin")
    monkeypatch.setattr(tasks.alerts, "collect", lambda *a, **k: [
        {"tone": "bad", "key": "backup_offsite_failed", "title": "No llega", "detail": "", "page": "backups",
         "action": "", "anchor": ""}])
    with app.app_context():
        cfg = settings()
        task = maintenance.find_task("notify_alerts")
        for _ in range(3):
            maintenance.run_task(get_db(), cfg, task)
        results = maintenance.state(get_db())["task_results"]["notify_alerts"]
        assert not results.get("error")
        assert [r["event"] for r in repo.history(get_db())] == ["alert"]


@pytest.mark.parametrize("change, shown", [
    (lambda conn, user: users.update(conn, user["id"], enabled=False), "La cuenta ya no existe o está desactivada."),
    (lambda conn, user: users.update(conn, user["id"], email=None), "La cuenta no tiene correo."),
    (lambda conn, user: notifications.save_choices(conn, user, {"account_security": []}),
     "La persona ya no lo quiere, o ya no se ofrece."),
    (lambda conn, user: notifications.save_choices(conn, user, {}, channels=[]),
     "La persona ya no lo quiere, o ya no se ofrece."),
], ids=["disabled", "no-email", "not-this-one", "not-by-email"])
def test_the_history_tells_why_it_was_not_sent(app, admin, change, shown):
    """El motivo se guarda como un código en inglés: el historial lo dice con palabras, en el idioma de quien mira."""
    client, _csrf = admin
    update_settings(app, notifications={"email": {"enabled": True, "host": "smtp.example.com",
                                                  "sender": "sw@example.com"}})
    add_user(app, "ana", email="ana@example.com")
    client.get("/admin/settings/notifications")          # cada petición aplica la configuración del proceso
    with app.app_context():
        audit.log(get_db(), "password_changed", "ana", username="ana")
        change(get_db(), get_user(app, "ana"))
        assert delivery.deliver(get_db(), settings(), lambda *a, **k: "", gather=False)["skipped"] == 1
        code = next(r["error"] for r in repo.history(get_db()) if r["state"] == "skipped")
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert shown in html and code not in html


def test_personal_notifications_in_the_profile(app, client):
    update_settings(app, notifications={"email": {"enabled": True, "host": "smtp.example.com",
                                                  "sender": "sw@example.com"}})
    client, csrf = signed_in(app, "ana", client=client, email="ana@example.com")
    page = client.get("/profile/notifications")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "A ana@example.com" in html and "Archivos recibidos en un buzón" in html and "Tus enlaces" in html
    assert 'name="notify_link_uploaded_email"' in html and 'name="via_telegram"' not in html     # sin el bot, no se ofrece
    assert 'name="notify_link_uploaded_telegram"' not in html
    data = {"_csrf": csrf, "via_email": "on", "notify_link_uploaded_email": "on"}
    assert client.post("/profile/notifications", data=data).status_code == 302
    with app.app_context():
        user = get_user(app, "ana")
        assert notifications.wants(user, "link_uploaded", "email") and not notifications.wants(user, "new_login", "email")
        # Telegram (no ofrecido ahora) se queda como estaba: de serie, sí
        assert notifications.channels_of(user, "link_uploaded") == ["email", "telegram"]
    detail = last_audit(app, "preferences_updated")["detail"]
    assert detail.startswith("channels=telegram,email email=link_uploaded telegram=") and "new_login" in detail.split()[2]


def test_profile_section_hidden_without_email_channel(logged):
    client, csrf = logged
    assert client.get("/profile/notifications").status_code == 404
    assert "/profile/notifications" not in client.get("/profile").get_data(as_text=True)


# --------------------------------------------------------------------------- Microsoft 365 y Telegram desde la página

@pytest.fixture
def device(monkeypatch):
    """El código de dispositivo de Microsoft, sin salir a internet: ``answers`` es lo que devuelve cada consulta."""
    from storageweb.providers.entraid import register
    state = {"answers": [], "started": []}

    def start(scopes, client_id, authority):
        state["started"].append((scopes, client_id, authority))
        return {"device_code": "dc", "user_code": "ABCD-EFGH", "verification_uri": "https://microsoft.com/devicelogin",
                "expires_in": 900, "interval": 5}
    monkeypatch.setattr(register, "device_start", start)
    monkeypatch.setattr(register, "device_poll", lambda code, client_id, authority: state["answers"].pop(0))
    return state


def test_register_the_mail_app(app, admin, device, monkeypatch):
    from storageweb.providers.entraid import register
    client, csrf = admin
    months = []
    monkeypatch.setattr(register, "register_mail_app", lambda token, name, secret_months, delegated_only: months.append(
        secret_months) or {
        "tenant_id": "11111111-1111-1111-1111-111111111111", "client_id": "22222222-2222-2222-2222-222222222222",
        "client_secret": "nuevo-secreto", "secret_expires_at": "2028-12-01T00:00:00+00:00", "warnings": [],
        "portal_url": "https://x"})
    page = client.post("/admin/settings/notifications/m365/register", data={"_csrf": csrf, "secret_months": "36"},
                       follow_redirects=True)
    html = page.get_data(as_text=True)
    assert "ABCD-EFGH" in html and device["started"][0][1] == register.DEVICE_CLIENT_ID
    device["answers"] += [{"error": "authorization_pending"}, {"access_token": "admin-token"}]
    poll = client.post("/admin/settings/notifications/m365/poll", data={"_csrf": csrf},
                       headers={"Accept": "application/json"})
    assert poll.get_json()["state"] == "pending"
    poll = client.post("/admin/settings/notifications/m365/poll", data={"_csrf": csrf},
                       headers={"Accept": "application/json"})
    assert poll.get_json()["state"] == "done"
    assert "registrada en Entra ID y guardada" in poll.get_json()["message"]        # en el modal
    with app.app_context():
        mail = settings()["notifications"]["email"]
    assert (mail["method"], mail["graph_auth"], mail["graph_client_id"], mail["graph_client_secret"]) == (
        "graph", "app", "22222222-2222-2222-2222-222222222222", "nuevo-secreto")
    assert months == [36] and mail["graph_secret_months"] == 36  # la del primer paso (más de 24: por la API se puede)
    assert "nuevo-secreto" not in client.get("/admin/settings/notifications").get_data(as_text=True)
    assert last_audit(app, "entraid_app_registered")["detail"] == "section=notifications"


def test_connect_and_disconnect_the_account(app, admin, device):
    import base64
    import json
    client, csrf = admin
    claims = base64.urlsafe_b64encode(json.dumps({"preferred_username": "avisos@contoso.com"}).encode()).decode()
    client.post("/admin/settings/notifications/m365/connect", data={"_csrf": csrf})
    assert device["started"][0][0].startswith("https://graph.microsoft.com/Mail.Send offline_access")
    device["answers"].append({"access_token": "a", "refresh_token": "rt", "id_token": f"x.{claims.rstrip('=')}.y"})
    page = client.post("/admin/settings/notifications/m365/poll", data={"_csrf": csrf}, follow_redirects=True)
    html = page.get_data(as_text=True)
    assert "Sesión iniciada como avisos@contoso.com" in html and "<strong>avisos@contoso.com</strong>" in html
    assert "El correo sale como esta cuenta" in html
    with app.app_context():
        assert settings()["notifications"]["email"]["graph_auth"] == "user"
    assert last_audit(app, "mail_account_connected")["target"] == "avisos@contoso.com"
    page = client.post("/admin/settings/notifications/m365/disconnect", data={"_csrf": csrf}, follow_redirects=True)
    assert "Sin conectar" in page.get_data(as_text=True)
    assert last_audit(app, "mail_account_disconnected")["target"] == "avisos@contoso.com"


def test_look_for_telegram_chats(app, admin, monkeypatch):
    client, csrf = admin
    page = client.post("/admin/settings/notifications/telegram/chats", data={"_csrf": csrf}, follow_redirects=True)
    assert "Guarda antes el token del bot" in page.get_data(as_text=True)
    update_settings(app, notifications={"telegram": {"token": "123456789:AAH" + "x" * 32}})
    from storageweb.providers import telegram
    monkeypatch.setattr(telegram, "chats", lambda token: [{"id": "-100555", "name": "Sistemas", "kind": "supergroup"}])
    page = client.post("/admin/settings/notifications/telegram/chats", data={"_csrf": csrf}, follow_redirects=True)
    html = page.get_data(as_text=True)
    assert 'data-chat="-100555"' in html and "Sistemas" in html and "grupo" in html and "Añadir a «Chats»" in html
    # Uno que ya está en «Chats»: se dice, sin botón
    update_settings(app, notifications={"telegram": {"token": "123456789:AAH" + "x" * 32, "chats": ["-100555"]}})
    html = client.post("/admin/settings/notifications/telegram/chats", data={"_csrf": csrf},
                       follow_redirects=True).get_data(as_text=True)
    assert "ya están todos en «Chats»" in html and 'data-chat="-100555"' not in html   # no se vuelve a ofrecer
    # Al escribir en «Chats», sugerencias de los mismos (por nombre o número; lo escrito, en el cuerpo)
    telegram._recent.clear()

    def suggest(text):
        return client.post("/admin/settings/notifications/telegram/suggest", json={"q": text},
                           headers={"X-CSRF-Token": csrf, "Accept": "application/json"}).get_json()["items"]
    assert suggest("siste") == [{"value": "-100555", "label": "Sistemas", "source": "grupo"}]
    assert suggest("555")[0]["value"] == "-100555" and suggest("nada") == []
    assert client.get("/admin/settings/notifications/telegram/suggest?q=siste").status_code == 405


# --------------------------------------------------------------------------- la aplicación de correo, como la del SSO

MAIL_APP = {"enabled": True, "method": "graph", "graph_auth": "app", "graph_tenant_id": "contoso.onmicrosoft.com",
            "graph_client_id": "22222222-2222-2222-2222-222222222222", "graph_client_secret": "s3cr3t",
            "sender": "avisos@contoso.com", "to": ["it@contoso.com"]}


def _token(claims: dict) -> str:
    import base64
    import json
    return "x." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".y"


def test_check_the_mail_app(app, admin, monkeypatch):
    client, csrf = admin
    update_settings(app, notifications={"email": MAIL_APP})
    from storageweb.providers.entraid import check as entraid_check
    from storageweb.providers.entraid import common as entraid_common
    monkeypatch.setattr(entraid_check, "_http_get", lambda url, timeout: (200, {}, "{}"))
    answers = {"roles": ["Mail.Send", "User.Read.All"]}
    monkeypatch.setattr(entraid_common, "app_token_request", lambda cfg, timeout: {"access_token": _token(answers)})
    page = client.post("/admin/settings/notifications/m365/test", data={"_csrf": csrf}, follow_redirects=True)
    html = page.get_data(as_text=True)
    assert "Permiso de aplicación Mail.Send concedido" in html and "User.Read.All" in html    # en su modal
    assert 'data-open-dialog="m365-check-details"' in html and 'id="m365-check-details"' in html
    assert "No se sabe cuándo caduca el secreto" in html and "Reparar automáticamente" not in html
    # Sin Mail.Send: lo arregla «Reparar»
    answers["roles"] = []
    page = client.post("/admin/settings/notifications/m365/test", data={"_csrf": csrf}, follow_redirects=True)
    html = page.get_data(as_text=True)
    assert "no está concedido" in html and "Reparar automáticamente" in html
    assert "1 problema en la prueba de conexión" in html
    # Ocultar desde la página (admin/forms.js): JSON, sin recargar; la prueba deja de verse
    hidden = client.post("/admin/settings/notifications/m365/test/hide", data={"_csrf": csrf},
                         headers={"Accept": "application/json"})
    assert hidden.get_json()["ok"] is True
    assert "m365-check-details" not in client.get("/admin/settings/notifications").get_data(as_text=True)
    # Un secreto caducado: «Reparar» trae uno nuevo
    monkeypatch.setattr(entraid_common, "app_token_request", lambda cfg, timeout: {
        "error": "invalid_client", "error_description": "AADSTS7000222: expired"})
    page = client.post("/admin/settings/notifications/m365/test", data={"_csrf": csrf}, follow_redirects=True)
    assert "El secreto ha caducado" in page.get_data(as_text=True) or "caducado" in page.get_data(as_text=True)
    assert last_audit(app, "notification_tested")["target"] == "email"


def test_rotate_and_repair_the_mail_app(app, admin, device, monkeypatch):
    from storageweb.providers.entraid import register
    from storageweb.core.notifications import m365
    client, csrf = admin
    update_settings(app, notifications={"email": MAIL_APP})
    monkeypatch.setattr(m365, "check", lambda *a, **k: [{"key": "secret", "ok": True, "message": "ok"}])
    monkeypatch.setattr(register, "rotate_secret", lambda token, client_id, secret_months: {
        "client_secret": "otro-secreto", "secret_expires_at": "2027-06-01T00:00:00+00:00"})
    page = client.post("/admin/settings/notifications/m365/rotate", data={"_csrf": csrf}, follow_redirects=True)
    assert "Renovar el secreto" in page.get_data(as_text=True)
    assert device["started"][-1][1] == register.DEVICE_CLIENT_ID
    device["answers"].append({"access_token": "admin"})
    page = client.post("/admin/settings/notifications/m365/poll", data={"_csrf": csrf}, follow_redirects=True)
    assert "Secreto nuevo guardado" in page.get_data(as_text=True)
    with app.app_context():
        mail = settings()["notifications"]["email"]
    assert mail["graph_client_secret"] == "otro-secreto" and mail["graph_secret_expires_at"].startswith("2027-06-01")
    assert last_audit(app, "entraid_secret_rotated")["target"] == MAIL_APP["graph_client_id"]
    # Reparar: lo que arregla, en el aviso y en la auditoría
    seen = {}

    def repair(token, client_id, new_secret, secret_months, delegated_only, current_secret):
        seen.update(client=client_id, new_secret=new_secret, delegated_only=delegated_only, secret=current_secret)
        return {"fixed": ["Permiso de aplicación Mail.Send concedido"], "warnings": [],
                "steps": [{"key": "step0", "ok": True, "message": "Permisos"}],
                "secret_expires_at": "2028-11-20T13:10:00+00:00"}      # leída de Entra ID (el secreto pegado a mano)
    monkeypatch.setattr(register, "repair_mail_app", repair)
    client.post("/admin/settings/notifications/m365/repair", data={"_csrf": csrf})
    device["answers"].append({"access_token": "admin"})
    data = client.post("/admin/settings/notifications/m365/poll", data={"_csrf": csrf},
                       headers={"Accept": "application/json"}).get_json()
    # El modal se queda con el aviso, lo hecho y la comprobación de después; al cerrarlo, solo el estado se renueva
    assert data["swap"] == "#notify-email-state, #m365-check-slot, #m365-account, #m365-sender"
    # Mientras algo se activa, el modal repite la prueba aquí: contesta con su resultado
    assert data["recheck"] == "/admin/settings/notifications/m365/test"
    again = client.post(data["recheck"], data={"_csrf": csrf}, headers={"Accept": "application/json"}).get_json()
    assert again["checks"] == [{"key": "secret", "ok": True, "message": "ok"}]
    assert data["state"] == "done" and [s["message"] for s in data["steps"]][0] == "Permisos"
    assert "Aplicación reparada: Permiso de aplicación Mail.Send concedido" in data["message"]
    assert any("Caducidad del secreto guardada" in s["message"] for s in data["steps"])
    assert data["checks"] == [{"key": "secret", "ok": True, "message": "ok"}]
    assert seen == {"client": MAIL_APP["graph_client_id"], "new_secret": False, "delegated_only": False,
                    "secret": "otro-secreto"}
    with app.app_context():
        assert settings()["notifications"]["email"]["graph_secret_expires_at"].startswith("2028-11-20")
    assert last_audit(app, "entraid_app_repaired")["target"] == MAIL_APP["graph_client_id"]


def test_the_overview_warns_before_the_mail_secret_expires(app, admin):
    from datetime import timedelta
    from storageweb.clock import utcnow
    client, csrf = admin
    soon = (utcnow() + timedelta(days=10)).isoformat(timespec="seconds")
    update_settings(app, notifications={"email": {**MAIL_APP, "graph_secret_expires_at": soon}})
    html = client.get("/admin/?view=pending").get_data(as_text=True)
    assert "El secreto de la aplicación de correo caduca en" in html
    page = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "Abrir en Entra ID" in page and "Renovar secreto" in page


def test_register_a_mail_app_only_for_an_account(app, admin, device, monkeypatch):
    """El primer paso del modal: nombre y «Solo para iniciar sesión con una cuenta» (sin Mail.Send de aplicación ni
    secreto): el correo pasa a «Cuenta» con ese cliente."""
    from storageweb.providers.entraid import register
    client, csrf = admin
    seen = {}

    def fake(token, name, secret_months, delegated_only):
        seen.update(name=name, delegated_only=delegated_only)
        return {"tenant_id": "11111111-1111-1111-1111-111111111111",
                "client_id": "33333333-3333-3333-3333-333333333333", "warnings": [], "portal_url": "https://x"}
    monkeypatch.setattr(register, "register_mail_app", fake)
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'id="m365-register-setup"' in html and "Notificaciones de StorageWeb" in html
    resp = client.post("/admin/settings/notifications/m365/register", headers={"Accept": "application/json"},
                       data={"_csrf": csrf, "app_name": "Avisos (DEV)", "delegated_only": "on"})
    assert 'id="device-flow"' in resp.get_json()["html"]            # el modal del código, sin recargar
    device["answers"].append({"access_token": "admin"})
    data = client.post("/admin/settings/notifications/m365/poll", data={"_csrf": csrf},
                       headers={"Accept": "application/json"}).get_json()
    assert data["state"] == "done" and "Ahora inicia sesión con la cuenta que envía" in data["message"]
    assert data["checks"] == []           # sin prueba de después: todavía no hay cuenta (es el paso siguiente)
    assert seen == {"name": "Avisos (DEV)", "delegated_only": True}
    with app.app_context():
        mail = settings()["notifications"]["email"]
    assert (mail["graph_auth"], mail["graph_user_client_id"], mail["graph_client_secret"]) == (
        "user", "33333333-3333-3333-3333-333333333333", "")
    assert mail["graph_client_id"] == ""             # la del modo aplicación, sin tocar
    assert mail["graph_user_app_name"] == "Avisos (DEV)"     # su nombre, para enseñarlo con el identificador
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "<dt>Nombre</dt><dd>Avisos (DEV)</dd>" in html and '<dd class="mono">33333333-3333-3333-3333-333333333333</dd>' in html


def test_the_secret_expiry_is_read_only(app, admin):
    """La caducidad la guarda StorageWeb (de Entra ID): ni «cambiado», ni Restablecer, ni cuenta en la página."""
    client, csrf = admin
    update_settings(app, notifications={"email": {**MAIL_APP, "graph_secret_expires_at": "2028-11-20T15:43:00+00:00",
                                                  "graph_secret_months": 36}})
    page = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'value="notifications.email.graph_secret_expires_at"' not in page       # sin botón Restablecer
    assert page.count("20 de noviembre de 2028") == 1 and 'id="f-notifications-email-graph_secret_expires_at"' in page
    assert 'value="notifications.email.graph_secret_months"' in page            # uno con valor de serie, sí
    assert 'value="notifications.email.graph_client_secret"' in page            # y un secreto (no hay otra forma)
    # Uno cuyo valor de serie es vacío (un texto, una lista): ni «modificado» ni Restablecer (solo lo borraría)
    assert 'value="notifications.email.graph_client_id"' not in page and 'value="notifications.email.to"' not in page
    client.post("/admin/settings/reset-field", data={"_csrf": csrf, "field": "notifications.email.graph_secret_expires_at"})
    assert stored_settings(app)["notifications"]["email"]["graph_secret_expires_at"].startswith("2028-11-20")
    with app.test_request_context():
        from storageweb.web import nav
        changed = nav.context(["notifications.email.graph_secret_expires_at", "notifications.email.graph_client_id",
                               "notifications.email.graph_secret_months"])
        assert changed["nav_changed"] == {"notifications": 1}
    # Restablecer un secreto lo hace el servidor; desde la página (admin/forms.js), JSON y sin recargar. Con el canal
    # encendido no se puede (le haría falta): lo dice en el aviso
    def reset():
        return client.post("/admin/settings/reset-field", data={"_csrf": csrf, "field": "notifications.email.graph_client_secret"},
                           headers={"Accept": "application/json"}).get_json()
    assert reset()["ok"] is False and "No se puede restablecer" in reset()["message"]
    update_settings(app, notifications={"email": {**MAIL_APP, "enabled": False}})
    answer = client.post("/admin/settings/reset-field", data={"_csrf": csrf, "field": "notifications.email.graph_client_secret"},
                         headers={"Accept": "application/json"}).get_json()
    assert answer["ok"] is True and "Secreto de cliente" in answer["message"]
    assert stored_settings(app)["notifications"]["email"].get("graph_client_secret", "") == ""
    # Un secreto pegado a mano: no se sabe cuándo caduca, y el estado dice cómo saberlo
    update_settings(app, notifications={"email": {**MAIL_APP, "graph_secret_expires_at": ""}})
    page = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "No se sabe cuándo caduca este secreto" in page


def test_addresses_to_choose_and_the_recipients_as_a_list(app, admin, monkeypatch):
    """El remitente y «Enviar a» buscan entre las cuentas y los directorios (Entra ID…); «Enviar a» llega como lista."""
    from storageweb.core.accounts import directory
    from storageweb.providers.base import DirectoryPerson
    from tests.helpers import add_user
    client, csrf = admin
    add_user(app, "lucia", email="lucia@example.com", display_name="Lucía Pérez")

    class Directory:
        key, label = ENTRAID_KEY, "Entra ID"

        def section(self, cfg):
            return {}

        def search_people(self, section, text, limit):
            return [DirectoryPerson("1", "buzon", "Buzón de avisos", "avisos@example.com"),
                    DirectoryPerson("2", "lucia", "Lucía", "LUCIA@example.com")]     # repetida: gana la cuenta
    monkeypatch.setattr(directory, "import_methods", lambda cfg: [Directory()])
    url = "/admin/settings/notifications/addresses"

    def ask(text, token=csrf):
        return client.post(url, json={"q": text}, headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert client.get(url + "?q=luc").status_code == 405         # lo buscado nunca en la URL
    assert ask("luc", "otro").status_code in (400, 403)          # sin el token CSRF, no
    assert ask("luc").get_json()["items"] == [
        {"value": "lucia@example.com", "label": "Lucía Pérez", "source": "Cuenta de StorageWeb"},
        {"value": "avisos@example.com", "label": "Buzón de avisos", "source": "Entra ID"}]
    assert ask("l").get_json() == {"items": []}
    # «Enviar a»: las etiquetas (separadas por comas) o, sin JavaScript, una por línea
    form = settings_form(client, "notifications")
    form["notifications_email_to"] = "it@example.com, ops@example.com;" + chr(10) + "IT@example.com"
    assert client.post("/admin/settings/notifications", data=form).status_code == 302
    with app.app_context():
        assert settings()["notifications"]["email"]["to"] == ["it@example.com", "ops@example.com"]
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'data-list="email"' in html and "it@example.com, ops@example.com</textarea>" in html


def test_the_email_tab_says_where_the_alerts_go_and_the_personal_tab_who_gets_them(app, admin):
    """Los dos datos van juntos en la página y cada uno enseña lo suyo: las direcciones de administración en Correo y
    a cuántas personas se llega en Personales."""
    client, _token = admin
    with app.app_context():
        update_settings(app, notifications={"email": {"enabled": True, "to": ["it@example.org"], "host": "smtp.example.org",
                                                      "sender": "storageweb@example.org"}})
    html = visible(client.get("/admin/settings/notifications").get_data(as_text=True))
    assert "Ahora van a: it@example.org" in html
    assert "Con Telegram vinculado" in html


def test_a_cancelled_sign_in_says_so(app, admin, device):
    client, csrf = admin
    client.post("/admin/settings/notifications/m365/connect", data={"_csrf": csrf})
    client.post("/admin/settings/notifications/m365/cancel", data={"_csrf": csrf})
    data = client.post("/admin/settings/notifications/m365/poll", data={"_csrf": csrf},
                       headers={"Accept": "application/json"}).get_json()
    assert "ha caducado o se ha cancelado" in data["message"]


def test_stop_using_the_own_sign_in_application(app, admin, device):
    """Modo Cuenta con aplicación propia: «Desvincular la aplicación» vuelve al cliente público de Microsoft y
    desconecta la cuenta (su token era de esa aplicación), sin tocar la del modo aplicación; sin recargar (JSON)."""
    from storageweb.core.notifications import m365
    client, csrf = admin
    update_settings(app, notifications={"email": {"method": "graph", "graph_auth": "user",
                                                  "graph_client_id": "22222222-2222-2222-2222-222222222222",
                                                  "graph_user_client_id": "33333333-3333-3333-3333-333333333333"}})
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "Desvincular la aplicación" in html and 'form="m365-unlink-form"' in html
    answer = client.post("/admin/settings/notifications/m365/unregister", data={"_csrf": csrf},
                         headers={"Accept": "application/json"}).get_json()
    assert answer["ok"] is True and "cliente público de Microsoft" in answer["message"]
    with app.app_context():
        mail = settings()["notifications"]["email"]
        assert mail["graph_user_client_id"] == "" and m365.account(get_db()) is None
        assert mail["graph_client_id"] == "22222222-2222-2222-2222-222222222222"     # la del modo aplicación, sigue
    assert last_audit(app, "mail_app_unregistered")["target"] == "33333333-3333-3333-3333-333333333333"
    assert 'form="m365-unlink-form"' not in client.get("/admin/settings/notifications").get_data(as_text=True)


def test_account_mode_in_two_steps(app, admin):
    """Modo cuenta: 1, con qué aplicación se inicia sesión (la elegida marcada; la otra, con su acción); 2, la cuenta."""
    client, csrf = admin
    update_settings(app, notifications={"email": {"method": "graph", "graph_auth": "user"}})
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "Con qué aplicación se inicia sesión" in html and "La cuenta que envía" in html
    assert 'name="notifications_email_login_app" value="public" checked' in html and "Registrarla en Entra ID" in html   # el público
    assert 'form="m365-unlink-form"' not in html
    update_settings(app, notifications={"email": {"method": "graph", "graph_auth": "user",
                                                  "graph_user_client_id": "33333333-3333-3333-3333-333333333333"}})
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert "Desvincular la aplicación" in html                                                 # una propia
    assert 'name="notifications_email_login_app" value="own" checked' in html


def test_choosing_the_public_client_and_saving_unlinks_the_own_application(app, admin, device):
    """La tarjeta del modo cuenta es un ajuste: el cliente público y Guardar dejan de usar la aplicación propia (y la
    cuenta conectada, que era de ella, se desconecta); la propia sin registrar no se puede guardar."""
    from storageweb.core.notifications import m365
    client, csrf = admin
    update_settings(app, notifications={"email": {"method": "graph", "graph_auth": "user"}})
    form = settings_form(client, "notifications")
    form["notifications_email_login_app"] = "own"
    page = client.post("/admin/settings/notifications", data=form)
    assert page.status_code == 400 and "regístrala antes" in page.get_data(as_text=True)
    update_settings(app, notifications={"email": {"method": "graph", "graph_auth": "user",
                                                  "graph_client_id": "22222222-2222-2222-2222-222222222222",
                                                  "graph_user_client_id": "33333333-3333-3333-3333-333333333333"}})
    with app.app_context():
        m365.connect(get_db(), None, {"refresh_token": "rt", "access_token": "x.e30.y"}, "33333333", "organizations", "root")
    form = settings_form(client, "notifications")
    form["notifications_email_login_app"] = "public"
    assert client.post("/admin/settings/notifications", data=form).status_code == 302
    with app.app_context():
        mail = settings()["notifications"]["email"]
        assert mail["graph_user_client_id"] == "" and m365.account(get_db()) is None
        assert mail["graph_client_id"] == "22222222-2222-2222-2222-222222222222"     # la del modo aplicación, sigue
    assert last_audit(app, "mail_app_unregistered")["target"] == "33333333-3333-3333-3333-333333333333"


def test_mail_secret_warning_days_and_unlinking_the_application(app, admin):
    """Modo aplicación: los días de aviso del secreto son un ajuste (como en el inicio de sesión) y «Desvincular la
    aplicación» borra tenant, cliente y secreto y apaga el correo si iba con ella (la aplicación sigue en Entra ID)."""
    from datetime import timedelta
    from storageweb.clock import utcnow
    client, csrf = admin
    in_45 = (utcnow() + timedelta(days=45)).isoformat(timespec="seconds")
    update_settings(app, notifications={"email": {**MAIL_APP, "graph_secret_expires_at": in_45}})
    assert "El secreto de la aplicación de correo caduca en" not in client.get("/admin/?view=pending").get_data(as_text=True)
    update_settings(app, notifications={"email": {**MAIL_APP, "graph_secret_expires_at": in_45, "graph_secret_warn_days": 60}})
    assert "El secreto de la aplicación de correo caduca en" in client.get("/admin/?view=pending").get_data(as_text=True)
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'name="notifications_email_graph_secret_warn_days" value="60"' in html and 'form="m365-unlink-app-form"' in html
    answer = client.post("/admin/settings/notifications/m365/unregister", data={"_csrf": csrf, "unlink": "app"},
                         headers={"Accept": "application/json"}).get_json()
    assert answer["ok"] is True and "se ha apagado" in answer["message"]
    with app.app_context():
        mail = settings()["notifications"]["email"]
    assert (mail["graph_tenant_id"], mail["graph_client_id"], mail["graph_client_secret"], mail["enabled"]) == ("", "", "", False)
    assert last_audit(app, "mail_app_unregistered")["detail"] == "kind=app"


# --------------------------------------------------------------------------- Telegram: probar y vincular el de cada persona

BOT = "123456789:AAH" + "x" * 32


@pytest.fixture
def bot(monkeypatch):
    """La API del bot (``telegram._call``): el bot, un grupo y quién pulsó *Iniciar*."""
    from storageweb.providers import telegram
    telegram.clear_cache()
    state = {"updates": [], "sent": []}

    def fake(token, method, payload=None):
        if method == "getMe":
            return {"ok": True, "result": {"id": 7, "username": "sw_avisos_bot", "first_name": "Avisos"}}
        if method == "getChat":
            if payload["chat_id"] != "-1001":
                raise telegram.TelegramError("Bad Request: chat not found")
            return {"ok": True, "result": {"id": -1001, "type": "supergroup", "title": "Sistemas"}}
        if method == "getChatMember":
            return {"ok": True, "result": {"status": "member"}}
        if method.startswith("getUpdates"):
            return {"ok": True, "result": state["updates"]}
        if method == "sendMessage":
            state["sent"].append(payload)
        return {"ok": True, "result": {}}
    monkeypatch.setattr(telegram, "_call", fake)
    yield state
    telegram.clear_cache()


def test_test_the_telegram_connection_without_sending(app, admin, bot):
    client, csrf = admin
    update_settings(app, notifications={"telegram": {"token": BOT, "chats": ["-1001", "-404"]}})
    answer = client.post("/admin/settings/notifications/telegram/test", data={"_csrf": csrf},
                         headers={"Accept": "application/json", "X-CSRF-Token": csrf})
    data = answer.get_json()
    assert [c["ok"] for c in data["checks"]] == [True, True, False] and bot["sent"] == []
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'id="telegram-check-details"' in html and "Sistemas (grupo): el bot puede escribir" in html
    assert last_audit(app, "notification_tested")["target"] == "telegram"
    client.post("/admin/settings/notifications/telegram/test/hide", data={"_csrf": csrf})
    assert 'id="telegram-check-details"' not in client.get("/admin/settings/notifications").get_data(as_text=True)


def test_topics_and_quiet_are_saved(app, admin):
    client, csrf = admin
    form = settings_form(client, "notifications")
    form.update({"notifications_telegram_token": BOT, "notifications_telegram_topic_security": "12", "notifications_telegram_topic_system": ""})
    form.pop("notifications_telegram_quiet", None)
    client.post("/admin/settings/notifications", data=form)
    with app.app_context():
        bot_cfg = settings()["notifications"]["telegram"]
    assert bot_cfg["topics"] == {"security": 12} and bot_cfg["quiet"] is False
    form = settings_form(client, "notifications")
    form["notifications_telegram_topic_accounts"] = "tres"
    html = client.post("/admin/settings/notifications", data=form, follow_redirects=True).get_data(as_text=True)
    assert "Temas" in html and "tiene que ser un número" in html


def test_link_your_telegram_from_the_profile(app, client, bot):
    update_settings(app, notifications={"telegram": {"enabled": True, "token": BOT}})
    client, csrf = signed_in(app, "ana", client=client)
    html = client.get("/profile/notifications").get_data(as_text=True)
    assert 'name="via_telegram"' in html and "Vincular Telegram" in html
    assert 'name="notify_link_uploaded_telegram"' in html and "Vincula antes tu Telegram" in html     # sin vincular, apagado
    # Empieza: el enlace al bot con un código de un solo uso
    client.post("/profile/telegram/connect", data={"_csrf": csrf})
    html = client.get("/profile/notifications").get_data(as_text=True)
    code = html.split("https://t.me/sw_avisos_bot?start=", 1)[1].split('"', 1)[0]
    assert len(code) > 15 and 'data-poll-url="/profile/telegram/poll"' in html

    def poll():
        return client.post("/profile/telegram/poll", data={"_csrf": csrf},
                           headers={"Accept": "application/json"}).get_json()
    assert poll()["state"] == "pending"
    # Otro que escribe el mismo texto desde un grupo no cuenta; quien pulsa Iniciar en privado, sí
    bot["updates"] = [{"message": {"chat": {"id": -5, "type": "group", "title": "G"}, "text": f"/start {code}"}},
                      {"message": {"chat": {"id": 5005, "type": "private", "first_name": "Ana"},
                                   "text": f"/start {code}"}}]
    assert poll() == {"state": "done", "message": "Telegram vinculado: Ana."}
    assert get_user(app, "ana")["telegram_chat_id"] == "5005"
    assert bot["sent"][0]["chat_id"] == "5005" and "vinculado" in bot["sent"][0]["text"]
    assert last_audit(app, "telegram_connected")["detail"] == 'name="Ana"'
    assert poll()["state"] == "expired"                                       # el código ya no vale
    # Por dónde: solo Telegram (el correo no está: ana no tiene dirección)
    html = client.get("/profile/notifications").get_data(as_text=True)
    assert 'name="via_telegram" checked' in html and "Desvincular" in html
    client.post("/profile/notifications", data={"_csrf": csrf})              # quita Telegram
    with app.app_context():
        assert notifications.via(get_user(app, "ana")) == ["email"]      # el correo, como estaba (sin dirección, no se toca)
    # Desvincular
    client.post("/profile/telegram/disconnect", data={"_csrf": csrf})
    assert get_user(app, "ana")["telegram_chat_id"] is None
    assert last_audit(app, "telegram_disconnected") is not None


def test_the_telegram_link_expires(app, client, bot, monkeypatch):
    from storageweb.web.views.profile import notifications as profile_notifications
    update_settings(app, notifications={"telegram": {"enabled": True, "token": BOT}})
    client, csrf = signed_in(app, "ana", client=client)
    monkeypatch.setattr(profile_notifications, "LINK_SECONDS", -1)                         # ya caducado
    client.post("/profile/telegram/connect", data={"_csrf": csrf})
    answer = client.post("/profile/telegram/poll", data={"_csrf": csrf}, headers={"Accept": "application/json"})
    assert answer.get_json()["state"] == "expired"
    assert "Vincular Telegram" in client.get("/profile/notifications").get_data(as_text=True)
    # Sin los avisos personales por Telegram, ni la sección (sin correo) ni el vínculo
    update_settings(app, notifications={"telegram": {"enabled": True, "token": BOT, "personal_enabled": False}})
    assert client.get("/profile/notifications").status_code == 404
    assert client.post("/profile/telegram/connect", data={"_csrf": csrf}).status_code == 404


def test_send_yourself_a_test_from_the_profile(app, client, bot, monkeypatch):
    from storageweb.web.views.profile import notifications as profile_notifications
    mails = []
    monkeypatch.setattr(channels, "send_email", lambda cfg, to, subject, text, html: mails.append(to) or ", ".join(to))
    update_settings(app, notifications={"email": {"enabled": True, "host": "smtp.example.com", "sender": "sw@example.com"},
                                        "telegram": {"enabled": True, "token": BOT}})
    client, csrf = signed_in(app, "ana", client=client, email="ana@example.com")
    html = client.get("/profile/notifications").get_data(as_text=True)
    assert 'id="notify-test-form"' in html and "data-quiet" in html and "Enviar una prueba" in html

    def test():
        return client.post("/profile/notifications/test", data={"_csrf": csrf},
                           headers={"Accept": "application/json"}).get_json()
    # Sin Telegram vinculado: solo por correo
    answer = test()
    assert answer["ok"] and answer["message"] == "Notificación de prueba enviada." and mails == [["ana@example.com"]]
    assert answer["points"] == [{"label": "Por correo:", "text": "ana@example.com", "ok": True}]
    assert bot["sent"] == [] and last_audit(app, "notification_tested")["target"] == "profile"
    assert not test()["ok"]                                            # otra enseguida, no
    monkeypatch.setattr(profile_notifications, "TEST_EVERY_SECONDS", 0)
    # Con Telegram, por los dos; solo Telegram si es lo que eligió
    with app.app_context():
        users.update(get_db(), get_user(app, "ana")["id"], telegram_chat_id="5005")
    answer = test()
    assert answer["points"][1] == {"label": "Por Telegram:", "text": "tu Telegram", "ok": True} and len(mails) == 2
    assert "tus notificaciones de StorageWeb llegan aquí" in bot["sent"][-1]["text"]
    client.post("/profile/notifications", data={"_csrf": csrf, "via_telegram": "on"})
    test()
    assert len(mails) == 2 and len(bot["sent"]) == 2
    # Nada elegido: lo dice
    client.post("/profile/notifications", data={"_csrf": csrf})
    answer = test()
    assert not answer["ok"] and "No hay por dónde enviarla" in answer["message"]
    assert last_audit(app, "notification_tested")["detail"] == "channel=telegram result=ok"


def test_each_notice_by_its_own_channels(app, client, bot, monkeypatch):
    from storageweb.db.repositories import notifications as repo
    update_settings(app, notifications={"email": {"enabled": True, "host": "smtp.example.com", "sender": "sw@example.com"},
                                        "telegram": {"enabled": True, "token": BOT}})
    client, csrf = signed_in(app, "ana", client=client, email="ana@example.com")
    with app.app_context():
        users.update(get_db(), get_user(app, "ana")["id"], telegram_chat_id="5005")
    # La seguridad por los dos; los buzones solo por Telegram; lo demás, nada
    client.post("/profile/notifications", data={"_csrf": csrf, "via_email": "on", "via_telegram": "on",
                                                "notify_account_security_email": "on", "notify_account_security_telegram": "on",
                                                "notify_link_uploaded_telegram": "on"})
    with app.app_context():
        ana = get_user(app, "ana")
        assert notifications.channels_of(ana, "account_security") == ["email", "telegram"]
        assert notifications.channels_of(ana, "link_uploaded") == ["telegram"] and notifications.channels_of(ana, "quota_near") == []
        notifications.configure(settings())
        audit.log(get_db(), "password_changed", "ana", username="ana")
        audit.log(get_db(), "link_uploaded", "home:/buzon/a.pdf", detail="link=abcd1234 owner=ana size=10")
        rows = [(r["event"], r["channel"]) for r in repo.ready(get_db(), "9999") if r["audience"] == "user"]
    assert sorted(rows) == [("account_security", "email"), ("account_security", "telegram"), ("link_uploaded", "telegram")]
    html = client.get("/profile/notifications").get_data(as_text=True)
    import re

    def checked(name):
        return bool(re.search(r'name="%s"[^>]*\schecked\W' % name, html))

    assert checked("notify_link_uploaded_telegram") and not checked("notify_link_uploaded_email")
    # La prueba de una ficha va solo por ese canal, aunque esté apagado
    client.post("/profile/notifications", data={"_csrf": csrf, "via_email": "on"})
    monkeypatch.setattr(channels, "send_email", lambda *a: "x")
    answer = client.post("/profile/notifications/test", data={"_csrf": csrf, "channel": "telegram"},
                         headers={"Accept": "application/json"}).get_json()
    assert [p["label"] for p in answer["points"]] == ["Por Telegram:"] and bot["sent"]


def test_the_personal_tab_says_who_they_can_reach(app, admin):
    client, csrf = admin
    update_settings(app, notifications={"email": {"enabled": True, "host": "smtp.example.com", "sender": "sw@example.com"},
                                        "telegram": {"enabled": True, "token": BOT}})
    with app.app_context():
        users.create(get_db(), username="eva", source="local", email="eva@example.com")
        uid = users.create(get_db(), username="leo", source="local")
        users.create(get_db(), username="sin", source="local")
        users.update(get_db(), uid, telegram_chat_id="7007")
        people = notifications.recipients(get_db(), settings())
    names = [p["username"] for p in people["none"]]
    assert people["telegram"] == 1 and "sin" in names and "eva" not in names and "leo" not in names
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    assert 'id="notify-personal-state"' in html and "Sus enlaces" in html and "apagado si no se cambia" in html
    assert "Con Telegram vinculado" in html and 'data-open-dialog="notify-people-none"' in html
    assert 'id="notify-people-none"' in html and "<strong>sin</strong>" in html and "<strong>eva</strong>" not in html
    assert "Telegram sin vincular" in html and "pídeles que vinculen su Telegram" in html
    assert "Necesitan el canal de correo" not in html


def test_the_personal_tab_speaks_of_their_links(admin):
    client, csrf = admin
    html = client.get("/admin/settings/notifications").get_data(as_text=True)
    tab = html[html.index('id="notify-personal"'):html.index('id="notify-personal-state"')]
    assert "uno de sus enlaces" in tab and "Descargas de sus enlaces" in tab and "Su carpeta personal" in tab
    assert "tus enlaces" not in tab and "tu cuenta" not in tab


def test_the_band_says_which_channels_work(admin, app):
    """La franja de arriba: sin canales, gris; encendido, por dónde se avisa; si el último envío falló, naranja y cuál
    (lo mismo que dice el aviso del Resumen)."""
    client, _ = admin

    def band():
        html = visible(client.get("/admin/settings/notifications").get_data(as_text=True))
        at = html.index('id="notify-band"')
        return html[html.rindex("<div", 0, at):html.index("</div>", at)]
    assert "is-off" in band() and "No se avisa por ningún sitio" in band()
    update_settings(app, notifications={"webhook": WEBHOOK})
    assert "is-ok" in band() and "Se avisa por Webhook" in band() and "0 enviadas en 7 días" in band()
    with app.app_context():
        delivery._note_health(get_db(), {"webhook": {"ok": False, "at": "2026-12-25T10:00:00+00:00", "error": "HTTP 500"}})
    assert "is-warn" in band() and "No llega por Webhook" in band()
