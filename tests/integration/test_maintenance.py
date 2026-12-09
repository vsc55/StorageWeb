"""Sistema → Mantenimiento y Copias de seguridad desde la web: crear, descargar y borrar una copia, compactar la base de
datos, limpiar y exportar la auditoría, cada tarea con su nombre y su explicación, y «Ejecutar ahora» (solo un
administrador)."""
import re

from storageweb.web.context import get_db


def test_backups_from_the_web(app, admin):
    client, token = admin
    resp = client.post("/admin/settings/maintenance/backups", data={"_csrf": token})
    assert resp.status_code == 302
    html = client.get("/admin/settings/backups").get_data(as_text=True)
    import re
    name = re.search(r"<code>(storageweb-backup-[^<]+)</code>", html).group(1)
    resp = client.get(f"/admin/settings/maintenance/backups/{name}")
    assert resp.status_code == 200 and resp.data[:2] == b"\x1f\x8b" and "attachment" in resp.headers["Content-Disposition"]
    resp.close()  # en Windows el fichero no se puede borrar mientras la respuesta lo tenga abierto
    assert client.get("/admin/settings/maintenance/backups/..%2Fconfig.json").status_code == 404
    client.post(f"/admin/settings/maintenance/backups/{name}/delete", data={"_csrf": token})
    assert f"<code>{name}</code>" not in client.get("/admin/settings/backups").get_data(as_text=True)


def test_vacuum_purge_and_csv(app, admin):
    client, token = admin
    assert client.post("/admin/settings/maintenance/vacuum", data={"_csrf": token}).status_code == 302
    # Limpiar la auditoría ya: en Seguridad → Auditoría (no en Mantenimiento)
    html = client.post("/admin/audit/purge", data={"_csrf": token}, follow_redirects=True).get_data(as_text=True)
    assert "Define antes la retención" in html
    assert client.post("/admin/settings/maintenance/purge", data={"_csrf": token}).status_code == 404
    page = client.get("/admin/settings/maintenance").get_data(as_text=True)
    assert "audit/purge" not in page and "audit/export" not in page
    resp = client.get("/admin/audit/export?action=login")
    text = resp.data.decode("utf-8-sig")
    assert resp.mimetype == "text/csv" and text.splitlines()[0] == "ts,level,username,user_uid,action,target,target_uid,ip,detail"
    # El desplegable Exportar de la auditoría: CSV y JSON, con los filtros puestos
    page = client.get("/admin/settings/audit?action=login").get_data(as_text=True)
    assert "/admin/audit/export?format=csv&amp;action=login" in page and "/admin/audit/export?format=json&amp;action=login" in page
    rows = client.get("/admin/audit/export?format=json&action=login").get_json()
    assert rows and set(rows[0]) == {"ts", "level", "username", "user_uid", "action", "target", "target_uid", "ip", "detail"}
    assert {r["action"] for r in rows} == {"login"}
    assert client.get("/admin/audit/export?format=xml").status_code == 404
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
    html = client.get("/admin/settings/maintenance").get_data(as_text=True)
    assert "Comprobar la papelera" in html and "Ejecutar ahora" in html and 'id="task-trash_check"' in html
    assert "Compactar la base de datos" in html                  # la base de datos vive aquí, no en Copias
    assert "Compactar la base de datos" not in client.get("/admin/settings/backups").get_data(as_text=True)

    assert "&#34;task&#34;: &#34;trash_check&#34;" in html     # con JavaScript, una tarea con su ventana (data-job)
    # Sin JavaScript: la misma tarea (en los tests, en la petición) y lo que encontró en el aviso
    resp = client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "cleanup"},
                       follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "«Cerrar las sesiones caducadas» hecha: Todo en orden. Sesiones caducadas cerradas: 0" in html
    with app.app_context():
        conn = get_db()
        assert maintenance.state(conn).get("cleanup")       # apuntada como hecha
        rows = audit.recent(conn, action="maintenance_run")
        assert rows and rows[0]["target"] is None and rows[0]["detail"] == "task=cleanup closed=0"

    assert client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "nada"}).status_code == 404
    assert client.post("/admin/settings/maintenance/run", data={"task": "trash_check"}).status_code in (302, 400, 403)

    assert maintenance._claim("trash_check")                    # ya en marcha (la programada, otro clic)
    try:
        html = client.get("/admin/settings/maintenance").get_data(as_text=True)
        assert "En marcha…" in html
        html = client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "trash_check"},
                           follow_redirects=True).get_data(as_text=True)
        assert "«Comprobar la papelera» ya está en marcha." in html
    finally:
        maintenance._release("trash_check")


def test_maintenance_run_needs_admin(app, logged):
    client, token = logged
    assert client.post("/admin/settings/maintenance/run", data={"_csrf": token, "task": "cleanup"}).status_code == 403
