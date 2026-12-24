"""SAML 2.0 (providers/saml): varios proveedores a la vez, cada uno un método de inicio de sesión (``saml-<id>``). Un proveedor
de mentira que firma de verdad (signxml con su clave y su certificado): el inicio de sesión completo (petición por
HTTP-Redirect, respuesta por HTTP-POST), lo que se rechaza (firma tocada, otro certificado, otro destinatario, repetida,
sin haberla pedido), los metadatos de StorageWeb y el alta desde «Añadir SSO» eligiendo SAML."""
from __future__ import annotations

import base64
import io
import re
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("signxml")

from lxml import etree  # noqa: E402
from signxml import XMLSigner  # noqa: E402

from storageweb import providers  # noqa: E402
from storageweb.providers.saml import metadata, protocol  # noqa: E402
from storageweb.settings import secretbox  # noqa: E402
from storageweb.web.context import get_db  # noqa: E402
from tests.helpers import P, add_user, last_detail, stored_settings, update_settings  # noqa: E402

IDP = "https://adfs.example.com/adfs/services/trust"
SSO = "https://adfs.example.com/adfs/ls/"
PUBLIC = "https://files.example.com"
METHOD = f"saml-{P('adfs')}"         # la clave del proveedor de las pruebas: saml-<uid>
ACS = f"{PUBLIC}/auth/{METHOD}/callback"
ENTITY = f"{PUBLIC}/auth/{METHOD}/metadata"
GROUPS = "http://schemas.xmlsoap.org/claims/Group"
EMAIL = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"
KEY, CERT = protocol.new_sp_keypair("idp")
OTHER_KEY, OTHER_CERT = protocol.new_sp_keypair("otro")
URL = "/admin/settings/auth"


def _b64der(pem: str) -> str:
    return "".join(line for line in pem.splitlines() if "CERTIFICATE" not in line)


def idp_metadata(cert: str = CERT, *more: str) -> str:
    """Sus metadatos, con ``cert`` y ``more`` (los demás certificados de la aplicación, como los publica Entra ID)."""
    keys = "".join(
        '<md:KeyDescriptor use="signing"><ds:KeyInfo xmlns:ds="http://www.w3.org/2000/09/xmldsig#"><ds:X509Data>'
        f'<ds:X509Certificate>{_b64der(c)}</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>'
        for c in (cert, *more))
    return (f'<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{IDP}">'
            '<md:IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
            f"{keys}"
            f'<md:SingleSignOnService Binding="{metadata.REDIRECT}" Location="{SSO}"/>'
            f'<md:SingleSignOnService Binding="{metadata.POST}" Location="{SSO}"/>'
            "</md:IDPSSODescriptor></md:EntityDescriptor>")


def provider(**values) -> dict:
    return {"uid": P("adfs"), "label": "AD FS", "preset": "adfs", "enabled": True, "metadata_xml": idp_metadata(),
            "metadata_url": "https://adfs.example.com/FederationMetadata/2007-06/FederationMetadata.xml",
            "email_attribute": EMAIL, "groups_attribute": GROUPS, **values}


def _instant(delta=0) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=delta)).strftime("%Y-%m-%dT%H:%M:%S.1234567Z")


def response(request_id: str, *, key=KEY, cert=CERT, audience=ENTITY, recipient=ACS, name_id="ana@contoso.com",
             groups=("Sistemas",), tamper=False, sign="assertion", context="") -> str:
    """Una respuesta del proveedor (base64), firmada en la aserción (o en la respuesta entera)."""
    aid = "_" + uuid.uuid4().hex
    attributes = "".join(f'<saml:AttributeValue>{g}</saml:AttributeValue>' for g in groups)
    authn_ctx = f"<saml:AuthnContext><saml:AuthnContextClassRef>{context}</saml:AuthnContextClassRef></saml:AuthnContext>" if context else ""
    assertion = (
        f'<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" ID="{aid}" Version="2.0" IssueInstant="{_instant()}">'
        f"<saml:Issuer>{IDP}</saml:Issuer>"
        f'<saml:Subject><saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified">{name_id}</saml:NameID>'
        f'<saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer"><saml:SubjectConfirmationData '
        f'InResponseTo="{request_id}" NotOnOrAfter="{_instant(5)}" Recipient="{recipient}"/></saml:SubjectConfirmation></saml:Subject>'
        f'<saml:Conditions NotBefore="{_instant(-1)}" NotOnOrAfter="{_instant(60)}"><saml:AudienceRestriction>'
        f"<saml:Audience>{audience}</saml:Audience></saml:AudienceRestriction></saml:Conditions>"
        f'<saml:AttributeStatement><saml:Attribute Name="{EMAIL}"><saml:AttributeValue>ana.garcia@contoso.com</saml:AttributeValue></saml:Attribute>'
        f'<saml:Attribute Name="{GROUPS}">{attributes}</saml:Attribute></saml:AttributeStatement>'
        f'<saml:AuthnStatement AuthnInstant="{_instant()}" SessionIndex="sesion-1">{authn_ctx}</saml:AuthnStatement></saml:Assertion>')
    signer = XMLSigner(c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#")
    el = etree.fromstring(assertion)
    if sign == "assertion":
        el = signer.sign(el, key=key, cert=cert, reference_uri=aid, id_attribute="ID")
    body = etree.tostring(el).decode()
    if tamper:
        body = body.replace("Sistemas", "Administradores")
    rid = "_" + uuid.uuid4().hex
    doc = (f'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" ID="{rid}" Version="2.0" '
           f'IssueInstant="{_instant()}" Destination="{ACS}" InResponseTo="{request_id}">'
           f'<saml:Issuer xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion">{IDP}</saml:Issuer>'
           '<samlp:Status><samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status>'
           f"{body}</samlp:Response>")
    if sign == "response":
        doc = etree.tostring(signer.sign(etree.fromstring(doc), key=key, cert=cert, reference_uri=rid,
                                         id_attribute="ID")).decode()
    return base64.b64encode(doc.encode()).decode()


@pytest.fixture
def saml_app(make_app):
    def _make(**values):
        return make_app({"network": {"public_url": PUBLIC}, "auth": {"saml": {"providers": [provider(**values)]}}})
    return _make


@pytest.fixture(autouse=True)
def _forget():
    yield
    providers.sync({"auth": {"saml": {"providers": []}, "oidc": {"providers": []}}})


def start(client):
    """Empieza a entrar: la dirección del proveedor, el ID de la petición y el RelayState."""
    resp = client.get(f"/auth/{METHOD}/login")
    assert resp.status_code == 302 and resp.location.startswith(SSO + "?")
    q = {k: v[0] for k, v in parse_qs(urlparse(resp.location).query).items()}
    request_xml = zlib.decompress(base64.b64decode(q["SAMLRequest"]), -15).decode()
    request = etree.fromstring(request_xml.encode())
    assert request.get("AssertionConsumerServiceURL") == ACS and request.get("Destination") == SSO
    assert request.findtext("{urn:oasis:names:tc:SAML:2.0:assertion}Issuer") == ENTITY
    return request.get("ID"), q["RelayState"], q


def signed_in(client) -> bool:
    return client.get("/home").status_code == 200


# --------------------------------------------------------------------------- metadatos

def test_metadata_parsing_and_errors():
    idp = metadata.parse(idp_metadata())
    assert idp.entity_id == IDP and idp.sso_redirect == SSO and len(idp.certificates) == 1
    assert idp.certificates[0].days_left > 3000
    for bad in ("<x/>", "no es xml", '<!DOCTYPE x [<!ENTITY a "b">]><x/>',
                idp_metadata().replace(metadata.REDIRECT, "otro")):
        with pytest.raises(metadata.MetadataError):
            metadata.parse(bad)


def test_storageweb_metadata(saml_app):
    app = saml_app()
    body = app.test_client().get(f"/auth/{METHOD}/metadata")
    assert body.status_code == 200 and body.mimetype == "application/samlmetadata+xml"
    xml = body.get_data(as_text=True)
    assert f'entityID="{ENTITY}"' in xml and f'Location="{ACS}"' in xml


# --------------------------------------------------------------------------- entrar

@pytest.mark.parametrize("sign", ["assertion", "response"])
def test_full_sign_in(saml_app, sign):
    app = saml_app(role_mappings={"Sistemas": "admin"}, diagnostics=True)
    client = app.test_client()
    html = client.get("/login").get_data(as_text=True)
    assert "Iniciar sesión con AD FS" in html and 'href="#i-adfs"' in html
    request_id, relay, _q = start(client)
    resp = client.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": response(request_id, sign=sign,
                                                                                 context="http://schemas.microsoft.com/claims/multipleauthn"),
                                                         "RelayState": relay})
    assert resp.status_code == 302 and signed_in(client)
    with app.app_context():
        from storageweb.core import people
        from storageweb.core.accounts import login_state
        user = people.get_by_username(get_db(), "ana@contoso.com")
        seen = login_state.last_login_attributes(get_db(), METHOD)
    assert user["source"] == METHOD and user["role"] == "admin" and user["email"] == "ana.garcia@contoso.com"
    assert "sistemas" in user["external_groups"] and seen["values"][GROUPS] == ["Sistemas"]
    assert last_detail(app, "login") == f"method={METHOD} mfa=yes"


@pytest.mark.parametrize("change, code", [
    ({"tamper": True}, "invalid_signature"),
    ({"key": OTHER_KEY, "cert": OTHER_CERT}, "invalid_signature"),
    ({"sign": "none"}, "invalid_signature"),
    ({"audience": "https://otro.example.com"}, "invalid_audience"),
    ({"recipient": "https://otro.example.com/acs"}, "invalid_subject"),
])
def test_bad_responses_are_refused(saml_app, change, code):
    app = saml_app()
    client = app.test_client()
    request_id, relay, _q = start(client)
    client.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": response(request_id, **change), "RelayState": relay})
    assert not signed_in(client)
    assert last_detail(app, "login_failed") == f"method={METHOD} reason={code}"


def test_only_the_certificate_in_use_is_accepted(saml_app):
    """Los metadatos de Entra ID traen todos los certificados de la aplicación, también los que ya no firman (uno
    comprometido que no se ha borrado). Sabiendo cuál está en uso (su huella, que anota StorageWeb), solo vale ese; sin
    saberlo, o si la anotada ya no está en sus metadatos (se borró allí), cualquiera de ellos."""
    both = idp_metadata(CERT, OTHER_CERT)
    in_use = metadata.parse(idp_metadata()).certificates[0].thumbprint

    def attempt(app, **change):
        client = app.test_client()
        request_id, relay, _q = start(client)
        client.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": response(request_id, **change), "RelayState": relay})
        return signed_in(client)

    app = saml_app(metadata_xml=both, entraid_cert_thumbprint=in_use.upper())
    assert not attempt(app, key=OTHER_KEY, cert=OTHER_CERT)
    assert last_detail(app, "login_failed") == f"method={METHOD} reason=other_certificate"
    assert attempt(app)
    providers.sync({"auth": {"saml": {"providers": []}, "oidc": {"providers": []}}})
    assert attempt(saml_app(metadata_xml=both), key=OTHER_KEY, cert=OTHER_CERT)              # sin saber cuál
    providers.sync({"auth": {"saml": {"providers": []}, "oidc": {"providers": []}}})
    gone = saml_app(metadata_xml=idp_metadata(OTHER_CERT), entraid_cert_thumbprint=in_use)   # ya no está
    assert attempt(gone, key=OTHER_KEY, cert=OTHER_CERT)


def test_replay_and_unsolicited_are_refused(saml_app):
    app = saml_app()
    client = app.test_client()
    request_id, relay, _q = start(client)
    answer = response(request_id)
    client.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": answer, "RelayState": relay})
    assert signed_in(client)
    # La misma respuesta otra vez (otro navegador): ya no hay petición que la espere
    other = app.test_client()
    other.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": answer, "RelayState": relay})
    assert not signed_in(other)
    # Una respuesta que nadie pidió (IdP-initiated o robada)
    other.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": response("_nadie"), "RelayState": "x"})
    assert not signed_in(other)


def test_allowed_groups(saml_app):
    app = saml_app(allowed_groups=["StorageWeb"])
    client = app.test_client()
    request_id, relay, _q = start(client)
    client.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": response(request_id), "RelayState": relay})
    assert not signed_in(client) and last_detail(app, "login_denied") == f"method={METHOD} reason=not_allowed"


def test_signed_requests(saml_app):
    key, cert = protocol.new_sp_keypair("sp")
    app = saml_app(sign_requests=True, sp_key=key, sp_cert=cert)
    _rid, _relay, q = start(app.test_client())
    assert q["SigAlg"] == protocol.RSA_SHA256 and q["Signature"]
    assert _b64der(cert) in app.test_client().get(f"/auth/{METHOD}/metadata").get_data(as_text=True)


def test_unavailable_without_signxml(saml_app, monkeypatch):
    app = saml_app()
    app.test_client().get("/login")
    monkeypatch.setattr(protocol, "unavailable", lambda: "signxml")
    assert providers.get(METHOD).unavailable()


# --------------------------------------------------------------------------- la página

def test_add_a_saml_provider_from_the_add_tab(admin, app):
    client, token = admin
    html = client.get(URL).get_data(as_text=True)
    shown = re.search(r'value="([^"]+)" id="saml-new-acs"', html).group(1)     # lo que se registra antes
    assert 'data-protocols="saml"' in html and 'name="protocol" value="saml"' in html and 'href="#i-adfs"' in html
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "adfs", "label": "AD FS", "protocol": "saml",
                                                  "metadata_file": (io.BytesIO(idp_metadata().encode()), "md.xml")},
                       content_type="multipart/form-data")
    item = stored_settings(app)["auth"]["saml"]["providers"][0]
    key = f"saml-{item['uid']}"                                   # su uid, al azar: no sale del nombre
    assert resp.location.endswith(f"#p-{key}") and item["uid"] != P("adfs")
    assert shown.endswith(f"/auth/{key}/callback")                # la dirección que enseñaba, la suya
    assert item["label"] == "AD FS" and item["groups_attribute"] == GROUPS and not item["enabled"]
    assert secretbox.is_encrypted(item["sp_key"]) and "BEGIN CERTIFICATE" in item["sp_cert"]
    page = client.get(URL).get_data(as_text=True)
    assert f'id="p-{key}"' in page and IDP in page and f"/auth/{key}/metadata" in page
    assert f'name="{key}_groups_attribute"' in page
    # Sin metadatos (ni dirección ni fichero): no se da de alta
    resp = client.post(URL + "/oidc/add", data={"_csrf": token, "preset": "adfs", "label": "Otro", "protocol": "saml"},
                       content_type="multipart/form-data")
    assert len(stored_settings(app)["auth"]["saml"]["providers"]) == 1


def test_upload_metadata_again_and_remove(admin, app):
    client, token = admin
    update_settings(app, auth={"saml": {"providers": [provider(enabled=False)]}})
    new = idp_metadata(OTHER_CERT)
    got = client.post(URL + f"/saml/{P('adfs')}/metadata", data={"_csrf": token, "metadata_file": (io.BytesIO(new.encode()), "m.xml")},
                      content_type="multipart/form-data", headers={"Accept": "application/json"}).get_json()
    assert got["ok"]
    assert stored_settings(app)["auth"]["saml"]["providers"][0]["metadata_xml"] == new
    add_user(app, "ana", None, source=METHOD)
    client.post(URL + f"/saml/{P('adfs')}/delete", data={"_csrf": token})
    assert stored_settings(app)["auth"]["saml"]["providers"]               # con cuentas, no se quita


def test_diagnostics_is_off_by_default_and_can_be_deleted(saml_app):
    """Lo que manda en cada entrada solo se guarda con *Diagnóstico* encendido (apagado de serie: nada de nadie); y
    *Eliminar lo guardado* lo quita (sin recargar la página), con su rastro en la auditoría."""
    from storageweb.core.accounts import login_state
    from tests.helpers import signed_in as admin_in, update_settings
    app = saml_app()
    client = app.test_client()
    request_id, relay, _q = start(client)
    client.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": response(request_id), "RelayState": relay})
    with app.app_context():
        assert login_state.last_login_attributes(get_db(), METHOD) is None          # apagado: nada
    update_settings(app, auth={"saml": {"providers": [provider(diagnostics=True)]}})
    client = app.test_client()
    request_id, relay, _q = start(client)
    client.post(f"/auth/{METHOD}/callback", data={"SAMLResponse": response(request_id), "RelayState": relay})
    with app.app_context():
        assert login_state.last_login_attributes(get_db(), METHOD)["values"][GROUPS] == ["Sistemas"]
    admin, token = admin_in(app, "root", role="admin", csrf_url=URL)
    html = admin.get(URL).get_data(as_text=True)
    assert f'form="diag-clear-{METHOD}"' in html and f'id="diag-data-{METHOD}"' in html
    resp = admin.post(f"/admin/settings/auth/{METHOD}/diagnostics/clear", data={"_csrf": token},
                      headers={"Accept": "application/json"})
    assert resp.get_json()["ok"]
    with app.app_context():
        assert login_state.last_login_attributes(get_db(), METHOD) is None
    assert last_detail(app, "login_diagnostics_cleared") == f"method={METHOD}"
    assert admin.post("/admin/settings/auth/local/diagnostics/clear", data={"_csrf": token}).status_code == 404
