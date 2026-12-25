"""Un formulario que no se guarda, igual en todas partes: 400, la misma página con lo escrito y, arriba, el aviso común
(``form_error`` de _ui.html) con el campo al que apunta (``data-form-error``, su ``name``); nunca un aviso emergente."""
from __future__ import annotations

import re

import pytest

from storageweb.core import groups as group_core
from storageweb.web.context import get_db
from tests.helpers import G, L, S, U, add_user, signed_in, visible
from tests.helpers import store_settings as put_settings


def _error(response) -> tuple[str, str]:
    """(campo, mensaje) del aviso de la página; que además sea el único."""
    assert response.status_code == 400
    html = visible(response.get_data(as_text=True))
    found = re.findall(r'<div class="flash flash-error form-error" role="alert"([^>]*)>([^<]*)</div>', html)
    assert len(found) == 1, found
    assert "toast-error" not in html
    field = re.search(r'data-form-error="([^"]*)"', found[0][0])
    return field.group(1) if field else "", found[0][1]


@pytest.mark.parametrize(("data", "field"), [
    ({"username": "ana maría"}, "username"),
    ({"username": "nueva", "password": "corta", "repeat_password": "corta"}, "password"),
    ({"username": "nueva", "password": "Una-Clave-Larga-2026", "repeat_password": "Otra-2026"}, "repeat_password"),
    ({"username": "nueva", "password": "Una-Clave-Larga-2026", "home_path": r"\\nas\x"}, "home_path"),
])
def test_new_user(admin, data, field):
    client, token = admin
    response = client.post("/admin/users/new", data={"_csrf": token, "source": "local", "role": "user",
                                                     "display_name": "Lo escrito", **data})
    assert _error(response)[0] == field
    assert "Lo escrito" in response.get_data(as_text=True)


def test_edit_user_keeps_what_was_written_and_where_to_return(app, admin):
    client, token = admin
    user = add_user(app, "ana")
    url = f"/admin/users/{U(user)}"
    data = {"_csrf": token, "role": "user", "display_name": "Lo escrito", "home_path": r"\\nas\x",
            "next": "/admin/users/panel?tab=folder"}
    response = client.post(url, data=data)
    field, message = _error(response)
    assert field == "home_path" and message.startswith("No se guardaron los cambios: ")
    html = response.get_data(as_text=True)
    assert "Lo escrito" in html and 'name="next" value="/admin/users/panel?tab=folder"' in html
    response = client.post(url, data={**data, "home_path": ""})
    assert response.location.endswith("/admin/users/panel?tab=folder")


def test_password_of_another_account(app, admin):
    client, token = admin
    url = f"/admin/users/{U(add_user(app, 'ana'))}/password"
    data = {"_csrf": token, "password": "Una-Clave-Larga-2026", "repeat_password": "Otra-2026"}
    assert _error(client.post(url, data=data))[0] == "repeat_password"
    # El modal (JSON) lleva el texto
    response = client.post(url, data=data, headers={"Accept": "application/json"})
    assert response.status_code == 400 and response.get_json() == {"error": "Las contraseñas nuevas no coinciden."}


def test_groups(app, admin):
    client, token = admin
    with app.app_context():
        uid = G(group_core.create_group(get_db(), label="Obras"))
        group_core.create_group(get_db(), label="Ventas")
    assert _error(client.post("/admin/groups/new", data={"_csrf": token, "label": ""}))[0] == "label"
    response = client.post("/admin/groups/new", data={"_csrf": token, "label": "Otro", "member_names": "nadie"})
    assert _error(response)[0] == "member_names"
    response = client.post(f"/admin/groups/{uid}", data={"_csrf": token, "label": "", "description": "Lo escrito",
                                                         "next": "/admin/groups/panel"})
    assert _error(response)[0] == "label"
    html = response.get_data(as_text=True)
    assert "Lo escrito" in html and 'name="next" value="/admin/groups/panel"' in html
    response = client.post(f"/admin/groups/{uid}", data={"_csrf": token, "label": "Obras", "home_quota_mb": "mucho"})
    assert _error(response)[0] == "home_quota_mb"


def test_roles(admin):
    client, token = admin
    assert _error(client.post("/admin/access/roles/new", data={"_csrf": token, "label": ""}))[0] == "label"


def test_folder_location_and_credential(make_app, tmp_path):
    app = make_app({"storage": {"locations": [{"uid": L("nas"), "label": "NAS", "type": "smb", "host": "nas",
                                               "share": "datos"}],
                                "shares": [{"uid": S("docs"), "address": "docs", "label": "Docs",
                                            "path": str(tmp_path)}]}})
    client, token = signed_in(app, "root", role="admin")
    # Una carpeta sin ruta y con una cuota que no es un número: lo que se lee es el nombre del campo, no el del ajuste
    url = f"/admin/access/shares/{S('docs')}"
    field, message = _error(client.post(url, data={"_csrf": token, "label": "Docs", "address": "docs", "path": ""}))
    assert field == "path" and "storage." not in message
    field, message = _error(client.post(url, data={"_csrf": token, "label": "Docs", "address": "docs",
                                                   "path": str(tmp_path), "quota_mb": "mucho"}))
    assert field == "quota_mb" and "storage." not in message
    # Una ubicación con un puerto que no vale: ni «Ubicación 'NAS'» (ya se está en ella) ni el nombre técnico
    field, message = _error(client.post(f"/admin/locations/{L('nas')}", data={
        "_csrf": token, "label": "NAS", "host": "nas", "share": "datos", "port": "99999"}))
    assert field == "port" and "«port»" not in message and "port " not in message and "NAS" not in message
    # Una credencial sin contraseña
    field, message = _error(client.post("/admin/credentials/new", data={
        "_csrf": token, "kind": "password", "label": "La del NAS", "username": "", "password": ""}))
    assert field == "username" and "La del NAS" not in message


def test_my_password_comes_back_to_its_form(logged):
    client, token = logged
    response = client.post("/profile/password", data={"_csrf": token, "current_password": "no es", "new_password": "x",
                                                      "repeat_password": "x"}, follow_redirects=True)
    html = visible(response.get_data(as_text=True))
    assert '<details class="profile-more" open>' in html
    assert 'data-form-error="current_password"' in html and "toast-error" not in html
    # Solo una vez
    assert "data-form-error" not in client.get("/profile/security").get_data(as_text=True)


def test_the_band_of_a_page_says_what_there_is_and_not_what_was_written(app, admin):
    """Con un error, los campos llevan lo escrito y la banda de arriba, lo guardado."""
    client, token = admin
    with app.app_context():
        put_settings(app, {"network": {"public_url": "https://buena.example.com"}})
    before = client.get("/admin/settings/network").get_data(as_text=True)
    band = re.search(r'<span class="status-bar-text">.*?<svg', before, re.S).group(0)
    response = client.post("/admin/settings/network", data={"_csrf": token, "network_public_url": "ftp://mala"})
    assert response.status_code == 400
    after = response.get_data(as_text=True)
    assert band in after and "ftp://mala" in after
    # Y las que leen los ajustes directamente en la plantilla
    text = "Visor encendido · textos de hasta 2 MB"
    assert text in client.get("/admin/settings/preview").get_data(as_text=True)
    response = client.post("/admin/settings/preview", data={"_csrf": token, "preview_enabled": "1", "preview_max_mb": "99"})
    assert response.status_code == 400 and text in response.get_data(as_text=True)
