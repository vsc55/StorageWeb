"""Carpetas en ubicaciones externas (S3 y SMB con clientes falsos) y su administración."""
import json
import socket

import pytest

from storageweb.core import backends, locations
from storageweb.core.locations import TESTS_KEY
from storageweb.core.monitoring import exposition
from storageweb.db.repositories import audit
from storageweb.settings import ConfigError, location_types
from storageweb.web.context import boot_config, get_db, settings
from tests.fakes import FakeSMB
from tests.helpers import S, L, audit_actions, get_csrf, signed_in, visible


S3_LOC = {"uid": L("s3"), "label": "Bucket", "type": "s3", "bucket": "bucket", "prefix": "sw",
          "access_key": "AK", "secret_key": "SECRETO"}
NAS_LOC = {"uid": L("nas"), "label": "NAS", "type": "smb", "host":"nas", "share": "files", "path": "sw",
           "username": "u", "password": "CLAVE"}


@pytest.fixture
def nas(monkeypatch, tmp_path):
    root = tmp_path / "smb"
    (root / "nas" / "files" / "sw").mkdir(parents=True)
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", lambda loc: FakeSMB(root))
    backends.clear_cache()
    yield root / "nas" / "files" / "sw"
    backends.clear_cache()


def _storage(**extra):
    return {"storage": {"locations": [S3_LOC, NAS_LOC], "create_shares": True, **extra}}


def _api(client, token, method, url, body=None):
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    if isinstance(body, bytes):
        return client.open(url, method=method, data=body, headers=headers, content_type="application/octet-stream")
    return client.open(url, method=method, data=json.dumps(body) if body is not None else None, headers=headers,
                       content_type="application/json")


def test_shared_folder_in_s3(make_app, s3, nas):
    app = make_app(_storage(shares=[{"uid": S("docs"), "address": "docs", "label": "Docs", "location_uid": L("s3"), "path": "docs"}]))
    client, token = signed_in(app, "ana")

    # La carpeta se crea en el bucket al entrar (create_shares) y se puede usar como cualquier otra
    assert client.get("/f/docs/").status_code == 200
    assert "sw/docs/" in s3.objects
    client.post("/mkdir/docs/", data={"_csrf": token, "name": "informes"})
    assert "sw/docs/informes/" in s3.objects
    from io import BytesIO
    r = client.post("/upload/docs/informes", data={"_csrf": token, "files": (BytesIO(b"hola mundo"), "a.txt")},
                    content_type="multipart/form-data", headers={"Accept": "application/json"})
    assert r.get_json() == {"saved": ["a.txt"], "errors": []}
    assert s3.objects["sw/docs/informes/a.txt"][0] == b"hola mundo"
    listing = client.get("/f/docs/informes", headers={"Accept": "application/json"}).get_json()
    assert [(e["name"], e["size"]) for e in listing["entries"]] == [("a.txt", 10)]

    # Descarga completa y por rangos (reanudar, vídeo)
    r = client.get("/download/docs/informes/a.txt")
    assert r.status_code == 200 and r.data == b"hola mundo" and r.headers["Content-Length"] == "10"
    assert "attachment" in r.headers["Content-Disposition"]
    r = client.get("/download/docs/informes/a.txt", headers={"Range": "bytes=5-"})
    assert r.status_code == 206 and r.data == b"mundo" and r.headers["Content-Range"] == "bytes 5-9/10"

    # Subida por partes: el .part está en <data_dir>/uploads y al terminar se envía al bucket
    data = bytes(range(256)) * 100
    uid = _api(client, token, "POST", "/api/uploads",
               {"address": "docs", "path": "informes", "name": "a.txt", "size": len(data)}).get_json()["upload_id"]
    for off in range(0, len(data), 10000):
        assert _api(client, token, "PUT", f"/api/uploads/{uid}?offset={off}", data[off:off + 10000]).status_code == 200
    r = _api(client, token, "POST", f"/api/uploads/{uid}/complete")
    assert r.get_json() == {"name": "a (1).txt", "size": len(data)}
    assert s3.objects["sw/docs/informes/a (1).txt"][0] == data
    with app.app_context():
        assert not list(backends.staging_dir(settings()).glob("*.part"))

    # Renombrar y borrar (carpeta con contenido)
    client.post("/rename/docs/informes/a.txt", data={"_csrf": token, "name": "b.txt"})
    assert "sw/docs/informes/b.txt" in s3.objects and "sw/docs/informes/a.txt" not in s3.objects
    client.post("/delete/docs/informes", data={"_csrf": token})
    assert not [k for k in s3.objects if k.startswith("sw/docs/informes")]
    actions = audit_actions(app, 20)
    assert {"upload", "download", "mkdir", "rename", "delete"} <= set(actions)


def test_personal_folders_in_smb(make_app, s3, nas):
    app = make_app(_storage(home_location=L("nas"), home_location_template="homes/{username}"))
    client, token = signed_in(app, "ana")
    from io import BytesIO
    client.post("/upload/home/", data={"_csrf": token, "files": (BytesIO(b"x"), "nota.txt")},
                content_type="multipart/form-data")
    assert (nas / "homes" / "ana" / "nota.txt").read_bytes() == b"x"
    assert client.get("/download/home/nota.txt").data == b"x"


def test_unreachable_location_only_breaks_its_folder(make_app, s3, nas):
    app = make_app(_storage(shares=[{"uid": S("docs"), "address": "docs", "label": "Docs", "location_uid": L("s3"), "path": "docs"}]))
    client, _ = signed_in(app, "ana", csrf_url=None)
    s3.fail = "AccessDenied"
    r = client.get("/f/docs/")
    assert r.status_code == 502 and "S3 ha denegado el acceso" in r.get_data(as_text=True)
    assert client.get("/f/home/").status_code == 200


def test_admin_manages_locations(make_app, s3, nas):
    app = make_app({"storage": {"create_shares": True}})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    empty = client.get("/admin/locations/").get_data(as_text=True)
    assert "Las carpetas, fuera de este servidor" in empty and "Para qué sirve una" in empty    # sin ninguna, qué es
    # Sin ubicaciones, la carpeta nueva ya ofrece dónde guardar (solo el disco) y cómo añadir una
    page = client.get("/admin/access/shares/new").get_data(as_text=True)
    assert 'name="location_uid"' in page and "Disco del servidor" in page and "añade una ubicación" in page
    assert 'name="storage_home_location"' in client.get("/admin/settings/homes").get_data(as_text=True)

    form = {"_csrf": token, "type": "s3", "uid": L("s3"), "label": "Bucket", "bucket": "bucket", "prefix": "",
            "region": "", "endpoint_url": "", "access_key": "AK", "secret_key": "SECRETO"}
    r = client.post("/admin/locations/new", data=form)
    assert r.status_code == 302
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    uid = loc["uid"]                              # el que le dio el servidor (uno nuevo, aleatorio)
    assert loc["secret_key"] == "SECRETO" and loc["path_style"] is False

    # El secreto no se muestra y, vacío, se conserva
    page = client.get(f"/admin/locations/{uid}").get_data(as_text=True)
    assert "SECRETO" not in page and "(guardada; vacía = se conserva)" in page
    client.post(f"/admin/locations/{uid}", data={**form, "secret_key": "", "label": "Bucket 2", "test_after_save": "1"})
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    assert loc["secret_key"] == "SECRETO" and loc["label"] == "Bucket 2"
    assert "La conexión con «Bucket 2» funciona" in client.get(f"/admin/locations/{uid}").get_data(as_text=True)

    s3.fail = "InvalidAccessKeyId"
    client.post(f"/admin/locations/{uid}/test", data={"_csrf": token})
    assert "ha fallado" in client.get(f"/admin/locations/{uid}").get_data(as_text=True)

    # Usarla en una carpeta compartida; no se puede quitar mientras la use
    r = client.post("/admin/access/shares/new", data={"_csrf": token, "address": "docs", "label": "Docs",
                                                       "location_uid": uid, "path": "docs", "add_kind": "all"})
    assert r.status_code == 302
    folders = client.get("/admin/access/shares").get_data(as_text=True)
    assert "s3://bucket/docs" in folders
    client.post(f"/admin/locations/{uid}/delete", data={"_csrf": token})
    with app.app_context():
        assert len(settings()["storage"]["locations"]) == 1
    assert "La usan: Docs" in client.get(f"/admin/locations/{uid}").get_data(as_text=True)

    # Carpetas personales en la ubicación (página Carpetas personales)
    assert 'name="storage_home_location"' in client.get("/admin/settings/homes").get_data(as_text=True)

    with app.app_context():                                # la creó la web: su uid, uno nuevo
        docs = next(s["uid"] for s in settings()["storage"]["shares"] if s["address"] == "docs")
    client.post(f"/admin/access/shares/{docs}/delete", data={"_csrf": token})
    client.post(f"/admin/locations/{uid}/delete", data={"_csrf": token})
    with app.app_context():
        assert settings()["storage"]["locations"] == []
        actions = {r["action"] for r in audit.recent(get_db(), 30)}
    assert {"location_created", "location_updated", "location_tested", "location_deleted"} <= actions


def test_admin_sftp_location_form(make_app, tmp_path, monkeypatch):
    """Tipo con clave privada (campo de varias líneas, secreto) y ruta absoluta del servidor."""
    from tests.fakes import FakeSFTPSession
    remote = tmp_path / "sftp-remoto"
    remote.mkdir()
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "sftp", lambda loc: FakeSFTPSession(remote))
    backends.clear_cache()
    app = make_app()
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    page = client.get("/admin/locations/new?type=sftp").get_data(as_text=True)
    assert 'name="private_key"' in page and "<textarea" in page and 'name="host_key"' in page
    # Al crear, solo Búsqueda y Conexión (abierta): la dirección y su identificador se ven al guardarla
    assert 'data-tab-key="connection" data-tab-default' in page and 'data-tab-key="summary"' not in page
    assert "Su identificador se ve al guardarla" in page and 'data-live-address' in page
    # No es una página de ajustes: sin borradores; la barra de guardar de una ficha (sale con cambios), y al guardar se
    # prueba (test_after_save)
    assert "data-watch" not in page and "data-save-bar" not in page and 'data-record-save="loc-form"' in page
    assert 'name="test_after_save"' in page and "admin/location-form.js" in page
    index = client.get("/admin/locations/").get_data(as_text=True)
    assert "Nueva ubicación" in index and 'href="/admin/locations/new"' in index
    # Nueva ubicación: primero el tipo (un formulario GET que lleva a ?type=), una tarjeta por tipo con para qué sirve
    # y lo que da; del elegido, lo que va a hacer falta y lo que costará
    types = client.get("/admin/locations/new").get_data(as_text=True)
    assert 'name="type" value="sftp"' in types and "<strong>SFTP</strong>" in types and 'action="/admin/locations/new"' in types
    assert "Un servidor Linux por SSH" in types and "dice su espacio" in types and "1 · Tipo" in types
    assert types.count('class="loc-type-card"') >= 6                    # una tarjeta por tipo
    assert "SFTP: lo que vas a necesitar" in types and "Seguir con SFTP →" in types
    form = {"_csrf": token, "type": "sftp", "uid": L("srv"), "label": "Servidor", "host": "files.example",
            "port": "22", "path": "/srv/datos", "host_key": "", "username": "ana", "password": "",
            "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\nCLAVE\n-----END OPENSSH PRIVATE KEY-----"}
    assert client.post("/admin/locations/new", data=form).status_code == 302
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    uid = loc["uid"]                              # el que le dio el servidor (uno nuevo, aleatorio)
    page = client.get(f"/admin/locations/{uid}").get_data(as_text=True)
    assert "CLAVE" not in page and "(guardada; vacía = se conserva)" in page
    client.post(f"/admin/locations/{uid}", data={**form, "private_key": "", "label": "Servidor 2", "test_after_save": "1"})
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    assert "CLAVE" in loc["private_key"] and loc["path"] == "/srv/datos" and loc["label"] == "Servidor 2"
    page = client.get(f"/admin/locations/{uid}").get_data(as_text=True)
    assert "ha fallado: La carpeta no existe en el servidor: sftp://ana@files.example/srv/datos" in page
    (remote / "srv" / "datos").mkdir(parents=True)
    client.post(f"/admin/locations/{uid}/test", data={"_csrf": token})
    assert "La conexión con «Servidor 2» funciona." in client.get(f"/admin/locations/{uid}").get_data(as_text=True)
    backends.clear_cache()


def test_locations_locked_by_config_file(write_config, s3):
    from storageweb import create_app
    app = create_app(str(write_config(_storage())))
    app.testing = True
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    assert "Nueva ubicación" in visible(client.get("/admin/locations/").get_data(as_text=True))   # se pueden añadir otras
    page = visible(client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True))
    assert "config.json</span>" in page                                          # en la lista, la de config.json
    fixed = client.get(f"/admin/locations/{L('s3')}").get_data(as_text=True)
    assert '<fieldset class="plain-fieldset" disabled>' in fixed                    # Búsqueda y Conexión, de solo lectura
    # El estado no es configuración: sus campos, fuera de lo bloqueado (y con su barra de guardar)
    assert fixed.index('name="mode" value="maintenance" form="loc-mode-form"') < fixed.index('<fieldset class="plain-fieldset" disabled>')
    assert 'data-record-save="loc-mode-form"' in fixed
    token = get_csrf(client, "/admin/locations/")
    r = client.post(f"/admin/locations/{L('s3')}/delete", data={"_csrf": token})
    assert r.status_code == 302
    with app.app_context():
        assert len(settings()["storage"]["locations"]) == 2                       # la de config.json no se borra
    # El listado de la configuración no enseña los secretos
    with app.app_context():
        from storageweb.settings.loader import mask_secrets
        masked = json.dumps(mask_secrets(settings()))
    assert "SECRETO" not in masked and "CLAVE" not in masked
    # El estado no es configuración: también se pone en mantenimiento (y se quita) la que viene de config.json
    got = client.post(f"/admin/locations/{L('s3')}/mode", data={"_csrf": token, "mode": "maintenance"},
                      headers={"Accept": "application/json"}).get_json()
    assert got["ok"] is True and "está en mantenimiento" in got["message"]
    assert 'class="tab-state is-warn"' in client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    # Ni en la lista de valores de Sistema → Información ni en el buscador (se muestran por su nombre)
    with app.app_context():
        from storageweb.settings import fields
        assert fields.display("storage.locations", settings()["storage"]["locations"], limit=10_000) == "Bucket, NAS"                                  # por su etiqueta, no su uid


def test_the_last_test_is_kept_and_shown(make_app, s3, nas):
    """«Probar» apunta la última prueba (con su hora, si funcionó y lo que tardó): la lista y la ficha la enseñan sin
    conectarse; desde la página contesta en JSON (sin recargar) y la tarjeta y el resumen se renuevan."""
    app = make_app(_storage(shares=[{"uid": S("proyectos"), "address": "proyectos", "path": "proyectos", "location_uid": L("nas"), "users": ["*"]}]))
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    index = client.get("/admin/locations/").get_data(as_text=True)
    assert "2 sin probar" in index and 'id="loc-band"' in index and 'id="loc-now"' in index
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert 'data-quiet-swap="#loc-head, #loc-band, #loc-nav, #loc-summary, #loc-space, #loc-conn-test"' in page
    got = client.post(f"/admin/locations/{L('nas')}/test", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert got.status_code == 200 and got.get_json()["ok"] is True and "funciona" in got.get_json()["message"]
    s3.fail = "InvalidAccessKeyId"
    assert client.post(f"/admin/locations/{L('s3')}/test", data={"_csrf": token}).status_code == 302
    index = client.get("/admin/locations/").get_data(as_text=True)
    # Ahora: cuántas conectan, cuál falla y la casilla de hoy de cada una en la rejilla de pruebas
    assert "1 de 2" in index and "falla «Bucket»" in index and 'class="loc-dot is-ok"' in index and 'class="loc-dot is-bad"' in index
    s3_page = client.get(f"/admin/locations/{L('s3')}").get_data(as_text=True)
    assert 'class="tab-state is-bad"' in s3_page and "S3 ha denegado el acceso" in s3_page
    # La ficha: la dirección completa, la última prueba, quién la usa (con su enlace) y el espacio
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert 'id="loc-summary"' in page and "Dirección completa" in page and "Última prueba" in page and "con lo guardado" in page
    assert f'href="/admin/access/shares/{S("proyectos")}"' in page and "Medido hace" in page    # «Probar» también lo mide
    with app.app_context():
        from storageweb.core import locations, maintenance
        tests = locations.last_tests(maintenance.state(get_db()))
    assert tests[L("nas")]["ok"] and tests[L("nas")]["test_origin"] == "web" and not tests[L("s3")]["ok"]


def test_space_is_measured_shown_and_warned(make_app, s3, nas, monkeypatch):
    """«Probar» mide también el espacio (SMB lo dice): la tarjeta y la ficha lo enseñan sin conectarse, en rojo con
    menos libre que el aviso de la ubicación, que es un campo de la ficha; el Resumen avisa. S3 no tiene límite."""
    monkeypatch.setattr(FakeSMB, "volume", (100 * 1024 ** 3, 6 * 1024 ** 3))      # 6 % libre
    app = make_app(_storage(shares=[{"uid": S("proyectos"), "address": "proyectos", "path": "proyectos", "location_uid": L("nas"), "users": ["*"]}]))
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    assert "Sin medir todavía" in client.get("/admin/locations/").get_data(as_text=True)
    for name in ("nas", "s3"):
        assert client.post(f"/admin/locations/{L(name)}/test", data={"_csrf": token},
                           headers={"Accept": "application/json"}).get_json()["ok"] is True
    index = client.get("/admin/locations/").get_data(as_text=True)
    assert "Queda poco espacio" in index and "94 %" in index and "sin límite" in index
    assert "loc-stack is-bad" in index and "Espacio libre" in index and "«Bucket» no tiene límite" in index
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert "loc-space-box is-bad" in page and "Avisar con poco espacio" in page and "por debajo del" in page
    assert 'name="low_space_percent"' in page and 'value="10"' in page
    assert "Queda poco espacio en «NAS»" in client.get("/admin/?view=pending").get_data(as_text=True)
    # Con el aviso en el 5 %, ya no: solo «se está llenando» (más del 80 % usado)
    form = {"_csrf": token, "label": "NAS", "host":"nas", "port": "445", "share": "files", "path": "sw",
            "encrypt": "on", "username": "u", "password": "", "low_space_percent": "5"}
    assert client.post(f"/admin/locations/{L('nas')}", data=form).status_code == 302
    with app.app_context():
        assert settings()["storage"]["locations"][1]["low_space_percent"] == 5
    index = client.get("/admin/locations/").get_data(as_text=True)
    assert "loc-stack is-bad" not in index and "loc-stack is-warn" in index and "Se está llenando" in index
    assert "Queda poco espacio en" not in visible(client.get("/admin/?view=pending").get_data(as_text=True))
    # Un aviso que no es un número no se guarda
    bad = client.post(f"/admin/locations/{L('nas')}", data={**form, "low_space_percent": "mucho"})
    assert bad.status_code == 400 and "avisar con menos espacio libre" in bad.get_data(as_text=True)


def test_daily_task_measures_what_storageweb_takes(make_app, s3, nas, monkeypatch):
    """La tarea «Espacio del almacenamiento» mide cada ubicación y lo que ocupan ahí las carpetas de StorageWeb: la
    ficha lo enseña por carpeta, con la barra en tres partes."""
    monkeypatch.setattr(FakeSMB, "volume", (100 * 1024 ** 3, 40 * 1024 ** 3))
    (nas / "proyectos").mkdir()
    (nas / "proyectos" / "plano.dwg").write_bytes(b"x" * 5000)
    app = make_app(_storage(shares=[{"uid": S("proyectos"), "address": "proyectos", "path": "proyectos", "location_uid": L("nas"), "users": ["*"]}]))
    with app.app_context():
        from storageweb.core import maintenance
        from storageweb.core.locations import space as location_space
        maintenance.run_task(get_db(), settings(), maintenance.find_task("storage_usage"))
        got = location_space.last(maintenance.state(get_db()))
    assert got[L("nas")]["total"] == 100 * 1024 ** 3 and got[L("nas")]["history"]
    assert got[L("nas")]["ours"]["folders"] == [{"kind": "share", "uid": S("proyectos"), "label": "proyectos",
                                              "used": 5000, "size_complete": True, "quota_mb": 0}]
    assert got[L("s3")]["unlimited"]
    client, _token = signed_in(app, "root", role="admin", csrf_url=None)
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert "Lo que ocupa cada carpeta" in page and "sin cuota" in page
    assert "Ocupa StorageWeb" in page and "4,9 KB" in page


def test_maintenance_and_read_only(make_app, s3, nas):
    """En mantenimiento, las carpetas de la ubicación no se abren (503 location_maintenance, con el mensaje) y el
    Resumen lo dice; en solo lectura se ven pero no se escribe; «Reactivar» la deja como siempre. Todo sin recargar."""
    (nas / "proyectos").mkdir()
    app = make_app(_storage(shares=[{"uid": S("proyectos"), "address": "proyectos", "path": "proyectos", "location_uid": L("nas"), "users": ["*"]}]))
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/", display_name="Rosa Ortiz")
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    # La pestaña Estado: los tres en tarjetas (envían #loc-mode-form, sin recargar), lo que verá quien entre y hasta
    assert all(f'name="mode" value="{key}" form="loc-mode-form"' in page for key in ("active", "read_only", "maintenance"))
    assert 'id="loc-mode-form"' in page and 'name="note" form="loc-mode-form"' in page and 'data-record-save="loc-mode-form"' in page
    json_headers = {"Accept": "application/json"}

    def set_mode(**form):
        return client.post(f"/admin/locations/{L('nas')}/mode", data={"_csrf": token, **form}, headers=json_headers).get_json()

    got = set_mode(mode="maintenance", note="Cambio de discos", until="")
    assert got == {"ok": True, "message": "«NAS» está en mantenimiento: Cambio de discos."}
    listing = client.get("/f/proyectos/", headers=json_headers)
    assert listing.status_code == 503 and listing.headers["X-StorageWeb-Reason"] == "location_maintenance"
    assert "Cambio de discos" in client.get("/f/proyectos/").get_data(as_text=True)
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert "loc-state-dot is-maintenance" in page and "loc-mode-strip is-maintenance" in page and "Cambio de discos" in page
    assert "1 en mantenimiento" in client.get("/admin/locations/").get_data(as_text=True)
    # Quién lo puso: su nombre visible (la cuenta, al pasar el ratón), también si luego se renombra la cuenta
    assert '<span class="person-name" title="root">Rosa Ortiz</span>' in page
    with app.app_context():
        from storageweb.db.repositories import users
        users.update(get_db(), users.get_by_username(get_db(), "root")["id"], display_name=None)
        users.rename(get_db(), users.get_by_username(get_db(), "root")["id"], "raiz")
    assert '<span class="person-name" title="raiz">raiz</span>' in client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    # Un estado guardado sin la cuenta (``set_by_id``: uno de antes) se enseña con el nombre guardado, en todas las vistas
    with app.app_context():
        from storageweb.settings import store
        store.put_location_modes(get_db(), {L("nas"): {"mode": "maintenance", "note": "Discos", "until": None,
                                                       "set_at": "2026-01-01T00:00:00+00:00", "set_by": "antigua"}})
    assert ">antigua</span>" in client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert "«NAS» está en mantenimiento" in client.get("/admin/?view=pending").get_data(as_text=True)
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert "loc-mode-strip is-maintenance" in page and "Reactivar" in page and "Desde el" in page
    assert 'name="mode" value="maintenance" form="loc-mode-form" checked' in page     # la de ahora, marcada
    assert "nadie entra hasta que vuelva a estar activa" in page
    # La hora de vuelta: en el pasado no vale
    assert set_mode(mode="maintenance", until="2001-01-01T10:00")["ok"] is False
    # Solo lectura: se ve, pero sin permiso de escribir (desde el menú: solo el estado, sin mensaje ni hora)
    assert set_mode(mode="read_only")["ok"] is True
    listing = client.get("/f/proyectos/", headers=json_headers)
    assert listing.status_code == 200 and "upload" not in listing.get_json()["permissions"]
    assert set_mode(mode="active") == {"ok": True, "message": "«NAS» vuelve a estar activa."}
    assert "upload" in client.get("/f/proyectos/", headers=json_headers).get_json()["permissions"]
    assert {"location_paused", "location_set_read_only", "location_enabled"} <= set(audit_actions(app, 40))


def test_list_and_record(make_app, s3, nas):
    """Lista y ficha: todas en el menú de la izquierda, debajo de «Ubicaciones» (cada una #loc-<uid>, lo que renuevan
    «Probar» y el estado); la abierta, a todo el ancho, con «Probar», «Clonar» y sus pestañas; Explorar se pide al
    abrirla. «Ahora», solo datos."""
    app = make_app(_storage())
    client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    uid = L("nas")
    page = client.get(f"/admin/locations/{uid}").get_data(as_text=True)
    assert f'id="loc-{uid}"' in page and f'id="loc-{L("s3")}"' in page and 'id="loc-list"' in page
    assert f'action="/admin/locations/{uid}/test"' in page and f'href="/admin/locations/new?copy={uid}"' in page
    assert 'class="record-tag is-large"' in page and 'id="loc-list"' in page and "Buscar una ubicación…" not in page   # (con más de 8)
    assert all(f'data-tab-key="{key}"' in page for key in ("summary", "space", "state", "explore", "search", "connection"))
    assert f'data-tab-load="/admin/locations/{uid}/explore"' in page and 'data-tab-param="tab"' in page
    # Conexión: el esquema de cómo conecta, de las opciones de su tipo (SMB: servidor, puerto, la compartida y la
    # carpeta, la cuenta, el cifrado), que admin/locations.js rehace al escribir
    assert 'class="card loc-diag"' in page and 'data-names="host"' in page and 'data-names="share path"' in page
    assert 'data-names="port"' in page and 'data-names="username"' in page and 'data-flag="encrypt"' in page
    # De prueba, cómo se ve: con esquema (de serie) o asistente (admin/location-conn.js); sin la plegada
    assert all(f'data-conn-view="{v}"' in page for v in ("form", "wizard"))
    # El nombre y la descripción, en una ventana («Editar» de la cabecera), no en Conexión; al crear una, en Conexión
    assert 'data-open-dialog="loc-name-dialog"' in page and 'name="label" form="loc-form"' in page
    # Al crear una, el nombre y la descripción van en la cabecera, como campos, con «Cancelar»
    fresh = client.get("/admin/locations/new?type=smb").get_data(as_text=True)
    assert 'class="loc-new-name"' not in page and 'class="loc-new-name"' in fresh and 'name="description" form="loc-form"' in fresh
    assert 'href="/admin/locations/new?type=smb"' in fresh
    assert 'data-conn-part="credentials"' in page and "admin/location-conn.js" in page
    assert 'aria-current="page"' in page and 'class="tab is-sub is-active"' in page and 'class="record-page loc-page side-tabs"' in page
    # Con ?tab=explore, el explorador ya viene dentro (sin pedirlo)
    assert "data-tab-load=" not in client.get(f"/admin/locations/{uid}?tab=explore").get_data(as_text=True).split('data-tab-key="explore"')[1].split("</fieldset>")[0]
    index = client.get("/admin/locations/").get_data(as_text=True)
    assert 'id="loc-now"' in index and "Qué ha pasado" in index and f'href="/admin/locations/{uid}?tab=space"' in index
    assert 'class="record-page loc-page side-tabs"' in index and "Las pruebas de cada día" in index and "7 días" in index
    # En Ahora también, las ubicaciones colgando de «Ubicaciones» (ninguna marcada), con cuántas hay
    assert f'id="loc-{uid}"' in index and "el disco y 2 remotas" in index and 'class="tab is-sub is-active"' not in index
    # El periodo: 24 horas (una casilla por hora), 7 o 30 días; se recuerda
    hours = client.get("/admin/locations/?period=24h").get_data(as_text=True)
    assert "Las pruebas de cada hora" in hours and hours.count('class="loc-dot is-') == 2 * 24
    assert client.get("/admin/locations/").get_data(as_text=True).count('class="loc-dot is-') == 2 * 24
    assert client.get("/admin/locations/?period=30d").get_data(as_text=True).count('class="loc-dot is-') == 2 * 30
    # Clonar: la misma, con la etiqueta de copia y sin sus secretos
    clone = client.get(f"/admin/locations/new?copy={uid}").get_data(as_text=True)
    assert 'value="NAS (copia)"' in clone and 'name="original_uid" value=""' in clone


def test_test_all_at_once(make_app, s3, nas, monkeypatch):
    """«Probar todas» (la cabecera): cada ubicación con su espacio, sin recargar; las de mantenimiento, no."""
    monkeypatch.setattr(FakeSMB, "volume", (100 * 1024 ** 3, 50 * 1024 ** 3))
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    page = client.get("/admin/locations/").get_data(as_text=True)
    assert "Probar todas" in page and 'data-quiet-swap="#loc-band, #loc-nav, #loc-now, #loc-head, #loc-summary"' in page
    assert 'id="loc-list"' in client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    s3.fail = "InvalidAccessKeyId"
    json_headers = {"Accept": "application/json"}
    got = client.post("/admin/locations/test-all", data={"_csrf": token}, headers=json_headers).get_json()
    assert got == {"ok": False, "message": "2 ubicaciones probadas: falla Bucket."}
    with app.app_context():
        from storageweb.core import locations, maintenance
        from storageweb.core.locations import space as location_space
        state = maintenance.state(get_db())
        tests, spaces = locations.last_tests(state), location_space.last(state)
    assert tests[L("nas")]["ok"] and not tests[L("s3")]["ok"] and spaces[L("nas")]["total"] == 100 * 1024 ** 3
    s3.fail = None
    client.post(f"/admin/locations/{L('s3')}/mode", data={"_csrf": token, "mode": "maintenance"}, headers=json_headers)
    got = client.post("/admin/locations/test-all", data={"_csrf": token}, headers=json_headers).get_json()
    assert got["message"] == "1 ubicación probada: todas conectan. 1 en mantenimiento no se ha probado."


def test_explore_a_location(make_app, s3, nas):
    """Explorar: la raíz agrupada por para qué es cada carpeta; las personales, solo nombre y tamaño; dentro, una
    tabla; «Medir» sin recargar; borrar solo lo que no usa nadie, escribiendo su nombre, en segundo plano."""
    from tests.helpers import add_user
    (nas / "proyectos" / "2026").mkdir(parents=True)
    (nas / "homes" / "ana").mkdir(parents=True)
    (nas / "homes" / "ana" / "privado.txt").write_text("de ana")
    (nas / "homes" / "pedro").mkdir()                                # de una cuenta que ya no existe
    (nas / "viejo" / "sub").mkdir(parents=True)
    (nas / "viejo" / "sub" / "a.bin").write_bytes(b"x" * 3000)
    (nas / "LEEME.txt").write_text("hola")
    app = make_app(_storage(shares=[{"uid": S("proyectos"), "address": "proyectos", "label": "Proyectos", "path": "proyectos", "location_uid": L("nas"),
                                      "users": ["*"]}], home_location=L("nas"), home_location_template="homes/{username}"))
    add_user(app, "ana")
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    page = client.get(f"/admin/locations/{L('nas')}/explore").get_data(as_text=True)
    # La ficha con la pestaña Explorar abierta y el explorador dentro
    assert 'data-tab-key="explore" data-tab-default' in page and 'id="loc-explore"' in page
    assert "Carpetas compartidas" in page and "Carpetas personales" in page
    go = f'href="/admin/locations/{L("nas")}/explore?path='
    assert "Sin usar" in page and "LEEME.txt" in page and go + 'proyectos#loc-explore"' in page
    assert go + 'homes#loc-explore"' in page and 'data-orphan="viejo"' in page
    # En la raíz, las personales en una fila (cuántas son); las de una cuenta que ya no existe, con lo que no usa nadie
    assert "Carpetas personales (2 personas)" in page and 'data-orphan="homes/pedro"' in page and "?path=homes/ana" not in page
    assert "No las usa nadie" in page and "De StorageWeb" in page and "1 compartida y 2 personales" in page
    homes = client.get(f"/admin/locations/{L('nas')}/explore?path=homes").get_data(as_text=True)
    assert "Carpeta personal de ana" in homes and "?path=homes/ana" not in homes          # solo el nombre
    assert "Carpeta personal de una cuenta que ya no existe" in homes and 'data-orphan="homes/pedro"' in homes
    assert client.get(f"/admin/locations/{L('nas')}/explore?path=homes/ana").status_code == 403      # nunca se entra
    inside = client.get(f"/admin/locations/{L('nas')}/explore?path=viejo").get_data(as_text=True)
    assert "sub" in inside and "ex-table" in inside
    # Medir, sin recargar
    json_headers = {"Accept": "application/json"}
    got = client.post(f"/admin/locations/{L('nas')}/explore/measure", data={"_csrf": token, "path": "viejo"}, headers=json_headers)
    assert got.get_json() == {"ok": True, "message": "1 carpeta medida."}
    assert "2,9 KB" in client.get(f"/admin/locations/{L('nas')}/explore").get_data(as_text=True)
    # Borrar: solo lo que no usa nadie y con su nombre escrito; en segundo plano y para siempre
    jobs_headers = {"X-CSRF-Token": token, "Accept": "application/json"}

    def delete(rel, confirm):
        return client.post("/jobs", json={"action": "orphan_delete", "location_uid": L("nas"), "items": [rel], "confirm": confirm},
                           headers=jobs_headers)

    assert delete("viejo", "otro").status_code == 400
    assert delete("proyectos", "proyectos").status_code == 409
    assert delete("homes/ana", "ana").status_code == 409
    done = delete("viejo", "viejo")
    assert done.status_code == 202 and done.get_json()["state"] == "done" and not (nas / "viejo").exists()
    assert delete("homes/pedro", "pedro").status_code == 202 and not (nas / "homes" / "pedro").exists()
    assert (nas / "homes" / "ana" / "privado.txt").exists()
    actions = audit_actions(app, 40)
    assert actions.count("location_folder_deleted") == 2 and "location_browsed" in actions
    # En mantenimiento no se explora; y es solo para administradores
    client.post(f"/admin/locations/{L('nas')}/mode", data={"_csrf": token, "mode": "maintenance"}, headers=json_headers)
    assert "Mientras esté en mantenimiento no se explora" in client.get(f"/admin/locations/{L('nas')}/explore").get_data(as_text=True)
    assert delete("LEEME.txt", "LEEME.txt").status_code in (400, 409)
    other, _ = signed_in(app, "ana", csrf_url=None, create=False)
    assert other.get(f"/admin/locations/{L('nas')}/explore").status_code in (302, 403)


def test_personal_folders_in_a_location_made_on_the_web(make_app, s3, nas):
    """Las carpetas personales en una ubicación creada desde la web (vive en su tabla, no en los ajustes): se guarda
    (la validación ve las ubicaciones) y la carpeta de cada uno se crea dentro de ella al entrar."""
    from tests.helpers import page_form
    app = make_app(_storage())
    client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/settings/homes")
    data = page_form(client, "/admin/settings/homes")
    data["storage_home_location"] = [L("nas")]
    assert client.post("/admin/settings/homes", data=data).status_code == 302
    with app.app_context():
        assert settings()["storage"]["home_location"] == L("nas")
    ana, _ = signed_in(app, "ana", csrf_url=None)
    assert ana.get("/f/home/").status_code == 200
    assert (nas / "homes" / "ana").is_dir()



def test_try_what_is_written_without_saving(make_app, nas):
    """«Probar» del formulario: prueba lo escrito sin guardar nada (los secretos vacíos, los guardados), en JSON."""
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    form = {"_csrf": token, "type": "smb", "uid": L("otro"), "label": "Otro", "host":"nas", "share": "files",
            "path": "sw", "port": "445", "username": "u", "password": "CLAVE", "encrypt": "on"}
    answer = client.post("/admin/locations/test-draft", data=form, headers=headers).get_json()
    assert answer["ok"] and "Conecta" in answer["message"]
    with app.test_request_context():
        assert [loc["label"] for loc in settings()["storage"]["locations"]] == ["Bucket", "NAS"]       # nada guardado
    answer = client.post("/admin/locations/test-draft", data={**form, "host": ""}, headers=headers).get_json()
    assert answer["ok"] is False and answer["message"]
    # Una guardada: la contraseña vacía es la de antes
    answer = client.post("/admin/locations/test-draft", data={**form, "original_uid": L("nas"), "password": ""},
                         headers=headers).get_json()
    assert answer["ok"]


def test_a_saved_secret_only_goes_to_the_same_place(make_app, nas):
    """Con la contraseña vacía se reusa la guardada, pero solo si no ha cambiado a dónde se conecta: con otro servidor,
    el aviso pide escribirla otra vez (y la guardada sigue ahí); la carpeta sí puede cambiar. La prueba de algo sin
    guardar no deja su cliente (con sus credenciales) en la caché."""
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    form = {"_csrf": token, "type": "smb", "original_uid": L("nas"), "label": "NAS", "host": "nas",
            "share": "files", "path": "sw", "port": "445", "username": "u", "password": "", "encrypt": "on"}
    before = set(backends._clients)
    assert client.post("/admin/locations/test-draft", data=form, headers=headers).get_json()["ok"]
    assert set(backends._clients) == before                                    # sin cliente nuevo en la caché
    moved = client.post("/admin/locations/test-draft", data={**form, "host": "servidor-mio"}, headers=headers).get_json()
    assert moved["ok"] is False and "Servidor" in moved["message"] and "vuelve a escribir" in moved["message"]
    saved = client.post(f"/admin/locations/{L('nas')}", data={**form, "host": "servidor-mio"}, follow_redirects=True)
    assert "vuelve a escribir" in visible(saved.get_data(as_text=True))           # al guardar, igual
    with app.test_request_context():
        nas_loc = next(loc for loc in settings()["storage"]["locations"] if loc["uid"] == L("nas"))
        assert nas_loc["host"] == "nas" and nas_loc["password"] == "CLAVE"     # nada cambiado ni borrado
    # Escrita otra vez, se prueba (aquí no conecta: ese servidor no existe, pero ya no es el aviso)
    again = client.post("/admin/locations/test-draft", data={**form, "host": "servidor-mio", "password": "OTRA"},
                        headers=headers).get_json()
    assert "vuelve a escribir" not in again["message"]
    # Otra carpeta del mismo servidor: la guardada vale
    assert "vuelve a escribir" not in client.post("/admin/locations/test-draft", data={**form, "path": "otra"},
                                                  headers=headers).get_json()["message"]
    # Quitar el cifrado también cuenta (la guardada iría con menos protección)
    plain = {k: v for k, v in form.items() if k != "encrypt"}
    weaker = client.post("/admin/locations/test-draft", data=plain, headers=headers).get_json()
    assert weaker["ok"] is False and "Cifrar" in weaker["message"]
    # Escribir otra vez la misma contraseña con otro servidor: es una escrita, no la guardada reusada (sin aviso)
    same = client.post("/admin/locations/test-draft", data={**form, "host": "servidor-mio", "password": "CLAVE"},
                       headers=headers).get_json()
    assert "vuelve a escribir" not in same["message"]


def test_a_locked_location_is_tested_as_it_is(write_config, nas):
    """Fijada en config.json: «Probar» prueba la guardada tal cual (lo escrito en el formulario no cuenta)."""
    from storageweb import create_app
    app = create_app(str(write_config(_storage())))
    app.testing = True
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    token = get_csrf(client, "/admin/locations/")
    answer = client.post("/admin/locations/test-draft", headers={"X-CSRF-Token": token, "Accept": "application/json"},
                         data={"_csrf": token, "type": "smb", "original_uid": L("nas"), "label": "nas", "host": "servidor-mio",
                               "share": "files", "path": "sw", "username": "u", "password": ""}).get_json()
    assert answer["ok"] and "Conecta" in answer["message"]


def test_a_new_location_never_inherits_from_a_deleted_one(make_app, nas):
    """El uid lo da el servidor y es nuevo cada vez: borrar una ubicación y crear otra con la misma etiqueta no le pasa
    su última prueba (ni su espacio, su estado o sus avisos, que van por el uid)."""
    from storageweb.core import locations as location_core, maintenance
    app = make_app()
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    form = {"_csrf": token, "type": "smb", "label": "NAS", "host":"nas", "share": "files", "path": "sw",
            "port": "445", "username": "u", "password": "CLAVE", "encrypt": "on"}

    def created() -> str:
        with app.app_context():
            return settings()["storage"]["locations"][0]["uid"]

    def tested() -> dict:
        with app.app_context():
            return location_core.last_tests(maintenance.state(get_db()))

    client.post("/admin/locations/new", data={**form, "test_after_save": "1"})             # guardar y probar
    first = created()
    assert tested()[first]["ok"]
    client.post(f"/admin/locations/{first}/delete", data={"_csrf": token})
    assert client.post("/admin/locations/new", data=form).status_code == 302          # la misma etiqueta, sin probar
    second = created()
    assert second != first and second not in tested()
    assert "Sin probar" in client.get(f"/admin/locations/{second}").get_data(as_text=True)
    assert client.get(f"/admin/locations/{first}").status_code == 404


def test_description_and_the_identifier_to_copy(make_app, nas):
    """Una descripción opcional (en la lista y en el resumen; hasta 300 caracteres) y, en Conexión, su identificador
    para copiarlo a config.json o a la API."""
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    form = {"_csrf": token, "label": "NAS", "description": "NAS de la planta 2, lo gestiona sistemas",
            "host":"nas", "port": "445", "share": "files", "path": "sw", "encrypt": "on", "username": "u",
            "password": ""}
    assert client.post(f"/admin/locations/{L('nas')}", data=form).status_code == 302
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert 'title="NAS de la planta 2, lo gestiona sistemas · ' in page             # en la lista, al pasar el ratón
    assert '<p class="muted small loc-what-desc">NAS de la planta 2, lo gestiona sistemas</p>' in page   # y en «Qué es»
    # «Qué es»: la dirección con su botón «Copiar», el tipo y la cuota en pastillas
    assert 'data-copy="#loc-where"' in page and "Cuenta para la cuota" in page and 'class="record-pill"' in page
    assert 'name="description"' in page and f'id="loc-uid" title="{L("nas")}">{L("nas")}</code>' in page and 'data-copy="#loc-uid"' in page
    # En servicio, «Mensaje y hora de vuelta…» también está: abre el diálogo con el estado de ahora marcado
    assert 'name="mode" value="active" form="loc-mode-form" checked' in page
    too_long = client.post(f"/admin/locations/{L('nas')}", data={**form, "description": "x" * 301})
    assert too_long.status_code == 400 and "300" in too_long.get_data(as_text=True)



def test_how_long_a_location_is_waited_for():
    """Cada una lo suyo; lo que no dice, lo general."""
    opt = next(o for o in location_types.LIMITS if o.name == "read_seconds")
    assert opt.normalize("", "U") == 0 and opt.normalize("120", "U") == 120
    for bad in ("-1", "601", "rápido"):
        with pytest.raises(ConfigError):
            opt.normalize(bad, "U")
    for schema in location_types.all_schemas():                         # los intentos, solo donde se repite
        limits = [o for o in schema.options if o.section == "limits"]
        assert limits == [o for o in location_types.LIMITS if o.name != "attempts" or schema.type in ("s3", "azure")]
    cfg = {"storage": {"remote_connect_seconds": 5, "remote_query_seconds": 7, "remote_read_seconds": 60,
                       "remote_write_seconds": 70, "remote_total_seconds": 80, "remote_attempts": 1,
                       "remote_at_once": 0,
                       "remote_cut_after": 4, "remote_cut_seconds": 20}}
    found = backends.limits_of(backends.connectable(cfg, {"uid": "x", "read_seconds": 90, "at_once": 2}))
    assert found == (5, 7, 90, 70, 80, 1, 2, 4, 20)
    assert backends.limits_of({"uid": "x"}) == (10, 15, 30, 60, 60, 2, 0, 3, 30)


def test_index_one_location_now(make_app, s3, nas):
    """«Indexar ahora» (pestaña Búsqueda, con el motor de índice): la tarea «Índice de búsqueda», a mano y solo con los
    sitios de esa ubicación (POST /jobs con ``only``); 404 con una que no existe o con otra tarea."""
    (nas / "proyectos").mkdir()
    (nas / "proyectos" / "plano.txt").write_text("hola")
    shares = [{"uid": S("proyectos"), "address": "proyectos", "path": "proyectos", "location_uid": L("nas"), "users": ["*"]}]
    app = make_app({**_storage(shares=shares), "finder": {"engine": "index"}})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert "Indexar ahora" in page and 'id="loc-index-run"' in page and 'data-jobs-swap="#loc-search, #loc-explore"' in page
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    done = client.post("/jobs", json={"action": "maintenance", "task": "finder_index", "location": L("nas")}, headers=headers)
    assert done.status_code == 202 and done.get_json()["state"] == "done"
    with app.app_context():
        from storageweb.core.finder import index as finder_index
        got = finder_index.location_overview(get_db(), settings(), L("nas"))
    assert got["folders"] >= 1 and got["files"] == 1
    page = client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True)
    assert "Carpetas listadas" in page
    assert client.post("/jobs", json={"action": "maintenance", "task": "finder_index", "location": L("nada")},
                       headers=headers).status_code == 404
    assert client.post("/jobs", json={"action": "maintenance", "task": "quota_measure", "location": L("nas")},
                       headers=headers).status_code == 404


def test_the_address_as_written(make_app, nas):
    """La dirección como queda con lo escrito (pestaña Conexión, mientras se escribe): sin secretos ni conexión."""
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/locations/")
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    got = client.post("/admin/locations/address", data={"type": "smb", "host":"nas", "share": "datos", "path": "sw"},
                      headers=headers).get_json()
    assert got == {"address": "\\\\nas\\datos\\sw"}
    assert client.post("/admin/locations/address", data={"type": "nada"}, headers=headers).get_json() == {"address": ""}


def test_a_location_that_does_not_answer_is_seen_at_once(make_app):
    """Se ve sin esperar a la prueba siguiente, y también que ha vuelto."""
    with socket.create_server(("127.0.0.1", 0)) as sock:
        port = sock.getsockname()[1]                          # ahí no escucha nadie
    app = make_app({"storage": {
        "locations": [{"uid": L("nas"), "label": "NAS", "type": "webdav", "url": f"http://127.0.0.1:{port}/",
                       "connect_seconds": 1, "cut_after": 1, "cut_seconds": 45}],
        "shares": [{"uid": S("nube"), "address": "nube", "label": "Nube", "location_uid": L("nas"), "path": ""}]}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    page = f"/admin/locations/{L('nas')}"
    assert "Sin probar" in client.get(page).get_data(as_text=True)
    assert client.get("/f/nube/").status_code == 503
    html = client.get(page).get_data(as_text=True)
    assert "No responde" in html and "se prueba sola cada 45 s" in html and "0 de 4 operaciones ahora" in html
    assert "«NAS» no conecta" in client.get("/admin/").get_data(as_text=True)
    with app.app_context():
        rows = {f.name: f.samples for f in exposition.snapshot(get_db(), settings(), boot_config())}
        assert rows["storageweb_location_cut"] == [({"location": L("nas")}, 1)]
        gate = backends.gates()[L("nas")]
        failed = {TESTS_KEY: {L("nas"): {"ok": False, "error": "x", "at": "2020-01-01T00:00:00+00:00"}}}
        assert locations.last_tests(failed)[L("nas")]["cut"]
        with gate.operation(forced=True):                     # contesta
            pass
        assert locations.last_tests(failed)[L("nas")]["ok"] and locations.last_tests({}) == {}
