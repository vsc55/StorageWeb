"""Sistema → Mantenimiento y Copias de seguridad desde la web: crear, descargar y borrar una copia, compactar la base de
datos, limpiar y exportar la auditoría, cada tarea con su nombre y su explicación, y «Ejecutar ahora» (solo un
administrador)."""
import re

from storageweb.web.context import get_db


def test_backups_from_the_web(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/backups/create", data={"_csrf": token})
    assert resp.status_code == 302
    html = client.get("/admin/settings/backups").get_data(as_text=True)
    import re
    name = re.search(r"<code>(storageweb-backup-[^<]+)</code>", html).group(1)
    resp = client.get(f"/admin/settings/backups/{name}")
    assert resp.status_code == 200 and resp.data[:2] == b"\x1f\x8b" and "attachment" in resp.headers["Content-Disposition"]
    resp.close()  # en Windows el fichero no se puede borrar mientras la respuesta lo tenga abierto
    assert client.get("/admin/settings/backups/..%2Fconfig.json").status_code == 404
    client.post(f"/admin/settings/backups/{name}/delete", data={"_csrf": token})
    assert f"<code>{name}</code>" not in client.get("/admin/settings/backups").get_data(as_text=True)


def test_vacuum_purge_and_csv(app, admin):
    client, token = admin
    # Compactar: la tarea «Compactar la base de datos» (sin JavaScript, la página dice que está hecha)
    assert client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "db_vacuum"}).status_code == 302
    # Limpiar la auditoría ya: en Seguridad → Auditoría (no en Mantenimiento)
    html = client.post("/admin/settings/audit/cleanup", data={"_csrf": token}, follow_redirects=True).get_data(as_text=True)
    assert "Define antes la retención" in html
    assert client.post("/admin/settings/maintenance/purge", data={"_csrf": token}).status_code == 404
    page = client.get("/admin/settings/maintenance").get_data(as_text=True)
    assert "audit/cleanup" not in page and "audit/export" not in page
    resp = client.get("/admin/settings/audit/export?action=login")
    text = resp.data.decode("utf-8-sig")
    assert resp.mimetype == "text/csv" and text.splitlines()[0] == "at,level,username,user_uid,action,target,target_uid,ip,detail"
    # El desplegable Exportar de la auditoría: CSV y JSON, con los filtros puestos
    page = client.get("/admin/settings/audit?action=login").get_data(as_text=True)
    assert "/admin/settings/audit/export?format=csv&amp;action=login" in page and "/admin/settings/audit/export?format=json&amp;action=login" in page
    rows = client.get("/admin/settings/audit/export?format=json&action=login").get_json()
    assert rows and set(rows[0]) == {"at", "level", "username", "user_uid", "action", "target", "target_uid", "ip", "detail"}
    assert {r["action"] for r in rows} == {"login"}
    assert client.get("/admin/settings/audit/export?format=xml").status_code == 404
    assert ",root," in text and ",login," in text and "db_vacuum" not in text     # (entre los dos, el uid de root)


def test_every_task_has_a_label_and_hint():
    """La página de Mantenimiento enseña cada tarea con su nombre y qué hace: ninguna sin ellos."""
    from storageweb.core import maintenance
    from pathlib import Path

    import storageweb
    icons = (Path(storageweb.__file__).parent / "web" / "templates" / "_icons.html").read_text(encoding="utf-8")
    for t in maintenance.tasks():
        assert str(t.label) != t.name and str(t.hint), t.name
        assert f'id="i-{t.icon}"' in icons, (t.name, t.icon)          # su icono existe


def test_maintenance_page_and_run_now(app, admin):
    from storageweb.core import maintenance
    from storageweb.db.repositories import audit
    client, token = admin
    html = client.get("/admin/settings/maintenance?tab=tasks").get_data(as_text=True)
    assert "Comprobar la papelera" in html and "Ejecutar ahora" in html and 'id="mt-task-trash_check"' in html
    assert "Compactar la base de datos" in html                  # la base de datos vive aquí, no en Copias
    assert "Compactar la base de datos" not in client.get("/admin/settings/backups").get_data(as_text=True)

    assert "&#34;task&#34;: &#34;trash_check&#34;" in html     # con JavaScript, una tarea con su ventana (data-job)
    # Sin JavaScript: la misma tarea (en los tests, en la petición) y lo que encontró en el aviso
    resp = client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "session_cleanup"},
                       follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "«Cerrar las sesiones caducadas» hecha: Todo en orden. Sesiones caducadas cerradas: 0" in html
    with app.app_context():
        conn = get_db()
        assert maintenance.state(conn).get("session_cleanup")       # apuntada como hecha
        rows = audit.recent(conn, action="maintenance_ran")
        assert rows and rows[0]["target"] is None and rows[0]["detail"] == "task=session_cleanup closed=0"

    assert client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "nada"}).status_code == 404
    assert client.post("/admin/settings/maintenance/run", data={"task": "trash_check"}).status_code in (302, 400, 403)

    assert maintenance._claim("trash_check")                    # ya en marcha (la programada, otro clic)
    try:
        html = client.get("/admin/settings/maintenance?tab=tasks").get_data(as_text=True)
        assert "En marcha…" in html
        html = client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "trash_check"},
                           follow_redirects=True).get_data(as_text=True)
        assert "«Comprobar la papelera» ya está en marcha." in html
    finally:
        maintenance._release("trash_check")


def test_maintenance_run_needs_admin(app, logged):
    client, token = logged
    assert client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "session_cleanup"}).status_code == 403


def test_maintenance_band_background_services_and_database(app, admin):
    """La banda (en todas las pestañas), En segundo plano (las cifras y una raya por minuto de la última hora),
    Servicios (un interruptor por servicio y lo que ve quien llega) y Base de datos (la ficha, lo que guarda y cómo
    ha crecido)."""
    client, _token = admin
    page = lambda tab: client.get(f"/admin/settings/maintenance?tab={tab}").get_data(as_text=True)  # noqa: E731
    html = page("background")
    assert 'id="mt-band"' in html and "tareas activas" in html and "servicios abiertos" in html
    assert html.count('class="mt-pulse-bar') == 60 and "Vueltas del programador" in html
    html = page("services")
    assert html.count('<li class="mt-service-row') == 3 and html.count("data-mt-service-close=") == 3 and "Lo que ve quien llega" in html
    html = page("database")
    assert 'id="mt-db"' in html and "Lo que guarda" in html and "Registro de auditoría" in html
    assert "Sin comprobar" in html and "Por ahora, solo hoy" in html and 'class="mt-db-growth-bar is-today"' in html
    html = page("keep")
    assert "<legend>Cuánto se guarda</legend>" in html and 'name="notifications_history_keep_days"' in html


def test_database_check_and_compact_without_reloading(app, admin):
    client, token = admin
    # Comprobar la base de datos es la tarea «Comprobar la base de datos» (con su ventana de progreso: jobs.js)
    html = client.get("/admin/settings/maintenance?tab=database").get_data(as_text=True)
    assert "&#34;task&#34;: &#34;db_check&#34;" in html or '"task": "db_check"' in html
    client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "db_check"})
    from tests.helpers import last_audit
    assert "task=db_check" in last_audit(app, "maintenance_ran")["detail"]
    html = client.get("/admin/settings/maintenance?tab=database").get_data(as_text=True)
    assert "Correcta" in html and "Sin comprobar" not in html
    client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "db_vacuum"})
    assert " size_after=" in last_audit(app, "db_vacuumed")["detail"]
    assert "La última vez:" in client.get("/admin/settings/maintenance?tab=database").get_data(as_text=True)


def test_extend_a_closed_service_and_its_history(app, admin):
    """«Alargar 1 h» suma una hora a lo que le quedaba (con su motivo); el historial lo cuenta como un solo cierre y
    dice cómo acabó."""
    client, token = admin
    json_headers = {"Accept": "application/json"}
    close = {"_csrf": token, "service": "api", "minutes": "30", "note": "Cambio de discos"}
    assert client.post("/admin/settings/maintenance/services/close", data=close, headers=json_headers).get_json()["ok"]
    from storageweb.clock import parse_iso, utcnow
    from storageweb.core import blocking
    with app.app_context():
        before = parse_iso(blocking.stored(get_db())["api"]["until"])
    resp = client.post("/admin/settings/maintenance/services/close", headers=json_headers,
                       data={"_csrf": token, "service": "api", "extend": "1"})
    assert resp.get_json()["ok"]
    with app.app_context():
        entry = blocking.stored(get_db())["api"]
        assert entry["note"] == "Cambio de discos"
        assert 85 <= (parse_iso(entry["until"]) - utcnow()).total_seconds() / 60 <= 91
        assert parse_iso(entry["until"]) > before
        history = blocking.closure_history(get_db())
    assert len(history) == 1 and history[0]["end_reason"] == "open" and history[0]["note"] == "Cambio de discos"
    html = client.get("/admin/settings/maintenance?tab=services").get_data(as_text=True)
    assert "Alargar 1 h" in html and "Abrir ahora" in html and "sigue cerrado" in html and "Cambio de discos" in html
    client.post("/admin/settings/maintenance/services/open", data={"_csrf": token, "service": "api"}, headers=json_headers)
    with app.app_context():
        assert blocking.closure_history(get_db())[0]["end_reason"] == "manual"
    # Un servicio sin hora de vuelta no se alarga
    close.update(minutes="0")
    client.post("/admin/settings/maintenance/services/close", data=close, headers=json_headers)
    resp = client.post("/admin/settings/maintenance/services/close", headers=json_headers,
                       data={"_csrf": token, "service": "api", "extend": "1"})
    assert resp.get_json()["ok"] is False


def test_now_tab_summary_and_grid(app, admin):
    """Ahora: la misma cabecera (periodo, Resumen | Cuadrícula, las cuatro cifras) en las dos vistas; la vista y el
    periodo se recuerdan."""
    client, token = admin
    client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "session_cleanup"})
    html = client.get("/admin/settings/maintenance?period=24h&now_view=summary").get_data(as_text=True)
    assert 'id="mt-now-body"' in html and "Ejecuciones" in html and "Lo que más tiempo lleva" in html
    assert "Cuadrícula" in html and 'class="mt-now-cell' not in html
    html = client.get("/admin/settings/maintenance?now_view=grid").get_data(as_text=True)
    assert "Cada tarea, cada hora" in html and 'class="mt-now-cell is-' in html and "Para revisar" in html
    html = client.get("/admin/settings/maintenance").get_data(as_text=True)     # recordadas: 24 horas y la cuadrícula
    assert "Cada tarea, cada hora" in html


def test_how_long_it_is_kept_detail_and_growth(app, admin):
    """*Cuánto se guarda*, Lista y ficha: cada tema con qué guarda y su página (con la zona); cada límite con lo que
    hay, su aviso (con «Siempre», lo que se borraría con 365 días) y «Cómo ha ido creciendo», que se pide aparte."""
    from storageweb.core import audit
    client, token = admin
    with app.app_context():
        conn = get_db()
        audit.log(conn, "login", username="ana")
        conn.commit()
    client.post("/admin/settings/maintenance", data={"_csrf": token, "maintenance_audit_keep_days": "0"})
    html = client.get("/admin/settings/maintenance?keep_view=panels").get_data(as_text=True)
    assert "Lo que hace cada persona y el sistema" in html and "Seguridad → Auditoría →" in html
    assert "Ahora hay" in html and "Se guarda todo. Con 365 días, esta noche se borrarían" in html
    url = "/admin/settings/maintenance/keep/growth?field=maintenance.audit_keep_days"
    assert f'data-keep-growth="{url}"' in html.replace("&amp;", "&")
    part = client.get(url).get_data(as_text=True)
    assert part.count('class="mt-db-growth-bar') == 12 and "is-today" in part
    assert client.get("/admin/settings/maintenance/keep/growth?field=uploads.keep_unused_hours").status_code == 404
    assert client.get("/admin/settings/maintenance/keep/growth?field=nothing").status_code == 404


def test_only_the_open_tab_is_drawn(app, admin):
    """Solo se pinta entera la pestaña abierta (la pedida con ?tab=, la de los parámetros de su vista o la última);
    las demás, un hueco que trae su contenido al abrirla, con sus ajustes cambiados y sus anclas."""
    client, token = admin
    html = client.get("/admin/settings/maintenance?tab=schedule").get_data(as_text=True)
    assert 'id="mt-schedule"' in html and 'name="maintenance_scheduler_seconds"' in html and 'data-tab-param="tab"' in html
    assert 'id="mt-tasks" data-tab-load="/admin/settings/maintenance?tab=tasks"' in html and 'id="mt-task-session_cleanup"' not in html
    assert 'data-tab-anchors="mt-task-history mt-task-' in html and "f-maintenance-audit_keep_days" in html
    # La última abierta se recuerda; los parámetros de una vista abren la suya
    assert 'name="maintenance_scheduler_seconds"' in client.get("/admin/settings/maintenance").get_data(as_text=True)
    assert 'id="mt-keep" data-tab-load' not in (html := client.get("/admin/settings/maintenance?keep_view=table").get_data(as_text=True))
    assert 'name="notifications_history_keep_days"' in html and 'name="maintenance_scheduler_seconds"' not in html
    # Un ajuste cambiado de una pestaña sin pintar: su número, en el hueco
    client.post("/admin/settings/maintenance?tab=keep", data={"_csrf": token, "notifications_history_keep_days": "10"})
    html = client.get("/admin/settings/maintenance?tab=now").get_data(as_text=True)
    assert 'data-tab-changed="notifications.history_keep_days"' in html
    # Guardar vuelve a la misma pestaña
    resp = client.post("/admin/settings/maintenance?tab=keep", data={"_csrf": token, "notifications_history_keep_days": "12"})
    assert resp.headers["Location"].endswith("/admin/settings/maintenance?tab=keep")
