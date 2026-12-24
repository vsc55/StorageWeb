"""Los proveedores de las listas (OIDC, Entra ID, SAML) fijados campo a campo, por su uid, en el entorno (Docker) o
en config.json (settings/items.py): lo fijado sale bloqueado, con su candado, y no se guarda desde la web (un secreto
del entorno nunca acaba en la base de datos); lo demás del proveedor y los otros proveedores se siguen editando."""
from __future__ import annotations

from tests.helpers import P, settings_form, signed_in, stored_settings
from tests.sso_helpers import ENTRAID, ENTRAID_KEY, entraid_item

URL = "/admin/settings/auth"
KEYCLOAK = P("mi-keycloak")                     # uno que solo está en el entorno


def _var(uid: str) -> str:
    """Cómo nombra el entorno a un proveedor: su uid en mayúsculas, cada «-» escrito «_»."""
    return "STORAGEWEB_AUTH__OIDC__PROVIDERS__" + uid.upper().replace("-", "_")


ENTRAID_VAR, KEYCLOAK_VAR = _var(ENTRAID), _var(KEYCLOAK)
ENV = {f"{ENTRAID_VAR}__CLIENT_SECRET": "secreto-del-entorno",
       f"{ENTRAID_VAR}__TENANT_ID": "tenant-env",
       # uno que solo está en el entorno: se crea con lo que dice
       f"{KEYCLOAK_VAR}__PRESET": "keycloak",
       f"{KEYCLOAK_VAR}__LABEL": "Keycloak de Docker",
       f"{KEYCLOAK_VAR}__ISSUER": "https://sso.example.com/realms/x"}


def _app(make_app, monkeypatch):
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    app = make_app({"auth": {"oidc": {"providers": [entraid_item(client_id="cliente-web")]}}})
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    return app, client, token


def test_fixed_fields_are_locked_one_by_one(make_app, monkeypatch):
    app, client, token = _app(make_app, monkeypatch)
    runtime = app.extensions["storageweb.runtime"]
    assert runtime.lock_of(f"auth.oidc.providers.{ENTRAID}.client_secret") == "env"
    assert runtime.lock_of(f"auth.oidc.providers.{ENTRAID}.client_id") is None             # ese, de la web
    assert runtime.lock_of(f"auth.oidc.providers.{KEYCLOAK}.issuer") == "env"
    html = client.get(URL).get_data(as_text=True)
    assert f'name="{ENTRAID_KEY}_tenant_id" value="tenant-env"' in html
    assert f'disabled type="text" name="{ENTRAID_KEY}_tenant_id"' in html                 # bloqueado
    assert f'type="text" name="{ENTRAID_KEY}_client_id" value="cliente-web"' in html       # editable
    assert f"{ENTRAID_VAR}__TENANT_ID" in html                 # su candado lo dice
    assert "Keycloak de Docker" in html
    # Con algo fijado, no se quita desde la web (ni con su formulario)
    assert f'form="oidc-remove-{ENTRAID}"' not in html
    resp = client.post(f"{URL}/oidc/{ENTRAID}/remove", data={"_csrf": token}, headers={"Accept": "application/json"})
    assert resp.get_json()["ok"] is False


def test_saving_keeps_what_is_fixed_out_of_the_database(make_app, monkeypatch):
    app, client, token = _app(make_app, monkeypatch)
    data = settings_form(client, "auth")
    data.update({f"{ENTRAID_KEY}_client_id": "cliente-nuevo", f"{ENTRAID_KEY}_button_label": "Entrar con la empresa"})
    assert client.post(URL, data=data).status_code == 302
    stored = {i["uid"]: i for i in stored_settings(app)["auth"]["oidc"]["providers"]}
    assert stored[ENTRAID]["client_id"] == "cliente-nuevo"
    assert stored[ENTRAID]["button_label"] == "Entrar con la empresa"
    assert "client_secret" not in stored[ENTRAID] and "tenant_id" not in stored[ENTRAID]   # los del entorno, no
    assert "issuer" not in stored.get(KEYCLOAK, {})
    with app.test_request_context():
        from storageweb.web.context import settings
        effective = {i["uid"]: i for i in settings()["auth"]["oidc"]["providers"]}
    assert effective[ENTRAID]["client_secret"] == "secreto-del-entorno"
    assert effective[ENTRAID]["tenant_id"] == "tenant-env" and effective[ENTRAID]["client_id"] == "cliente-nuevo"


def test_programmatic_changes_cannot_touch_fixed_fields(make_app, monkeypatch):
    """Un cambio hecho por código (registrar la aplicación, renovar el secreto…) a un campo fijado es un error."""
    from storageweb.settings.errors import ConfigError
    from storageweb.web.context import runtime as runtime_of, get_db, settings
    from storageweb.settings import runtime_view
    import pytest
    app, _client, _token = _app(make_app, monkeypatch)
    with app.test_request_context():
        view = runtime_view(settings())
        for item in view["auth"]["oidc"]["providers"]:
            if item["uid"] == ENTRAID:
                item["client_secret"] = "otro"
        with pytest.raises(ConfigError):
            runtime_of().save(get_db(), view, "root", strict=True, base=runtime_view(settings()))


def test_field_info_of_a_provider_field(make_app, monkeypatch):
    """La ⓘ de cada campo de un proveedor: qué es, su valor y el de serie, y cómo fijarlo con la variable de ese
    proveedor; un secreto nunca vuelve; uno que no existe, 404."""
    import html as html_lib
    app, client, _token = _app(make_app, monkeypatch)
    page = client.get(URL).get_data(as_text=True)
    assert f'data-field-info="auth.oidc.providers.{ENTRAID}.secret_months"' in page
    assert 'data-field-info="auth.saml.providers' not in page            # (no hay SAML en esta prueba)
    info = lambda field: client.get("/admin/settings/field-info", query_string={"field": field})  # noqa: E731
    found = html_lib.unescape(info(f"auth.oidc.providers.{ENTRAID}.secret_months").get_data(as_text=True))
    assert f"{ENTRAID_VAR}__SECRET_MONTHS" in found
    assert '"providers": [' in found and f'"uid": "{ENTRAID}"' in found and "meses" in found
    secret = html_lib.unescape(info(f"auth.oidc.providers.{ENTRAID}.client_secret").get_data(as_text=True))
    assert "secreto-del-entorno" not in secret and "enc:v1:" in secret
    assert f"{ENTRAID_VAR}__CLIENT_SECRET" in secret           # de dónde sale ahora
    dashed = html_lib.unescape(info(f"auth.oidc.providers.{KEYCLOAK}.issuer").get_data(as_text=True))
    assert f"{KEYCLOAK_VAR}__ISSUER" in dashed               # el guion, «_»
    assert info("auth.oidc.providers.no-existe.label").status_code == 404
    assert info(f"auth.oidc.providers.{ENTRAID}.no_es_un_campo").status_code == 404
