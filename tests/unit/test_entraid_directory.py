"""El directorio de Entra ID (providers/entraid/directory.py, Microsoft simulado): nombres de grupos, renovación del
secreto y lectura de grupos; y el cliente de Graph de Personas → Importar: la página siguiente se compone aquí con el
$skiptoken (nunca con la dirección que llegue de fuera) y quién puede entrar si la aplicación exige asignación
(miembros directos de los grupos asignados)."""
from __future__ import annotations

import pytest

from storageweb.providers.entraid import directory as ed
from storageweb.providers.entraid import oauth2
from storageweb.providers.entraid import register as er
from tests.sso_helpers import entraid_cfg


# --------------------------------------------------------------------------- grupos y secreto

ECFG = {"tenant_id": "t1", "client_id": "c1", "client_secret": "s", "timeout_seconds": 5}
G1, G2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def graph(monkeypatch):
    calls = []
    answers = {}
    tokens = []

    def fake(method, url, *, token=None, form=None, body=None):
        path = url.replace(er.GRAPH, "")
        calls.append((method, path, body))
        for (m, prefix), answer in answers.items():
            if m == method and path.startswith(prefix):
                return answer
        return 200, {}

    def token_post(url, data, timeout):
        tokens.append(data)
        return {"access_token": "app-token"}

    monkeypatch.setattr(er.http, "_request", fake)
    monkeypatch.setattr(ed, "_request", fake)
    monkeypatch.setattr(oauth2, "_http_post", token_post)
    ed.clear_cache()
    yield calls, answers, tokens
    ed.clear_cache()


def test_names_for_with_cache(graph):
    calls, answers, tokens = graph
    answers[("POST", "/directoryObjects/getByIds")] = (200, {"value": [{"id": G1, "displayName": "Sistemas"}]})
    assert ed.names_for(ECFG, [G1, G2.upper(), "StorageWeb.Admin"]) == {G1: "Sistemas"}
    assert sorted(calls[0][2]["ids"]) == sorted([G1, G2]) and calls[0][2]["types"] == ["group"]
    assert "StorageWeb.Admin" not in str(calls[0][2]["ids"])        # los App Roles no se consultan
    assert ed.names_for(ECFG, [G1, G2]) == {G1: "Sistemas"} and len(calls) == 1   # caché (también del «no existe»)
    assert len(tokens) == 1 and tokens[0]["grant_type"] == "client_credentials"


def test_names_for_not_configured_or_forbidden(graph):
    calls, answers, _tokens = graph
    assert ed.names_for({"tenant_id": "t1"}, [G1]) == {} and calls == []
    answers[("POST", "/directoryObjects/getByIds")] = (403, {"error": {"message": "Insufficient privileges"}})
    assert ed.names_for(ECFG, [G1]) == {}


def test_search_groups(graph):
    calls, answers, _tokens = graph
    answers[("GET", "/groups?")] = (200, {"value": [{"id": G2.upper(), "displayName": "Ventas"},
                                                    {"id": G1, "displayName": "Administración"}]})
    assert ed.search_groups(ECFG, "a") == []                        # mínimo dos letras
    found = ed.search_groups(ECFG, "Ad'm")
    assert [g["label"] for g in found] == ["Administración", "Ventas"] and found[1]["external_id"] == G2
    assert "startswith(displayName,'Ad%27%27m')" in calls[0][1]
    assert ed.names_for(ECFG, [G2]) == {G2: "Ventas"} and len(calls) == 1      # la búsqueda alimenta la caché


def test_rotate_secret(graph):
    calls, answers, _tokens = graph
    answers[("GET", "/applications?")] = (200, {"value": [{"id": "obj-1", "appId": "c1", "displayName": "Archivos"}]})
    answers[("POST", "/applications/obj-1/addPassword")] = (200, {"secretText": "nuevo", "endDateTime": "2029-01-01T00:00:00Z"})
    assert er.rotate_secret("tok", "c1") == {"client_secret": "nuevo", "secret_expires_at": "2029-01-01T00:00:00Z"}
    answers[("GET", "/applications?")] = (200, {"value": []})
    with pytest.raises(er.RegisterError, match="no existe"):
        er.rotate_secret("tok", "c1")


def test_grant_group_read_adds_permission_once(graph):
    calls, answers, _tokens = graph
    answers[("GET", "/applications?")] = (200, {"value": [{"id": "obj-1", "appId": "c1", "requiredResourceAccess": [
        {"resourceAppId": er.GRAPH_APP_ID, "resourceAccess": [{"id": er.LOGIN_SCOPES["openid"], "type": "Scope"}]}]}]})
    answers[("GET", "/servicePrincipals?$filter=appId eq 'c1'")] = (200, {"value": [{"id": "sp-app"}]})
    answers[("GET", "/servicePrincipals?$filter=appId eq '00000003")] = (200, {"value": [{"id": "sp-graph"}]})
    answers[("POST", "/servicePrincipals/sp-app/appRoleAssignments")] = (
        400, {"error": {"message": "Permission being assigned already exists on the object"}})
    er.grant_group_read("tok", "c1")                                 # «ya existe» no es error
    patch = next(b for m, p, b in calls if m == "PATCH")
    graph_access = patch["requiredResourceAccess"][0]["resourceAccess"]
    assert {"id": er.GROUP_READ_ALL, "type": "Role"} in graph_access and len(graph_access) == 4
    assert {"id": er.USER_READ_ALL, "type": "Role"} in graph_access
    assert {"id": er.APPLICATION_READ_ALL, "type": "Role"} in graph_access     # si exige asignación (Importar)
    assigned = [b["appRoleId"] for m, p, b in calls if p.endswith("/appRoleAssignments")]
    assert assigned == [er.GROUP_READ_ALL, er.USER_READ_ALL, er.APPLICATION_READ_ALL]


def test_info_for_brings_the_description(graph):
    calls, answers, _tokens = graph
    answers[("POST", "/directoryObjects/getByIds")] = (200, {"value": [
        {"id": G1, "displayName": "Sistemas", "description": " Equipo de IT "}]})
    assert ed.info_for(ECFG, [G1]) == {G1: {"label": "Sistemas", "description": "Equipo de IT", "kind": "group"}}
    assert ed.names_for(ECFG, [G1]) == {G1: "Sistemas"} and len(calls) == 1      # misma caché
    answers[("GET", "/groups?")] = (200, {"value": [{"id": G2, "displayName": "Ventas", "description": None}]})
    assert ed.search_groups(ECFG, "Ven") == [{"external_id": G2, "label": "Ventas", "description": "", "kind": "group"}]
    assert "$select=id,displayName,description,groupTypes,securityEnabled" in calls[-1][1]


def test_group_kinds(graph):
    """El tipo de cada grupo, para el buscador de los ajustes: de Microsoft 365, de seguridad o sin saberlo."""
    assert ed._kind({"groupTypes": ["Unified"], "securityEnabled": True}) == "m365"
    assert ed._kind({"groupTypes": [], "securityEnabled": True}) == "security"
    assert ed._kind({"groupTypes": None, "securityEnabled": False}) == "group"
    assert ed._kind({}) == "group"
    calls, answers, _tokens = graph
    answers[("GET", "/groups?")] = (200, {"value": [
        {"id": G1, "displayName": "Sistemas", "groupTypes": [], "securityEnabled": True},
        {"id": G2, "displayName": "Ventas", "groupTypes": ["Unified"], "securityEnabled": False}]})
    assert [g["kind"] for g in ed.search_groups(ECFG, "Si")] == ["security", "m365"]
    assert ed.info_for(ECFG, [G2]) == {G2: {"label": "Ventas", "description": "", "kind": "m365"}}   # en la caché


def test_app_roles_of_the_application(graph):
    """Los App Roles activos de la aplicación, ordenados por valor; una lectura por minuto como mucho."""
    calls, answers, _tokens = graph
    answers[("GET", "/servicePrincipals?")] = (200, {"value": [{"appRoles": [
        {"value": "StorageWeb.User", "displayName": "StorageWeb User", "description": " Usuarios ", "isEnabled": True},
        {"value": "Auditores", "displayName": "Auditores", "isEnabled": True},
        {"value": "Viejo", "displayName": "Viejo", "isEnabled": False},          # desactivado: Microsoft no lo manda
        {"displayName": "Sin valor", "isEnabled": True}]}]})                    # sin valor: no llega en el token
    roles = ed.app_roles(ECFG)
    assert roles == [{"value": "Auditores", "label": "Auditores", "description": ""},
                     {"value": "StorageWeb.User", "label": "StorageWeb User", "description": "Usuarios"}]
    assert calls[-1][1] == "/servicePrincipals?$filter=appId eq 'c1'&$select=appRoles"
    assert ed.app_roles(ECFG) == roles and len(calls) == 1                     # de la caché
    ed.clear_cache()
    answers[("GET", "/servicePrincipals?")] = (403, {"error": {"message": "Insufficient privileges"}})
    assert ed.app_roles(ECFG) is None                                           # sin Application.Read.All
    assert ed.app_roles({**ECFG, "client_secret": ""}) is None                  # sin directorio, ni se pregunta


def test_without_network_the_directory_answers_empty(graph, monkeypatch):
    # Sin red (o Microsoft caído) el token de aplicación falla con SSOError: las páginas que muestran nombres de
    # grupos no deben romperse (salió como error 500 en Grupos y en Inicio de sesión)
    from storageweb.providers.base import SSOError

    def down(url, data, timeout):
        raise SSOError("network_error", "No se pudo contactar con el proveedor")

    monkeypatch.setattr(oauth2, "_http_post", down)
    assert ed.names_for(ECFG, [G1]) == {}
    assert ed.info_for(ECFG, [G1]) == {}
    assert ed.search_groups(ECFG, "Ventas") is None          # «no se pudo leer» (el buscador del alta: vacío)
    assert ed.list_groups(ECFG) is None


def test_list_groups_by_pages(graph):
    calls, answers, _tokens = graph
    answers[("GET", "/groups?")] = (200, {"value": [{"id": G1.upper(), "displayName": "Sistemas", "description": "IT"}],
                                          "@odata.nextLink": "https://evil.example/x?$skiptoken=NEXT1"})
    groups, following = ed.list_groups(ECFG, "", 1)
    assert groups == [{"external_id": G1, "label": "Sistemas", "description": "IT", "kind": "group"}] and following == "NEXT1"
    assert calls[-1][1].startswith("/groups?$select=id,displayName,description,groupTypes,securityEnabled&$top=1"
                                   "&$orderby=displayName")
    ed.list_groups(ECFG, following, 1)
    assert calls[-1][1].endswith("$skiptoken=NEXT1")                      # la dirección la compone StorageWeb
    assert ed.list_groups(ECFG, "a b<script>", 1) is None
    assert ed.names_for(ECFG, [G1]) == {G1: "Sistemas"}                     # el nombre queda guardado


# --------------------------------------------------------------------------- importar personas

@pytest.fixture
def people_graph(monkeypatch):
    asked = []
    answers = {}

    def fake(method, url, token=None, body=None, form=None):
        asked.append(url)
        for prefix, answer in answers.items():
            if url.startswith(prefix):
                return answer
        return 404, {}

    monkeypatch.setattr(ed, "_request", fake)
    monkeypatch.setattr(ed, "app_token", lambda section: "tok")
    ed.clear_cache()
    return asked, answers


def test_next_page_uses_only_the_skiptoken(people_graph):
    asked, answers = people_graph
    answers[f"{ed.GRAPH}/users?"] = (200, {"value": [{"id": "a"}],
                                          "@odata.nextLink": "https://evil.example/steal?$skiptoken=ABC123&x=1"})
    users, following = ed.list_users(entraid_cfg(), "", 50)
    assert users == [{"id": "a"}] and following == "ABC123"
    ed.list_users(entraid_cfg(), following, 50)
    assert asked[-1].startswith(f"{ed.GRAPH}/users?") and "$skiptoken=ABC123" in asked[-1]
    assert "evil.example" not in "".join(asked)
    assert ed.list_users(entraid_cfg(), "a b<script>", 50) is None                  # un cursor que no lo parece


def test_who_can_sign_in_when_assignment_is_required(people_graph):
    _asked, answers = people_graph
    answers[f"{ed.GRAPH}/servicePrincipals?"] = (200, {"value": [{"id": "sp1", "appRoleAssignmentRequired": True}]})
    answers[f"{ed.GRAPH}/servicePrincipals/sp1/appRoleAssignedTo"] = (200, {"value": [
        {"principalId": "U-DIRECT", "principalType": "User"}, {"principalId": "g1", "principalType": "Group"}]})
    answers[f"{ed.GRAPH}/groups/g1/members"] = (200, {"value": [{"id": "U-MEMBER"}]})
    info = ed.assignment(entraid_cfg())
    assert ed.assigned("u-direct", info) and ed.assigned("U-MEMBER", info) and not ed.assigned("otra", info)
    ed.clear_cache()
    answers[f"{ed.GRAPH}/servicePrincipals?"] = (200, {"value": [{"id": "sp1", "appRoleAssignmentRequired": False}]})
    assert ed.assigned("cualquiera", ed.assignment(entraid_cfg()))
    ed.clear_cache()
    answers[f"{ed.GRAPH}/servicePrincipals?"] = (403, {"error": {"message": "Insufficient privileges"}})
    assert ed.assignment(entraid_cfg()) is None                                    # sin permiso: no se sabe
