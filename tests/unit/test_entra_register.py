"""Registro automático en Entra ID (Graph simulado: se comprueba qué se pide y en qué orden)."""

import pytest

from storageweb.providers.entra import register as er
from tests.sso_helpers import make_jwt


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
    monkeypatch.setattr(er, "_request", fake)
    monkeypatch.setattr(er.time, "sleep", lambda s: None)
    return calls, answers


def test_register_full(graph):
    calls, _answers = graph
    result = er.register_app(make_jwt(tid="tenant-1", oid="admin-oid"), name="Archivos",
                             redirect_uri="https://files.example.com/auth/entraid/callback",
                             group_claims=True, require_assignment=True)
    assert result["tenant_id"] == "tenant-1" and result["client_id"] == "client-1"
    assert result["signin_consent"] == ["openid", "profile", "email", "User.Read"]
    assert result["client_secret"] == "s3cr3t" and result["warnings"] == []

    app = calls[0][2]
    assert calls[0][:2] == ("POST", "/applications")
    assert app["web"]["redirectUris"] == ["https://files.example.com/auth/entraid/callback"]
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

    monkeypatch.setattr(er, "_request", fake)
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

    monkeypatch.setattr(er, "_graph", failing)
    with pytest.raises(er.RegisterError) as exc:
        er.register_app(make_jwt(tid="t", oid="o"), name="StorageWeb", redirect_uri="https://x/auth/entraid/callback")
    assert "boom" in str(exc.value) and "Entra" in str(exc.value)



def test_repair_fixes_only_what_is_missing(graph):
    calls, answers = graph
    admin_role = {"id": "r-admin", "value": "StorageWeb.Admin", "displayName": "StorageWeb Admin", "isEnabled": True,
                  "allowedMemberTypes": ["User"], "description": "x"}
    app = {"id": "obj-1", "appId": "c1", "displayName": "StorageWeb", "web": {"redirectUris": ["https://old/cb"]},
           "appRoles": [admin_role],
           "requiredResourceAccess": [{"resourceAppId": er.GRAPH_APP_ID,
                                       "resourceAccess": [{"id": er.SIGN_IN_SCOPES["openid"], "type": "Scope"}]}]}
    answers[("GET", "/applications?")] = (200, {"value": [app]})
    generic = answers.pop(("GET", "/servicePrincipals?"))  # la consulta concreta tiene que ir antes que la genérica
    answers[("GET", "/servicePrincipals?$filter=appId eq 'c1'")] = (200, {"value": [{"id": "sp-1"}]})
    answers[("GET", "/servicePrincipals?")] = generic
    answers[("GET", "/oauth2PermissionGrants?")] = (200, {"value": []})
    answers[("POST", "/servicePrincipals/sp-1/appRoleAssignments")] = (201, {})
    answers[("POST", "/applications/obj-1/addPassword")] = (200, {"secretText": "nuevo", "endDateTime": "2028-01-01"})
    result = er.repair_app(make_jwt(tid="t"), "c1", redirect_uri="https://files/auth/entraid/callback", new_secret=True,
                           logout_url="https://files/auth/entraid/frontchannel-logout")
    assert result["warnings"] == []
    assert result["client_secret"]  # el secreto nuevo (el Graph simulado responde con uno fijo)
    patches = [b for m, p, b in calls if m == "PATCH" and p == "/applications/obj-1"]
    assert {"web": {"redirectUris": ["https://old/cb", "https://files/auth/entraid/callback"]}} in patches
    access = next(b for b in patches if "requiredResourceAccess" in b)["requiredResourceAccess"][0]["resourceAccess"]
    assert {(a["id"], a["type"]) for a in access} >= {(i, "Scope") for i in er.SIGN_IN_SCOPES.values()} | {
        (er.GROUP_READ_ALL, "Role"), (er.USER_READ_ALL, "Role")}
    assert {"web": {"logoutUrl": "https://files/auth/entraid/frontchannel-logout"}} in patches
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
    full = [{"id": i, "type": "Scope"} for i in er.SIGN_IN_SCOPES.values()] + [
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
    result = er.repair_app(make_jwt(tid="t"), "c1", redirect_uri="https://files/cb", logout_url="https://files/fc")
    assert result["fixed"] == [] and result["warnings"] == []
    assert result["signin_consent"] == list(er.SIGN_IN_SCOPES)  # ya estaba: se confirma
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
