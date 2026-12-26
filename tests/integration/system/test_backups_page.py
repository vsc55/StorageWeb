"""Sistema → Copias de seguridad: la página con una pestaña por cosa. Ahora (solo datos: las copias hechas por quién las
hizo, lo enviado fuera, lo que ocupan, si sirven aquí, la cronología: ``core/backups/page``), Copias (cada una con su
origen y su versión, Exportar), Automáticas, Fuera del servidor y Restaurar (la copia elegida con ``?restore=``)."""
from __future__ import annotations

import re
from datetime import timedelta, timezone

import pytest

from storageweb import __version__
from storageweb.clock import utcnow
from storageweb.core import audit, backups, maintenance
from storageweb.core.backups import retention
from storageweb.core.backups import page as backups_page
from storageweb.settings.checks import BACKUP_KEEP_LIMITS
from storageweb.web.context import boot_config, get_db, settings
from tests.helpers import automatic_backup, backup_tar, get_csrf, signed_in, update_settings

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
    for tab in ("Ahora", "Copias", "Automáticas", "Retención", "Fuera del servidor", "Restaurar"):
        assert f"<legend>{tab}</legend>" in html, tab
    assert 'id="bk-band"' in html and "Todavía no hay copias" in html
    # «Hacer una copia ahora» es la tarea en segundo plano (con su modal) y al acabar renueva solo unas partes
    assert 'id="bk-run-backup"' in html and 'data-jobs-swap="#bk-band, #bk-now' in html
    for name in ("maintenance_offsite_location", "maintenance_offsite_path", "maintenance_backup_rotate_manual",
                 *(f"maintenance_{key}" for key in BACKUP_KEEP_LIMITS)):
        assert f'name="{name}"' in html, name


def test_each_backup_says_where_it_came_from(admin_app):
    app, client = admin_app
    name = _create(app, client)
    with app.app_context():
        conn = get_db()
        folder = backups.backup_dir(boot_config())
        rows = backups_page.rows(conn, backups.list_backups(boot_config()), folder)
    row = rows[0]
    assert row["name"] == name and row["kind"] == "web" and row["username"] == "root"
    assert name.startswith("storageweb-backup-manual-") and not row["protected"]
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
        rows = backups_page.with_fates(rows, retention.policy(settings()), utcnow(), timezone.utc)
        found = backups_page.overview(conn, settings(), "24h", rows, folder)
    assert found["made"] == {"auto": 1, "web": 1, "cli": 0, "failed": 1} and found["total"] == 2
    assert found["sent_count"] == 1 and found["send_failed_count"] == 1 and found["leaving_count"] == 0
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
    html = client.get(URL).get_data(as_text=True)
    assert "Sin metadatos" not in html and "rebuild-info" not in html      # con ellos, no hay nada que regenerar

    cut = f"{archive.PREFIX}20260101-000001{archive.SUFFIX}"
    whole = (folder / good).read_bytes()
    (folder / cut).write_bytes(whole[:len(whole) // 2])
    html = client.get(URL).get_data(as_text=True)
    assert "Origen desconocido" in html and "Dañada</span>" not in html                             # aún no se sabe
    client.post(f"{URL}/{cut}/rebuild-info", data={"_csrf": get_csrf(client, URL)})
    assert "Dañada</span>" in client.get(URL).get_data(as_text=True)
    assert "cortada o dañada por dentro" in client.get(f"{URL}/{cut}/info").get_data(as_text=True)
    assert client.post(f"{URL}/otra.tar.gz/rebuild-info", data={"_csrf": get_csrf(client, URL)}).status_code == 404


# --------------------------------------------------------------------------- la retención

STEPS = {"maintenance_backup_keep_count": "2", "maintenance_backup_keep_daily_count": "0", "maintenance_backup_keep_weekly_count": "0",
         "maintenance_backup_keep_monthly_count": "0", "maintenance_backup_keep_yearly_count": "0"}


def _save_steps(client, **more) -> None:
    """Guarda la retención: solo las dos últimas (STEPS) y, en lo demás, lo menos que se admite."""
    form = {f"maintenance_{k}": str(low) for k, (low, _high) in BACKUP_KEEP_LIMITS.items()}
    resp = client.post(URL, data={"_csrf": get_csrf(client, URL), "maintenance_offsite_path": "copias", **form, **STEPS, **more})
    assert resp.status_code == 302


def _names(app) -> set[str]:
    with app.app_context():
        return {b["name"] for b in backups.list_backups(boot_config())}


def test_saving_the_retention_applies_it_with_the_next_backup(admin_app):
    """Guardar los escalones no borra nada; al hacer otra copia se eliminan las que no pide ninguno. La hecha a mano ni
    cuenta ni se toca, salvo que se diga."""
    app, client = admin_app
    old = [automatic_backup(app, days) for days in (1, 2, 3)]
    hand = _create(app, client)
    assert _names(app) == {*old, hand}                                       # la Equilibrada, la de serie, las guarda todas
    _save_steps(client)
    assert _names(app) == {*old, hand}
    second = _create(app, client)
    assert _names(app) == {*old[:2], hand, second}
    with app.app_context():
        assert "removed_count=1" in audit.recent(get_db(), 5, actions=("backup_created",))[0]["detail"]

    _save_steps(client, maintenance_backup_rotate_manual="on")
    third = _create(app, client)
    assert _names(app) == {second, third}


def test_a_number_out_of_its_limits_is_not_saved(admin_app):
    app, client = admin_app
    form = {f"maintenance_{k}": str(low) for k, (low, _high) in BACKUP_KEEP_LIMITS.items()}
    resp = client.post(URL, data={"_csrf": get_csrf(client, URL), "maintenance_offsite_path": "copias", **form,
                                  "maintenance_backup_keep_daily_count": "999999999999"})
    assert "field-error" in resp.get_data(as_text=True)                      # y la página se pinta con lo escrito
    with app.app_context():
        assert settings()["maintenance"]["backup_keep_daily_count"] == 14


def test_the_forecast_and_the_ones_that_would_go_use_what_is_written(admin_app):
    """Lo que se tendrá con el tiempo y «Ver qué copias se irían», con los números del formulario, sin guardarlos."""
    app, client = admin_app
    newest, middle, oldest = (automatic_backup(app, days) for days in (1, 2, 3))
    token = get_csrf(client, URL)
    page = client.get(URL).get_data(as_text=True)
    assert 'id="bk-forecast-backup"' in page and 'id="bk-forecast-offsite"' in page
    forecast = client.post(f"{URL}/retention/forecast", data={"_csrf": token, **STEPS}).get_data(as_text=True)
    assert forecast.lstrip().startswith("<section") and "2 copias guardadas" in forecast
    odd = client.post(f"{URL}/retention/forecast", data={"_csrf": token, **STEPS, "maintenance_backup_keep_count": "nada"})
    assert odd.status_code == 200 and "7 copias guardadas" in odd.get_data(as_text=True)          # como está guardado
    window = client.post(f"{URL}/retention/preview", data={"_csrf": token, **STEPS}).get_data(as_text=True)
    gone, kept = window.split(">Se quedan<", 1)
    assert "se eliminarán 2" in gone and f"{middle}/protect" in gone and f"{oldest}/protect" in gone
    assert "De las 2 últimas" in kept and newest not in gone and "Más antigua de lo que se guarda" in gone
    assert "Con las 2 últimas, de las 3 de ahora se queda 1 y se liberan" in gone
    assert f"{newest}/protect" in kept                       # las que se quedan también se protegen
    assert client.post(f"{URL}/retention/preview?place=offsite", data={"_csrf": token}).status_code == 404   # sin ubicación
    assert client.post(f"{URL}/retention/preview?place=otra", data={"_csrf": token}).status_code == 404
    assert len(_names(app)) == 3


def test_a_protected_backup_is_not_deleted_by_itself(admin_app):
    app, client = admin_app
    old, _newer, _newest = (automatic_backup(app, days) for days in (900, 2, 1))
    _save_steps(client)
    headers = {"X-CSRF-Token": get_csrf(client, URL), "Accept": "application/json"}
    assert "Se va con la próxima" in client.get(f"{URL}/{old}/info").get_data(as_text=True)
    done = client.post(f"{URL}/{old}/protect", data={"protected": "1"}, headers=headers).get_json()
    assert done["ok"] is True and "protegida" in done["message"]
    assert "Hasta que alguien la elimine" in client.get(f"{URL}/{old}/info").get_data(as_text=True)
    _create(app, client)
    assert old in _names(app)
    client.post(f"{URL}/{old}/rebuild-info", data={"_csrf": headers["X-CSRF-Token"]})
    assert "1 ahora: se protegen" in client.get(URL).get_data(as_text=True)  # regenerar sus metadatos no la desprotege
    client.post(f"{URL}/{old}/protect", data={"protected": "0"}, headers=headers)
    _create(app, client)
    assert old not in _names(app)
    with app.app_context():
        actions = [r["action"] for r in audit.recent(get_db(), limit=10)]
    assert "backup_protected" in actions and "backup_unprotected" in actions
    assert client.post(f"{URL}/otra.tar.gz/protect", data={"protected": "1"}, headers=headers).status_code == 404


def test_an_uploaded_backup_does_not_enter_the_steps_with_its_old_name(admin_app):
    """La automática de otro servidor, subida con su nombre, entra como subida: si no, la siguiente copia se la llevaría."""
    import io
    app, client = admin_app
    name = _create(app, client).replace("manual-", "")
    with app.app_context():
        data = next(backups.backup_dir(boot_config()).glob("*.tar.gz")).read_bytes()
    client.post(f"{URL}/upload", data={"_csrf": get_csrf(client, URL), "backup": (io.BytesIO(data), name)})
    assert name not in _names(app) and any("-uploaded-" in n for n in _names(app))


def test_the_date_of_a_backup_is_that_of_its_name(admin_app):
    """La que se enseña es la misma con la que decide la retención, aunque al moverla el archivo tenga la de hoy."""
    app, _client = admin_app
    old, new = (automatic_backup(app, days) for days in (400, 1))
    with app.app_context():
        found = backups.list_backups(boot_config())
    assert [b["name"] for b in found] == [new, old]
    assert found[1]["created_at"].startswith(f"{utcnow() - timedelta(days=400):%Y-%m-%d}")


def _outlook(client) -> tuple[str, str]:
    """*Ahora*: hasta dónde se puede volver y lo que viene, solo el texto."""
    html = client.get(URL).get_data(as_text=True)
    reach = html.split('aria-labelledby="bk-reach-title"', 1)[1].split("</section>", 1)[0]
    coming = html.split('aria-labelledby="bk-upcoming-title"', 1)[1].split("</section>", 1)[0]
    return tuple(" ".join(re.sub(r"<[^>]+>", " ", part).split()) for part in (reach, coming))


def test_now_says_how_far_back_you_can_go(admin_app):
    app, client = admin_app
    reach, coming = _outlook(client)
    assert "Todavía no hay copias" in reach and "0 de 14 días" in reach
    assert "Ninguna copia automática programada" in coming and "Programarlas" in coming
    # Solo una hecha a mano: se puede volver a ella, pero no cuenta en ningún escalón
    _create(app, client)
    reach, _coming = _outlook(client)
    assert "y no más atrás" in reach and "1 hecha o subida a mano, o protegida, se queda aparte" in reach
    assert "0 de 14 días" in reach and "las hechas a mano no cuentan" in reach
    # Una con el nombre de antes, hecha desde la web, cuenta, pero sigue avisando: nadie las hace solas
    with app.app_context():
        backups.backup_made(get_db(), boot_config(), backups.create_backup(boot_config(), by_hand=False), "root", "web", send=False)
    reach, _coming = _outlook(client)
    assert "1 de 14 días" in reach and "no se llenan" in reach
    # Con automáticas de los últimos días y una de hace tiempo, los escalones se llenan y ya no avisa
    for days in (1, 2, 40):
        automatic_backup(app, days)
    reach, _coming = _outlook(client)
    assert "cualquiera de los últimos 3 días, y hasta el" in reach
    assert "4 de 7" in reach and "3 de 14 días" in reach and "no se llenan" not in reach


def test_now_says_what_is_coming(admin_app):
    app, client = admin_app
    old, _new = automatic_backup(app, 1), automatic_backup(app, 0)
    _save_steps(client)
    _reach, coming = _outlook(client)
    assert "La próxima Se elimina 1 copia · la del" in coming and "al hacer la próxima copia" in coming
    # Programada, con su día
    with app.app_context():
        maintenance.put_state(get_db(), "backup", utcnow().isoformat())
    update_settings(app, maintenance={"schedule": {"backup": 1440}})
    _reach, coming = _outlook(client)
    assert "Mañana Copia automática · a las" in coming and "Mañana Se elimina 1 copia · la del" in coming
    # Protegida, se queda, y la cronología lo cuenta
    client.post(f"{URL}/{old}/protect", data={"_csrf": get_csrf(client, URL), "protected": "1"})
    _reach, coming = _outlook(client)
    assert "root protegió storageweb-backup-" in client.get(URL).get_data(as_text=True)
    assert "Se elimina 1 copia" in coming and "Mañana Se elimina" not in coming      # la otra, pasado mañana
