"""Registrar StorageWeb en Entra ID (providers/entraid/register.py, Graph simulado: qué se pide y en qué orden): la
aplicación de OpenID Connect y la aplicación SAML, como la guía de Microsoft «Configure SAML-based single sign-on using
Microsoft Graph»."""
import pytest

from storageweb.providers.entraid import register as er
from tests.helpers import P
from tests.sso_helpers import ENTRAID_KEY, make_jwt


# --------------------------------------------------------------------------- OpenID Connect

@pytest.fixture
def graph(monkeypatch):
    """Registra cada petición y responde según la ruta."""
    calls = []
    answers = {}

    def fake(method, url, *, token=None, form=None, body=None):
        path = url.replace(er.GRAPH, "")
        calls.append((method, path, body or form))
        for (m, prefix), answer in answers.items():
            if m == method and path.startswith(prefix):
                return answer(body) if callable(answer) else answer
        return 200, {}

    answers[("POST", "/applications/")] = (200, {"secretText": "s3cr3t", "endDateTime": "2028-11-13T00:00:00Z"})
    answers[("POST", "/applications")] = (201, {"id": "obj-1", "appId": "client-1"})
    answers[("POST", "/servicePrincipals/")] = (201, {})
    answers[("POST", "/servicePrincipals")] = (201, {"id": "sp-1"})
    answers[("GET", "/servicePrincipals?")] = (200, {"value": [{"id": "graph-sp"}]})
    answers[("POST", "/oauth2PermissionGrants")] = (201, {})
    monkeypatch.setattr(er.http, "_request", fake)
    monkeypatch.setattr(er.steps.time, "sleep", lambda s: None)
    return calls, answers


def test_register_full(graph):
    calls, _answers = graph
    result = er.register_app(make_jwt(tid="tenant-1", oid="admin-oid"), name="Archivos",
                             redirect_uri=f"https://files.example.com/auth/{ENTRAID_KEY}/callback",
                             group_claims=True, require_assignment=True)
    assert result["tenant_id"] == "tenant-1" and result["client_id"] == "client-1"
    assert result["login_consent"] == ["openid", "profile", "email", "User.Read"]
    assert result["client_secret"] == "s3cr3t" and result["warnings"] == []

    app = calls[0][2]
    assert calls[0][:2] == ("POST", "/applications")
    assert app["web"]["redirectUris"] == [f"https://files.example.com/auth/{ENTRAID_KEY}/callback"]
    assert app["signInAudience"] == "AzureADMyOrg" and app["groupMembershipClaims"] == "SecurityGroup"
    assert {r["value"] for r in app["appRoles"]} == {"StorageWeb.Admin", "StorageWeb.User", "StorageWeb.None"}
    assert result["role_mappings"] == {"StorageWeb.Admin": "admin", "StorageWeb.User": "user", "StorageWeb.None": "none"}
    paths = [(m, p.split("?")[0]) for m, p, _b in calls]
    assert ("PATCH", "/servicePrincipals/sp-1") in paths                       # asignación requerida
    grant = next(b for m, p, b in calls if p == "/oauth2PermissionGrants")
    assert grant["consentType"] == "AllPrincipals" and grant["scope"] == "openid profile email User.Read"
    assign = next(b for m, p, b in calls if p.endswith("/appRoleAssignedTo"))
    admin_role = next(r["id"] for r in app["appRoles"] if r["value"] == "StorageWeb.Admin")
    assert assign == {"principalId": "admin-oid", "resourceId": "sp-1", "appRoleId": admin_role}


def test_register_minimal_and_best_effort_warnings(graph):
    calls, answers = graph
    answers[("POST", "/oauth2PermissionGrants")] = (403, {"error": {"message": "Insufficient privileges"}})
    result = er.register_app(make_jwt(tid="t", oid="o"), name="X", redirect_uri="https://x/cb", app_roles=False)
    assert result["client_secret"] == "s3cr3t"
    assert len(result["warnings"]) == 1 and "Insufficient privileges" in result["warnings"][0]
    assert not any(p.endswith("/appRoleAssignedTo") for _m, p, _b in calls)
    assert "groupMembershipClaims" not in calls[0][2] and calls[0][2]["appRoles"] == []


def test_register_fails_without_tenant(graph):
    with pytest.raises(er.RegisterError):
        er.register_app("no-es-un-jwt", name="X", redirect_uri="https://x/cb")


def test_register_app_creation_error(graph):
    _calls, answers = graph
    answers[("POST", "/applications")] = (403, {"error": {"message": "Authorization_RequestDenied"}})
    with pytest.raises(er.RegisterError, match="Authorization_RequestDenied"):
        er.register_app(make_jwt(tid="t"), name="X", redirect_uri="https://x/cb")


def test_device_start_and_poll(monkeypatch):
    sent = []

    def fake(method, url, *, token=None, form=None, body=None):
        sent.append((url, form))
        if url.endswith("/devicecode"):
            return 200, {"device_code": "dc", "user_code": "ABCD-1234", "verification_uri": "https://microsoft.com/devicelogin"}
        return 400, {"error": "authorization_pending"}

    monkeypatch.setattr(er.http, "_request", fake)
    assert er.device_start()["user_code"] == "ABCD-1234"
    assert "Application.ReadWrite.All" in sent[0][1]["scope"] and sent[0][1]["client_id"] == er.DEVICE_CLIENT_ID
    assert er.device_poll("dc") == {"error": "authorization_pending"}
    assert sent[1][1]["grant_type"] == "urn:ietf:params:oauth:grant-type:device_code"


def test_graph_urls_are_encoded_before_sending(monkeypatch):
    """Las consultas de Graph llevan espacios y comillas ($filter=appId eq '…'): Python 3.14 rechaza esas URLs
    sin codificar. Se prueba hasta la petición HTTP (los demás tests sustituyen _request entero)."""
    from tests.helpers import fake_http
    asked = fake_http(monkeypatch, lambda method, url, body: (200, {"value": [{"id": "sp-graph"}]}))
    assert er._graph_sp_id("token") == "sp-graph"
    sent = [url for _method, url, _body in asked]
    assert " " not in sent[0] and "appId%20eq%20'00000003-0000-0000-c000-000000000000'" in sent[0]
    assert "$filter=" in sent[0] and "&$select=id" in sent[0]
    # Lo ya codificado no se codifica dos veces (la búsqueda de grupos codifica el texto antes)
    er._request("GET", f"{er.GRAPH}/groups?$filter=startswith(displayName,'caf%C3%A9')")
    assert asked[-1][1].endswith("startswith(displayName,'caf%C3%A9')")


def test_connection_errors_become_register_errors(monkeypatch):
    from storageweb.httpclient import HTTPFailure
    from tests.helpers import fake_http
    fake_http(monkeypatch, lambda method, url, body: HTTPFailure("graph.microsoft.com: bad"))
    with pytest.raises(er.RegisterError):
        er._request("GET", f"{er.GRAPH}/x")
    # Una respuesta correcta que no es JSON, también (un proxy que contesta otra cosa)
    fake_http(monkeypatch, lambda method, url, body: (200, b"<html>proxy</html>"))
    with pytest.raises(er.RegisterError):
        er._request("GET", f"{er.GRAPH}/x")


def test_failure_after_creating_the_app_names_it(graph, monkeypatch):
    """Si algo falla después de crear la aplicación, el mensaje dice cuál quedó creada para borrarla."""
    original = er._graph

    def failing(method, path, token, body=None, ok=(200, 201, 204)):
        if path.endswith("/addPassword"):
            raise er.RegisterError("boom")
        return original(method, path, token, body, ok)

    monkeypatch.setattr(er.http, "_graph", failing)
    with pytest.raises(er.RegisterError) as exc:
        er.register_app(make_jwt(tid="t", oid="o"), name="StorageWeb", redirect_uri=f"https://x/auth/{ENTRAID_KEY}/callback")
    assert "boom" in str(exc.value) and "Entra" in str(exc.value)



def test_repair_fixes_only_what_is_missing(graph):
    calls, answers = graph
    admin_role = {"id": "r-admin", "value": "StorageWeb.Admin", "displayName": "StorageWeb Admin", "isEnabled": True,
                  "allowedMemberTypes": ["User"], "description": "x"}
    app = {"id": "obj-1", "appId": "c1", "displayName": "StorageWeb", "web": {"redirectUris": ["https://old/cb"]},
           "appRoles": [admin_role],
           "requiredResourceAccess": [{"resourceAppId": er.GRAPH_APP_ID,
                                       "resourceAccess": [{"id": er.LOGIN_SCOPES["openid"], "type": "Scope"}]}]}
    answers[("GET", "/applications?")] = (200, {"value": [app]})
    generic = answers.pop(("GET", "/servicePrincipals?"))  # la consulta concreta tiene que ir antes que la genérica
    answers[("GET", "/servicePrincipals?$filter=appId eq 'c1'")] = (200, {"value": [{"id": "sp-1"}]})
    answers[("GET", "/servicePrincipals?")] = generic
    answers[("GET", "/oauth2PermissionGrants?")] = (200, {"value": []})
    answers[("POST", "/servicePrincipals/sp-1/appRoleAssignments")] = (201, {})
    answers[("POST", "/applications/obj-1/addPassword")] = (200, {"secretText": "nuevo", "endDateTime": "2028-01-01"})
    result = er.repair_app(make_jwt(tid="t"), "c1", redirect_uri=f"https://files/auth/{ENTRAID_KEY}/callback", new_secret=True,
                           frontchannel_logout_url=f"https://files/auth/{ENTRAID_KEY}/frontchannel-logout")
    assert result["warnings"] == []
    assert result["client_secret"]  # el secreto nuevo (el Graph simulado responde con uno fijo)
    patches = [b for m, p, b in calls if m == "PATCH" and p == "/applications/obj-1"]
    assert {"web": {"redirectUris": ["https://old/cb", f"https://files/auth/{ENTRAID_KEY}/callback"]}} in patches
    access = next(b for b in patches if "requiredResourceAccess" in b)["requiredResourceAccess"][0]["resourceAccess"]
    assert {(a["id"], a["type"]) for a in access} >= {(i, "Scope") for i in er.LOGIN_SCOPES.values()} | {
        (er.GROUP_READ_ALL, "Role"), (er.USER_READ_ALL, "Role")}
    assert {"web": {"logoutUrl": f"https://files/auth/{ENTRAID_KEY}/frontchannel-logout"}} in patches
    claims = next(b for b in patches if "optionalClaims" in b)["optionalClaims"]["idToken"]
    assert {c["name"] for c in claims} == {"email", "sid"}
    grant = next(b for m, p, b in calls if m == "POST" and p == "/oauth2PermissionGrants")
    assert grant["consentType"] == "AllPrincipals" and grant["clientId"] == "sp-1"
    # La API para entrar desde VS Code con la cuenta de Windows: URI, permiso y VS Code autorizado
    api = [b["api"] for b in patches if "api" in b]
    assert {"identifierUris": ["api://c1"]} in patches
    assert any(a.get("oauth2PermissionScopes", [{}])[0].get("value") == "access_as_user" for a in api)
    assert any(a.get("preAuthorizedApplications", [{}])[0].get("appId") == er.VSCODE_CLIENT_ID for a in api)
    # Los App Roles que faltaban, sin tocar el que ya había (ni su id: las asignaciones van por él)
    roles = next(b for b in patches if "appRoles" in b)["appRoles"]
    assert roles[0] == admin_role and {r["value"] for r in roles[1:]} == {"StorageWeb.User", "StorageWeb.None"}
    assert result["role_mappings"] == er.ROLE_MAPPINGS
    # redirect, cierre de sesión, App Roles, claims, permisos, consentimiento, Group.Read.All, User.Read.All,
    # Application.Read.All, URI de la API, su permiso, VS Code autorizado, secreto
    assert len(result["fixed"]) == 13


def test_repair_leaves_a_correct_app_alone(graph):
    calls, answers = graph
    full = [{"id": i, "type": "Scope"} for i in er.LOGIN_SCOPES.values()] + [
        {"id": er.GROUP_READ_ALL, "type": "Role"}, {"id": er.USER_READ_ALL, "type": "Role"},
        {"id": er.APPLICATION_READ_ALL, "type": "Role"}]
    app = {"id": "obj-1", "appId": "c1", "web": {"redirectUris": ["https://files/cb"], "logoutUrl": "https://files/fc"},
           "requiredResourceAccess": [{"resourceAppId": er.GRAPH_APP_ID, "resourceAccess": full}],
           "optionalClaims": {"idToken": [{"name": "email"}, {"name": "sid"}, {"name": "groups"}]},
           "identifierUris": ["api://c1"],
           "appRoles": [{"id": f"r{i}", "value": value.upper()} for i, (value, _l, _r) in enumerate(er.APP_ROLES)],
           "api": {"requestedAccessTokenVersion": 2,
                   "oauth2PermissionScopes": [{"id": "s1", "value": "access_as_user"}],
                   "preAuthorizedApplications": [{"appId": er.VSCODE_CLIENT_ID, "delegatedPermissionIds": ["s1"]}]}}
    answers[("GET", "/applications?")] = (200, {"value": [app]})
    answers[("GET", "/oauth2PermissionGrants?")] = (200, {"value": [
        {"id": "g1", "consentType": "AllPrincipals", "scope": "openid profile email User.Read"}]})
    answers[("POST", "/servicePrincipals/")] = (400, {"error": {"message": "Permission already exists"}})
    result = er.repair_app(make_jwt(tid="t"), "c1", redirect_uri="https://files/cb", frontchannel_logout_url="https://files/fc")
    assert result["fixed"] == [] and result["warnings"] == []
    assert result["login_consent"] == list(er.LOGIN_SCOPES)  # ya estaba: se confirma
    assert not [c for c in calls if c[0] in ("PATCH", "POST") and c[1].startswith("/applications")]
    # La parte de VS Code lee lo que la aplicación ya expone: sin ello, sustituiría el permiso activo (Entra lo niega)
    assert any(c[0] == "GET" and "api,identifierUris" in c[1] for c in calls)


def test_repair_keeps_going_when_one_step_fails(graph):
    calls, answers = graph
    answers[("GET", "/applications?")] = (200, {"value": [{"id": "obj-1", "appId": "c1", "web": {"redirectUris": []},
                                                            "requiredResourceAccess": []}]})
    answers[("PATCH", "/applications/obj-1")] = (403, {"error": {"message": "Insufficient privileges"}})
    answers[("GET", "/oauth2PermissionGrants?")] = (200, {"value": []})
    result = er.repair_app(make_jwt(tid="t"), "c1", redirect_uri="https://files/cb")
    assert any("Insufficient privileges" in w for w in result["warnings"])
    assert any(m == "POST" and p == "/oauth2PermissionGrants" for m, p, _b in calls), "sigue con el consentimiento"


def test_repair_describes_the_app_roles_created_with_the_old_text(graph):
    """Los App Roles de StorageWeb creados con la descripción de antes (solo repetía el nombre) pasan a la que dice qué
    da cada uno, sin tocar su id (las asignaciones van por él); una descripción escrita a mano se queda."""
    calls, answers = graph
    old = [{"id": f"r{i}", "value": value, "displayName": label, "isEnabled": True, "allowedMemberTypes": ["User"],
            "description": f"{label} de StorageWeb (DEV) - SSO"} for i, (value, label, _r) in enumerate(er.APP_ROLES)]
    old[1]["description"] = "La de nuestro equipo"                  # escrita a mano
    app = {"id": "obj-1", "appId": "c1", "displayName": "StorageWeb (DEV) - SSO", "web": {}, "appRoles": old}
    answers[("GET", "/applications?")] = (200, {"value": [app]})
    result = er.repair_app(make_jwt(tid="t"), "c1", redirect_uri="https://files/cb")
    roles = next(b for m, p, b in calls if m == "PATCH" and "appRoles" in b)["appRoles"]
    by_value = {r["value"]: r for r in roles}
    assert [r["id"] for r in roles] == ["r0", "r1", "r2"]                       # los mismos, sin crear otros
    assert "StorageWeb (DEV) - SSO" in by_value["StorageWeb.Admin"]["description"]
    assert by_value["StorageWeb.Admin"]["description"] != old[0]["description"]
    assert by_value["StorageWeb.User"]["description"] == "La de nuestro equipo"
    assert any("StorageWeb.Admin" in f and "StorageWeb.None" in f for f in result["fixed"])



def test_a_redirect_from_microsoft_is_not_an_answer(monkeypatch):
    """Las redirecciones no se siguen; una de Microsoft no es una respuesta de la API (sin cuerpo, el sondeo del código
    de dispositivo la tomaría por «sin token» y daría el flujo por acabado): es RegisterError, y el sondeo sigue."""
    from tests.helpers import fake_http
    fake_http(monkeypatch, lambda method, url, body: (302, b""))
    with pytest.raises(er.RegisterError, match="302"):
        er.device_poll("dc")


# --------------------------------------------------------------------------- SAML

ENTITY = f"https://files.example.com/auth/saml-{P('entra')}/metadata"
ACS = f"https://files.example.com/auth/saml-{P('entra')}/callback"
TEMPLATE_ROLES = [{"id": "r-user", "value": None, "displayName": "User"},
                  {"id": "r-msiam", "value": "msiam_access", "displayName": "msiam_access"}]


@pytest.fixture
def saml_graph(monkeypatch):
    calls, answers = [], {}

    def fake(method, url, *, token=None, form=None, body=None):
        path = url.replace(er.GRAPH, "")
        calls.append((method, path, body))
        for (m, prefix), answer in answers.items():
            if m == method and path.startswith(prefix):
                return answer(body) if callable(answer) else answer
        return 204, {}

    answers[("POST", "/applicationTemplates/")] = (201, {
        "application": {"objectId": "obj-1", "appId": "client-1"}, "servicePrincipal": {"objectId": "sp-1"}})
    answers[("GET", "/applications/obj-1")] = (200, {"appRoles": TEMPLATE_ROLES})
    answers[("POST", "/servicePrincipals/sp-1/addTokenSigningCertificate")] = (200, {
        "thumbprint": "AB12", "endDateTime": "2029-12-01T00:00:00Z"})
    answers[("POST", "/servicePrincipals/sp-1/appRoleAssignedTo")] = (201, {})
    monkeypatch.setattr(er.http, "_request", fake)
    monkeypatch.setattr(er.saml_app.time, "sleep", lambda s: None)
    return calls, answers


def test_register_saml_app(saml_graph):
    calls, _answers = saml_graph
    result = er.register_saml_app(make_jwt(tid="tenant-1", oid="admin-oid"), name="Archivos", entity_id=ENTITY,
                                  acs_url=ACS, group_claims=True, require_assignment=True)
    paths = [(m, p) for m, p, _b in calls]
    # 1 · desde la plantilla «no de la galería» (aplicación y aplicación empresarial a la vez)
    assert paths[0] == ("POST", f"/applicationTemplates/{er.NON_GALLERY_TEMPLATE}/instantiate")
    assert calls[0][2] == {"displayName": "Archivos"}
    # 2 · modo SAML y asignación requerida
    sp = next(b for m, p, b in calls if (m, p) == ("PATCH", "/servicePrincipals/sp-1") and "preferredSingleSignOnMode" in b)
    assert sp == {"preferredSingleSignOnMode": "saml", "appRoleAssignmentRequired": True}
    # 3 · su identificador, su dirección de vuelta, los grupos y los App Roles (los de la plantilla se quedan)
    app = next(b for m, p, b in calls if (m, p) == ("PATCH", "/applications/obj-1"))
    assert app["identifierUris"] == [ENTITY] and app["web"] == {"redirectUris": [ACS]}
    assert app["groupMembershipClaims"] == "SecurityGroup"
    values = [r["value"] for r in app["appRoles"]]
    assert values[:2] == [None, "msiam_access"] and values[2:] == ["StorageWeb.Admin", "StorageWeb.User", "StorageWeb.None"]
    # 4 · el certificado de firma, el activo
    cert = next(b for m, p, b in calls if p.endswith("/addTokenSigningCertificate"))
    assert cert["displayName"] == "CN=Archivos"
    assert ("PATCH", "/servicePrincipals/sp-1") in paths
    assert any(b == {"preferredTokenSigningKeyThumbprint": "AB12"} for _m, _p, b in calls)
    # 5 · quien la registra, StorageWeb.Admin
    assign = next(b for m, p, b in calls if p.endswith("/appRoleAssignedTo"))
    admin_role = next(r["id"] for r in app["appRoles"] if r["value"] == "StorageWeb.Admin")
    assert assign == {"principalId": "admin-oid", "resourceId": "sp-1", "appRoleId": admin_role}

    # 6 · la API para VS Code (la cuenta de Windows): su identificador se añade, sin quitar el Entity ID
    assert {"identifierUris": [ENTITY, "api://client-1"]} in [b for m, p, b in calls if m == "PATCH"]
    assert result["tenant_id"] == "tenant-1" and result["client_id"] == "client-1"
    assert result["metadata_url"] == ("https://login.microsoftonline.com/tenant-1/federationmetadata/2007-06/"
                                      "federationmetadata.xml?appid=client-1")
    assert result["cert_expires_at"] == "2029-12-01T00:00:00Z" and result["warnings"] == []
    assert result["role_mappings"] == {"StorageWeb.Admin": "admin", "StorageWeb.User": "user", "StorageWeb.None": "none"}


def test_register_saml_waits_for_graph_to_see_it(saml_graph):
    """Lo recién creado tarda en verse: un 404 al principio se reintenta (y no cuenta como error)."""
    calls, answers = saml_graph
    seen = {"n": 0}

    def later(body):
        seen["n"] += 1
        return (404, {"error": {"message": "Resource does not exist"}}) if seen["n"] < 3 else (204, {})
    answers[("PATCH", "/servicePrincipals/sp-1")] = later
    result = er.register_saml_app(make_jwt(tid="t", oid="o"), name="X", entity_id=ENTITY, acs_url=ACS, app_roles=False)
    assert result["client_id"] == "client-1" and seen["n"] >= 3
    assert not any(p.endswith("/appRoleAssignedTo") for _m, p, _b in calls)     # sin App Roles, nada que asignar


def test_register_saml_says_what_to_delete_when_it_fails_after_creating(saml_graph):
    _calls, answers = saml_graph
    answers[("POST", "/servicePrincipals/sp-1/addTokenSigningCertificate")] = (403, {"error": {"message": "Prohibido"}})
    with pytest.raises(er.RegisterError) as exc:
        er.register_saml_app(make_jwt(tid="t", oid="o"), name="X", entity_id=ENTITY, acs_url=ACS)
    assert "client-1" in str(exc.value) and "Prohibido" in str(exc.value)


def test_renew_saml_certificate(saml_graph):
    calls, answers = saml_graph
    answers[("GET", "/applications?")] = (200, {"value": [{"id": "obj-1", "appId": "client-1", "displayName": "Archivos"}]})
    answers[("GET", "/servicePrincipals?")] = (200, {"value": [{"id": "sp-1"}]})
    result = er.rotate_saml_certificate(make_jwt(tid="tenant-1"), "client-1")
    assert result == {"cert_expires_at": "2029-12-01T00:00:00Z", "cert_thumbprint": "ab12", "tenant_id": "tenant-1",
                      "metadata_url": er.saml_metadata_url("tenant-1", "client-1")}
    assert any(b == {"preferredTokenSigningKeyThumbprint": "AB12"} for _m, _p, b in calls)


def test_signing_ok_reads_the_thumbprint_as_graph_sends_it():
    """``preferredTokenSigningKeyThumbprint`` va en hexadecimal; el ``customKeyIdentifier`` de sus keyCredentials, en
    base64 (es binario): un certificado vigente no se toma por caducado (Reparar creaba otro cada vez)."""
    import base64
    import datetime as dt
    thumb = "2AD39A5E7EFC50AC5AE10C2A4ED4C5D73ED78F9D"
    later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=900)).strftime("%Y-%m-%dT%H:%M:%SZ")
    as_graph = base64.b64encode(bytes.fromhex(thumb)).decode()
    sp = {"preferredTokenSigningKeyThumbprint": thumb, "keyCredentials": [
        {"usage": "Verify", "customKeyIdentifier": as_graph, "endDateTime": later},
        {"usage": "Sign", "customKeyIdentifier": as_graph, "endDateTime": later}]}
    assert er._signing_ok(sp)
    assert er._signing_ok({**sp, "keyCredentials": [{"usage": "Sign", "customKeyIdentifier": thumb.lower(), "endDateTime": later}]})
    other = base64.b64encode(bytes.fromhex("11" * 20)).decode()
    assert not er._signing_ok({**sp, "keyCredentials": [{"usage": "Sign", "customKeyIdentifier": other, "endDateTime": later}]})
    soon = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert not er._signing_ok({**sp, "keyCredentials": [{"usage": "Sign", "customKeyIdentifier": as_graph, "endDateTime": soon}]})


def test_repair_saml_app_only_fixes_what_is_missing(saml_graph):
    calls, answers = saml_graph
    answers[("GET", "/applications?")] = (200, {"value": [{
        "id": "obj-1", "appId": "client-1", "displayName": "Archivos", "identifierUris": ["https://otro/"],
        "web": {"redirectUris": [ACS]}, "appRoles": TEMPLATE_ROLES}]})
    answers[("GET", "/servicePrincipals?")] = (200, {"value": [{"id": "sp-1"}]})
    answers[("GET", "/servicePrincipals/sp-1")] = (200, {
        "preferredSingleSignOnMode": "saml", "preferredTokenSigningKeyThumbprint": "OLD",
        "keyCredentials": [{"usage": "Sign", "customKeyIdentifier": "OLD", "endDateTime": "2020-01-01T00:00:00Z"}]})
    result = er.repair_saml_app(make_jwt(tid="tenant-1"), "client-1", entity_id=ENTITY, acs_url=ACS, cert_months=12)
    patches = [(p, b) for m, p, b in calls if m == "PATCH"]
    assert ("/applications/obj-1", {"identifierUris": ["https://otro/", ENTITY]}) in patches      # el suyo, añadido
    assert ("/applications/obj-1", {"identifierUris": ["https://otro/", ENTITY, "api://client-1"]}) in patches  # VS Code
    assert not any("web" in b for _p, b in patches)                       # su dirección de vuelta ya estaba
    assert not any(b.get("preferredSingleSignOnMode") for _p, b in patches)                      # ya era SAML
    assert any(p.endswith("/addTokenSigningCertificate") for _m, p, _b in calls)                 # el suyo, caducado
    assert result["fixed"][:3] == ["su identificador (Entity ID)", "App Roles StorageWeb.Admin, StorageWeb.User, "
                                   "StorageWeb.None", "un certificado de firma nuevo"]
    assert result["warnings"] == [] and result["metadata_url"] == er.saml_metadata_url("tenant-1", "client-1")


def test_certificate_months(saml_graph):
    calls, _answers = saml_graph
    er.register_saml_app(make_jwt(tid="t", oid="o"), name="X", entity_id=ENTITY, acs_url=ACS, cert_months=6)
    cert = next(b for m, p, b in calls if p.endswith("/addTokenSigningCertificate"))
    from datetime import datetime, timezone
    days = (datetime.fromisoformat(cert["endDateTime"]) - datetime.now(timezone.utc)).days
    assert 178 <= days <= 180
    assert er.cert_months(99) == 36 and er.cert_months(0) == 36 and er.cert_months("x") == 36 and er.cert_months(1) == 1
