"""La ⓘ de cada ajuste (views/settings/field_info.py): qué hace, su valor y cómo fijarlo fuera de la web."""
import json

from tests.helpers import L, signed_in, update_settings, visible
from tests.sso_helpers import entraid_auth, entraid_cfg


def test_only_admins(app, logged):
    client, _csrf = logged
    assert client.get("/admin/settings/field-info?field=app_name").status_code in (302, 403)


def test_every_field_has_its_button(app, admin):
    client, _csrf = admin
    html = client.get("/admin/settings/general").get_data(as_text=True)
    assert 'data-field-info="app_name"' in html and "/admin/settings/field-info?field=app_name" in html


def test_card_of_a_field_changed_on_the_web(app, admin):
    client, _csrf = admin
    update_settings(app, app_name="Mi nube")
    answer = client.get("/admin/settings/field-info?field=app_name")
    assert answer.status_code == 200
    text = visible(answer.get_data(as_text=True))
    assert "Nombre de la aplicación" in text and "Mi nube" in text and "cambiado en la web" in text
    assert "StorageWeb" in text                                    # el de serie
    assert "STORAGEWEB_APP_NAME=&#39;Mi nube&#39;" in answer.get_data(as_text=True)
    assert "&#34;app_name&#34;: &#34;Mi nube&#34;" in answer.get_data(as_text=True)
    assert "Verlo en la referencia" in text


def test_secret_never_comes_back(app, admin):
    """La lista de proveedores OAuth2 / OIDC es un único campo: su ⓘ enseña cada proveedor con el secreto como
    ``enc:v1:…``, nunca el de verdad (un Entra ID ya no tiene una ⓘ por campo)."""
    client, _csrf = admin
    update_settings(app, auth=entraid_auth(**entraid_cfg(client_secret="muy-secreto")))
    html = client.get("/admin/settings/field-info?field=auth.oidc.providers").get_data(as_text=True)
    assert "muy-secreto" not in html and "&#34;client_secret&#34;: &#34;enc:v1:…&#34;" in html
    assert client.get("/admin/settings/field-info?field=auth.entraid.client_secret").status_code == 404


def test_unknown_path(app, admin):
    client, _csrf = admin
    assert client.get("/admin/settings/field-info?field=nada.de.nada").status_code == 404
    assert client.get("/admin/settings/field-info").status_code == 404


def test_locked_by_the_environment(monkeypatch, tmp_path):
    from storageweb import create_app

    monkeypatch.setenv("STORAGEWEB_PREVIEW__MAX_MB", "7")
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"data_dir": "data", "session": {"cookie_secure": False},
                                "server": {"behind_proxy": False}, "default_locale": "es"}), encoding="utf-8")
    app = create_app(str(path))
    app.testing = True
    client, _csrf = signed_in(app, "root", role="admin")
    html = client.get("/admin/settings/field-info?field=preview.max_mb").get_data(as_text=True)
    assert "Lo fija la variable de entorno STORAGEWEB_PREVIEW__MAX_MB" in visible(html)
    assert "STORAGEWEB_PREVIEW__MAX_MB=7" in html
    assert html.index('data-fi-tab="env"') < html.index('data-fi-tab="config"')      # primero, la que lo fija


def test_an_object_shows_its_keys_and_values(app, admin):
    """Qué se avisa (un objeto): cada aviso es una clave y los canales sus valores, por separado."""
    client, _csrf = admin
    update_settings(app, notifications={"events": {"admin_login": ["email"]}})
    html = client.get("/admin/settings/field-info?field=notifications.events").get_data(as_text=True)
    text = visible(html)
    assert "Claves" in text and "<code>admin_login</code>" in html and "<code>telegram</code>" in html
    assert html.count('class="is-now"') == 1                      # solo el que tiene su propio valor


def test_location_form_has_info_and_never_the_secret(app, admin):
    """Almacenamiento externo: la misma ⓘ en cada campo; una ubicación se fija entera y su contraseña nunca sale."""
    client, _csrf = admin
    html = client.get("/admin/locations/new?type=smb").get_data(as_text=True)
    assert 'data-field-info="storage.locations[].server"' in html and "/admin/locations/field-info?" in html
    answer = client.get("/admin/locations/field-info?type=smb&field=server")
    assert answer.status_code == 200
    text = answer.get_data(as_text=True)
    assert "storage.locations[].server" in text and "STORAGEWEB_STORAGE__LOCATIONS" in text
    update_settings(app, storage={"locations": [{"uid": L("nas"), "label": "nas", "type": "smb", "server": "nas.local", "share": "datos",
                                                 "username": "u", "password": "muy-secreto"}]})
    text = client.get(f"/admin/locations/field-info?type=smb&field=password&uid={L('nas')}").get_data(as_text=True)
    assert "muy-secreto" not in text and "enc:v1:…" in text and "nas.local" in text
    assert client.get("/admin/locations/field-info?type=nada&field=server").status_code == 404
    assert client.get("/admin/locations/field-info?type=smb&field=nada").status_code == 404


def test_no_secret_inside_another_field_nor_the_session_key(make_app):
    """Los secretos no salen tampoco dentro de un campo que no lo es (las opciones secretas de cada ubicación de
    ``storage.locations``), ni la clave que firma las cookies (``secret_key``: no se cifra, pero nunca se enseña)."""
    app = make_app({"secret_key": "clave-de-las-cookies-" + "x" * 32, "storage": {"locations": [
        {"uid": L("nas"), "label": "nas", "type": "smb", "server": "nas.local", "share": "datos", "username": "u",
         "password": "CLAVE-DEL-NAS"}]}})
    client, _csrf = signed_in(app, "root", role="admin")
    html = client.get("/admin/settings/field-info?field=storage.locations").get_data(as_text=True)
    assert "CLAVE-DEL-NAS" not in html and "nas.local" in html and "enc:v1:…" in html
    html = client.get("/admin/settings/field-info?field=secret_key").get_data(as_text=True)
    assert "clave-de-las-cookies" not in html and "nunca se enseña" in visible(html)


def test_every_variable_that_locks_it_and_a_dollar_in_compose(monkeypatch, tmp_path):
    """Si lo fijan el nombre corto de Docker y el largo, la ficha dice las dos (hay que quitar ambas); en el ejemplo de
    Docker Compose un «$» va doblado (si no, Compose lo toma por una variable)."""
    from storageweb import create_app
    from storageweb.settings import snippets

    monkeypatch.setenv("STORAGEWEB_PUBLIC_URL", "https://uno.example.com")
    monkeypatch.setenv("STORAGEWEB_NETWORK__PUBLIC_URL", "https://dos.example.com")
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"data_dir": "data", "session": {"cookie_secure": False},
                                "server": {"behind_proxy": False}, "default_locale": "es"}), encoding="utf-8")
    app = create_app(str(path))
    app.testing = True
    client, _csrf = signed_in(app, "root", role="admin")
    text = visible(client.get("/admin/settings/field-info?field=network.public_url").get_data(as_text=True))
    assert "STORAGEWEB_NETWORK__PUBLIC_URL, STORAGEWEB_PUBLIC_URL" in text and "quítalas todas" in text
    assert snippets.compose("app_name", "Portal $EQUIPO").endswith("'Portal $$EQUIPO'")
