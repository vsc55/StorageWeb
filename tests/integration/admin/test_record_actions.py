"""Eliminar, crear y cancelar en la administración: *Eliminar* va en su zona, al final de donde se configura, nunca en la
cabecera; un alta acaba en crear y *Cancelar*; desactivar a alguien pregunta en naranja y sin decir «con Local»."""
from __future__ import annotations

import re

from tests.helpers import L, S, U, add_user, signed_in, visible
from tests.sso_helpers import ENTRAID, ENTRAID_KEY, entraid_item

CREDENTIAL = "0f1b7c4a-3a52-4d0e-9c1e-5b7d2f6a8e10"


def _app(make_app, tmp_path):
    (tmp_path / "proyectos").mkdir()
    return make_app({"security": {"credentials": [{"uid": CREDENTIAL, "kind": "password", "label": "Copias", "username": "u",
                                                   "password": "CLAVE"}]},
                     "storage": {"shares": [{"uid": S("proyectos"), "address": "proyectos", "label": "Proyectos",
                                             "path": str(tmp_path / "proyectos")}],
                                 "locations": [{"uid": L("nas"), "label": "NAS", "type": "smb", "host": "nas", "share": "files",
                                                "username": "u", "password": "CLAVE"}]},
                     "auth": {"oidc": {"providers": [entraid_item()]}}})


def _tab(html: str, start: str, end: str = "</fieldset>\n") -> str:
    return html[html.index(start):].split(end, 1)[0]


def test_delete_is_at_the_end_of_the_settings_never_in_the_head(make_app, tmp_path):
    app = _app(make_app, tmp_path)
    client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/")
    for url, target in ((f"/admin/access/shares/{S('proyectos')}", f"/admin/access/shares/{S('proyectos')}/delete"),
                        (f"/admin/credentials/{CREDENTIAL}", f"/admin/credentials/{CREDENTIAL}/delete"),
                        (f"/admin/locations/{L('nas')}", f"/admin/locations/{L('nas')}/delete")):
        html = client.get(url).get_data(as_text=True)
        head = html[html.index('class="card record-head"'):html.index("js-tabs record-tabs")]
        assert "Eliminar" not in head and "btn-danger" not in head, url
        zone = _tab(html, 'class="danger-zone"', "</section>")
        assert html.count('class="danger-zone"') == 1 and target in zone and "data-confirm=" in zone, url
    # Un proveedor: en Avanzado, con cuántas cuentas lo impiden
    add_user(app, "ana@contoso.com", source=ENTRAID_KEY, password=None)
    html = visible(client.get("/admin/settings/auth").get_data(as_text=True))
    head = _tab(html, f'id="p-{ENTRAID_KEY}"', "</section>")
    assert "Eliminar" not in head and f'name="{ENTRAID_KEY}_enabled"' in head
    zone = html[:html.index(f'form="oidc-remove-{ENTRAID}"')]
    assert zone.rindex('class="danger-zone"') > zone.rindex(">Avanzado</legend>") and "Ahora tiene 1 cuenta." in zone
    assert re.search(rf'form="oidc-remove-{ENTRAID}" disabled>', html)      # como en las demás fichas: con cuentas, apagado


def test_a_used_location_says_why_it_cannot_be_deleted(make_app, tmp_path):
    app = make_app({"storage": {"locations": [{"uid": L("nas"), "label": "NAS", "type": "smb", "host": "nas", "share": "files",
                                               "username": "u", "password": "CLAVE"}],
                                "shares": [{"uid": S("fotos"), "address": "fotos", "label": "Fotos", "location_uid": L("nas"),
                                            "path": "fotos"}]}})
    client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/")
    zone = _tab(client.get(f"/admin/locations/{L('nas')}").get_data(as_text=True), 'class="danger-zone"', "</section>")
    assert "No se puede eliminar mientras la use alguna carpeta." in zone and re.search(r"<button[^>]* disabled>", zone)


def test_creating_ends_in_create_and_cancel(admin):
    client, _ = admin
    for url, create, back in (("/admin/users/new", "Crear usuario", "/admin/users"), ("/admin/groups/new", "Crear grupo", "/admin/groups"),
                              ("/admin/access/roles/new", "Crear rol", "/admin/access/roles"),
                              ("/admin/credentials/new", "Crear la credencial", "/admin/credentials")):
        html = visible(client.get(url).get_data(as_text=True))
        actions = _tab(html, 'class="form-actions', "</div>")
        assert create in actions and actions.index(create) < actions.index("Cancelar"), url
        assert re.search(r'<a class="btn" href="' + back + r'/?">Cancelar</a>', actions), url


def test_disabling_someone_asks_according_to_how_they_sign_in(make_app, tmp_path):
    app = _app(make_app, tmp_path)
    client, _ = signed_in(app, "root", role="admin", csrf_url="/admin/")
    local, sso = add_user(app, "luis"), add_user(app, "ana@contoso.com", source=ENTRAID_KEY, password=None)
    page = client.get(f"/admin/users/{U(local)}").get_data(as_text=True)
    assert "ni siquiera con" not in page and "hasta que se vuelva a activar" in page
    assert "hasta que se vuelva a activar" not in client.get(f"/admin/users/{U(sso)}").get_data(as_text=True)
    assert re.search(r'<button class="btn btn-small btn-warn"[^>]*>.{0,120}Desactivar', page)
