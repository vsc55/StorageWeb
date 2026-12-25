"""El Resumen con vistas: Por zonas (la de serie), Pendientes (con posponer), Tendencias, Espacio y Seguridad."""
from storageweb.core import maintenance, overview
from storageweb.db.repositories import audit
from tests.helpers import S, add_user, last_audit, visible


def _page(client, url="/admin/"):
    resp = client.get(url)
    assert resp.status_code == 200, url
    return visible(resp.get_data(as_text=True))


def test_every_view_renders_and_the_choice_is_remembered(admin):
    client, _csrf = admin
    html = _page(client)
    assert 'aria-current="page">Por zonas' in html.replace("\n", "")
    for view, text in (("pending", "Pospuestos"), ("trends", "Archivos subidos por día"),
                       ("space", "Cuotas, de más llena a menos"), ("security", "Quién intenta entrar"),
                       ("zones", "Lo que más se hace")):
        assert text in _page(client, f"/admin/?view={view}"), view
    _page(client, "/admin/?view=space")
    assert "Cuotas, de más llena a menos" in _page(client)            # sin ?view=: la última elegida
    assert "Cuotas, de más llena a menos" in _page(client, "/admin/?view=nada")  # una que no existe: la de antes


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
        t = overview.trends(conn, settings(), 7)
    assert len(t["labels"]) == 7 and t["uploads"]["total"] == 3 and t["uploads"]["size"] == 3584
    assert t["uploads"]["values"][-1] == 3 and t["uploads"]["bars"][-1] == 100
    assert t["failed"]["total"] >= 1 and t["logins"]["total"] >= 1      # más la entrada de root en la prueba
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
    assert "API y WebDAV" in html and "Explorador de la API" in html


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
