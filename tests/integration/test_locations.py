"""Carpetas en ubicaciones externas (S3 y SMB con clientes falsos) y su administración."""
import json

import pytest

from storageweb.core import backends
from storageweb.db.repositories import audit
from storageweb.settings import ConfigError
from storageweb.settings.location_types import Option
from storageweb.web.context import get_db, settings
from tests.fakes import FakeSMB
from tests.helpers import L, audit_actions, get_csrf, signed_in, visible


S3_LOC = {"uid": L("s3"), "label": "Bucket", "type": "s3", "bucket": "bucket", "prefix": "sw",
          "access_key": "AK", "secret_key": "SECRETO"}
NAS_LOC = {"uid": L("nas"), "label": "NAS", "type": "smb", "server": "nas", "share": "files", "path": "sw",
           "username": "u", "password": "CLAVE"}


@pytest.fixture
def nas(monkeypatch, tmp_path):
    root = tmp_path / "smb"
    (root / "nas" / "files" / "sw").mkdir(parents=True)
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "smb", lambda loc: FakeSMB(root))
    backends.clear_clients()
    yield root / "nas" / "files" / "sw"
    backends.clear_clients()


def _storage(**extra):
    return {"storage": {"locations": [S3_LOC, NAS_LOC], "create_shares": True, **extra}}


def _api(client, token, method, url, body=None):
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    if isinstance(body, bytes):
        return client.open(url, method=method, data=body, headers=headers, content_type="application/octet-stream")
    return client.open(url, method=method, data=json.dumps(body) if body is not None else None, headers=headers,
                       content_type="application/json")


def test_shared_folder_in_s3(make_app, s3, nas):
    app = make_app(_storage(shares=[{"name": "docs", "label": "Docs", "location": L("s3"), "path": "docs"}]))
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
               {"root": "docs", "path": "informes", "name": "a.txt", "size": len(data)}).get_json()["id"]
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
    app = make_app(_storage(shares=[{"name": "docs", "label": "Docs", "location": L("s3"), "path": "docs"}]))
    client, _ = signed_in(app, "ana", csrf_url=None)
    s3.fail = "AccessDenied"
    r = client.get("/f/docs/")
    assert r.status_code == 404 and "S3 ha denegado el acceso" in r.get_data(as_text=True)
    assert client.get("/f/home/").status_code == 200


def test_admin_manages_locations(make_app, s3, nas):
    app = make_app({"storage": {"create_shares": True}})
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    empty = client.get("/admin/storage/").get_data(as_text=True)
    assert "No hay almacenamiento externo" in empty and "se elige en Acceso" not in empty    # sin ninguna, nada que elegir
    # Sin ubicaciones, la carpeta nueva ya ofrece dónde guardar (solo el disco) y cómo añadir una
    page = client.get("/admin/access/folders/new").get_data(as_text=True)
    assert 'name="location"' in page and "Disco del servidor" in page and "añade una ubicación" in page
    assert 'name="home_location"' in client.get("/admin/settings/storage").get_data(as_text=True)

    form = {"_csrf": token, "type": "s3", "uid": L("s3"), "label": "Bucket", "bucket": "bucket", "prefix": "",
            "region": "", "endpoint_url": "", "access_key": "AK", "secret_key": "SECRETO"}
    r = client.post("/admin/storage/new", data=form)
    assert r.status_code == 302
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    uid = loc["uid"]                              # el que le dio el servidor (uno nuevo, aleatorio)
    assert loc["secret_key"] == "SECRETO" and loc["path_style"] is False

    # El secreto no se muestra y, vacío, se conserva
    page = client.get(f"/admin/storage/{uid}").get_data(as_text=True)
    assert "SECRETO" not in page and "(guardada)" in page
    client.post(f"/admin/storage/{uid}", data={**form, "secret_key": "", "label": "Bucket 2", "then": "test"})
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    assert loc["secret_key"] == "SECRETO" and loc["label"] == "Bucket 2"
    assert "La conexión con «Bucket 2» funciona" in client.get(f"/admin/storage/{uid}").get_data(as_text=True)

    s3.fail = "InvalidAccessKeyId"
    client.post(f"/admin/storage/{uid}/test", data={"_csrf": token})
    assert "ha fallado" in client.get(f"/admin/storage/{uid}").get_data(as_text=True)

    # Usarla en una carpeta compartida; no se puede quitar mientras la use
    r = client.post("/admin/access/folders/new", data={"_csrf": token, "name": "docs", "label": "Docs",
                                                       "location": uid, "path": "docs", "add_kind": "all"})
    assert r.status_code == 302
    folders = client.get("/admin/access/folders").get_data(as_text=True)
    assert "s3://bucket/docs" in folders
    client.post(f"/admin/storage/{uid}/delete", data={"_csrf": token})
    with app.app_context():
        assert len(settings()["storage"]["locations"]) == 1
    assert "La usan: Docs" in client.get(f"/admin/storage/{uid}").get_data(as_text=True)

    # Carpetas personales en la ubicación (página Carpetas personales)
    assert 'name="home_location"' in client.get("/admin/settings/storage").get_data(as_text=True)

    client.post("/admin/access/folders/docs/delete", data={"_csrf": token})
    client.post(f"/admin/storage/{uid}/delete", data={"_csrf": token})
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
    backends.clear_clients()
    app = make_app()
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    page = client.get("/admin/storage/new?type=sftp").get_data(as_text=True)
    assert 'name="private_key"' in page and "<textarea" in page and 'name="host_key"' in page
    # Al crear también, el resumen de al lado: qué es y qué falta (la dirección se ve al guardarla)
    assert 'id="loc-summary"' in page and "La dirección completa y su identificador se ven al guardarla" in page and "Sin probar" in page
    # No es una página de ajustes: sin barra de guardar ni borradores; Guardar y Guardar y probar van en el resumen
    assert "data-watch" not in page and "data-save-bar" not in page
    assert 'form="loc-form" name="then" value="test"' in page and "admin/location-form.js" in page
    index = client.get("/admin/storage/").get_data(as_text=True)
    assert "Nueva ubicación" in index and 'href="/admin/storage/new"' in index
    # Nueva ubicación: primero el tipo, en una rejilla con para qué sirve cada uno
    types = client.get("/admin/storage/new").get_data(as_text=True)
    assert 'href="/admin/storage/new?type=sftp"' in types and "<strong>SFTP</strong>" in types
    assert "Un servidor Linux por SSH" in types and "#i-key" in types
    assert types.count('class="loc-type-card"') >= 6                    # una tarjeta por tipo
    form = {"_csrf": token, "type": "sftp", "uid": L("srv"), "label": "Servidor", "host": "files.example",
            "port": "22", "path": "/srv/datos", "host_key": "", "username": "ana", "password": "",
            "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\nCLAVE\n-----END OPENSSH PRIVATE KEY-----"}
    assert client.post("/admin/storage/new", data=form).status_code == 302
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    uid = loc["uid"]                              # el que le dio el servidor (uno nuevo, aleatorio)
    page = client.get(f"/admin/storage/{uid}").get_data(as_text=True)
    assert "CLAVE" not in page and "(guardada)" in page
    client.post(f"/admin/storage/{uid}", data={**form, "private_key": "", "label": "Servidor 2", "then": "test"})
    with app.app_context():
        loc = settings()["storage"]["locations"][0]
    assert "CLAVE" in loc["private_key"] and loc["path"] == "/srv/datos" and loc["label"] == "Servidor 2"
    page = client.get(f"/admin/storage/{uid}").get_data(as_text=True)
    assert "ha fallado: La carpeta no existe en el servidor: sftp://ana@files.example/srv/datos" in page
    (remote / "srv" / "datos").mkdir(parents=True)
    client.post(f"/admin/storage/{uid}/test", data={"_csrf": token})
    assert "La conexión con «Servidor 2» funciona." in client.get(f"/admin/storage/{uid}").get_data(as_text=True)
    backends.clear_clients()


def test_locations_locked_by_config_file(write_config, s3):
    from storageweb import create_app
    app = create_app(str(write_config(_storage())))
    app.testing = True
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    page = visible(client.get("/admin/storage/").get_data(as_text=True))
    assert "config.json</span>" in page and "Nueva ubicación" in page            # se pueden añadir otras
    assert '<fieldset class="plain-fieldset" disabled>' in client.get(f"/admin/storage/{L('s3')}").get_data(as_text=True)
    token = get_csrf(client, "/admin/storage/")
    r = client.post(f"/admin/storage/{L('s3')}/delete", data={"_csrf": token})
    assert r.status_code == 302
    with app.app_context():
        assert len(settings()["storage"]["locations"]) == 2                       # la de config.json no se borra
    # El listado de la configuración no enseña los secretos
    with app.app_context():
        from storageweb.settings.loader import mask_secrets
        masked = json.dumps(mask_secrets(settings()))
    assert "SECRETO" not in masked and "CLAVE" not in masked
    # El estado no es configuración: también se pone en mantenimiento (y se quita) la que viene de config.json
    got = client.post(f"/admin/storage/{L('s3')}/mode", data={"_csrf": token, "mode": "maintenance"},
                      headers={"Accept": "application/json"}).get_json()
    assert got["ok"] is True and "está en mantenimiento" in got["message"]
    assert "loc-card is-maintenance" in client.get("/admin/storage/").get_data(as_text=True)
    # Ni en la lista de valores de Sistema → Información ni en el buscador (se muestran por su nombre)
    with app.app_context():
        from storageweb.settings import fields
        assert fields.display("storage.locations", settings()["storage"]["locations"], limit=10_000) == "Bucket, NAS"                                  # por su etiqueta, no su uid


def test_the_last_test_is_kept_and_shown(make_app, s3, nas):
    """«Probar» apunta la última prueba (con su hora, si funcionó y lo que tardó): la lista y la ficha la enseñan sin
    conectarse; desde la página contesta en JSON (sin recargar) y la tarjeta y el resumen se renuevan."""
    app = make_app(_storage(shares=[{"name": "proyectos", "path": "proyectos", "location": L("nas"), "users": ["*"]}]))
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    index = client.get("/admin/storage/").get_data(as_text=True)
    assert "Sin probar" in index and 'id="loc-plate"' in index and f'data-quiet-swap="#loc-{L("nas")}, #loc-plate"' in index
    got = client.post(f"/admin/storage/{L('nas')}/test", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert got.status_code == 200 and got.get_json()["ok"] is True and "funciona" in got.get_json()["message"]
    s3.fail = "InvalidAccessKeyId"
    assert client.post(f"/admin/storage/{L('s3')}/test", data={"_csrf": token, "back": "list"}).status_code == 302
    index = client.get("/admin/storage/").get_data(as_text=True)
    assert "loc-test-text is-ok" in index and "loc-test-text is-bad" in index and "loc-card is-bad" in index
    assert "<b>Conecta</b>" in index and "<b>Falla</b>" in index and "S3 ha denegado el acceso" in index
    # La ficha: la dirección completa, la última prueba, quién la usa (con su enlace) y el espacio
    page = client.get(f"/admin/storage/{L('nas')}").get_data(as_text=True)
    assert 'id="loc-summary"' in page and "Dirección completa" in page and "Última prueba" in page
    assert 'href="/admin/access/folders/proyectos"' in page and "Medido hace" in page    # «Probar» también lo mide
    with app.app_context():
        from storageweb.core import locations, maintenance
        tests = locations.last_tests(maintenance.state(get_db()))
    assert tests[L("nas")]["ok"] and tests[L("nas")]["by"] == "web" and not tests[L("s3")]["ok"]


def test_space_is_measured_shown_and_warned(make_app, s3, nas, monkeypatch):
    """«Probar» mide también el espacio (SMB lo dice): la tarjeta y la ficha lo enseñan sin conectarse, en rojo con
    menos libre que el aviso de la ubicación, que es un campo de la ficha; el Resumen avisa. S3 no tiene límite."""
    monkeypatch.setattr(FakeSMB, "volume", (100 * 1024 ** 3, 6 * 1024 ** 3))      # 6 % libre
    app = make_app(_storage(shares=[{"name": "proyectos", "path": "proyectos", "location": L("nas"), "users": ["*"]}]))
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    assert "Sin medir todavía" in client.get("/admin/storage/").get_data(as_text=True)
    for name in ("nas", "s3"):
        assert client.post(f"/admin/storage/{L(name)}/test", data={"_csrf": token},
                           headers={"Accept": "application/json"}).get_json()["ok"] is True
    index = client.get("/admin/storage/").get_data(as_text=True)
    assert "Queda poco espacio" in index and "libres de" in index and "94 %" in index and "Sin límite de espacio" in index
    assert "loc-stack is-low" in index and "Libre en las que lo dicen" in index
    page = client.get(f"/admin/storage/{L('nas')}").get_data(as_text=True)
    assert "loc-space-box is-low" in page and "Aviso de poco espacio" in page and "Con menos del" in page
    assert 'name="low_space_percent" form="loc-form"' in page and 'value="10"' in page
    assert "Queda poco espacio en «NAS»" in client.get("/admin/?view=pending").get_data(as_text=True)
    # Con el aviso en el 5 %, ya no: solo «se está llenando» (más del 80 % usado)
    form = {"_csrf": token, "label": "NAS", "server": "nas", "port": "445", "share": "files", "path": "sw",
            "encrypt": "on", "username": "u", "password": "", "low_space_percent": "5"}
    assert client.post(f"/admin/storage/{L('nas')}", data=form).status_code == 302
    with app.app_context():
        assert settings()["storage"]["locations"][1]["low_space_percent"] == 5
    index = client.get("/admin/storage/").get_data(as_text=True)
    assert "loc-level is-low" not in index and "loc-stack is-filling" in index and "Se está llenando" in index
    assert "Queda poco espacio en" not in visible(client.get("/admin/?view=pending").get_data(as_text=True))
    # Un aviso que no es un número no se guarda
    bad = client.post(f"/admin/storage/{L('nas')}", data={**form, "low_space_percent": "mucho"})
    assert bad.status_code == 400 and "avisar con menos espacio libre" in bad.get_data(as_text=True)


def test_daily_task_measures_what_storageweb_takes(make_app, s3, nas, monkeypatch):
    """La tarea «Espacio del almacenamiento» mide cada ubicación y lo que ocupan ahí las carpetas de StorageWeb: la
    ficha lo enseña por carpeta, con la barra en tres partes."""
    monkeypatch.setattr(FakeSMB, "volume", (100 * 1024 ** 3, 40 * 1024 ** 3))
    (nas / "proyectos").mkdir()
    (nas / "proyectos" / "plano.dwg").write_bytes(b"x" * 5000)
    app = make_app(_storage(shares=[{"name": "proyectos", "path": "proyectos", "location": L("nas"), "users": ["*"]}]))
    with app.app_context():
        from storageweb.core import maintenance
        from storageweb.core.locations import space as location_space
        maintenance.run_task(get_db(), settings(), maintenance.find_task("storage_usage"))
        got = location_space.last(maintenance.state(get_db()))
    assert got[L("nas")]["total"] == 100 * 1024 ** 3 and got[L("nas")]["history"]
    assert got[L("nas")]["ours"]["folders"] == [{"kind": "share", "name": "proyectos", "label": "proyectos",
                                              "used": 5000, "complete": True, "quota_mb": 0}]
    assert got[L("s3")]["unlimited"]
    client, _token = signed_in(app, "root", role="admin", csrf_url=None)
    page = client.get(f"/admin/storage/{L('nas')}").get_data(as_text=True)
    assert "Lo que ocupa cada carpeta" in page and 'class="is-ours"' in page and "sin cuota" in page


def test_maintenance_and_read_only(make_app, s3, nas):
    """En mantenimiento, las carpetas de la ubicación no se abren (503 location_maintenance, con el mensaje) y el
    Resumen lo dice; en solo lectura se ven pero no se escribe; «Reactivar» la deja como siempre. Todo sin recargar."""
    (nas / "proyectos").mkdir()
    app = make_app(_storage(shares=[{"name": "proyectos", "path": "proyectos", "location": L("nas"), "users": ["*"]}]))
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/", display_name="Rosa Ortiz")
    page = client.get("/admin/storage/").get_data(as_text=True)
    assert f'data-open-dialog="mode-{L("nas")}"' in page and f'id="mode-{L("nas")}"' in page and 'class="popover loc-state-pick"' in page
    json_headers = {"Accept": "application/json"}

    def set_mode(**form):
        return client.post(f"/admin/storage/{L('nas')}/mode", data={"_csrf": token, **form}, headers=json_headers).get_json()

    got = set_mode(mode="maintenance", message="Cambio de discos", until="")
    assert got == {"ok": True, "message": "«NAS» está en mantenimiento: Cambio de discos."}
    listing = client.get("/f/proyectos/", headers=json_headers)
    assert listing.status_code == 503 and listing.headers["X-StorageWeb-Reason"] == "location_maintenance"
    assert "Cambio de discos" in client.get("/f/proyectos/").get_data(as_text=True)
    page = client.get("/admin/storage/").get_data(as_text=True)
    assert "loc-card is-maintenance" in page and "loc-mode-note is-maintenance" in page and "Cambio de discos" in page
    assert "En solo lectura o mantenimiento" in page
    # Quién lo puso: su nombre visible (la cuenta, al pasar el ratón), también si luego se renombra la cuenta
    assert '<span class="person-name" title="root">Rosa Ortiz</span>' in page
    with app.app_context():
        from storageweb.db.repositories import users
        users.update(get_db(), users.get_by_username(get_db(), "root")["id"], display_name=None)
        users.rename(get_db(), users.get_by_username(get_db(), "root")["id"], "raiz")
    assert '<span class="person-name" title="raiz">raiz</span>' in client.get("/admin/storage/").get_data(as_text=True)
    # Un estado guardado sin la cuenta (``by_id``: uno de antes) se enseña con el nombre guardado, en todas las vistas
    with app.app_context():
        from storageweb.settings import store
        store.put_location_modes(get_db(), {L("nas"): {"mode": "maintenance", "message": "Discos", "until": None,
                                                       "at": "2026-01-01T00:00:00+00:00", "by": "antigua"}})
    for view in ("cards", "grid"):                     # (en «Filas», solo su mensaje)
        assert ">antigua</span>" in client.get(f"/admin/storage/?view={view}").get_data(as_text=True)
    assert "Discos" in client.get("/admin/storage/?view=rows").get_data(as_text=True)
    assert ">antigua</span>" in client.get(f"/admin/storage/{L('nas')}").get_data(as_text=True)
    # En la lista, el mismo selector del estado (sin «Reactivar» aparte: lo hace el selector), que vuelve a la lista
    # sin JavaScript
    assert 'class="popover loc-state-pick"' in page and 'name="back" value="list"' in page and "Reactivar" not in page
    assert "«NAS» está en mantenimiento" in client.get("/admin/?view=pending").get_data(as_text=True)
    ficha = client.get(f"/admin/storage/{L('nas')}").get_data(as_text=True)
    assert "loc-mode-strip is-maintenance" in ficha
    # El selector del estado y su menú: cada estado, al momento (el de ahora, marcado y sin pulsar), y «Mensaje y hora de
    # vuelta…», que abre el diálogo para personalizarlo, con el estado de ahora marcado
    assert 'class="popover loc-state-pick"' in ficha and "Mensaje y hora de vuelta…" in ficha
    assert all(f'<input type="hidden" name="mode" value="{key}">' in ficha for key in ("active", "read_only", "maintenance"))
    assert 'disabled aria-current="true"><span class="loc-state-dot is-maintenance"' in ficha
    assert 'data-dialog-choose="mode=maintenance"' in ficha
    # La hora de vuelta: en el pasado no vale
    assert set_mode(mode="maintenance", until="2001-01-01T10:00")["ok"] is False
    # Solo lectura: se ve, pero sin permiso de escribir (desde el menú: solo el estado, sin mensaje ni hora)
    assert set_mode(mode="read_only")["ok"] is True
    listing = client.get("/f/proyectos/", headers=json_headers)
    assert listing.status_code == 200 and "upload" not in listing.get_json()["permissions"]
    assert set_mode(mode="active") == {"ok": True, "message": "«NAS» vuelve a estar activa."}
    assert "upload" in client.get("/f/proyectos/", headers=json_headers).get_json()["permissions"]
    assert {"location_maintenance", "location_read_only", "location_enabled"} <= set(audit_actions(app, 40))


def test_list_views(make_app, s3, nas):
    """La lista se ve como tarjetas (de serie), filas o rejilla; la elegida se recuerda. En todas, cada ubicación es
    #loc-<uid> (lo que renuevan «Probar» y el estado), con su selector del estado, «Probar», «Explorar» y «Editar»."""
    app = make_app(_storage())
    client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    uid = L("nas")

    def view(query=""):
        page = client.get("/admin/storage/" + query).get_data(as_text=True)
        assert f'id="loc-{uid}"' in page and 'id="loc-list"' in page and 'class="popover loc-state-pick"' in page
        assert f'action="/admin/storage/{uid}/test"' in page and f'href="/admin/storage/{uid}/explore?from=list"' in page
        assert f'id="mode-{uid}"' in page
        return page

    page = view()
    assert "loc-view-cards" in page and 'aria-current="page"><svg class="icon icon-sm" aria-hidden="true"><use href="#i-panels">' in page
    assert "Tarjetas" in page and "Filas" in page and "Rejilla" in page
    page = view("?view=rows")
    assert "loc-view-rows" in page and 'role="table"' in page and 'aria-label="Más acciones"' in page
    assert "loc-view-rows" in view()                                   # se recuerda
    assert "loc-view-grid" in view("?view=grid") and "loc-card-foot" in view()
    assert "loc-view-grid" in view("?view=otra")                       # una que no existe: la de antes


def test_test_all_at_once(make_app, s3, nas, monkeypatch):
    """«Probar todas» (la cabecera): cada ubicación con su espacio, sin recargar; las de mantenimiento, no."""
    monkeypatch.setattr(FakeSMB, "volume", (100 * 1024 ** 3, 50 * 1024 ** 3))
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    page = client.get("/admin/storage/").get_data(as_text=True)
    assert "Probar todas" in page and 'data-quiet-swap="#loc-plate, #loc-list"' in page and 'id="loc-list"' in page
    s3.fail = "InvalidAccessKeyId"
    json_headers = {"Accept": "application/json"}
    got = client.post("/admin/storage/test-all", data={"_csrf": token}, headers=json_headers).get_json()
    assert got == {"ok": False, "message": "2 ubicaciones probadas: falla Bucket."}
    with app.app_context():
        from storageweb.core import locations, maintenance
        from storageweb.core.locations import space as location_space
        state = maintenance.state(get_db())
        tests, spaces = locations.last_tests(state), location_space.last(state)
    assert tests[L("nas")]["ok"] and not tests[L("s3")]["ok"] and spaces[L("nas")]["total"] == 100 * 1024 ** 3
    s3.fail = None
    client.post(f"/admin/storage/{L('s3')}/mode", data={"_csrf": token, "mode": "maintenance"}, headers=json_headers)
    got = client.post("/admin/storage/test-all", data={"_csrf": token}, headers=json_headers).get_json()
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
    app = make_app(_storage(shares=[{"name": "proyectos", "label": "Proyectos", "path": "proyectos", "location": L("nas"),
                                      "users": ["*"]}], home_location=L("nas"), home_location_template="homes/{username}"))
    add_user(app, "ana")
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    page = client.get(f"/admin/storage/{L('nas')}/explore").get_data(as_text=True)
    assert "Explorar «NAS»" in page and "Carpetas compartidas" in page and "Carpetas personales" in page
    assert f'href="/admin/storage/{L("nas")}"' in page                                     # sin «from»: vuelve a la ficha
    # Desde la lista: «volver» va a la lista (a su tarjeta), también al moverse por las carpetas
    assert f'href="/admin/storage/{L("nas")}/explore?from=list"' in client.get("/admin/storage/").get_data(as_text=True)
    from_list = client.get(f"/admin/storage/{L('nas')}/explore?from=list").get_data(as_text=True)
    assert f'href="/admin/storage/#loc-{L("nas")}"' in from_list and 'explore?p=viejo&amp;from=list"' in from_list
    assert "Sin usar" in page and "LEEME.txt" in page and f'href="/admin/storage/{L("nas")}/explore?p=proyectos"' in page
    assert f'href="/admin/storage/{L("nas")}/explore?p=homes"' in page and 'data-orphan="viejo"' in page
    # En la raíz, las personales una a una (en su grupo), sin enlace para entrar
    assert "Carpeta personal de ana" in page and 'data-orphan="homes/pedro"' in page and "?p=homes/ana" not in page
    homes = client.get(f"/admin/storage/{L('nas')}/explore?p=homes").get_data(as_text=True)
    assert "Carpeta personal de ana" in homes and "?p=homes/ana" not in homes          # solo el nombre
    assert "Carpeta personal de una cuenta que ya no existe" in homes and 'data-orphan="homes/pedro"' in homes
    assert client.get(f"/admin/storage/{L('nas')}/explore?p=homes/ana").status_code == 403      # nunca se entra
    inside = client.get(f"/admin/storage/{L('nas')}/explore?p=viejo").get_data(as_text=True)
    assert "sub" in inside and "ex-table" in inside
    # Medir, sin recargar
    json_headers = {"Accept": "application/json"}
    got = client.post(f"/admin/storage/{L('nas')}/explore/measure", data={"_csrf": token, "p": "viejo"}, headers=json_headers)
    assert got.get_json() == {"ok": True, "message": "1 carpeta medida."}
    assert "2,9 KB" in client.get(f"/admin/storage/{L('nas')}/explore").get_data(as_text=True)
    # Borrar: solo lo que no usa nadie y con su nombre escrito; en segundo plano y para siempre
    jobs_headers = {"X-CSRF-Token": token, "Accept": "application/json"}

    def delete(rel, confirm):
        return client.post("/jobs", json={"action": "orphan_delete", "location": L("nas"), "items": [rel], "confirm": confirm},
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
    client.post(f"/admin/storage/{L('nas')}/mode", data={"_csrf": token, "mode": "maintenance"}, headers=json_headers)
    assert "Mientras esté en mantenimiento no se explora" in client.get(f"/admin/storage/{L('nas')}/explore").get_data(as_text=True)
    assert delete("LEEME.txt", "LEEME.txt").status_code in (400, 409)
    other, _ = signed_in(app, "ana", csrf_url=None, create=False)
    assert other.get(f"/admin/storage/{L('nas')}/explore").status_code in (302, 403)


def test_personal_folders_in_a_location_made_on_the_web(make_app, s3, nas):
    """Las carpetas personales en una ubicación creada desde la web (vive en su tabla, no en los ajustes): se guarda
    (la validación ve las ubicaciones) y la carpeta de cada uno se crea dentro de ella al entrar."""
    from tests.helpers import page_form
    app = make_app(_storage())
    client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/settings/storage")
    data = page_form(client, "/admin/settings/storage")
    data["home_location"] = [L("nas")]
    assert client.post("/admin/settings/storage", data=data).status_code == 302
    with app.app_context():
        assert settings()["storage"]["home_location"] == L("nas")
    ana, _ = signed_in(app, "ana", csrf_url=None)
    assert ana.get("/f/home/").status_code == 200
    assert (nas / "homes" / "ana").is_dir()



def test_try_what_is_written_without_saving(make_app, nas):
    """«Probar» del formulario: prueba lo escrito sin guardar nada (los secretos vacíos, los guardados), en JSON."""
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    form = {"_csrf": token, "type": "smb", "uid": L("otro"), "label": "Otro", "server": "nas", "share": "files",
            "path": "sw", "port": "445", "username": "u", "password": "CLAVE", "encrypt": "on"}
    answer = client.post("/admin/storage/try", data=form, headers=headers).get_json()
    assert answer["ok"] and "Conecta" in answer["message"]
    with app.test_request_context():
        assert [loc["label"] for loc in settings()["storage"]["locations"]] == ["Bucket", "NAS"]       # nada guardado
    answer = client.post("/admin/storage/try", data={**form, "server": ""}, headers=headers).get_json()
    assert answer["ok"] is False and answer["message"]
    # Una guardada: la contraseña vacía es la de antes
    answer = client.post("/admin/storage/try", data={**form, "original": L("nas"), "password": ""},
                         headers=headers).get_json()
    assert answer["ok"]


def test_a_saved_secret_only_goes_to_the_same_place(make_app, nas):
    """Con la contraseña vacía se reusa la guardada, pero solo si no ha cambiado a dónde se conecta: con otro servidor,
    el aviso pide escribirla otra vez (y la guardada sigue ahí); la carpeta sí puede cambiar. La prueba de algo sin
    guardar no deja su cliente (con sus credenciales) en la caché."""
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    headers = {"X-CSRF-Token": token, "Accept": "application/json"}
    form = {"_csrf": token, "type": "smb", "original": L("nas"), "label": "NAS", "server": "nas",
            "share": "files", "path": "sw", "port": "445", "username": "u", "password": "", "encrypt": "on"}
    before = set(backends._clients)
    assert client.post("/admin/storage/try", data=form, headers=headers).get_json()["ok"]
    assert set(backends._clients) == before                                    # sin cliente nuevo en la caché
    moved = client.post("/admin/storage/try", data={**form, "server": "servidor-mio"}, headers=headers).get_json()
    assert moved["ok"] is False and "Servidor" in moved["message"] and "vuelve a escribir" in moved["message"]
    saved = client.post(f"/admin/storage/{L('nas')}", data={**form, "server": "servidor-mio"}, follow_redirects=True)
    assert "vuelve a escribir" in visible(saved.get_data(as_text=True))           # al guardar, igual
    with app.test_request_context():
        nas_loc = next(loc for loc in settings()["storage"]["locations"] if loc["uid"] == L("nas"))
        assert nas_loc["server"] == "nas" and nas_loc["password"] == "CLAVE"     # nada cambiado ni borrado
    # Escrita otra vez, se prueba (aquí no conecta: ese servidor no existe, pero ya no es el aviso)
    again = client.post("/admin/storage/try", data={**form, "server": "servidor-mio", "password": "OTRA"},
                        headers=headers).get_json()
    assert "vuelve a escribir" not in again["message"]
    # Otra carpeta del mismo servidor: la guardada vale
    assert "vuelve a escribir" not in client.post("/admin/storage/try", data={**form, "path": "otra"},
                                                  headers=headers).get_json()["message"]
    # Quitar el cifrado también cuenta (la guardada iría con menos protección)
    plain = {k: v for k, v in form.items() if k != "encrypt"}
    weaker = client.post("/admin/storage/try", data=plain, headers=headers).get_json()
    assert weaker["ok"] is False and "Cifrar" in weaker["message"]
    # Escribir otra vez la misma contraseña con otro servidor: es una escrita, no la guardada reusada (sin aviso)
    same = client.post("/admin/storage/try", data={**form, "server": "servidor-mio", "password": "CLAVE"},
                       headers=headers).get_json()
    assert "vuelve a escribir" not in same["message"]


def test_a_locked_location_is_tested_as_it_is(write_config, nas):
    """Fijada en config.json: «Probar» prueba la guardada tal cual (lo escrito en el formulario no cuenta)."""
    from storageweb import create_app
    app = create_app(str(write_config(_storage())))
    app.testing = True
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    token = get_csrf(client, "/admin/storage/")
    answer = client.post("/admin/storage/try", headers={"X-CSRF-Token": token, "Accept": "application/json"},
                         data={"_csrf": token, "type": "smb", "original": L("nas"), "label": "nas", "server": "servidor-mio",
                               "share": "files", "path": "sw", "username": "u", "password": ""}).get_json()
    assert answer["ok"] and "Conecta" in answer["message"]


def test_a_new_location_never_inherits_from_a_deleted_one(make_app, nas):
    """El uid lo da el servidor y es nuevo cada vez: borrar una ubicación y crear otra con la misma etiqueta no le pasa
    su última prueba (ni su espacio, su estado o sus avisos, que van por el uid)."""
    from storageweb.core import locations as location_core, maintenance
    app = make_app()
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    form = {"_csrf": token, "type": "smb", "label": "NAS", "server": "nas", "share": "files", "path": "sw",
            "port": "445", "username": "u", "password": "CLAVE", "encrypt": "on"}

    def created() -> str:
        with app.app_context():
            return settings()["storage"]["locations"][0]["uid"]

    def tested() -> dict:
        with app.app_context():
            return location_core.last_tests(maintenance.state(get_db()))

    client.post("/admin/storage/new", data={**form, "then": "test"})             # guardar y probar
    first = created()
    assert tested()[first]["ok"]
    client.post(f"/admin/storage/{first}/delete", data={"_csrf": token})
    assert client.post("/admin/storage/new", data=form).status_code == 302          # la misma etiqueta, sin probar
    second = created()
    assert second != first and second not in tested()
    assert "Sin probar" in client.get(f"/admin/storage/{second}").get_data(as_text=True)
    assert client.get(f"/admin/storage/{first}").status_code == 404


def test_description_and_the_identifier_to_copy(make_app, nas):
    """Una descripción opcional (se ve en la lista; hasta 300 caracteres) y, en el resumen de la ficha, su identificador
    para copiarlo a config.json o a la API."""
    app = make_app(_storage())
    client, token = signed_in(app, "root", role="admin", csrf_url="/admin/storage/")
    form = {"_csrf": token, "label": "NAS", "description": "NAS de la planta 2, lo gestiona sistemas",
            "server": "nas", "port": "445", "share": "files", "path": "sw", "encrypt": "on", "username": "u",
            "password": ""}
    assert client.post(f"/admin/storage/{L('nas')}", data=form).status_code == 302
    assert "NAS de la planta 2, lo gestiona sistemas" in client.get("/admin/storage/").get_data(as_text=True)
    page = client.get(f"/admin/storage/{L('nas')}").get_data(as_text=True)
    assert 'name="description"' in page and f'id="loc-uid" title="{L("nas")}">{L("nas")}</code>' in page and 'data-copy="#loc-uid"' in page
    # En servicio, «Mensaje y hora de vuelta…» también está: abre el diálogo con el estado de ahora marcado
    assert 'data-dialog-choose="mode=active"><svg' in page and "Mensaje y hora de vuelta…" in page
    too_long = client.post(f"/admin/storage/{L('nas')}", data={**form, "description": "x" * 301})
    assert too_long.status_code == 400 and "300" in too_long.get_data(as_text=True)



def test_location_timeout_option():
    opt = Option("timeout", "x", "doc", kind="seconds", default=30)
    assert opt.normalize("", "U") == 30 and opt.normalize("120", "U") == 120
    for bad in ("0", "601", "rápido"):
        with pytest.raises(ConfigError):
            opt.normalize(bad, "U")
    from storageweb.core.backends.webdav import WebDAVClient
    assert WebDAVClient({"url": "https://x/", "timeout": 90}).timeout == 90
    assert WebDAVClient({"url": "https://x/"}).timeout == 30
