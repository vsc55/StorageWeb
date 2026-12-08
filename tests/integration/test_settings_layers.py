"""Capas de configuración en la web: predeterminado < web < config.json < entorno, bloqueos y perfiles."""
from __future__ import annotations

import pytest

from storageweb.web.context import get_db, runtime, settings
from tests.helpers import L, page_form, signed_in


@pytest.fixture
def locked_app(monkeypatch, tmp_path):
    """App con app_name y las carpetas fijados en config.json y el Client ID en una variable de entorno."""
    import json

    from storageweb import create_app

    monkeypatch.setenv("STORAGEWEB_AUTH__ENTRAID__CLIENT_ID", "id-del-entorno")
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "data_dir": "data", "session": {"cookie_secure": False}, "server": {"behind_proxy": False},
        "app_name": "Del fichero",
        "storage": {"shares": [{"name": "fija", "label": "Fija", "path": str(tmp_path / "fija"), "users": ["*"]}]},
    }), encoding="utf-8")
    app = create_app(str(path))
    with app.app_context():  # los tests comprueban textos en español
        runtime().save(get_db(), {**runtime().current(get_db()), "default_locale": "es"}, "test")
    app.testing = True
    return app


def _admin(app):
    return signed_in(app, "root", role="admin", csrf_url="/admin/settings/general")


def test_locked_fields_are_shown_disabled(locked_app):
    client, _ = _admin(locked_app)
    html = client.get("/admin/settings/general").get_data(as_text=True)
    assert '<input data-field="app_name" disabled type="text" name="app_name"' in html and "config.json</span>" in html
    html = client.get("/admin/settings/auth").get_data(as_text=True)
    assert '<input data-field="auth.entraid.client_id" disabled type="text" name="entraid_client_id"' in html
    assert "STORAGEWEB_AUTH__ENTRAID__CLIENT_ID" in html            # el título dice qué variable lo fija
    assert '<input data-field="auth.entraid.tenant_id" type="text" name="entraid_tenant_id"' in html  # lo demás, editable
    html = client.get("/admin/settings/system").get_data(as_text=True)
    assert "<code>STORAGEWEB_AUTH__ENTRAID__CLIENT_ID</code>" in html
    assert "Carpetas compartidas</a>" not in html          # las carpetas no son ajustes: se bloquea cada una
    html = client.get("/admin/?view=pending").get_data(as_text=True)      # un aviso informativo: en Pendientes
    assert "2 ajustes están bloqueados" in html


def test_saving_a_section_ignores_locked_fields(locked_app):
    client, _ = _admin(locked_app)
    assert client.post("/admin/settings/general", data=page_form(client, "/admin/settings/general")).status_code == 302
    data = page_form(client, "/admin/settings/appearance")
    data["primary_color"] = ["custom"]
    data["primary_custom"] = ["#112233"]
    assert client.post("/admin/settings/appearance", data=data).status_code == 302
    with locked_app.test_request_context():
        assert settings()["app_name"] == "Del fichero" and settings()["branding"]["primary_color"] == "#112233"
        assert "app_name" not in runtime().overrides(get_db())
    with locked_app.app_context():
        assert runtime().origins(get_db()) == {"app_name": "file", "auth.entraid.client_id": "env",
                                               "branding.primary_color": "web"}


def test_locked_field_cannot_be_reset(locked_app):
    client, token = _admin(locked_app)
    html = client.post("/admin/settings/reset-field", data={"_csrf": token, "path": "app_name"},
                       follow_redirects=True).get_data(as_text=True)
    with locked_app.test_request_context():
        assert settings()["app_name"] == "Del fichero"
    assert "Del fichero" in html


def test_shares_from_config_are_read_only_and_others_can_be_added(locked_app, tmp_path):
    """Las carpetas de config.json se ven, de solo lectura, junto a las de la web (tabla shares), que se editan."""
    client, token = _admin(locked_app)
    html = client.get("/admin/access/folders").get_data(as_text=True)
    assert "Nueva carpeta compartida</a>" in html and "config.json</span>" in html
    html = client.get("/admin/access/folders/fija").get_data(as_text=True)
    assert '<fieldset class="plain-fieldset" disabled>' in html and "está definida en config.json" in html
    resp = client.post("/admin/access/folders/fija/delete", data={"_csrf": token}, follow_redirects=True)
    assert "no se puede cambiar desde la web" in resp.get_data(as_text=True)
    form = {"_csrf": token, "name": "web", "label": "De la web", "location": "", "path": str(tmp_path / "web"),
            "entry_kind": ["all"], "entry_ref": ["*"], "entry_level": ["write"]}
    client.post("/admin/access/folders/new", data=form)
    with locked_app.test_request_context():
        shares = settings()["storage"]["shares"]
        assert [(s["name"], s["origin"]) for s in shares] == [("fija", "file"), ("web", "web")]
        assert [r["name"] for r in get_db().execute("SELECT name FROM shares")] == ["web"]
    resp = client.post("/admin/access/folders/new", data={**form, "name": "fija"}, follow_redirects=True)
    assert resp.status_code == 400 and "fija" in resp.get_data(as_text=True)          # el nombre ya es de config.json


def test_entra_flows_refuse_locked_fields(locked_app):
    client, token = _admin(locked_app)
    html = client.post("/admin/settings/entra/rotate", data={"_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "STORAGEWEB_AUTH__ENTRAID__CLIENT_SECRET" not in html  # el secreto no está bloqueado…
    html = client.post("/admin/settings/entra/register", data={"_csrf": token},
                       follow_redirects=True).get_data(as_text=True)
    assert "STORAGEWEB_AUTH__ENTRAID__CLIENT_ID" in html          # …pero el registro escribiría el Client ID


def test_profiles_share_a_database(write_config, tmp_path):
    """Dos instancias con la misma base de datos y perfiles distintos tienen ajustes web distintos."""
    from storageweb import create_app

    db = str(tmp_path / "comun.db")
    apps = {}
    for profile in ("default", "oficina"):
        cfg_dir = tmp_path / profile
        cfg_dir.mkdir()
        path = write_config({"database": db, "settings_profile": profile})
        target = cfg_dir / "config.json"
        target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        apps[profile] = create_app(str(target))
        apps[profile].testing = True
    with apps["oficina"].app_context():
        view = {"app_name": "Oficina"}
        runtime().save(get_db(), {**runtime().current(get_db()), **view}, "test")
    with apps["oficina"].test_request_context():
        assert settings()["app_name"] == "Oficina"
    with apps["default"].test_request_context():
        assert settings()["app_name"] == "StorageWeb"
        rows = {(r["profile"], r["path"]) for r in get_db().execute("SELECT profile, path FROM settings_values")}
        assert ("oficina", "app_name") in rows and ("default", "app_name") not in rows


def test_invalid_profile_name(write_config):
    from storageweb import create_app
    from storageweb.settings import ConfigError

    with pytest.raises(ConfigError, match="settings_profile"):
        create_app(str(write_config({"settings_profile": "con espacios"})))


def test_reset_button_carries_the_default_and_messages_use_labels(app, admin):
    client, token = admin
    data = page_form(client, "/admin/settings/files")
    data.pop("create_shares", None)
    data["create_shares"] = ["on"]
    data["max_file_size_mb"] = ["50"]
    client.post("/admin/settings/files", data=data)
    html = client.get("/admin/settings/files").get_data(as_text=True)
    # El JavaScript pone estos valores en el formulario sin guardar (se aplican con «Guardar»)
    assert 'value="storage.create_shares"' in html and 'data-default="false"' in html
    assert 'value="storage.max_file_size_mb"' in html and 'data-default="0"' in html
    assert 'data-field="storage.create_shares"' in html
    # Sin JavaScript, el botón restablece en el servidor y el aviso nombra el campo por su etiqueta
    html = client.post("/admin/settings/reset-field", data={"_csrf": token, "path": "storage.create_shares"},
                       follow_redirects=True).get_data(as_text=True)
    assert "«Crear carpetas compartidas si no existen» vuelve a tener su valor predeterminado." in html
    html = client.get("/admin/settings/system").get_data(as_text=True)
    assert "Tamaño máximo por archivo (MB)" in html and "storage.max_file_size_mb" in html


def test_location_with_a_disk_template_fixed_in_config(tmp_path, monkeypatch):
    """La plantilla del disco fijada en config.json no impide tener las carpetas personales en una ubicación: dentro
    de ella manda su propia plantilla (home_location_template), que se cambia en la web."""
    import json

    from storageweb import create_app
    from storageweb.core import backends, storage
    from tests.fakes import FakeS3
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "data_dir": "data", "session": {"cookie_secure": False}, "server": {"behind_proxy": False},
        "storage": {"home_template": "../homes/{username}",
                    "locations": [{"uid": L("s3"), "label": "s3", "type": "s3", "bucket": "b", "access_key": "a", "secret_key": "s"}]},
    }), encoding="utf-8")
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "s3", lambda loc: FakeS3())
    backends.clear_clients()
    try:
        app = create_app(str(path))
        with app.app_context():
            runtime().save(get_db(), {**runtime().current(get_db()), "default_locale": "es"}, "test")
        app.testing = True
        client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/settings/storage")
        page = client.get("/admin/settings/storage").get_data(as_text=True)
        assert 'name="home_location_template" value="homes/{username}"' in page and "home-for-disk" in page
        data = page_form(client, "/admin/settings/storage")
        data["home_location"] = [L("s3")]
        data["home_location_template"] = ["personales/{username}"]
        assert client.post("/admin/settings/storage", data=data).status_code == 302
        with app.app_context():
            cfg = settings()
            assert cfg["storage"]["home_location"] == L("s3") and storage.home_template_of(cfg) == "personales/{username}"
            assert cfg["storage"]["home_template"].endswith("{username}")      # la del disco, intacta
    finally:
        backends.clear_clients()
