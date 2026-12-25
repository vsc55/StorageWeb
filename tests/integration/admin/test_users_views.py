"""Administración de usuarios: vistas Lista (A) y Paneles (B) y acciones en bloque."""
import pytest

from storageweb.core import groups as gc
from storageweb.web.context import get_db
from tests.helpers import S, add_user, login, visible, U, G, get_user, audit_actions, last_audit, update_settings
from tests.sso_helpers import ENTRAID_KEY, entraid_auth


@pytest.fixture
def app(make_app, tmp_path):
    return make_app({"storage": {"create_shares": True, "shares": [
        {"uid": S("software"), "address": "software", "label": "Software", "path": str(tmp_path / "sw"), "users": [], "groups": []},
        {"uid": S("publico"), "address": "publico", "label": "Público", "path": str(tmp_path / "pub"), "users": ["*"]}]}})


def _group(app, name, label):
    """Un grupo local (``name`` queda solo para leer mejor las pruebas: los grupos se nombran por su uid)."""
    with app.app_context():
        return gc.create_group(get_db(), label=label)


def _join(app, uid, *gids):
    with app.app_context():
        gc.set_manual_groups(get_db(), uid, [G(g) for g in gids])


@pytest.mark.parametrize("url", ["/admin/users/", "/admin/users/panel"])
def test_admin_only(logged, url):
    client, _ = logged
    assert client.get(url).status_code == 403


def test_index_remembers_last_view(admin):
    client, _ = admin
    assert client.get("/admin/users/").location.endswith("/admin/users/list")
    client.get("/admin/users/panel")
    assert client.get("/admin/users/").location.endswith("/admin/users/panel")


# --------------------------------------------------------------------------- A: lista

def test_list_filters_and_counts(app, admin):
    client, _ = admin
    group_id = _group(app, "it", "Sistemas")
    ana = add_user(app, "ana")
    _join(app, ana, group_id)
    update_settings(app, auth=entraid_auth())          # un Entra ID dado de alta (apagado): el origen de eva
    add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY)
    add_user(app, "baja", enabled=False)

    html = client.get("/admin/users/list").get_data(as_text=True)
    assert "4 usuarios · 3 activos · 1 desactivados" in html and '<span class="group-tag" title="Sistemas">Sistemas</span>' in html
    assert "Administradores" in html                                  # root, por rol

    def names(query):
        page = visible(client.get(f"/admin/users/list?{query}").get_data(as_text=True))
        return {n for n in ("ana", "eva@x.com", "baja", "root") if f'aria-label="Seleccionar {n}"' in page}
    assert names(f"source={ENTRAID_KEY}") == {"eva@x.com"}
    assert names("role=admin") == {"root"}
    assert names(f"group_uid={G(group_id)}") == {"ana"}
    assert names("enabled=0") == {"baja"}


def test_list_pagination(app, admin):
    client, _ = admin
    for i in range(30):
        add_user(app, f"u{i:02d}")
    html = client.get("/admin/users/list").get_data(as_text=True)
    assert "1–25 de 31" in html and "page=2" in html
    html = client.get("/admin/users/list?page=2").get_data(as_text=True)
    assert "26–31 de 31" in html and ">u29<" in html


def test_bulk_actions(app, admin):
    client, token = admin
    group_id = _group(app, "it", "Sistemas")
    a, b = add_user(app, "ana"), add_user(app, "beto")
    me = get_user(app, "root")["id"]

    client.post("/admin/users/bulk", data={"_csrf": token, "action": "disable", "user_uids": [U(a), U(b), U(me)]})
    assert not get_user(app, "ana")["enabled"] and not get_user(app, "beto")["enabled"]
    assert get_user(app, "root")["enabled"]                              # no se desactiva a sí mismo
    html = client.get("/admin/users/list").get_data(as_text=True)
    assert "No puedes desactivar tu propia cuenta" in html

    client.post("/admin/users/bulk", data={"_csrf": token, "action": "enable", "user_uids": [U(a), U(b)]})
    client.post("/admin/users/bulk", data={"_csrf": token, "action": "role:admin", "user_uids": [U(a)]})
    assert get_user(app, "ana")["role"] == "admin"
    client.post("/admin/users/bulk", data={"_csrf": token, "action": "add_group", "group_uid": G(group_id), "user_uids": [U(a), U(b)]})
    assert G(group_id) in get_user(app, "beto")["effective_groups"]
    resp = client.post("/admin/users/bulk", data={"_csrf": token, "action": "add_group", "user_uids": [U(a)],
                                                  "next": "/admin/users/list?enabled=1"})
    assert resp.location == "/admin/users/list?enabled=1"
    actions = audit_actions(app, 20)
    assert {"user_disabled", "user_enabled", "user_updated", "group_member_added"} <= set(actions)


# --------------------------------------------------------------------------- A: ficha

def test_record_shows_effective_access_and_activity(app, admin):
    client, token = admin
    group_id = _group(app, "it", "Sistemas")
    client.post("/admin/access/shares/matrix", data={"_csrf": token, f"access_{G(group_id)}_{S('software')}": "write"})
    ana = add_user(app, "ana")
    login(app.test_client(), "ana")
    _join(app, ana, group_id)
    html = client.get(f"/admin/users/{U(ana)}").get_data(as_text=True)
    assert "Acceso efectivo" in html and "grupo Sistemas" in html and "abierta a todos los usuarios" in html
    assert "Actividad" in html and "</strong> entró</span>" in html
    assert "<code>login</code>" not in html                                     # la frase, no el código
    client.post(f"/admin/users/{U(ana)}/status", data={"_csrf": token, "enabled": "0"})
    html = client.get(f"/admin/users/{U(ana)}").get_data(as_text=True)
    assert "no ve ninguna carpeta" in html


# --------------------------------------------------------------------------- B: paneles

def test_panel_tabs_and_edit_returns_to_panel(app, admin):
    client, token = admin
    ana = add_user(app, "ana", display_name="Ana López")
    html = client.get(f"/admin/users/panel?user_uid={U(ana)}").get_data(as_text=True)
    assert 'id="record-title">Ana López</h2>' in html and 'name="display_name"' in html
    assert all(text in html for text in ("Añadir a un grupo", "Mi carpeta", "auditoría"))
    assert f'name="next" value="/admin/users/panel?user_uid={U(ana)}"' in html          # guardar vuelve a Paneles
    resp = client.post(f"/admin/users/{U(ana)}", data={
        "_csrf": token, "display_name": "Ana L.", "email": "", "role": "user", "home_path": "", "enabled": "on",
        "next": f"/admin/users/panel?user_uid={U(ana)}&tab=profile"})
    assert resp.location.endswith(f"/admin/users/panel?user_uid={U(ana)}&tab=profile")
    assert get_user(app, "ana")["display_name"] == "Ana L."


def test_the_record_is_the_same_in_its_page_and_in_panels(app, admin):
    """Una persona y un grupo tienen una sola ficha: las mismas pestañas, con los mismos nombres y en el mismo orden, en
    su página y en Paneles; su página lleva además la lista de todos a la izquierda, con el abierto marcado."""
    import re

    client, _ = admin
    ana, group_id = add_user(app, "ana"), _group(app, "it", "Sistemas")
    tabs = lambda html: re.findall(r'data-tab-key="(\w+)">\s*<legend>([^<]+)</legend>', html)   # noqa: E731
    for page, panel, wanted in (
            (f"/admin/users/{U(ana)}", f"/admin/users/panel?user_uid={U(ana)}",
             ["Perfil", "Grupos", "Carpeta personal", "Seguridad", "Favoritos", "Acceso efectivo", "Actividad"]),
            (f"/admin/groups/{G(group_id)}", f"/admin/groups/panel?group_uid={G(group_id)}",
             ["Miembros", "Carpetas compartidas", "Propiedades", "Rol", "Cuota"])):
        own, in_panels = (client.get(url).get_data(as_text=True) for url in (page, panel))
        assert [label for _key, label in tabs(own)] == wanted and tabs(own) == tabs(in_panels)
        side = own[own.index('class="record-page side-tabs"'):own.index('class="record-main side-main"')]
        assert re.findall(r'<a class="tab is-sub is-active" href="([^"]+)"', side) == [page]
        assert 'class="master-detail"' not in own and 'class="record-page' not in in_panels


def test_the_side_list_does_not_grow_with_the_users():
    from storageweb.web.forms import around

    rows = [{"id": i} for i in range(500)]
    assert around(rows[:80], rows[3]) == rows[:80]                          # caben todos
    for at in (0, 250, 499):
        shown = around(rows, rows[at], 100)
        assert len(shown) == 100 and rows[at] in shown


def test_cards_view_removed(admin):
    client, _ = admin
    assert client.get("/admin/users/cards").status_code == 404


def test_rail_link_goes_to_last_view(app, admin):
    client, _ = admin
    html = client.get("/admin/users/list").get_data(as_text=True)
    assert 'href="/admin/users/"' in html


def test_public_ids_in_addresses_and_forms(app, admin):
    """Usuarios y grupos se nombran por su identificador público (UUID) en las direcciones y los formularios: el
    número interno no sirve y no aparece en la página."""
    import re
    from html.parser import HTMLParser

    client, token = admin
    ana = add_user(app, "ana")
    with app.app_context():
        from storageweb.core import groups as gc
        from storageweb.web.context import get_db
        group_id = gc.create_group(get_db(), label="Finanzas")
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", U(ana))
    assert client.get(f"/admin/users/{ana}").status_code == 404              # el número interno no vale
    assert client.get(f"/admin/groups/{group_id}").status_code == 404
    assert client.get(f"/admin/users/{U(ana)}").status_code == 200

    class Fields(HTMLParser):                                                # lo que enviaría el navegador
        def __init__(self):
            super().__init__()
            self.found = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag in ("input", "select", "option"):
                self.found.append((tag, attrs.get("name"), attrs.get("value")))

    reader = Fields()
    reader.feed(client.get("/admin/users/list").get_data(as_text=True))
    assert ("input", "user_uids", U(ana)) in reader.found
    assert ("select", "group_uid", None) in reader.found and ("option", None, G(group_id)) in reader.found
    reader = Fields()
    reader.feed(client.get(f"/admin/users/{U(ana)}").get_data(as_text=True))
    assert ("select", "group_uid", None) in reader.found and ("option", None, G(group_id)) in reader.found
    client.post(f"/admin/users/{U(ana)}/groups", data={"_csrf": token, "group_uid": G(group_id)})
    assert "Finanzas" in client.get(f"/admin/users/{U(ana)}").get_data(as_text=True)


def test_entraid_accounts_can_be_disabled_but_not_your_own(make_app):
    """Una cuenta de Entra ID se desactiva como cualquier otra; la propia no (el botón se ve, desactivado, con el
    motivo, y guardar la ficha la deja activa)."""
    from storageweb.db.repositories import users as user_repo
    from storageweb.web.context import get_db
    from tests.helpers import add_user, get_csrf, login
    from tests.sso_helpers import entraid_cfg

    app = make_app({"auth": entraid_auth(**entraid_cfg())})
    add_user(app, "root", role="admin")
    with app.app_context():
        user_repo.create(get_db(), username="ana@contoso.com", source=ENTRAID_KEY, role="user", password_hash=None)
        ana = user_repo.get_by_username(get_db(), "ana@contoso.com")
        root = user_repo.get_by_username(get_db(), "root")
    client = app.test_client()
    login(client, "root")
    csrf = get_csrf(client, "/admin/users/list")
    client.post(f"/admin/users/{ana['uid']}/status", data={"_csrf": csrf, "enabled": "0"})
    with app.app_context():
        assert not user_repo.get_by_username(get_db(), "ana@contoso.com")["enabled"]
    own = client.get(f"/admin/users/{root['uid']}").get_data(as_text=True)
    assert "No puedes desactivar ni borrar tu propia cuenta" in own and f"/admin/users/{root['uid']}/status" not in own
    assert 'type="button" disabled title="No puedes desactivar tu propia cuenta."' in own
    form = {"_csrf": csrf, "role": "admin", "enabled": "on", "display_name": "", "email": ""}
    client.post(f"/admin/users/{root['uid']}", data=form)
    with app.app_context():
        assert user_repo.get_by_username(get_db(), "root")["enabled"]


def test_change_password_in_a_modal(app, admin):
    """El formulario solo (?fragment=form) para el modal de admin/password-modal.js, y respuestas JSON: el error para
    enseñarlo dentro y el aviso al acertar (sin flash: ya lo enseña el modal)."""
    client, token = admin
    luis = add_user(app, "luis")
    url = f"/admin/users/{U(luis)}/password"
    fragment = client.get(url + "?fragment=form").get_data(as_text=True)
    assert fragment.lstrip().startswith(("{#", "<form")) and "<html" not in fragment
    assert "password-modal-form" in fragment and "js-password-error" in fragment and "data-close" in fragment
    page = client.get(url).get_data(as_text=True)
    assert "<html" in page and 'class="card form-grid"' in page                  # sin JavaScript, la página
    assert "data-password-modal" in client.get("/admin/users/list").get_data(as_text=True)
    json_headers = {"Accept": "application/json", "X-CSRF-Token": token}
    resp = client.post(url, data={"password": "Una-Clave-Larga-2026", "repeat_password": "otra"},
                       headers=json_headers)
    assert resp.status_code == 400 and "no coinciden" in resp.get_json()["error"]
    resp = client.post(url, data={"password": "Una-Clave-Larga-2026", "repeat_password": "Una-Clave-Larga-2026"},
                       headers=json_headers)
    assert resp.status_code == 200 and "luis" in resp.get_json()["message"]
    assert last_audit(app, "password_reset_by_admin")["target"] == "luis"
    assert login(app.test_client(), "luis", "Una-Clave-Larga-2026").status_code == 302
