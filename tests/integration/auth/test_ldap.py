"""Entrar con un directorio LDAP o Active Directory (providers/ldap) contra uno simulado (tests/ldap_fake.py: ldap3 en
modo MOCK_SYNC): la cuenta, sus grupos y su rol; los rechazos; su pestaña, darlo de alta, probar la conexión y quitarlo;
Probar una cuenta y Diagnóstico; importar personas y la revisión periódica."""
import pytest

pytest.importorskip("ldap3")

from storageweb import providers
from storageweb.core.accounts import directory
from storageweb.web.context import get_db
from tests import ldap_fake
from tests.helpers import P, add_user, last_audit, last_detail, login, signed_in, stored_settings, visible
from tests.sso_helpers import ENTRAID_KEY, entraid_auth

UID = P("ldap")
KEY = f"ldap-{UID}"
URL = "/admin/settings/auth"
JSON = {"Accept": "application/json"}


@pytest.fixture
def fake(monkeypatch):
    return ldap_fake.directory(monkeypatch)


@pytest.fixture
def ldap_app(make_app, fake):
    def _make(**values):
        return make_app({"auth": {"ldap": {"providers": [ldap_fake.item(UID, **values)]}}})
    return _make


@pytest.fixture(autouse=True)
def _forget():
    yield
    providers.sync({"auth": {"ldap": {"providers": []}, "oidc": {"providers": []}, "saml": {"providers": []}}})


def _user(app, username):
    with app.app_context():
        from storageweb.core import people
        return people.get_by_username(get_db(), username)


def _signed_in(client) -> bool:
    return client.get("/home").status_code == 200


# --------------------------------------------------------------------------- entrar

def test_sign_in_creates_the_account_with_its_groups_and_role(ldap_app):
    app = ldap_app(role_mappings={"sistemas": "admin"}, group_mode="memberof", nested_groups=True, diagnostics=True)
    client = app.test_client()
    resp = login(client, "ana", "secreto")
    assert resp.status_code == 302 and _signed_in(client)
    user = _user(app, "ana")
    assert user["source"] == KEY and user["role"] == "admin"
    assert user["display_name"] == "Ana García" and user["email"] == "ana@example.com" and user["external_id"]
    assert {"sistemas", "oficina"} <= set(user["external_groups"].split(","))     # también el de su grupo
    # Diagnóstico: lo que dijo el directorio (encendido)
    with app.app_context():
        from storageweb.core.accounts import login_state
        seen = login_state.last_login_attributes(get_db(), KEY)
    assert seen["username"] == "ana" and seen["values"]["uid"] == ["ana"] and "dn" in seen["values"]


@pytest.mark.parametrize("username, password, why", [
    ("ana", "mal", "contraseña"),
    ("nadie", "secreto", "no existe"),
    ("ana", "", "vacía: nunca se envía"),
    ("bloqueado", "secreto", "bloqueada en el directorio"),
])
def test_refused(ldap_app, username, password, why):
    app = ldap_app()
    client = app.test_client()
    login(client, username, password)
    assert not _signed_in(client), why
    assert _user(app, username) is None


def test_only_the_allowed_groups(ldap_app):
    app = ldap_app(allowed_groups=["ventas"])
    client = app.test_client()
    login(client, "ana", "secreto")
    assert not _signed_in(client)
    login(client, "luis", "secreto")
    assert _signed_in(client)


def test_the_account_is_bound_to_its_person(ldap_app, fake):
    """Su cuenta se une a la persona del directorio por su identificador: si el nombre pasa a ser de otra persona,
    esa no entra en la cuenta de la primera."""
    app = ldap_app()
    login(app.test_client(), "ana", "secreto")
    with app.app_context():
        from storageweb.core import people
        people.update(get_db(), _user(app, "ana")["id"], external_id="otra-persona")
    client = app.test_client()
    login(client, "ana", "secreto")
    assert not _signed_in(client)


def test_signing_in_with_another_name_of_the_same_person(ldap_app):
    """Un filtro que también acepta su correo (como el UPN de Active Directory): su cuenta es la del nombre de usuario
    del directorio, no lo que escribió."""
    app = ldap_app(user_filter="(&(objectClass=person)(|(uid={username})(mail={username})))")
    client = app.test_client()
    login(client, "ana@example.com", "secreto")
    assert _signed_in(client)
    assert _user(app, "ana") is not None and _user(app, "ana@example.com") is None


def test_off_or_without_auto_provision(ldap_app):
    app = ldap_app(auto_provision=False)
    client = app.test_client()
    login(client, "ana", "secreto")
    assert not _signed_in(client)
    app = ldap_app(enabled=False)
    client = app.test_client()
    login(client, "ana", "secreto")
    assert not _signed_in(client)


def test_directory_down(ldap_app, fake):
    app = ldap_app()
    fake.down = True
    client = app.test_client()
    login(client, "ana", "secreto")
    assert not _signed_in(client)


# --------------------------------------------------------------------------- su pestaña

def test_its_tab_does_not_connect_and_the_add_tab_is_there(ldap_app, fake):
    app = ldap_app(role_mappings={"sistemas": "admin"}, allowed_groups=["sistemas"])
    client, _token = signed_in(app, "root", role="admin", csrf_url=None)
    before = fake.connections
    html = visible(client.get(URL).get_data(as_text=True))
    assert fake.connections == before                      # abrir la página nunca habla con el directorio
    assert f'id="p-{KEY}"' in html and "<legend>LDAP / AD</legend>" in html
    assert "Añadir un directorio LDAP" in html and "Active Directory" in html and "FreeIPA" in html
    assert f'name="{KEY}_bind_password"' in html and ldap_fake.SERVICE_PASSWORD not in html     # la contraseña nunca sale



@pytest.mark.parametrize("label, changed", [("Directorio", True), ("OpenLDAP", False)])
def test_its_name_is_marked_against_its_template(ldap_app, label, changed):
    """El nombre lleva la marca de «cambiado» (y ↺ al de su plantilla) solo si no es el de su plantilla."""
    client, _token = signed_in(ldap_app(label=label), "root", role="admin", csrf_url=None)
    html = client.get(URL).get_data(as_text=True)
    assert (f'data-set-field="{KEY}_label" data-set-value="OpenLDAP"' in html) is changed

def test_add_check_and_remove(make_app, fake):
    app = make_app({})
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    data = {"_csrf": token, "preset": "openldap", "label": "Contoso", "server": "fake-ldap", "security": "none",
            "base_dn": ldap_fake.BASE, "bind_dn": ldap_fake.SERVICE, "bind_password": ldap_fake.SERVICE_PASSWORD}
    # Probar con lo escrito, sin guardar
    got = client.post(f"{URL}/ldap/test-draft", json={k: v for k, v in data.items() if k != "_csrf"},
                      headers={"X-CSRF-Token": token}).get_json()
    assert got["ok"] and "Todo es correcto" in got["html"] and "Encuentra personas (3)" in got["html"]
    assert client.post(f"{URL}/ldap/add", data=data).status_code == 302
    item = next(i for i in stored_settings(app)["auth"]["ldap"]["providers"] if i["label"] == "Contoso")
    assert item["preset"] == "openldap" and item["username_attribute"] == "uid" and not item["enabled"]
    assert str(item["bind_password"]).startswith("enc:v1:")                  # cifrada
    assert (last_audit(app, "provider_created")["target"], last_detail(app, "provider_created")) == (f"ldap-{item['uid']}", "preset=openldap")
    # Probar la conexión de lo guardado: sin recargar (JSON) y queda en su pestaña
    got = client.post(f"{URL}/ldap/{item['uid']}/test", data={"_csrf": token}, headers=JSON).get_json()
    assert got["ok"]
    fake.down = True
    got = client.post(f"{URL}/ldap/{item['uid']}/test", data={"_csrf": token}, headers=JSON).get_json()
    assert not got["ok"] and last_detail(app, "ldap_tested") == f"method=ldap-{item['uid']} result=failed"
    fake.down = False
    # Quitarlo
    assert client.post(f"{URL}/ldap/{item['uid']}/delete", data={"_csrf": token}).status_code == 302
    assert not stored_settings(app).get("auth", {}).get("ldap", {}).get("providers")


def test_the_templates():
    """Cada plantilla pone cómo se encuentra a las personas y sus grupos (Active Directory: sAMAccountName o UPN,
    objectGUID, memberOf con los anidados)."""
    from storageweb.providers.ldap import method
    ad = method.new_item(preset="ad")
    assert ad["username_attribute"] == "sAMAccountName" and ad["id_attribute"] == "objectGUID"
    assert "userPrincipalName={username}" in ad["user_filter"] and ad["group_mode"] == "memberof" and ad["nested_groups"]
    assert method.new_item(preset="freeipa")["id_attribute"] == "ipaUniqueID"
    assert method.new_item(preset="otro")["user_filter"] == method.new_item(preset="generic")["user_filter"]


def test_saving_its_tab_keeps_the_password(ldap_app):
    app = ldap_app()
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    form = {"_csrf": token, f"{KEY}_tab": "1", f"{KEY}_enabled": "on", f"{KEY}_label": "Oficina",
            f"{KEY}_server": "fake-ldap", f"{KEY}_security": "none", f"{KEY}_base_dn": ldap_fake.BASE,
            f"{KEY}_user_filter": "(&(objectClass=person)(uid={username}))", f"{KEY}_username_attribute": "uid",
            f"{KEY}_group_mode": "search", f"{KEY}_bind_password": "", f"{KEY}_auto_provision": "on"}
    client.post(f"{URL}", data=form)
    item = stored_settings(app)["auth"]["ldap"]["providers"][0]
    assert item["label"] == "Oficina"
    with app.app_context():
        from storageweb.web.context import settings
        assert settings()["auth"]["ldap"]["providers"][0]["bind_password"] == ldap_fake.SERVICE_PASSWORD


def test_unavailable_without_ldap3(ldap_app, monkeypatch):
    from storageweb.providers.ldap import client as ldap_client
    monkeypatch.setattr(ldap_client, "unavailable", lambda: "ldap3 is not installed")
    app = ldap_app()
    client = app.test_client()
    login(client, "ana", "secreto")
    assert not _signed_in(client)
    admin, _token = signed_in(app, "root", role="admin", csrf_url=None)
    assert "extra «ldap»" in admin.get(URL).get_data(as_text=True)


# --------------------------------------------------------------------------- probar y diagnóstico

def test_test_an_account_with_it(ldap_app):
    app = ldap_app(role_mappings={"sistemas": "admin"})
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    got = client.post(f"{URL}/test", json={"method": KEY, "username": "ana", "password": "secreto"},
                      headers={"X-CSRF-Token": token}).get_json()
    html = visible(got["html"])
    assert got["ok"] and "ana entraría" in html and "Administrador" in html and "Atributos · " in html
    assert _user(app, "ana") is None                         # nada creado
    got = client.post(f"{URL}/test", json={"method": KEY, "username": "bloqueado", "password": "secreto"},
                      headers={"X-CSRF-Token": token}).get_json()
    assert not got["ok"] and "desactivada en el directorio" in visible(got["html"])
    assert last_detail(app, "login_tested") == f"method={KEY} result=failed reason=disabled_in_directory"


# --------------------------------------------------------------------------- importar y revisión periódica

def test_import_people_and_groups(ldap_app):
    app = ldap_app(role_mappings={"ventas": "admin"})
    with app.app_context():
        from storageweb.web.context import settings
        cfg = settings()
        method = providers.get(KEY)
        assert method in directory.import_methods(cfg)
        found = method.search_people(method.section(cfg), "lu")
        assert [p.username for p in found] == ["luis"]
        user, how, _warning = directory.import_account(get_db(), cfg, KEY, found[0].external_id)
        assert how == "created" and user["role"] == "admin" and user["source"] == KEY
        groups = method.directory(method.section(cfg)).search("ven")
        assert groups == [{"external_id": "ventas", "label": "ventas", "description": ""}]
    # Ya importado: entra en su cuenta (la misma persona)
    client = app.test_client()
    login(client, "luis", "secreto")
    assert _signed_in(client) and _user(app, "luis")["id"] == user["id"]


def test_the_groups_of_entra_id_keep_their_name(make_app, fake, monkeypatch):
    """Con un directorio LDAP y Entra ID a la vez, el Object ID de un grupo lo nombra Entra ID, y el nombre de un grupo
    del directorio, el directorio: gana la primera respuesta, y LDAP no puede decir que conoce el de otro."""
    from storageweb.core import groups
    from storageweb.providers.entraid import directory as entraid_directory
    from storageweb.web.context import settings
    gid = "a1111111-1111-1111-1111-111111111111"
    app = make_app({"auth": {**entraid_auth(tenant_id="t1", client_id="c1", client_secret="s"),
                             "ldap": {"providers": [ldap_fake.item(UID)]}}})
    monkeypatch.setattr(entraid_directory, "names_for",
                        lambda section, ids: {i: "Sistemas" for i in ids if i.lower() == gid})
    with app.test_request_context():
        assert groups.directory_lookup(settings(), [gid, gid.upper(), "oficina"]) == {
            gid: (ENTRAID_KEY, "Sistemas"), gid.upper(): (ENTRAID_KEY, "Sistemas"), "oficina": (KEY, "oficina")}
    uid = add_user(app, "eva@x.com", password=None, source=ENTRAID_KEY, external_id="o-eva")
    with app.app_context():
        groups.sync_external(get_db(), uid, ENTRAID_KEY, [gid])
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    assert "<strong>Sistemas</strong>" in client.get("/admin/groups/pending").get_data(as_text=True)


def test_directory_sync_disables_who_is_locked(ldap_app, fake):
    app = ldap_app()
    login(app.test_client(), "ana", "secreto")
    # Bloqueada en el directorio después de entrar
    with app.app_context():
        from storageweb.web.context import settings
        entry = f"uid=ana,{ldap_fake.PEOPLE}"
        conn = fake.factory({}, ldap_fake.SERVICE, ldap_fake.SERVICE_PASSWORD)
        conn.bind()
        conn.modify(entry, {"pwdAccountLockedTime": [("MODIFY_REPLACE", ["000001010000Z"])]})
        summary = directory.sync_directory(get_db(), settings(), only=KEY)
    assert summary[KEY]["disabled"] == 1
    assert not _user(app, "ana")["enabled"] and _user(app, "ana")["disabled_reason"] == "directory"
