"""Capas de configuración en la web: predeterminado < web < config.json < entorno, bloqueos y perfiles."""
from __future__ import annotations

import pytest

from storageweb.web.context import get_db, runtime, settings
from tests.helpers import S, L, page_form, signed_in, stored_settings
from tests.sso_helpers import ENTRAID, ENTRAID_KEY, entraid_auth, entraid_cfg, entraid_item


ENTRAID_ENV = "STORAGEWEB_AUTH__OIDC__PROVIDERS"
ENTRAID_VAR = f"{ENTRAID_ENV}__{ENTRAID.upper().replace('-', '_')}"   # el del Entra ID: su uid, «-» → «_»


@pytest.fixture
def locked_app(monkeypatch, tmp_path):
    """App con app_name y las carpetas fijados en config.json y la lista de proveedores OAuth2 / OIDC (un Entra ID) en
    una variable de entorno."""
    import json

    from storageweb import create_app

    monkeypatch.setenv(ENTRAID_ENV, json.dumps([entraid_item(tenant_id="t1", client_id="id-del-entorno")]))
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "data_dir": "data", "session": {"cookie_secure": False}, "server": {"behind_proxy": False},
        "app_name": "Del fichero",
        "storage": {"shares": [{"uid": S("fija"), "address": "fija", "label": "Fija", "path": str(tmp_path / "fija"), "users": ["*"]}]},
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
    # Los campos del Entra ID que da el entorno (la lista en JSON: cuenta campo a campo), desactivados; los demás, no
    assert f'<input disabled type="text" name="{ENTRAID_KEY}_client_id" value="id-del-entorno"' in html
    assert f'<input disabled type="text" name="{ENTRAID_KEY}_tenant_id" value="t1"' in html
    assert f'<input type="number" name="{ENTRAID_KEY}_secret_warn_days"' in html
    assert f"<code>{ENTRAID_VAR}__TENANT_ID</code>" in html       # arriba, qué variable fija cada uno
    html = client.get("/admin/settings/about").get_data(as_text=True)
    assert f"<code>{ENTRAID_VAR}__CLIENT_ID</code>" in html
    assert "Carpetas compartidas</a>" not in html          # las carpetas no son ajustes: se bloquea cada una
    html = client.get("/admin/?view=pending").get_data(as_text=True)      # un aviso informativo: en Pendientes
    assert "5 ajustes están bloqueados" in html          # app_name y cuatro campos del Entra ID


def test_saving_a_section_ignores_locked_fields(locked_app):
    client, _ = _admin(locked_app)
    assert client.post("/admin/settings/general", data=page_form(client, "/admin/settings/general")).status_code == 302
    data = page_form(client, "/admin/settings/appearance")
    data["branding_primary_color"] = ["custom"]
    data["branding_primary_custom"] = ["#112233"]
    assert client.post("/admin/settings/appearance", data=data).status_code == 302
    with locked_app.test_request_context():
        assert settings()["app_name"] == "Del fichero" and settings()["branding"]["primary_color"] == "#112233"
        assert "app_name" not in runtime().overrides(get_db())
    with locked_app.app_context():
        assert runtime().origins(get_db()) == {
            "app_name": "file", "branding.primary_color": "web",
            **{f"auth.oidc.providers.{ENTRAID}.{name}": "env" for name in ("label", "preset", "tenant_id", "client_id")}}


def test_locked_field_cannot_be_reset(locked_app):
    client, token = _admin(locked_app)
    html = client.post("/admin/settings/reset-field", data={"_csrf": token, "field": "app_name"},
                       follow_redirects=True).get_data(as_text=True)
    with locked_app.test_request_context():
        assert settings()["app_name"] == "Del fichero"
    assert "Del fichero" in html


def test_shares_from_config_are_read_only_and_others_can_be_added(locked_app, tmp_path):
    """Las carpetas de config.json se ven, de solo lectura, junto a las de la web (tabla shares), que se editan."""
    client, token = _admin(locked_app)
    html = client.get("/admin/access/shares").get_data(as_text=True)
    assert "Nueva carpeta compartida</a>" in html and "config.json</span>" in html
    html = client.get(f"/admin/access/shares/{S('fija')}").get_data(as_text=True)
    assert '<fieldset class="plain-fieldset" disabled>' in html and "está definida en config.json" in html
    resp = client.post(f"/admin/access/shares/{S('fija')}/delete", data={"_csrf": token}, follow_redirects=True)
    assert "no se puede cambiar desde la web" in resp.get_data(as_text=True)
    form = {"_csrf": token, "address": "web", "label": "De la web", "location_uid": "", "path": str(tmp_path / "web"),
            "entry_kind": ["all"], "entry_ref": ["*"], "entry_access_level": ["write"]}
    client.post("/admin/access/shares/new", data=form)
    with locked_app.test_request_context():
        shares = settings()["storage"]["shares"]
        assert [(s["address"], s["origin"]) for s in shares] == [("fija", "file"), ("web", "web")]
        assert [r["address"] for r in get_db().execute("SELECT address FROM shares")] == ["web"]
    resp = client.post("/admin/access/shares/new", data={**form, "address": "fija"}, follow_redirects=True)
    assert resp.status_code == 400 and "fija" in resp.get_data(as_text=True)          # el nombre ya es de config.json


def test_entraid_flows_refuse_locked_fields(locked_app):
    """Con su tenant y su cliente fijados fuera de la web, registrar no empieza (no podría guardar lo que obtenga);
    renovar el secreto, que no está fijado, no lo impide eso."""
    client, token = _admin(locked_app)
    html = client.post("/admin/settings/auth/entraid/register", data={"_csrf": token, "provider_uid": ENTRAID},
                       follow_redirects=True).get_data(as_text=True)
    assert f"lo fija la variable de entorno {ENTRAID_VAR}__" in html and 'id="device-flow"' not in html
    html = client.post("/admin/settings/auth/entraid/rotate", data={"_csrf": token, "provider_uid": ENTRAID},
                       follow_redirects=True).get_data(as_text=True)
    assert "lo fija la variable de entorno" not in html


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
        rows = {(r["profile"], r["field"]) for r in get_db().execute("SELECT profile, field FROM settings_values")}
        assert ("oficina", "app_name") in rows and ("default", "app_name") not in rows


def test_invalid_profile_name(write_config):
    from storageweb import create_app
    from storageweb.settings import ConfigError

    with pytest.raises(ConfigError, match="settings_profile"):
        create_app(str(write_config({"settings_profile": "con espacios"})))


def test_reset_button_carries_the_default_and_messages_use_labels(app, admin):
    client, token = admin
    data = page_form(client, "/admin/settings/files")
    data.pop("storage_create_shares", None)
    data["storage_create_shares"] = ["on"]
    data["uploads_max_file_size_mb"] = ["50"]
    client.post("/admin/settings/files", data=data)
    html = client.get("/admin/settings/files").get_data(as_text=True)
    # El JavaScript pone estos valores en el formulario sin guardar (se aplican con «Guardar»)
    assert 'value="storage.create_shares"' in html and 'data-default="false"' in html
    assert 'value="uploads.max_file_size_mb"' in html and 'data-default="0"' in html
    assert 'data-field="storage.create_shares"' in html
    # Sin JavaScript, el botón restablece en el servidor y el aviso nombra el campo por su etiqueta
    html = client.post("/admin/settings/reset-field", data={"_csrf": token, "field": "storage.create_shares"},
                       follow_redirects=True).get_data(as_text=True)
    assert "«Crear carpetas compartidas si no existen» vuelve a tener su valor predeterminado." in html
    html = client.get("/admin/settings/about").get_data(as_text=True)
    assert "Tamaño máximo por archivo (MB)" in html and "uploads.max_file_size_mb" in html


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
    backends.clear_cache()
    try:
        app = create_app(str(path))
        with app.app_context():
            runtime().save(get_db(), {**runtime().current(get_db()), "default_locale": "es"}, "test")
        app.testing = True
        client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/settings/homes")
        page = client.get("/admin/settings/homes").get_data(as_text=True)
        assert 'name="storage_home_location_template" value="homes/{username}"' in page and "homes-for-disk" in page
        data = page_form(client, "/admin/settings/homes")
        data["storage_home_location"] = [L("s3")]
        data["storage_home_location_template"] = ["personales/{username}"]
        assert client.post("/admin/settings/homes", data=data).status_code == 302
        with app.app_context():
            cfg = settings()
            assert cfg["storage"]["home_location"] == L("s3") and storage.home_template_of(cfg) == "personales/{username}"
            assert cfg["storage"]["home_template"].endswith("{username}")      # la del disco, intacta
    finally:
        backends.clear_cache()



def test_settings_pages_save_them(make_app):
    app = make_app({"auth": entraid_auth(**entraid_cfg())})     # un Entra ID: su pestaña tiene sus límites del secreto
    client, token = signed_in(app, "root", role="admin")
    assert 'name="uploads_keep_unused_hours"' in client.get("/admin/settings/maintenance?tab=keep").get_data(as_text=True)
    assert 'name="finder_max_seconds"' in client.get("/admin/settings/finder").get_data(as_text=True)
    client.post("/admin/settings/files", data={"_csrf": token, "uploads_max_file_size_mb": "0", "storage_hidden_patterns": "",
                                               "storage_live_seconds": "5", "storage_live_scan_seconds": "30"})
    client.post("/admin/settings/maintenance", data={"_csrf": token, "uploads_keep_unused_hours": "48",
                                                     "finder_gone_keep_hours": "12"})
    client.post("/admin/settings/finder", data={"_csrf": token, "finder_engine": "live", "finder_max_results": "500",
                                                "finder_max_seconds": "20", "finder_max_folders": "50000",
                                                "search_content": "on", "finder_content_max_mb": "10",
                                                "finder_hashes": "on", "finder_hash_min_mb": "1"})
    client.post("/admin/settings/quotas", data={"_csrf": token, "quotas_home_quota_mb": "0", "quotas_enforce": "on",
                                                "quota_refresh_minutes": "60", "quotas_warn_percent": "80"})
    client.post("/admin/settings/apps", data={"_csrf": token, "security_api_tokens_enabled": "on", "security_api_token_max_days": "0",
                                                 "security_api_token_unused_days": "0", "security_webdav_enabled": "on"})
    stored = stored_settings(app)
    assert stored["uploads"]["keep_unused_hours"] == 48 and stored["finder"]["max_seconds"] == 20
    assert stored["finder"]["gone_keep_hours"] == 12
    assert stored["finder"]["max_results"] == 500 and stored["quotas"]["warn_percent"] == 80
    assert stored["security"]["api_token_unused_days"] == 0
    page = client.get("/admin/settings/auth").get_data(as_text=True)
    assert 'name="security_password_min_length"' not in page and f'name="{ENTRAID_KEY}_secret_months"' in page
    assert 'name="security_password_min_length"' in client.get("/admin/settings/passwords").get_data(as_text=True)
