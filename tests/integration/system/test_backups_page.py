"""Sistema → Copias de seguridad: la página con una pestaña por cosa. Ahora (solo datos: las copias hechas por quién las
hizo, lo enviado fuera, lo que ocupan, lo que llevan, la cronología: ``core/backups/page``), Copias (cada una con su
origen y su versión, Exportar), Automáticas, Fuera del servidor y Restaurar (la copia elegida con ``?restore=``)."""
from __future__ import annotations

import pytest

from storageweb.core import audit, backups
from storageweb.core.backups import page as backups_page
from storageweb.web.context import boot_config, get_db, settings
from tests.helpers import get_csrf, signed_in

URL = "/admin/settings/backups"


@pytest.fixture
def admin_app(make_app):
    app = make_app()
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    return app, client


def _create(app, client) -> str:
    client.post("/admin/settings/backups/create", data={"_csrf": get_csrf(client, URL)})
    with app.app_context():
        return backups.list_backups(boot_config())[0]["name"]


def test_the_page(admin_app):
    app, client = admin_app
    html = client.get(URL).get_data(as_text=True)
    for tab in ("Ahora", "Copias", "Automáticas", "Fuera del servidor", "Restaurar"):
        assert f"<legend>{tab}</legend>" in html, tab
    assert 'id="bk-band"' in html and "Todavía no hay copias" in html
    # «Hacer una copia ahora» es la tarea en segundo plano (con su modal) y al acabar renueva solo unas partes
    assert 'id="bk-run-backup"' in html and 'data-jobs-swap="#bk-band, #bk-now' in html
    for name in ("maintenance_backup_keep_count", "maintenance_offsite_location", "maintenance_offsite_path", "maintenance_offsite_keep_count"):
        assert f'name="{name}"' in html, name


def test_each_backup_says_where_it_came_from(admin_app):
    app, client = admin_app
    name = _create(app, client)
    with app.app_context():
        conn = get_db()
        folder = backups.backup_dir(boot_config())
        rows = backups_page.rows(conn, backups.list_backups(boot_config()), folder)
    row = rows[0]
    assert row["name"] == name and row["kind"] == "web" and row["username"] == "root" and row["rotates"]
    assert row["readable"] and row["schema_version"] and row["offsite"] == ""
    html = client.get(URL).get_data(as_text=True)
    assert "Desde la web" in html and name in html
    assert f'href="/admin/settings/backups?restore={name}#f-backup-restore" data-bk-restore' in html
    csv = client.get("/admin/settings/backups/export?format=csv")
    assert csv.status_code == 200 and name in csv.get_data(as_text=True)


def test_now_counts_backups_by_origin_and_joins_a_backup_with_its_send(admin_app):
    app, client = admin_app
    name = _create(app, client)
    with app.app_context():
        conn = get_db()
        audit.log(conn, "backup_created", "storageweb-backup-20260101-030000.tar.gz", username="system", detail="trigger=auto")
        audit.log(conn, "backup_failed", None, username="system", detail='error="no space left"')
        audit.log(conn, "backup_sent_offsite", name, username="root", detail='to="s3://copias/sw" removed_count=2')
        audit.log(conn, "backup_offsite_failed", name, username="system", detail='to="s3://copias/sw" error="timeout"')
        folder = backups.backup_dir(boot_config())
        rows = backups_page.rows(conn, backups.list_backups(boot_config()), folder)
        found = backups_page.overview(conn, settings(), "24h", rows, folder)
    assert found["made"] == {"auto": 1, "web": 1, "cli": 0, "failed": 1} and found["total"] == 2
    assert found["sent_count"] == 1 and found["send_failed_count"] == 1 and found["rotating_count"] == 1
    assert found["newest_backup"]["name"] == name and found["contents"][0]["name"] == "storageweb.db"
    items = [it for day in found["story"] for it in day["items"]]
    assert items[0]["kind"] == "offsite_failed" and items[0]["error"] == "timeout"
    assert {"offsite", "failed", "created"} <= {it["kind"] for it in items}
    page = client.get(URL + "?period=24h").get_data(as_text=True)
    assert "Copias hechas" in page and "La copia automática ha fallado" in page


def test_the_restore_tab_shows_the_chosen_backup(admin_app):
    app, client = admin_app
    first = _create(app, client)
    html = client.get(URL + f"?restore={first}").get_data(as_text=True)
    assert "Se puede restaurar aquí" in html and "Escribe RESTAURAR para confirmar" in html
    assert f'data-restore-url="/admin/settings/backups/{first}/restore"' in html
    # Una copia que no está en la lista: la más nueva
    chosen = f'data-bk-restore="/admin/settings/backups/restore/part?restore={first}" aria-current="true"'
    assert chosen in client.get(URL + "?restore=../otra").get_data(as_text=True)
    # Elegir otra copia o pestaña pide solo esta parte (sin el resto de la página)
    part = client.get(f"/admin/settings/backups/restore/part?restore={first}&tab=contents")
    html = part.get_data(as_text=True)
    assert part.status_code == 200 and html.lstrip().startswith('<div id="bk-restore"') and "Base de datos" in html


def test_a_backup_keeps_its_details_beside_it(admin_app):
    """Al lado de cada copia, su manifiesto y lo que ocupa cada fichero (para no abrirla); si falta o no es de ese
    fichero, se vuelve a sacar de la copia; borrar la copia lo borra."""
    import json
    from storageweb.core.backups import archive
    app, client = admin_app
    name = _create(app, client)
    with app.app_context():
        path = backups.backup_dir(boot_config()) / name
    side = archive.info_path(path)
    data = json.loads(side.read_text(encoding="utf-8"))
    assert data["manifest"]["schema_version"] and data["sizes"]["storageweb.db"] > 0
    assert data["size"] == path.stat().st_size
    side.write_text('{"size": 1, "mtime": 1, "manifest": {}, "sizes": {}}', encoding="utf-8")   # de otro fichero
    assert archive.info(path)["sizes"]["storageweb.db"] > 0                  # se vuelve a sacar de la copia
    assert name not in [p.name for p in path.parent.iterdir() if p.name.endswith(".json") and not p.name.startswith(name)]
    client.post(f"/admin/settings/backups/{name}/delete", data={"_csrf": get_csrf(client, URL)})
    assert not path.exists() and not side.exists()


def test_create_now_is_a_job_with_its_steps(make_app):
    """«Hacer una copia ahora» es la tarea en segundo plano: dice sus pasos de antemano (el checklist del modal) y al
    acabar están todos hechos; la copia queda como hecha desde la web."""
    app = make_app()
    client, token = signed_in(app, "root", role="admin")
    started = client.post("/jobs", json={"action": "maintenance", "task": "backup"},
                          headers={"X-CSRF-Token": token, "Accept": "application/json"})
    assert started.status_code in (200, 201, 202)
    job = started.get_json()
    if job.get("state") == "running":
        job = client.get(f"/jobs/{job['id']}", headers={"Accept": "application/json"}).get_json()
    assert job["state"] == "done" and job["source_label"] == "Copia de seguridad"   # a mano no es «Copia automática»
    assert job["plan"][:3] == ["Copiando la base de datos", "Añadiendo config.json y las claves", "Comprimiendo la copia"]
    assert job["done"] == job["total"] == len(job["plan"])
    with app.app_context():
        conn = get_db()
        rows = backups_page.rows(conn, backups.list_backups(boot_config()), backups.backup_dir(boot_config()))
    assert len(rows) == 1 and rows[0]["kind"] == "web"


def test_the_record_of_a_backup_has_what_it_carries_and_its_history(admin_app):
    app, client = admin_app
    name = _create(app, client)
    client.get(f"/admin/settings/backups/{name}")                          # descargada
    carries = client.get(URL + f"?restore={name}&tab=contents").get_data(as_text=True)
    assert "Base de datos" in carries and ("config.json" in carries or "encryption.key" in carries)
    history = client.get(URL + f"?restore={name}&tab=history").get_data(as_text=True)
    assert "hizo una copia" in history and "la descargó" in history


def test_several_backups_can_be_deleted_at_once(admin_app):
    """Marcar copias en *Copias* y «Eliminar»: las borra (con su fichero de al lado y su ``backup_deleted``); un nombre
    que no es una copia de la lista no se toca."""
    app, client = admin_app
    first = _create(app, client)
    second = _create(app, client)
    html = client.get(URL).get_data(as_text=True)
    assert 'name="names" value="%s" form="bk-many"' % first in html and 'id="bk-many"' in html
    resp = client.post("/admin/settings/backups/delete-many",
                       data={"_csrf": get_csrf(client, URL), "names": [first, second, "../config.json"]})
    assert resp.status_code == 302
    with app.app_context():
        assert backups.list_backups(boot_config()) == []
        actions = [r["action"] for r in audit.recent(get_db(), limit=10)]
    assert actions.count("backup_deleted") == 2


def test_the_info_window_of_a_backup(admin_app):
    """ⓘ de una copia: su origen, su manifiesto, lo que lleva y su historial, sin abrirla."""
    app, client = admin_app
    name = _create(app, client)
    assert f'data-bk-info="/admin/settings/backups/{name}/info"' in client.get(URL).get_data(as_text=True)
    html = client.get(f"/admin/settings/backups/{name}/info").get_data(as_text=True)
    for text in ("Manifiesto", "Qué lleva", "Historial", "Base de datos", "Desde la web", "hizo una copia", name):
        assert text in html, text
    assert 'class="bk-info-cols"' in html                     # dos columnas, sin scroll
    assert f"/admin/settings/audit?q={name}#audit-log" in html   # el resto del historial, en la auditoría
    assert client.get("/admin/settings/backups/otra.tar.gz/info").status_code == 404
