"""Sistema → Copias de seguridad: la página con una pestaña por cosa. Ahora (solo datos: las copias hechas por quién las
hizo, lo enviado fuera, lo que ocupan, si sirven aquí, la cronología: ``core/backups/page``), Copias (cada una con su
origen y su versión, Exportar), Automáticas, Fuera del servidor y Restaurar (la copia elegida con ``?restore=``)."""
from __future__ import annotations

import re

import pytest

from storageweb import __version__
from storageweb.core import audit, backups
from storageweb.core.backups import page as backups_page
from storageweb.web.context import boot_config, get_db, settings
from tests.helpers import backup_tar, get_csrf, signed_in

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
    assert found["newest_backup"]["name"] == name and found["usable_count"] == 1 and found["strip"] == ["ok"]
    items = [it for day in found["story"] for it in day["items"]]
    assert items[0]["kind"] == "offsite_failed" and items[0]["error"] == "timeout"
    assert {"offsite", "failed", "created"} <= {it["kind"] for it in items}
    page = client.get(URL + "?period=24h").get_data(as_text=True)
    assert "Copias hechas" in page and "La copia automática ha fallado" in page


def test_the_restore_tab_shows_the_chosen_backup(admin_app):
    app, client = admin_app
    first = _create(app, client)
    html = client.get(URL + f"?restore={first}").get_data(as_text=True)
    assert "Se puede restaurar</span>" in html and "Escribe RESTAURAR para confirmar" in html and "Qué puedes hacer" not in html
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
    fichero, se saca de la copia y se dice; borrar la copia lo borra."""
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
    found = archive.info(path)
    assert found["sizes"]["storageweb.db"] > 0 and not found["saved"]         # se saca de la copia
    assert "Sin metadatos" in client.get(URL).get_data(as_text=True)
    assert name not in [p.name for p in path.parent.iterdir() if p.name.endswith(".json") and not p.name.startswith(name)]
    client.post(f"/admin/settings/backups/{name}/delete", data={"_csrf": get_csrf(client, URL)})
    assert not path.exists() and not side.exists()


def test_the_page_never_opens_a_whole_backup(admin_app, monkeypatch):
    """Una copia se enseña leyendo solo su principio, también si no dice lo que ocupa cada fichero: abrirla entera
    (casi un segundo cada 100 MB) hacía tardar la página lo que sumaran todas."""
    from storageweb.core.backups import archive
    app, client = admin_app
    with app.app_context():
        folder = backups.backup_dir(boot_config())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{archive.PREFIX}20260101-000000{archive.SUFFIX}"
    manifest = {"format": 1, "storageweb_version": "0.9.0", "schema_version": 1, "created_at": "2026-01-01T00:00:00+00:00"}
    path.write_bytes(backup_tar({"storageweb.db": b"x"}, manifest))

    def opened(_archive):
        raise AssertionError("se ha abierto la copia entera")
    monkeypatch.setattr(archive, "_open", opened)
    page = client.get(URL)
    assert page.status_code == 200 and path.name in page.get_data(as_text=True)
    assert not archive.info_path(path).exists() and archive.info(path)["sizes"] == {}      # se dice, no se rehace solo


def test_the_page_warns_of_backups_that_cannot_be_restored_here(admin_app):
    """Una copia con una base de datos que esta versión no conoce, o que no se lee, sale marcada en la lista y en su ventana,
    y arriba se dice cuántas no sirven; si no sirve ninguna, la banda deja de estar en verde."""
    from storageweb.core.backups import archive
    app, client = admin_app
    with app.app_context():
        folder = backups.backup_dir(boot_config())
    folder.mkdir(parents=True, exist_ok=True)
    newer, broken = (f"{archive.PREFIX}20260101-00000{n}{archive.SUFFIX}" for n in (1, 2))
    manifest = {"format": 1, "storageweb_version": "9.0.0", "schema_version": 999, "created_at": "2026-01-01T00:00:00+00:00"}
    (folder / newer).write_bytes(backup_tar({"storageweb.db": b"x"}, manifest))
    (folder / broken).write_bytes(b"no es una copia")

    def band() -> str:
        return client.get(URL).get_data(as_text=True).split('id="bk-band"', 1)[1].split('id="bk-now"', 1)[0]
    html = client.get(URL).get_data(as_text=True)
    assert "No compatible</span>" in html and "Dañada</span>" in html
    assert "ninguna se puede restaurar aquí" in band()
    assert "Ninguna copia de seguridad se puede restaurar aquí" in client.get("/admin/").get_data(as_text=True)   # Resumen
    assert "is-warn" in html.split('id="bk-band"', 1)[0].rsplit("<", 1)[1] + band().split(">", 1)[0]
    info = client.get(f"{URL}/{newer}/info").get_data(as_text=True)
    assert "No compatible todavía" in info and "Esta copia no dice lo que lleva." in info and 'data-tone="warn"' in info
    assert "Hay que actualizar StorageWeb" in info and "<strong>9.0.0</strong>" in info and "btn-danger" not in info   # servirá
    info = client.get(f"{URL}/{broken}/info").get_data(as_text=True)
    assert 'data-tone="danger"' in info and "Copia dañada" in info and "Manifiesto" not in info and "btn-danger" in info

    good = _create(app, client)                                     # con una que sí sirve, solo se dice cuántas no
    assert 'data-tone="ok"' in client.get(f"{URL}/{good}/info").get_data(as_text=True)
    assert "2 no se pueden restaurar aquí" in band() and "ninguna" not in band()
    exported = client.get(URL + "/export?format=json").get_json()
    rows = exported if isinstance(exported, list) else next(v for v in exported.values() if isinstance(v, list))
    assert {r["name"]: r["restorable"] for r in rows} == {newer: False, broken: False, good: True}


def test_the_restore_tab_says_what_to_do_with_a_backup_that_does_not_work_here(admin_app):
    """*Restaurar* con una copia que no sirve aquí: por qué y qué se puede hacer, según sea de una versión anterior, más nueva o
    esté dañada, y según haya otra que sí sirva; la lista, en grupos."""
    from storageweb.core.backups import archive
    app, client = admin_app
    with app.app_context():
        folder = backups.backup_dir(boot_config())
    folder.mkdir(parents=True, exist_ok=True)
    older, newer, broken = (f"{archive.PREFIX}20260101-00000{n}{archive.SUFFIX}" for n in (1, 2, 3))
    for name, version in ((older, "0.1.0"), (newer, "9.0.0")):
        manifest = {"format": 1, "storageweb_version": version, "schema_version": 999, "created_at": "2026-01-01T00:00:00+00:00"}
        (folder / name).write_bytes(backup_tar({"storageweb.db": b"x"}, manifest))
    (folder / broken).write_bytes(b"no es una copia")

    def detail(name: str) -> str:
        html = client.get(f"/admin/settings/backups/restore/part?restore={name}").get_data(as_text=True)
        assert 'name="confirm"' not in html                          # no se puede restaurar
        return html.split('aria-labelledby="bk-chosen-title"', 1)[1]
    said = detail(older)
    assert "Esta copia no se puede restaurar aquí" in said and "Ninguna de las que tienes sirve aquí." in said
    assert "Hacer una copia ahora" in said and "Descargar" in said and "Elimínala" in said and "sí sirve" not in said
    said = detail(newer)
    assert "Cómo actualizar" in said and "/instalacion/actualizacion/" in said and "Elimínala" not in said      # servirá
    said = detail(broken)
    assert "Esta copia está dañada" in said and "Elimínala" in said and "Descargar" not in said

    good = _create(app, client)
    said = detail(older)
    assert "Restaura la última que sí sirve" in said and f"restore={good}" in said and "Ninguna" not in said
    html = client.get(f"/admin/settings/backups/restore/part?restore={older}").get_data(as_text=True)
    groups = re.findall(r'data-bk-group><span[^>]*>([^<]+)</span><span>(\d+)', html)
    assert groups == [("Se puede restaurar", "1"), ("Al actualizar StorageWeb", "1"), ("Dañada", "1"), ("No compatible", "1")]
    assert re.search(rf'panel-item is-selected"[^>]*restore={older}', html)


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


def test_the_backups_that_are_no_use_here_are_deleted_at_once(admin_app):
    """*Ahora → Compatibilidad*: por grupos, y «Eliminar» se lleva las de una versión anterior y las dañadas, nunca las que
    sirven ni las de una versión más nueva (servirán al actualizar)."""
    from storageweb.core.backups import archive
    app, client = admin_app
    good = _create(app, client)
    with app.app_context():
        folder = backups.backup_dir(boot_config())
    older, newer, broken = (f"{archive.PREFIX}20260101-00000{n}{archive.SUFFIX}" for n in (1, 2, 3))
    for name, version in ((older, "0.9.0"), (newer, "99.0.0")):
        manifest = {"format": 1, "storageweb_version": version, "schema_version": 999, "created_at": "2026-01-01T00:00:00+00:00",
                    "files": ["storageweb.db", "secret_key"]}
        (folder / name).write_bytes(backup_tar({"storageweb.db": b"x"}, manifest))
    (folder / broken).write_bytes(b"no es una copia")
    now = client.get(URL).get_data(as_text=True).split('id="bk-now"', 1)[1].split('id="backups"', 1)[0]
    assert "1 de 4" in now and "1 no compatible · 1 de una versión más nueva · 1 dañada" in now
    info = client.get(f"{URL}/{older}/info").get_data(as_text=True)
    assert "No compatible con este servidor" in info and f"<strong>{__version__}</strong>" in info and "btn-danger" in info
    assert "secret_key" in info and "Esta copia no dice lo que ocupa cada archivo." in info        # los de su manifiesto
    assert "0.9.0 (esquema 999)" in now and "Eliminar las 2 que no sirven" in now
    names = re.findall(r'name="names" value="([^"]+)" form="bk-unusable"', now)
    assert sorted(names) == sorted([older, broken])
    client.post("/admin/settings/backups/delete-many", data={"_csrf": get_csrf(client, URL), "names": names})
    assert {p.name for p in folder.glob("*" + archive.SUFFIX)} == {good, newer}
    now = client.get(URL).get_data(as_text=True)
    assert "que no sirve" not in now.split('id="bk-now"', 1)[1].split('id="backups"', 1)[0]


def test_a_backup_whose_file_is_missing(admin_app):
    """Solo queda su fichero de al lado: sale como «Falta el archivo» en la lista, en Compatibilidad, en su ventana y en el
    Resumen, sin contar como guardada ni poder restaurarse; «Quitar de la lista» borra ese fichero."""
    from storageweb.core.backups import archive
    app, client = admin_app
    good = _create(app, client)
    with app.app_context():
        folder = backups.backup_dir(boot_config())
    lost = f"{archive.PREFIX}20260101-000001{archive.SUFFIX}"
    side = archive.info_path(folder / lost)
    side.write_bytes(archive.info_path(folder / good).read_bytes())
    html = client.get(URL).get_data(as_text=True)
    now, listed = html.split('id="bk-now"', 1)[1].split('id="backups"', 1)
    assert "1 de 1" in now and "Falta el archivo" in now and 'data-bk-kind="missing"' in listed
    assert "falta el archivo de 1" in html.split('id="bk-band"', 1)[1].split('id="bk-now"', 1)[0]
    assert f'value="{lost}"' not in html and lost not in html.split('id="bk-restore"', 1)[1]       # ni se marca ni se restaura
    assert "Falta el archivo de 1 copia" in client.get("/admin/").get_data(as_text=True)
    info = client.get(f"{URL}/{lost}/info").get_data(as_text=True)
    assert 'data-tone="danger"' in info and "Falta el archivo de esta copia" in info and __version__ in info
    assert "Quitar de la lista" in info and "Descargar" not in info and "bk-versus" not in info
    assert "Subirla desde tu equipo" in info and str(folder) in info and "Traerla de fuera" not in info      # no se envió fuera
    assert "Ocupaba" in info and "Historial" not in info and "sin comprimir" not in info                    # nada en presente
    assert client.get(f"{URL}/{lost}/download").status_code == 404

    client.post(f"{URL}/{lost}/delete", data={"_csrf": get_csrf(client, URL)})
    assert not side.exists() and (folder / good).is_file()
    assert "Falta el archivo" not in client.get(URL).get_data(as_text=True)
    side.write_text("{roto", encoding="utf-8")                      # aunque sus datos no se lean
    assert client.get(f"{URL}/{lost}/info").status_code == 200 and "Falta el archivo" in client.get(URL).get_data(as_text=True)
    (folder / lost).write_bytes((folder / good).read_bytes())       # al devolverla a la carpeta, una más
    assert "Falta el archivo" not in client.get(URL).get_data(as_text=True)


def test_the_metadata_of_a_backup_can_be_rebuilt(admin_app):
    """Sin su fichero de al lado, la copia lo dice y se puede regenerar, leyéndola entera; una cortada (que por su principio
    parecía buena) pasa entonces a dañada."""
    from storageweb.core.backups import archive
    app, client = admin_app
    good = _create(app, client)
    with app.app_context():
        folder = backups.backup_dir(boot_config())
    archive.info_path(folder / good).unlink()
    html = client.get(URL).get_data(as_text=True)
    assert "Sin metadatos" in html and f"/{good}/rebuild-info" in html and not archive.info_path(folder / good).exists()
    assert "Regenerar los metadatos" in client.get(f"{URL}/{good}/info").get_data(as_text=True)
    client.post(f"{URL}/{good}/rebuild-info", data={"_csrf": get_csrf(client, URL)})
    assert archive.info(folder / good)["saved"] and archive.info(folder / good)["sizes"]["storageweb.db"] > 0
    assert "Sin metadatos" not in client.get(URL).get_data(as_text=True)

    cut = f"{archive.PREFIX}20260101-000001{archive.SUFFIX}"
    whole = (folder / good).read_bytes()
    (folder / cut).write_bytes(whole[:len(whole) // 2])
    html = client.get(URL).get_data(as_text=True)
    assert "Origen desconocido" in html and "Dañada</span>" not in html                             # aún no se sabe
    client.post(f"{URL}/{cut}/rebuild-info", data={"_csrf": get_csrf(client, URL)})
    assert "Dañada</span>" in client.get(URL).get_data(as_text=True)
    assert "cortada o dañada por dentro" in client.get(f"{URL}/{cut}/info").get_data(as_text=True)
    assert client.post(f"{URL}/otra.tar.gz/rebuild-info", data={"_csrf": get_csrf(client, URL)}).status_code == 404
