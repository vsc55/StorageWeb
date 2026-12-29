"""El Resumen con vistas: Por zonas (la de serie), Pendientes (con posponer), Tendencias, Espacio, Seguridad
y Funciones (sus interruptores, en test_features.py)."""
import re
import sqlite3
from datetime import date, timedelta

import pytest

from storageweb import clock
from storageweb.core import disk_usage, maintenance, overview, trends
from storageweb.db.repositories import audit
from tests.helpers import PU, S, add_user, last_audit, visible


def _page(client, url="/admin/"):
    resp = client.get(url)
    assert resp.status_code == 200, url
    return visible(resp.get_data(as_text=True))


def _zone_line(html: str, label: str) -> tuple[str, str]:
    """A dónde lleva la línea ``label`` de su tarjeta y lo que dice."""
    found = re.search(rf'<a class="ov-row" href="([^"]+)"[^>]*><span class="ov-row-label">{re.escape(label)}</span>\s*(.*?)</a>', html, re.S)
    assert found, label
    return found[1], " ".join(re.sub(r"<[^>]+>", "", found[2]).split())


def test_every_view_renders_and_the_choice_is_remembered(admin):
    client, _csrf = admin
    html = _page(client)
    assert 'aria-current="page">Por zonas' in html.replace("\n", "")
    for view, text in (("pending", "Pospuestos"), ("trends", "Archivos subidos por día"),
                       ("space", "Dónde se guarda"), ("security", "Estado de la seguridad"),
                       ("features", "encendidas."),
                       ("zones", "Lo que más se hace")):
        assert text in _page(client, f"/admin/?view={view}"), view
    _page(client, "/admin/?view=space")
    assert "Compartido fuera" in _page(client)            # sin ?view=: la última elegida
    assert "Compartido fuera" in _page(client, "/admin/?view=nada")  # una que no existe: la de antes


def test_zones_show_state_and_the_strip_links_each_notice(make_app, tmp_path):
    app = make_app({"storage": {"shares": [{"uid": S("facturas"), "address": "facturas", "label": "Facturas", "path": str(tmp_path / "no"),
                                            "users": ["*"]}]}})
    from tests.helpers import signed_in
    client, _csrf = signed_in(app, "root", role="admin", csrf_url=None)
    html = _page(client, "/admin/?view=zones")
    assert "Necesita tu atención · 1" in html and f'href="/admin/access/shares#share-{S("facturas")}"' in html
    assert "Por revisar" in html and "En orden" in html          # Acceso, con su aviso; las demás zonas, bien
    assert "Ver en Pendientes" in html


def test_pending_snooze_and_show_again(make_app, tmp_path):
    # Con carpetas permitidas y sin papelera: sin ellas, el disco del servidor y la papelera que solo ven los
    # administradores dejan sus avisos (informativos) en Pendientes
    app = make_app({"trash": {"enabled": False}, "storage": {"allowed_folders": [str(tmp_path)],
                                "shares": [{"uid": S("facturas"), "address": "facturas", "label": "Facturas", "path": str(tmp_path / "no"),
                                            "users": ["*"]}]}})
    from tests.helpers import signed_in
    client, csrf = signed_in(app, "root", role="admin", csrf_url="/admin/?view=pending")
    html = _page(client, "/admin/?view=pending")
    assert "La carpeta compartida «Facturas» no existe en el servidor" in html and "Nada pospuesto." in html
    assert 'class="rail-badge"' in html
    resp = client.post("/admin/alerts/share_missing/snooze", data={"_csrf": csrf, "days": "7"})
    assert resp.status_code == 302
    assert last_audit(app, "alert_snoozed")["detail"] == "days=7"
    # Los informativos de una instalación nueva (sin dirección pública, avisos de bloqueos sin canal…), también
    import re
    others = set(re.findall(r'/admin/alerts/([\w-]+)/snooze', _page(client, "/admin/?view=pending")))
    for key in others:
        client.post(f"/admin/alerts/{key}/snooze", data={"_csrf": csrf, "days": "7"})
    html = _page(client, "/admin/?view=pending")
    assert "Nada que hacer" in html and "Volver a enseñar" in html and 'class="rail-badge"' not in html
    assert "Todo en orden: nada necesita tu atención" in _page(client, "/admin/?view=zones")  # ni en la línea
    assert client.post("/admin/alerts/share_missing/snooze", data={"_csrf": csrf, "days": "3"}).status_code == 400
    assert client.post("/admin/alerts/no-existe/snooze", data={"_csrf": csrf, "days": "7"}).status_code == 404
    for key in {"share_missing", *others}:
        client.post(f"/admin/alerts/{key}/wake", data={"_csrf": csrf})
    assert "Nada pospuesto." in _page(client, "/admin/?view=pending")
    assert last_audit(app, "alert_woken") is not None
    # Pospuesto por un administrador, otro lo sigue viendo
    from tests.helpers import signed_in as other
    client.post("/admin/alerts/share_missing/snooze", data={"_csrf": csrf, "days": "1"})
    second, _ = other(app, "jefa", role="admin", csrf_url=None)
    assert "no existe en el servidor" in _page(second, "/admin/?view=pending")


def test_trends_count_the_audit_log_by_day(app, admin):
    client, _csrf = admin
    with app.app_context():
        from storageweb.web.context import get_db, settings
        conn = get_db()
        audit.log(conn, "login", None, username="ana")
        audit.log(conn, "upload", "home:/a.txt", username="ana", detail="size=2048")
        audit.log(conn, "upload", "home:/b.txt", username="ana", detail="size=1024 via=webdav")
        audit.log(conn, "upload", "home:/c.txt", username="ana", detail='size=512 via=api token="script"')    # con un token
        audit.log(conn, "login_failed", "beto")
        t = trends.trends(conn, settings(), "7d")
    uploads = t["measures"]["uploads"]
    assert t["days"] == 7 and uploads["total"] == 3 and uploads["size"] == 3584
    assert len(uploads["columns"]) == 7 and uploads["columns"][-1]["parts"] == {"uploads": 3} and uploads["columns"][-1]["percent"] == 100
    assert t["measures"]["failed"]["total"] >= 1 and t["measures"]["logins"]["total"] >= 1      # más la entrada de root en la prueba
    assert not t["compared"] and uploads["change"] is None               # la auditoría no llega a los días de antes
    assert t["top"][0]["username"] == "ana"
    html = _page(client, "/admin/?view=trends&period=30d")
    assert "3,5 KB" in html and "30 días" in html


def test_storage_usage_task_and_space_view(app, admin, tmp_path):
    client, _csrf = admin
    with app.app_context():
        from storageweb.web.context import get_db, settings
        task = maintenance.find_task("storage_usage")
        run = maintenance.run_task(get_db(), settings(), task)
        state = maintenance.state(get_db())[overview.SPACE_KEY]
    assert run is not None and state["history"][-1]["used"] > 0 and state["at"]
    html = _page(client, "/admin/?view=space")
    assert "Disco del servidor" in html and "libres de" in html and "Datos de StorageWeb" in html


def test_recent_activity_in_words(app, admin):
    client, _csrf = admin
    add_user(app, "ana")
    with app.app_context():
        from storageweb.web.context import get_db
        audit.log(get_db(), "upload", "home:/Proyectos/plan.pdf", username="ana", detail="size=10")
        audit.log(get_db(), "rare_action_for_the_test", "x", username="ana")
    html = _page(client, "/admin/?view=zones")
    assert "subió Proyectos/plan.pdf" in html
    assert "<code>rare_action_for_the_test</code> x" in html            # una que no tiene frase: su nombre


def test_security_view_uses_the_posture_checks(admin):
    client, _csrf = admin
    html = _page(client, "/admin/?view=security")
    assert "Estado de la seguridad" in html and "Verificación en dos pasos" in html
    assert _zone_line(html, "Explorador de la API")[1] == "encendido" and _zone_line(html, "Obligatoria para")[1] == "nadie"


def _index_app(make_app, tmp_path, **extra):
    shared = tmp_path / "equipo"
    shared.mkdir()
    (shared / "a.txt").write_bytes(b"a")
    return make_app({"storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"]}]}, "finder": {"engine": "index"}, **extra})


def test_overview_shows_integrity_and_the_search_index(make_app, tmp_path):
    from storageweb.web.context import get_db, settings
    from tests.helpers import signed_in
    app = _index_app(make_app, tmp_path)
    client, _csrf = signed_in(app, "root", role="admin", csrf_url=None)
    html = _page(client, "/admin/?view=zones")
    assert "Integridad" in html and "nada por revisar" in html          # Seguridad: lo de Integridad
    assert "Índice de búsqueda" in html and "0 % indexado" in html       # Sistema: aún sin ninguna vuelta
    with app.test_request_context():
        maintenance.run_task(get_db(), settings(), maintenance.find_task("finder_index"))
    html = _page(client, "/admin/?view=zones")
    assert "al día" in html and "última ejecución hace" in html
    html = _page(client, "/admin/?view=security")                         # su tarjeta en la vista Seguridad
    assert "archivos o avisos por revisar" in html and "de la vuelta" in html and "al día" in html
    from tests.helpers import update_settings
    update_settings(app, finder={"engine": "live"})                # sin índice: lo dice, sin cifras
    html = _page(client, "/admin/?view=zones")
    assert "apagado: busca en el momento" in html and "apagada (necesita el índice de búsqueda)" in html


def test_the_search_index_alerts_when_it_stops(make_app, tmp_path):
    from storageweb.clock import iso_ago
    from storageweb.core import alerts
    from storageweb.web.context import boot_config, get_db, settings
    from tests.helpers import update_settings
    app = _index_app(make_app, tmp_path, maintenance={"schedule": {"vulnerability_check": 0, "finder_index": 0}})

    def keys():
        with app.app_context():
            return {a["key"] for a in alerts.collect(settings(), boot_config(), maintenance.state(get_db()))
                    if a["key"].startswith("finder_index")}

    assert keys() == {"finder_index_off"}                                 # su tarea, en «Nunca»
    update_settings(app, maintenance={"schedule": {"vulnerability_check": 0, "finder_index": 15}})
    assert keys() == set()                                                # aún sin ninguna vuelta: nada
    with app.app_context():
        maintenance.put_state(get_db(), maintenance.RESULTS_KEY, {"finder_index": {"error": "disco lleno"}})
    assert keys() == {"finder_index_failed"}
    with app.app_context():
        maintenance.put_state(get_db(), maintenance.RESULTS_KEY, {})
        maintenance.put_state(get_db(), "finder_index", iso_ago(hours=2))  # cada 15 min y nada en 2 horas
    assert keys() == {"finder_index_stale"}
    with app.app_context():
        maintenance.put_state(get_db(), "finder_index", iso_ago(minutes=20))
    assert keys() == set()


# --------------------------------------------------------------------------- las cifras y los avisos de Por zonas

GB = 1024 ** 3


def _alerts(app, memo=None):
    from storageweb.core import alerts
    from storageweb.web.context import boot_config, settings
    with app.app_context():
        from storageweb.web.context import get_db
        found = alerts.collect(settings(), boot_config(), maintenance.state(get_db()), conn=get_db(), memo=memo)
    return {a["key"]: a for a in found}


def test_signed_in_now_counts_who_used_it_in_the_last_minutes(app, admin):
    from storageweb.clock import iso_ago
    from storageweb.core import sessions
    from storageweb.core.sessions import page as sessions_page
    client, _csrf = admin
    ana, luis = add_user(app, "ana"), add_user(app, "luis")
    with app.app_context():
        from storageweb.web.context import get_db
        conn = get_db()
        for sid, user_id, minutes in (("a", ana, 1), ("b", ana, 2), ("c", luis, 60)):   # luis: abierta, sin usarla
            sessions.create(conn, sid, user_id, "192.0.2.1", "x")
            conn.execute("UPDATE sessions SET last_seen_at = ? WHERE id = ?", (iso_ago(minutes=minutes), sid))
        conn.commit()
        assert sessions_page.online_people(conn) == 2                       # root (la de la prueba) y ana, una vez
    html = _page(client, "/admin/?view=zones")
    assert "<strong>2</strong><span>conectadas" in html and "En los últimos 5 minutos" in html


def test_service_accounts_are_not_counted_as_people(app, admin):
    client, _csrf = admin
    add_user(app, "ana")
    assert "<strong>2</strong><span>personas" in _page(client, "/admin/?view=zones")
    assert _zone_line(_page(client, "/admin/?view=zones"), "Cuentas de servicio") == ("/admin/users/list?source=service", "0")
    with app.app_context():
        from storageweb.core import people
        from storageweb.web.context import get_db
        from storageweb.db.repositories import users
        users.create(get_db(), username="copias", source="service", role="user")
        get_db().commit()
        assert people.counts(get_db()) == {"all": 3, "active": 3, "disabled": 0, "people": 2, "service": 1}
    html = _page(client, "/admin/?view=zones")
    assert "<strong>2</strong><span>personas" in html
    assert _zone_line(html, "Cuentas de servicio") == ("/admin/users/list?source=service", "1")


def test_little_space_on_the_server_disk_is_an_alert(make_app, tmp_path, monkeypatch):
    import shutil
    from storageweb.core import server_folders
    from tests.helpers import signed_in
    app = make_app({"storage": {"allowed_folders": [str(tmp_path)], "shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(tmp_path), "users": ["*"]}]}})
    assert "server_disk_space" not in _alerts(app)
    monkeypatch.setattr(server_folders, "usage_of", lambda path: shutil._ntuple_diskusage(100 * GB, 95 * GB, 5 * GB))
    found = _alerts(app)["server_disk_space"]
    assert found["tone"] == "warn" and "5,0 GB libres de 100,0 GB" in found["detail"]
    assert (found["page"], found["anchor"]) == ("locations", "loc-server")
    client, _csrf = signed_in(app, "root", role="admin", csrf_url=None)
    assert "Queda poco espacio en el disco del servidor" in _page(client, "/admin/?view=zones")
    html = _page(client, "/admin/locations/server")                          # y su página lo dice igual
    assert 'data-tab-state-text="Queda poco espacio"' in html and 'class="tab-state is-bad"' in html


def test_the_disk_alert_goes_to_information_when_storage_does_not_list_it(app):
    """Un disco lleno donde solo están los datos de StorageWeb no sale en *Almacenamiento*."""
    full = {"mount": "/datos", "total": 100, "used": 95, "free": 5, "percent": 95, "tone": "warn", "uses": ["Datos de StorageWeb"]}
    assert _alerts(app, {"local_disks": [full]})["server_disk_space"]["page"] == "about"


def test_local_disks_leave_network_folders_alone(tmp_path):
    cfg = {"data_dir": str(tmp_path), "storage": {"home_template": "//nas/homes/{username}",
                                                  "shares": [{"address": "e", "label": "Equipo", "path": "//nas/equipo"}]}}
    assert [d["uses"] for d in overview.local_disks(cfg)] == [["Datos de StorageWeb"]]


def test_quotas_over_and_near_are_alerts(make_app, tmp_path):
    from storageweb.core import quota
    from tests.helpers import signed_in
    app = make_app({"quotas": {"home_quota_mb": 0, "warn_percent": 80}, "storage": {"allowed_folders": [str(tmp_path)],
        "shares": [{"uid": S(n), "address": n, "label": n.title(), "path": str(tmp_path / n), "users": ["*"], "quota_mb": 1}
                   for n in ("lleno", "casi", "vacio", "nuevo")]}})
    for name, percent in (("lleno", 120), ("casi", 85), ("vacio", 10)):       # «nuevo», sin medir
        (tmp_path / name).mkdir()
        with app.app_context():
            quota._store({"location_uid": "", "path": str(tmp_path / name)}, quota.MB * percent // 100, True)
    (tmp_path / "nuevo").mkdir()
    client, _csrf = signed_in(app, "root", role="admin", csrf_url=None)
    html = _page(client, "/admin/?view=zones")                              # aplica quotas.warn_percent
    found = _alerts(app)
    assert found["quota_over"]["tone"] == "warn" and found["quota_over"]["detail"] == "Lleno (120 %)"
    assert found["quota_near"]["tone"] == "info" and found["quota_near"]["mark"] and found["quota_near"]["detail"] == "Casi (85 %)"
    assert found["quota_over"]["also"] == ("shares",)
    assert "Alguna carpeta pasa de su cuota" in html and "Cuotas, de más llena a menos" in html
    assert "120 %" in html and html.count("ov-percent-warn") == 2             # las dos, con el aviso de los ajustes (80 %)
    assert 'class="status-bar is-bad" id="quotas-band"' in _page(client, "/admin/settings/quotas")


def test_zone_state_follows_the_dots_of_its_menu():
    from storageweb.web.views.admin.overview import _zone_states
    base = {"key": "x", "also": (), "mark": False}
    assert set(_zone_states([{**base, "tone": "info", "page": "quotas"}]).values()) == {"ok"}    # sin punto: nada
    state = _zone_states([{**base, "tone": "info", "page": "quotas", "mark": True}])
    assert state["access"] == "warn" and state["system"] == "ok"
    state = _zone_states([{**base, "tone": "warn", "page": "blocking", "also": ("maintenance",)}])
    assert state["security"] == "warn" and state["system"] == "warn"           # también donde sale además
    assert _zone_states([{**base, "tone": "bad", "page": "users"}, {**base, "tone": "warn", "page": "users"}])["people"] == "bad"


def test_only_suggestions_left_is_said_with_a_link(app, admin, monkeypatch):
    from storageweb.web.views.admin import overview as view
    client, _csrf = admin
    base = {"key": "x", "title": "T", "detail": "", "page": "general", "action_label": "", "anchor": "", "mark": True,
            "also": (), "url": "/x", "tone": "info"}
    monkeypatch.setattr(view, "admin_alerts", lambda: [base, {**base, "key": "y"}])
    html = _page(client, "/admin/?view=zones")
    assert "Nada necesita tu atención" in html and "2 sugerencias para cuando tengas un rato" in html
    monkeypatch.setattr(view, "admin_alerts", lambda: [])
    assert "Todo en orden: nada necesita tu atención." in _page(client, "/admin/?view=zones")


def test_every_zone_line_leads_to_a_page(admin):
    client, _csrf = admin
    lines = re.findall(r'<a class="ov-row" href="([^"]+)"', _page(client, "/admin/?view=zones"))
    assert len(lines) >= 20
    for url in set(lines):
        assert client.get(url.partition("#")[0], follow_redirects=True).status_code == 200, url


def test_access_counts_links_and_the_traffic_of_today(app, admin):
    from storageweb.clock import iso_in
    client, _csrf = admin
    ana = add_user(app, "ana")
    with app.app_context():
        from storageweb.db.repositories import share_links
        from storageweb.web.context import get_db
        conn = get_db()
        for n, (password, minutes) in enumerate(((None, 60), ("x", None), (None, 60 * 24 * 30), (None, -60))):    # la última, caducada
            share_links.create(conn, owner_id=ana, token_hash=f"h{n}", token_enc="", root_key="home", rel=f"{n}.txt", is_dir=False,
                               mode="download", password_hash=password, expires_at=iso_in(minutes=minutes) if minutes else None,
                               max_downloads=None, note=None)
        audit.log(conn, "upload", "home:/a.bin", username="ana", detail="size=2048")
        audit.log(conn, "download", "home:/a.bin", username="ana")
        audit.log(conn, "link_downloaded", "home:/a.bin")
        audit.log(conn, "upload", "home:/viejo.bin", username="ana", detail="size=4096")
        conn.execute("UPDATE audit_log SET at = '2020-01-01T00:00:00+00:00' WHERE target = 'home:/viejo.bin'")
        conn.commit()
    html = _page(client, "/admin/?view=zones")
    assert [_zone_line(html, label)[1] for label in ("Enlaces para compartir", "Caducan esta semana", "Sin contraseña")] == ["3 activos", "1", "2"]
    assert _zone_line(html, "Subido hoy")[1] == "2,0 KB" and _zone_line(html, "Descargas hoy")[1] == "2"


@pytest.mark.parametrize(("days", "text", "tone"), [(-1, "cambiar ya", "bad"), (0, "cambiar hoy", "warn"), (3, "cambiar en 3 días", "warn"),
                                                    (300, "1", "")])
def test_the_credential_to_change_first(make_app, days, text, tone):
    from tests.helpers import P, signed_in
    app = make_app({"security": {"credentials": [{"uid": P("copias"), "kind": "password", "label": "Copias", "username": "u", "password": "p",
                                                  "rotate_by": (clock.utcnow().date() + timedelta(days=days)).isoformat(), "warn_days": 14}]}})
    client, _csrf = signed_in(app, "root", role="admin", csrf_url=None)
    html = _page(client, "/admin/?view=zones")
    assert _zone_line(html, "Credenciales") == ("/admin/credentials/", text)
    assert (f'ov-row-value is-{tone}"' in html[html.index("Credenciales</span>"):][:120]) == bool(tone)


def test_system_says_what_to_review(app, admin):
    client, _csrf = admin
    html = _page(client, "/admin/?view=zones")
    assert _zone_line(html, "Servicios cerrados")[1] == "ninguno" and _zone_line(html, "Notificaciones")[1] == "sin canal"
    with app.app_context():
        from storageweb.core import blocking
        from storageweb.web.context import get_db
        blocking.close(get_db(), "webdav", by="root")
        maintenance.put_state(get_db(), maintenance.RESULTS_KEY, {"trash_check": {"error": "disco lleno"}, "backup_check": None})
        get_db().commit()
    html = _page(client, "/admin/?view=zones")
    assert _zone_line(html, "Servicios cerrados") == ("/admin/settings/maintenance?tab=services", "WebDAV")
    assert _zone_line(html, "Tareas")[1] in ("1 por revisar", "el programador está parado")


@pytest.mark.parametrize(("enabled", "health", "expected"), [
    (False, {}, "off"), (True, {}, "unknown"), (True, {"email": {"ok": True}}, "ok"), (True, {"email": {"ok": False}}, "failing"),
    (True, {"webhook": {"ok": False}}, "unknown")])                    # la de un canal que se apagó no cuenta
def test_whether_notifications_arrive(monkeypatch, enabled, health, expected):
    from storageweb.core.notifications import channels, delivery
    monkeypatch.setattr(channels, "enabled", lambda _cfg, channel: enabled and channel == "email")
    monkeypatch.setattr(channels, "any_enabled", lambda _cfg: enabled)
    assert delivery.arriving({}, {delivery.HEALTH_KEY: health}) == expected


def test_recent_activity_joins_what_repeats_and_says_the_token(app, admin):
    client, _csrf = admin
    add_user(app, "ana")
    with app.app_context():
        from storageweb.web.context import get_db
        for n in range(14):
            audit.log(get_db(), "upload", f"home:/Obras/{n}.pdf", username="ana", detail="size=10 token=NAS")
        audit.log(get_db(), "mkdir", "home:/Otra", username="ana")
    html = _page(client, "/admin/?view=zones")
    assert "subió 14 archivos en Obras" in html and 'title="Con el token de API «NAS»"' in html
    assert "creó" in html and html.count('class="ov-token"') == 1


def test_new_token_opens_in_a_window_and_goes_away_with_the_tokens(app, admin):
    from tests.helpers import update_settings
    client, _csrf = admin
    update_settings(app, security={"api_tokens_enabled": True})
    html = _page(client, "/admin/?view=zones")
    assert "Nuevo token" in html and "data-form-modal" in html and "form-modal.js" in html and "Tokens por recoger" in html
    update_settings(app, security={"api_tokens_enabled": False})
    html = _page(client, "/admin/?view=zones")
    assert "Nuevo token" not in html and "Tokens por recoger" not in html and "Quién está conectado" in html


def test_snoozing_answers_in_place(app, admin):
    client, csrf = admin
    as_json = {"Accept": "application/json"}
    html = _page(client, "/admin/?view=pending")
    key = re.search(r'/admin/alerts/([^/"]+)/snooze"[^>]* data-quiet data-quiet-swap="#ov-tabs, #ov-view, #rail-overview"', html)[1]
    done = client.post(f"/admin/alerts/{key}/snooze", data={"_csrf": csrf, "days": "7"}, headers=as_json)
    assert done.get_json()["ok"] and "Pospuesto: «" in done.get_json()["message"]
    done = client.post(f"/admin/alerts/{key}/wake", data={"_csrf": csrf}, headers=as_json)
    assert "Vuelve a salir: «" in done.get_json()["message"]
    assert client.post(f"/admin/alerts/{key}/wake", data={"_csrf": csrf}, headers=as_json).get_json() == {"ok": True, "message": ""}


def test_it_watches_the_audit_log_and_the_tasks(app, admin):
    import json

    from storageweb import changes
    from tests.helpers import update_settings
    client, _csrf = admin

    def watched(view):
        html = _page(client, f"/admin/?view={view}")
        return json.loads(re.search(r'id="live-config">(.*?)</script>', html)[1]), html
    cfg, html = watched("zones")
    for part in cfg["parts"].split(", "):
        assert f'id="{part[1:]}"' in html, part
    with app.app_context():
        from storageweb.web.context import get_db
        for touch in (lambda: audit.log(get_db(), "mkdir", "home:/a", username="ana"),
                      lambda: maintenance.put_state(get_db(), "x", 1)):
            before = changes.version(cfg["ids"])
            touch()
            assert changes.version(cfg["ids"]) != before
    assert cfg["interval_seconds"] == 5 and watched("trends")[0]["interval_seconds"] == 60       # sumar 30 días cuesta más
    assert 'data-live-query="view=trends&amp;period=7d&amp;layout=one&amp;measure=uploads"' in watched("trends")[1]
    update_settings(app, storage={"live_seconds": 0})
    assert "live-config" not in _page(client, "/admin/?view=zones")


def test_the_strip_names_only_the_most_urgent(app, admin, monkeypatch):
    from storageweb.core import alerts
    from storageweb.web.views.admin import overview as view
    client, _csrf = admin
    found = [alerts.alert(tone, f"k{n}", f"Aviso {n}", "", "about", "Abrir") for n, tone in enumerate(("bad", "warn", "warn"))]
    found = [{**a, "url": "/x", "action_label": ""} for a in found]
    monkeypatch.setattr(view, "admin_alerts", lambda: found)
    html = _page(client, "/admin/?view=space")
    strip = html[html.index('id="ov-strip"'):].split("</section>")[0]
    assert "Aviso 0" in strip and "Aviso 1" not in strip and "y 2 más, en Pendientes" in strip


def test_trends_downloads_ways_and_visits(app, admin):
    client, _csrf = admin
    ana = add_user(app, "ana", display_name="Ana García")
    with app.app_context():
        from storageweb.db.repositories import share_links
        from storageweb.web.context import get_db, settings
        conn = get_db()
        uid = PU("ana")
        audit.log(conn, "upload", "home:/a.txt", username="ana", detail="size=10", user_uid=uid)
        audit.log(conn, "download", "home:/a.txt", username="ana", detail='via=webdav token="NAS"', user_uid=uid)
        audit.log(conn, "download", "home:/a.txt", username="ana", detail="mode=view", user_uid=uid)          # abrirlo no es descargarlo
        audit.log(conn, "link_downloaded", "home:/a.txt")
        audit.log(conn, "link_uploaded", "home:/b.txt", detail="link=abc owner=ana size=300")        # recibido en un buzón: también se subió
        link_id = share_links.create(conn, owner_id=ana, token_hash="h", token_enc="", root_key="home", rel="a.txt", is_dir=False,
                                     mode="download", password_hash=None, expires_at=None, max_downloads=None, note=None)
        link = share_links.get_by_id(conn, link_id)
        from storageweb.core import links
        for event in ("opened", "opened", "download"):
            links.record(conn, link, event)
        t = trends.trends(conn, settings(), "7d")
    assert t["measures"]["downloads"]["total"] == 2 and (t["measures"]["uploads"]["total"], t["measures"]["uploads"]["size"]) == (2, 310)
    assert t["use"]["by_via"] == {"web": 1, "webdav": 1, "vscode": 0, "api": 0, "links": 2}
    assert (t["visits"]["opened"], t["visits"]["download"]) == (2, 1)
    assert [(p["username"], p["user_uid"], p["count"]) for p in t["top"]] == [("ana", uid, 2)]
    html = _page(client, "/admin/?view=trends")
    assert "Desde dónde se usa" in html and "Visitas a los enlaces" in html and ">Ana García</a>" in html


def test_space_shows_how_it_grows_and_the_largest_homes(app, admin, monkeypatch):
    from storageweb.core import homes, quota
    client, _csrf = admin
    add_user(app, "ana", display_name="Ana García")
    add_user(app, "luis")
    html = _page(client, "/admin/?view=space")
    assert "Aún no hay historia" in html or "ov-growth" not in html
    monkeypatch.setattr(quota, "peek", lambda root: (5 * 1024 ** 2, True) if root["quota_key"].endswith("ana") else None)
    with app.app_context():
        from storageweb.web.context import get_db, settings
        found = homes.largest(get_db(), settings())
        assert [r["user"]["username"] for r in found["rows"]] == ["ana"] and (found["measured_count"], found["total"]) == (1, 3)
        maintenance.put_state(get_db(), overview.SPACE_KEY, {"history": [
            {"date": f"2026-12-{day:02d}", "used": used * 1024 ** 3} for day, used in ((1, 10), (4, 12), (9, 20))]})
        get_db().commit()
    html = _page(client, "/admin/?view=space")
    assert "+10,0 GB en 7 días" in html and "4 dic 2026: 12,0 GB" in html
    assert ">Ana García</a>" in html and "5,0 MB" in html and "1 de 3 medidas" in html


def test_the_growth_line_places_each_day():
    assert overview.growth([{"date": "2026-12-01", "used": 5}]) is None
    flat = overview.growth([{"date": "2026-12-01", "used": 5}, {"date": "2026-12-02", "used": 5}])
    assert flat["points"] == "0.0,50.0 100.0,50.0"
    line = overview.growth([{"date": "2026-12-01", "used": 5}, {"date": "2026-12-04", "used": 9}, {"date": "2026-12-05", "used": 7}])
    assert line["points"] == "0.0,96.0 75.0,4.0 100.0,50.0"                  # tres días sin anotar: su hueco
    assert [(d["x"], d["width"]) for d in line["days"]] == [("0.00", "37.50"), ("37.50", "50.00"), ("87.50", "12.50")]


def _event(conn, action, days_ago, **kwargs):
    from storageweb.clock import iso_ago
    audit.log(conn, action, "home:/a.txt", username="ana", **kwargs)
    conn.execute("UPDATE audit_log SET at = ? WHERE id = (SELECT MAX(id) FROM audit_log)", (iso_ago(days=days_ago),))


def test_trends_compare_with_the_days_before_and_keep_the_closed_ones(app, admin, monkeypatch):
    client, _csrf = admin
    trends.clear_cache()
    with app.app_context():
        from storageweb.web.context import get_db, settings
        conn = get_db()
        _event(conn, "download", 20)                                      # la auditoría llega más atrás: se compara
        for days_ago in (2, 2, 2, 9, 9):
            _event(conn, "download", days_ago)
        conn.commit()
        got = trends.trends(conn, settings(), "7d")["measures"]["downloads"]
        assert (got["total"], got["previous"], got["change"], got["worst"]) == (3, 2, 50, 3)
        assert got["compared_columns"][4]["percent"] == 100 and len(got["points"].split()) == 7
        since = []
        count = trends._count
        monkeypatch.setattr(trends, "_count", lambda conn, off, start: since.append(start) or count(conn, off, start))
        assert trends.trends(conn, settings(), "7d")["measures"]["downloads"] == got
        _event(conn, "download", 2)                                       # algo nuevo en un día que ya se contó (una copia restaurada)
        conn.commit()
        assert trends.trends(conn, settings(), "7d")["measures"]["downloads"]["total"] == 4
        assert since[0] > since[1]                                        # la segunda vez solo se cuenta hoy; con el cambio, desde ese día
    html = _page(client, "/admin/?view=trends&measure=downloads")
    assert "+100 %" in html and "comparado con los 7 días anteriores" in html and "Los 7 días anteriores <strong>2</strong>" in html


def test_ticks_are_a_few_round_numbers():
    assert trends.ticks(0) == [] and trends.ticks(1) == [1] and trends.ticks(8) == [2, 4, 6, 8]
    assert trends.ticks(37) == [10, 20, 30] and trends.ticks(320) == [100, 200, 300]
    for top in range(1, 3000):
        assert 1 <= len(trends.ticks(top)) <= 5 and trends.ticks(top)[-1] <= top


def test_trends_and_space_remember_how_they_are_shown(admin):
    client, _csrf = admin
    html = _page(client, "/admin/?view=trends&layout=each")
    assert 'id="tr-failed"' in html and 'id="tr-chart"' not in html
    assert 'id="tr-failed"' in _page(client, "/admin/?view=trends")
    assert "ov-chart-plot" in _page(client, "/admin/?view=trends&layout=one&measure=failed")
    assert "Intentos fallidos" in re.search(r'<h2 class="ov-h3" id="tr-chart">(.*?)</h2>', _page(client, "/admin/?view=trends"))[1]
    assert 'id="tr-chart"' in _page(client, "/admin/?view=trends&measure=space")
    for layout, own in (("list", "space-backups"), ("forecast", "space-left"), ("usage", "space-parts")):
        assert f'id="{own}"' in _page(client, f"/admin/?view=space&layout={layout}")
        html = _page(client, "/admin/?view=space&layout=one")              # la de otra vista no vale: la de antes
        assert f'id="{own}"' in html and f'data-live-query="view=space&amp;layout={layout}"' in html


def test_disk_usage_counts_each_folder_once(make_app, tmp_path):
    from storageweb.web.context import get_db, settings
    shares = tmp_path / "equipo"
    inner = shares / "dentro"
    inner.mkdir(parents=True)
    (shares / ".sw-trash").mkdir()
    (shares / ".sw-trash" / "x").write_bytes(b"x" * 500)               # la papelera se cuenta aparte
    (shares / "a.bin").write_bytes(b"a" * 1000)
    (inner / "b.bin").write_bytes(b"b" * 300)
    app = make_app({"storage": {"home_template": str(tmp_path / "homes" / "{username}"), "shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shares), "users": ["*"]},
        {"uid": S("dentro"), "address": "dentro", "label": "Dentro", "path": str(inner), "users": ["*"]}]}})
    add_user(app, "ana")
    home = tmp_path / "homes" / "ana"
    home.mkdir(parents=True)
    (home / "c.bin").write_bytes(b"c" * 200)
    with app.app_context():
        noted = disk_usage.measure(get_db(), settings())
        assert noted["parts"]["shares"] == 1300 and noted["parts"]["homes"] == 200 and noted["size_complete"]
        assert [(r["uid"], r["used"]) for r in noted["shares"]] == [(S("equipo"), 1000), (S("dentro"), 300)]
        assert noted["parts"]["data"] > 0 and noted["homes"][0]["uid"] == PU("ana")
        assert not disk_usage.measure(get_db(), settings(), seconds=-1)["size_complete"]
        rows = disk_usage.largest_folders(get_db(), settings(), noted, [])
        assert [(r["label"] or r["person"].username, r["used"]) for r in rows] == [("Equipo", 1000), ("Dentro", 300), ("ana", 200)]
        disks = [{"total": 10_000_000, "used": 9_000_000, "free": 1_000_000}]
        parts = disk_usage.parts(disks, noted, 500)
        assert sum(r["size"] for r in parts["rows"]) == 10_000_000 and parts["rows"][-1]["key"] == "free"
        assert next(r["size"] for r in parts["rows"] if r["key"] == "trash") == 500
        assert disk_usage.parts(disks, None, 0) is None


def test_what_could_be_deleted_from_the_largest():
    from storageweb.clock import iso_ago
    backups = [{"created_at": iso_ago(days=n), "size": 10} for n in (40, 50, 60)]      # la última, aunque sea vieja, no
    rows = disk_usage.to_free({"duplicates": {"count": 4, "size": 5}}, {"count": 2, "size": 100}, backups)
    assert [(r["key"], r["count"], r["size"]) for r in rows] == [("trash", 2, 100), ("backups", 2, 20), ("duplicates", 4, 5)]
    assert disk_usage.to_free(None, {"count": 0, "size": 0}, []) == []


@pytest.mark.parametrize("per_day, free, days_left, full, dashed", [
    (10, 100, 10, True, True), (0, 100, None, False, False), (-5, 100, None, False, False), (1, 1000, 1000, False, True), (10, 0, 0, True, True)])
def test_forecast_says_how_many_days_are_left(per_day, free, days_left, full, dashed):
    history = [{"date": (date(2026, 12, 1) + timedelta(days=n)).isoformat(), "used": 500 + n * per_day} for n in range(20)]
    got = overview.forecast(history, free)
    assert got["days_left"] == days_left and bool(got["full_on"]) == full and bool(got["ahead"]) == dashed
    assert all(0 <= float(n) <= 100 for spot in f'{got["points"]} {got["ahead"]}'.split() for n in spot.split(","))
    if per_day == 10 and free:
        assert got["full_on"] == "2026-12-30" and got["capacity"] == 790
    assert overview.forecast(history[:1], free) is None


def test_each_view_reads_only_what_it_shows(app, admin, monkeypatch):
    """El número de la pestaña Seguridad sale en todas las vistas, pero su tablero (sesiones, tokens, últimos sucesos)
    solo se lee en las que lo enseñan; y las cuentas activas, una vez para los avisos y la página."""
    client, _csrf = admin
    queries, real_connect = [], sqlite3.connect

    def traced(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        conn.set_trace_callback(queries.append)
        return conn
    monkeypatch.setattr(sqlite3, "connect", traced)
    app.extensions["storageweb.db_pool"].clear()        # la que ya estaba abierta no se sigue
    numbers = set()
    for view in overview.VIEWS:
        queries.clear()
        html = client.get(f"/admin/?view={view}").get_data(as_text=True)
        tab = re.search(r'href="/admin/\?view=security"[^>]*>(.*?)</a>', html, re.S)
        numbers.add("".join(re.findall(r"\d+", re.sub(r"<[^>]+>", " ", tab[1]))))
        board = [q for q in queries if q.startswith("SELECT s.*, u.username")]
        assert bool(board) == (view in ("zones", "security")), view
        if view == "features":
            assert len([q for q in queries if q.startswith("SELECT * FROM users WHERE enabled = 1")]) == 1
    assert len(numbers) == 1, numbers              # el mismo número en todas
