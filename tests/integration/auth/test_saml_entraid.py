"""SAML con Entra ID, «Regístrala por mí»: el alta sin metadatos, el asistente (código de dispositivo, Microsoft
simulado), lo que se guarda (su aplicación, los App Roles, los metadatos de la aplicación) y renovar su certificado."""
import pytest

pytest.importorskip("signxml")

from storageweb.providers.entraid import register as er  # noqa: E402
from storageweb.providers.saml import metadata, protocol  # noqa: E402
from storageweb.providers.saml import method as saml_method  # noqa: E402
from storageweb.web.views.settings import entraid_saml as saml_views  # noqa: E402
from tests.helpers import P, signed_in, stored_settings  # noqa: E402

JSON = {"Accept": "application/json"}
URL = "/admin/settings/auth"
PUBLIC = "https://files.example.com"
_KEY, CERT = protocol.new_sp_keypair("entra")
IDP = "https://sts.windows.net/tenant-1/"


def _short_cert(days: int) -> str:
    """Un certificado autofirmado que caduca en ``days`` días (PEM): uno que hay que renovar ya."""
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Microsoft Azure Federated SSO Certificate")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=days)).sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def entraid_metadata(*certs: str) -> str:
    """Los metadatos de su aplicación, con ``certs`` (PEM; de serie, ``CERT``): Entra ID publica todos los de la
    aplicación, también los que ya no usa."""
    keys = "".join(
        '<md:KeyDescriptor use="signing"><ds:KeyInfo xmlns:ds="http://www.w3.org/2000/09/xmldsig#"><ds:X509Data>'
        "<ds:X509Certificate>" + "".join(line for line in pem.splitlines() if "CERTIFICATE" not in line)
        + "</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>" for pem in (certs or (CERT,)))
    return (f'<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{IDP}">'
            '<md:IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
            f"{keys}"
            f'<md:SingleSignOnService Binding="{metadata.REDIRECT}" Location="https://login.microsoftonline.com/tenant-1/saml2"/>'
            "</md:IDPSSODescriptor></md:EntityDescriptor>")


@pytest.fixture(autouse=True)
def _forget():
    """Los proveedores de la lista se registran como métodos al usarlos: que no queden para los tests de después."""
    yield
    from storageweb import providers
    providers.sync({"auth": {"saml": {"providers": []}, "oidc": {"providers": []}}})


@pytest.fixture
def admin_client(make_app):
    app = make_app({"network": {"public_url": PUBLIC}})
    client, token = signed_in(app, "root", role="admin", csrf_url=URL)
    return app, client, token


@pytest.fixture
def microsoft(monkeypatch):
    """Microsoft simulado: el primer sondeo, pendiente; después, el token. Lo que se le pidió queda en ``state``."""
    state = {"polls": 0, "registered": None, "renewed": None, "metadata": entraid_metadata()}

    def device_start(*args):
        return {"device_code": "dc", "user_code": "SAML-1234", "verification_uri": "https://microsoft.com/devicelogin",
                "expires_in": 900, "interval": 5}

    def device_poll(code, *args):
        state["polls"] += 1
        return {"error": "authorization_pending"} if state["polls"] == 1 else {"access_token": "tok"}

    def register_saml_app(token, **options):
        state["registered"] = options
        return {"tenant_id": "tenant-1", "client_id": "client-1", "object_id": "o", "sp_id": "sp",
                "metadata_url": er.saml_metadata_url("tenant-1", "client-1"), "cert_expires_at": "2029-12-01T00:00:00Z",
                "cert_thumbprint": metadata.parse(entraid_metadata()).certificates[0].thumbprint,
                "role_mappings": dict(er.ROLE_MAPPINGS), "warnings": [], "portal_url": er.portal_url("client-1"),
                "steps": [{"key": "step0", "ok": True, "message": "Aplicación creada"}]}

    def rotate_saml_certificate(token, client_id, months=36):
        state["renewed"] = client_id
        state["months"] = months
        return {"cert_expires_at": "2029-12-01T00:00:00Z", "tenant_id": "tenant-1",
                "metadata_url": er.saml_metadata_url("tenant-1", client_id)}

    def fetch(url):
        if state["metadata"] is None:
            raise metadata.MetadataError("HTTP 404")
        state["fetched"] = url
        return state["metadata"]

    monkeypatch.setattr(er, "device_start", device_start)
    monkeypatch.setattr(er, "device_poll", device_poll)
    monkeypatch.setattr(er, "register_saml_app", register_saml_app)
    monkeypatch.setattr(er, "rotate_saml_certificate", rotate_saml_certificate)
    monkeypatch.setattr(metadata, "fetch", fetch)
    monkeypatch.setattr(saml_views.time, "sleep", lambda s: None)
    return state


def _item(app, label="Contoso"):
    """El proveedor SAML por su nombre: uno dado de alta en la web tiene un uid al azar."""
    return next(i for i in stored_settings(app)["auth"]["saml"]["providers"] if i["label"] == label)


def _poll(client, token):
    return client.post("/admin/settings/auth/entraid/saml/poll", headers={**JSON, "X-CSRF-Token": token}).get_json()


def test_register_the_saml_application(admin_client, microsoft):
    app, client, token = admin_client
    html = client.get(URL).get_data(as_text=True)
    assert 'name="entraid_way" value="register"' in html and "StorageWeb crea la aplicación SAML" in html

    # Alta con «Regístrala por mí»: sin metadatos (lo escrito no cuenta) y al asistente
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "entraid", "protocol": "saml",
                                               "entraid_way": "register", "label": "Contoso",
                                               "metadata_url": "https://no.cuenta/metadata.xml"})
    item = _item(app)
    uid = item["uid"]                                              # al azar: no sale del nombre
    assert resp.location.endswith(f"/admin/settings/auth/entraid/saml/{uid}/register") and uid != P("contoso")
    assert item["metadata_xml"] == "" and item["metadata_url"] == "" and not item["enabled"]
    assert item["roles_attribute"] == "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"

    page = client.get(resp.location).get_data(as_text=True)
    assert f"{PUBLIC}/auth/saml-{uid}/metadata" in page and f"{PUBLIC}/auth/saml-{uid}/callback" in page
    client.post(resp.location, data={"_csrf": token, "app_name": "Archivos (Contoso)", "app_roles": "on",
                                     "group_claims": "on"})
    assert 'value="SAML-1234"' in client.get(URL).get_data(as_text=True)          # el modal del código

    assert _poll(client, token)["state"] == "pending"
    data = _poll(client, token)
    assert data["state"] == "done" and data["redirect"].endswith(f"#p-saml-{uid}")
    assert microsoft["registered"] == {"name": "Archivos (Contoso)", "entity_id": f"{PUBLIC}/auth/saml-{uid}/metadata",
                                       "acs_url": f"{PUBLIC}/auth/saml-{uid}/callback", "app_roles": True,
                                       "group_claims": True, "require_assignment": False, "cert_months": 36}
    assert [s["key"] for s in data["steps"]] == ["step0", "metadata", "saved"]

    item = _item(app)
    assert (item["entraid_tenant_id"], item["entraid_client_id"]) == ("tenant-1", "client-1")
    assert item["metadata_url"] == er.saml_metadata_url("tenant-1", "client-1") and item["metadata_at"]
    assert metadata.parse(item["metadata_xml"]).entity_id == IDP
    assert item["role_mappings"] == {"StorageWeb.Admin": "admin", "StorageWeb.User": "user", "StorageWeb.None": "none"}
    assert "entraid_app_registered" in client.get("/admin/settings/audit").get_data(as_text=True)

    # Su pestaña: el certificado en uso (la huella anotada) y abrir la aplicación en Entra ID; renovarlo, todavía no
    # (le quedan años: cada renovación crea otro certificado en la aplicación)
    assert item["entraid_cert_thumbprint"] == metadata.parse(entraid_metadata()).certificates[0].thumbprint
    html = client.get(URL).get_data(as_text=True)
    assert "Certificado en uso" not in html and ">En uso<" in html and "appId/client-1" in html
    assert "Renovar el certificado<" in html and "por ejemplo, si se ha comprometido" in html       # aún le queda


def test_metadata_not_there_yet_is_a_warning(admin_client, microsoft):
    app, client, token = admin_client
    microsoft["metadata"] = None
    client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "entraid", "protocol": "saml",
                                        "entraid_way": "register", "label": "Contoso"})
    uid = _item(app)["uid"]
    client.post(f"/admin/settings/auth/entraid/saml/{uid}/register", data={"_csrf": token, "app_name": "X"})
    _poll(client, token)
    data = _poll(client, token)
    assert data["state"] == "done"
    step = next(s for s in data["steps"] if s["key"] == "metadata")
    assert not step["ok"] and "Releer los metadatos" in step["message"]
    item = _item(app)
    assert item["entraid_client_id"] == "client-1" and item["metadata_xml"] == ""       # releerlos después, desde su URL
    assert item["metadata_url"] == er.saml_metadata_url("tenant-1", "client-1")


def test_renew_the_certificate(admin_client, microsoft):
    app, client, token = admin_client
    from tests.helpers import update_settings
    update_settings(app, auth={"saml": {"providers": [saml_method.new_item(
        uid=P("contoso"), label="Contoso", preset="entraid", metadata_xml=entraid_metadata(), entraid_tenant_id="tenant-1",
        entraid_client_id="client-1")]}})
    microsoft["metadata"] = entraid_metadata()
    client.post(f"/admin/settings/auth/entraid/saml/{P('contoso')}/rotate", data={"_csrf": token})
    _poll(client, token)
    data = _poll(client, token)
    assert data["state"] == "done" and data["swap"] == f"#saml-state-saml-{P('contoso')}, #saml-check-dialog-saml-{P('contoso')}"
    assert microsoft["renewed"] == "client-1"
    assert microsoft["fetched"] == er.saml_metadata_url("tenant-1", "client-1")
    assert "entraid_cert_rotated" in client.get("/admin/settings/audit").get_data(as_text=True)


def test_the_certificate_in_use_and_the_others(admin_client, microsoft):
    """Sus metadatos traen todos los certificados de la aplicación: la tarjeta enseña el que firma (su huella, la que
    anotó StorageWeb) y los demás aparte; «Renovar», siempre: con lo que hay que hacer si se renueva antes de tiempo
    (uno comprometido) mientras al que firma le queda tiempo."""
    app, client, token = admin_client
    from tests.helpers import update_settings
    old = _short_cert(5)
    xml = entraid_metadata(old, CERT)
    in_use = metadata.parse(entraid_metadata()).certificates[0].thumbprint
    item = saml_method.new_item(uid=P("contoso"), label="Contoso", preset="entraid", metadata_xml=xml,
                                entraid_tenant_id="tenant-1", entraid_client_id="client-1", entraid_cert_thumbprint=in_use)
    update_settings(app, auth={"saml": {"providers": [item]}})
    html = client.get(URL).get_data(as_text=True)
    assert ">En uso<" in html and "1 certificado más en su aplicación, sin usar" in html
    assert "por ejemplo, si se ha comprometido" in html          # el que caduca en 5 días no es el que firma
    # Sin saber cuál firma (una aplicación de antes): todos, y «Reparar la aplicación» lo anota
    update_settings(app, auth={"saml": {"providers": [{**item, "entraid_cert_thumbprint": ""}]}})
    html = client.get(URL).get_data(as_text=True)
    assert "más en su aplicación, sin usar" not in html and "«Reparar la aplicación» anota con cuál firma" in html
    # El que firma caduca pronto: «Renovar el certificado»
    soon = metadata.parse(entraid_metadata(old)).certificates[0].thumbprint
    update_settings(app, auth={"saml": {"providers": [{**item, "entraid_cert_thumbprint": soon}]}})
    html = client.get(URL).get_data(as_text=True)
    assert "Renovar el certificado<" in html and "por ejemplo, si se ha comprometido" not in html
    assert f"/admin/settings/auth/entraid/saml/{P('contoso')}/rotate" in html


def test_only_for_entraid_and_not_without_its_application(admin_client, microsoft):
    app, client, token = admin_client
    from tests.helpers import update_settings
    update_settings(app, auth={"saml": {"providers": [
        saml_method.new_item(uid=P("adfs"), label="AD FS", preset="adfs"),
        saml_method.new_item(uid=P("contoso"), label="Contoso", preset="entraid")]}})
    assert client.get(f"/admin/settings/auth/entraid/saml/{P('adfs')}/register").status_code == 404
    html = client.get(URL).get_data(as_text=True)          # el de Entra ID, sin aplicación: «Registrar en Entra ID»
    assert f'href="/admin/settings/auth/entraid/saml/{P("contoso")}/register"' in html
    assert f"/admin/settings/auth/entraid/saml/{P('adfs')}/register" not in html
    resp = client.post(f"/admin/settings/auth/entraid/saml/{P('contoso')}/rotate", data={"_csrf": token}, headers=JSON)
    assert "no registró su aplicación" in resp.get_json()["message"]


def test_roles_count_as_groups():
    """Los App Roles de Entra ID llegan en su propio atributo: cuentan como grupos (tabla de roles, permitidos)."""
    role = "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"
    groups = "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups"
    section = saml_method.new_item(uid=P("x"), groups_attribute=groups, roles_attribute=role,
                                   allowed_groups=["StorageWeb.User"])
    found = {"attributes": {role: ["StorageWeb.User"], groups: ["g-1"]}, "name_id": "ana@contoso.com",
             "name_id_format": "", "session_index": "", "authn_context": ""}
    assert saml_method.identity_from_assertion(section, found).groups == ["StorageWeb.User", "g-1"]


def test_already_have_it_asks_for_the_tenant_and_the_application(admin_client, microsoft):
    """«Ya la tengo»: su tenant y su aplicación, no la dirección de sus metadatos (salen de ahí)."""
    app, client, token = admin_client
    html = client.get(URL).get_data(as_text=True)
    assert 'name="saml_tenant_id"' in html and 'name="saml_app_id"' in html
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "entraid", "protocol": "saml",
                                               "entraid_way": "own", "label": "Contoso", "saml_tenant_id": "tenant-1"})
    assert "Escribe su ID del tenant y su ID de cliente" in client.get(resp.location).get_data(as_text=True)
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "entraid", "protocol": "saml",
                                               "entraid_way": "own", "label": "Contoso", "saml_tenant_id": "tenant-1",
                                               "saml_app_id": "client-1"})
    item = _item(app)
    assert resp.location.endswith(f"#p-saml-{item['uid']}")
    assert microsoft["fetched"] == er.saml_metadata_url("tenant-1", "client-1")
    assert (item["entraid_tenant_id"], item["entraid_client_id"]) == ("tenant-1", "client-1") and item["metadata_xml"]


def test_its_tab_with_entraid_id(admin_client, microsoft):
    """Su pestaña: el tenant y la aplicación (la dirección de los metadatos se calcula al guardar); sus atributos (los de
    Microsoft) no salen, y se conservan al guardar."""
    from tests.helpers import settings_form, update_settings
    app, client, token = admin_client
    update_settings(app, auth={"saml": {"providers": [saml_method.new_item(
        uid=P("contoso"), label="Contoso", preset="entraid", metadata_xml=entraid_metadata(), entraid_tenant_id="tenant-1",
        entraid_client_id="client-1", metadata_url=er.saml_metadata_url("tenant-1", "client-1"),
        email_attribute="correo", groups_attribute="http://schemas.microsoft.com/ws/2008/06/identity/claims/groups")]}})
    html = client.get(URL).get_data(as_text=True)
    assert f'name="saml-{P("contoso")}_entraid_tenant_id" value="tenant-1"' in html
    assert f'name="saml-{P("contoso")}_metadata_url"' not in html
    # Sus atributos (los nombres fijos de Microsoft) no salen en la web; al guardar, se quedan como estaban
    assert f'name="saml-{P("contoso")}_email_attribute"' not in html and f'name="saml-{P("contoso")}_groups_attribute"' not in html

    data = settings_form(client, "auth")
    data.update({f"saml-{P('contoso')}_entraid_tenant_id": "tenant-2", f"saml-{P('contoso')}_label": "Contoso"})
    assert client.post(URL, data=data).status_code == 302
    item = _item(app)
    assert item["entraid_tenant_id"] == "tenant-2" and item["entraid_client_id"] == "client-1"
    assert item["metadata_url"] == er.saml_metadata_url("tenant-2", "client-1")
    assert item["email_attribute"] == "correo" and item["metadata_xml"]                # lo demás, como estaba


def _registered(app):
    from tests.helpers import update_settings
    update_settings(app, auth={"saml": {"providers": [saml_method.new_item(
        uid=P("contoso"), label="Contoso", preset="entraid", enabled=True, metadata_xml=entraid_metadata(),
        entraid_tenant_id="tenant-1", entraid_client_id="client-1", cert_months=12,
        metadata_url=er.saml_metadata_url("tenant-1", "client-1"))]}})


def test_test_the_connection(admin_client, microsoft):
    """*Probar conexión*, sin iniciar sesión: los metadatos de su aplicación, de su tenant, su certificado y el guardado."""
    app, client, token = admin_client
    _registered(app)
    html = client.get(URL).get_data(as_text=True)
    for button in (f"saml-check-{P('contoso')}", f"saml-entraid-repair-{P('contoso')}"):
        assert f'form="{button}"' in html
    assert "saml-entraid-unlink" not in html and "Desvincular la aplicación" not in html     # solo en el de OIDC
    resp = client.post(f"/admin/settings/auth/entraid/saml/{P('contoso')}/test", data={"_csrf": token}, headers=JSON)
    assert resp.get_json()["ok"] is True
    html = client.get(URL).get_data(as_text=True)
    assert "Entra ID da los metadatos de la aplicación." in html and "Son del tenant tenant-1." in html
    assert "Es el guardado." in html and f'id="saml-check-details-saml-{P("contoso")}"' in html

    # Si Entra cambió el certificado: no es el guardado, y «Reparar» lo arregla (relee los metadatos)
    _key, other = protocol.new_sp_keypair("otro")
    microsoft["metadata"] = entraid_metadata().replace(
        "".join(line for line in CERT.splitlines() if "CERTIFICATE" not in line),
        "".join(line for line in other.splitlines() if "CERTIFICATE" not in line))
    client.post(f"/admin/settings/auth/entraid/saml/{P('contoso')}/test", data={"_csrf": token}, headers=JSON)
    html = client.get(URL).get_data(as_text=True)
    assert "No es el guardado: relee los metadatos" in html and "Reparar automáticamente" in html
    client.post(f"/admin/settings/auth/entraid/saml/{P('contoso')}/test/hide", data={"_csrf": token}, headers=JSON)
    assert f'id="saml-check-details-saml-{P("contoso")}"' not in client.get(URL).get_data(as_text=True)


def test_repair_the_application(admin_client, microsoft, monkeypatch):
    app, client, token = admin_client
    _registered(app)
    seen = {}

    def repair_saml_app(token, client_id, **options):
        seen.update(client_id=client_id, **options)
        return {"fixed": ["su identificador (Entity ID)"], "warnings": [], "tenant_id": "tenant-1",
                "metadata_url": er.saml_metadata_url("tenant-1", client_id),
                "steps": [{"key": "step0", "ok": True, "message": "Su identificador (Entity ID)"}]}
    monkeypatch.setattr(er, "repair_saml_app", repair_saml_app)
    client.post(f"/admin/settings/auth/entraid/saml/{P('contoso')}/repair", data={"_csrf": token})
    _poll(client, token)
    data = _poll(client, token)
    assert data["state"] == "done" and "Reparado: su identificador (Entity ID)" in data["message"]
    assert data["swap"] == f"#saml-state-saml-{P('contoso')}, #saml-check-dialog-saml-{P('contoso')}"
    assert seen == {"client_id": "client-1", "entity_id": f"{PUBLIC}/auth/saml-{P('contoso')}/metadata",
                    "acs_url": f"{PUBLIC}/auth/saml-{P('contoso')}/callback", "cert_months": 12}
    assert [s["key"] for s in data["steps"]] == ["step0", "metadata", "saved"]
    assert "entraid_app_repaired" in client.get("/admin/settings/audit").get_data(as_text=True)



def test_certificate_settings(admin_client, microsoft):
    """Cuánto dura un certificado nuevo y cuándo avisa: en la tarjeta del certificado; el asistente usa sus meses."""
    from tests.helpers import settings_form
    app, client, token = admin_client
    _registered(app)
    data = settings_form(client, "auth")
    data.update({f"saml-{P('contoso')}_cert_months": "24", f"saml-{P('contoso')}_cert_warn_days": "45"})
    assert client.post(URL, data=data).status_code == 302
    item = _item(app)
    assert (item["cert_months"], item["cert_warn_days"]) == (24, 45)
    data.update({f"saml-{P('contoso')}_cert_months": "48"})
    client.post(URL, data=data)
    assert _item(app)["cert_months"] == 24                       # más de 36: no se guarda
    assert 'name="cert_months" value="24"' in client.get(f"/admin/settings/auth/entraid/saml/{P('contoso')}/register").get_data(as_text=True)


def test_vscode_with_the_windows_account(make_app, monkeypatch):
    """VS Code con la cuenta de Windows, también con SAML: un token de la API de su aplicación, la misma cuenta que la
    entrada web (la reconoce el NameID, que es el UPN: el «preferred_username» del token)."""
    from storageweb.core import people
    from storageweb.web.context import get_db
    from tests.sso_helpers import desktop_token, fake_microsoft
    from tests.helpers import add_user
    from tests.sso_helpers import CLIENT_ID, TENANT
    fake_microsoft(monkeypatch)
    item = saml_method.new_item(uid=P("contoso"), label="Contoso", preset="entraid", enabled=True,
                                metadata_xml=entraid_metadata(), entraid_tenant_id=TENANT, entraid_client_id=CLIENT_ID,
                                desktop_login=True, roles_attribute="r")
    app = make_app({"network": {"public_url": PUBLIC}, "auth": {"saml": {"providers": [item]}}})
    add_user(app, "juan@contoso.com", source=f"saml-{P('contoso')}", external_id="Juan@Contoso.com")      # la de la web
    found = app.test_client().get("/connect/desktop").get_json()["methods"]
    assert found == [{"key": f"saml-{P('contoso')}", "label": "Contoso", "provider": "microsoft", "tenant_id": TENANT,
                      "scopes": [f"api://{CLIENT_ID}/access_as_user"]}]
    resp = app.test_client().post("/connect/desktop", json={"method": f"saml-{P('contoso')}", "client": "vscode",
                                                            "access_token": desktop_token(roles=["StorageWeb.User"]),
                                                            "device": "PC-JUAN"})
    assert resp.status_code == 200 and resp.get_json()["username"] == "juan@contoso.com"
    with app.app_context():
        assert len([u for u in people.list_all(get_db()) if u["source"] == f"saml-{P('contoso')}"]) == 1    # la misma cuenta
    # Con el nombre sacado de otro atributo, no se ofrece (sería otra cuenta)
    other = make_app({"network": {"public_url": PUBLIC}, "auth": {"saml": {"providers": [
        {**item, "username_attribute": "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"}]}}})
    assert other.test_client().get("/connect/desktop").get_json()["methods"] == []
