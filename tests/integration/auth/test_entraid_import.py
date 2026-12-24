"""Personas → Importar de Microsoft Entra ID: buscar en el directorio e importar antes de que entren, con el mismo
nombre e identificador que les daría su primer inicio de sesión (que luego enlaza con esa cuenta). Graph simulado."""
from __future__ import annotations

import pytest

from storageweb.db.repositories import users
from storageweb.providers.entraid import directory as entraid_directory
from storageweb.web.context import get_db
from tests.helpers import add_user, last_audit, signed_in
from tests.sso_helpers import ENTRAID_KEY, sso_login

G_IT = "22222222-2222-2222-2222-222222222222"
JUAN = {"id": "oid-juan", "displayName": "Juan Pérez", "userPrincipalName": "Juan@Contoso.com",
        "mail": "juan@contoso.com", "accountEnabled": True, "jobTitle": "Técnico", "department": "IT"}
PEDRO = {"id": "oid-pedro", "displayName": "Pedro Ruiz", "userPrincipalName": "pedro@contoso.com",
         "mail": "pedro@contoso.com", "accountEnabled": True}


@pytest.fixture
def graph(monkeypatch):
    class Graph:
        people = {"oid-juan": JUAN, "oid-pedro": PEDRO}
        groups: list | None = [G_IT]
        searched: list = []

    g = Graph()
    g.searched = []
    monkeypatch.setattr(entraid_directory, "search_users",
                        lambda section, text, limit=25: (g.searched.append(text), [
                            u for u in g.people.values()
                            if u["displayName"].lower().startswith(text.lower())
                            or u["userPrincipalName"].lower().startswith(text.lower())])[1])
    monkeypatch.setattr(entraid_directory, "get_user", lambda section, oid: g.people.get(oid))
    monkeypatch.setattr(entraid_directory, "member_groups", lambda section, oid: g.groups)
    g.assignment = {"required": False, "users": set()}
    monkeypatch.setattr(entraid_directory, "assignment", lambda section: g.assignment)

    def pages(section, skiptoken="", page_size=50):
        everyone = sorted(g.people.values(), key=lambda u: u["displayName"])
        start = int(skiptoken or 0)
        chunk = everyone[start:start + 1]                       # una por página: se ve la carga al bajar
        return chunk, (str(start + 1) if start + 1 < len(everyone) else "")
    monkeypatch.setattr(entraid_directory, "list_users", pages)
    return g


def _admin(app):
    return signed_in(app, "root", role="admin", csrf_url="/admin/users/list")


def test_search_and_import_before_they_sign_in(entraid_app, graph, token_endpoint):
    app = entraid_app(role_mappings={G_IT: "admin"})
    client, token = _admin(app)
    listing = client.get("/admin/users/list").get_data(as_text=True)
    assert "Importar de Entra ID" in listing and f"/admin/users/import?method={ENTRAID_KEY}" in listing
    page = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "q": "ju", "search_only": "1"}
                       ).get_data(as_text=True)
    assert "Juan Pérez" in page and "juan@contoso.com" in page and "Técnico · IT" in page and "Pedro" not in page
    assert graph.searched == ["ju"]
    resp = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "q": "ju",
                                                    "external_id": "oid-juan"})
    assert resp.status_code == 302 and "/admin/users/import" in resp.location and "ju" not in resp.location
    # Lo buscado vuelve tras importar, sin ir en la URL
    assert 'value="ju"' in client.get(resp.location).get_data(as_text=True)
    with app.app_context():
        juan = users.get_by_external(get_db(), ENTRAID_KEY, "oid-juan")
    # El mismo nombre que le daría Microsoft (en minúsculas), su rol por el mapeo de grupos y sus grupos ya
    assert juan["username"] == "juan@contoso.com" and juan["role"] == "admin" and G_IT in juan["external_groups"]
    assert juan["display_name"] == "Juan Pérez"
    assert last_audit(app, "user_imported")["detail"] == f"method={ENTRAID_KEY} role=admin kind=created"
    again = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "oid-juan"},
                        follow_redirects=True).get_data(as_text=True)
    assert "ya está importada" in again
    assert "ya importada" in client.post("/admin/users/import", data={
        "_csrf": token, "method": ENTRAID_KEY, "q": "ju", "search_only": "1"}).get_data(as_text=True)
    # Su primer inicio de sesión entra en ESA cuenta (no crea otra)
    person = app.test_client()
    assert sso_login(person, token_endpoint).status_code == 302
    with app.app_context():
        assert len([u for u in users.list_all(get_db()) if u["source"] == ENTRAID_KEY]) == 1


def test_live_search_returns_only_the_results(entraid_app, graph):
    app = entraid_app()
    client, token = _admin(app)
    page = client.get("/admin/users/import").get_data(as_text=True)
    assert 'id="import-results"' in page and "/static/js/admin/directory-import.js" in page
    assert '<form method="post" action="/admin/users/import" class="card import-search"' in page   # nunca en la URL

    def live(text):
        return client.post("/admin/users/import", data={"method": ENTRAID_KEY, "q": text, "fragment": "results", "search_only": "1"},
                           headers={"X-CSRF-Token": token}).get_data(as_text=True)
    part = live("ju")
    assert "Juan Pérez" in part and "<html" not in part and 'name="external_id" value="oid-juan"' in part
    assert live("j").strip() == ""                                                                # menos de 2 letras


def test_the_browser_only_sends_the_identifier(entraid_app, graph):
    app = entraid_app()
    client, token = _admin(app)
    # Lo que diga el formulario aparte del identificador no cuenta: se vuelve a leer del directorio
    client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "oid-pedro",
                                             "username": "otro-nombre", "role": "admin"})
    with app.app_context():
        pedro = users.get_by_external(get_db(), ENTRAID_KEY, "oid-pedro")
    assert pedro["username"] == "pedro@contoso.com" and pedro["role"] == "none"
    page = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "no-existe"},
                       follow_redirects=True).get_data(as_text=True)
    assert "No se encontró a esa persona" in page


def test_not_in_the_allowed_groups(entraid_app, graph):
    app = entraid_app(allowed_groups=["99999999-9999-9999-9999-999999999999"])
    client, token = _admin(app)
    page = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "oid-juan"},
                       follow_redirects=True).get_data(as_text=True)
    assert "no está en los grupos que pueden entrar" in page                # no podría entrar: no se importa


def test_name_conflicts_and_linking(entraid_app, graph):
    app = entraid_app()
    client, token = _admin(app)
    add_user(app, "pedro@contoso.com")                                       # una local con el mismo nombre
    assert "el nombre ya existe" in client.post("/admin/users/import", data={
        "_csrf": token, "method": ENTRAID_KEY, "q": "pe", "search_only": "1"}).get_data(as_text=True)
    page = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "oid-pedro"},
                       follow_redirects=True).get_data(as_text=True)
    assert "Ya hay una cuenta llamada" in page
    add_user(app, "juan@contoso.com", source=ENTRAID_KEY)                        # dada de alta a mano, sin identificador
    client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "oid-juan"})
    with app.app_context():
        assert users.get_by_external(get_db(), ENTRAID_KEY, "oid-juan")["username"] == "juan@contoso.com"
    assert last_audit(app, "user_imported")["detail"].endswith(" kind=linked")


def test_strip_domain_and_unreadable_directory(entraid_app, graph, monkeypatch):
    app = entraid_app(strip_domain=True)
    client, token = _admin(app)
    client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "oid-juan"})
    with app.app_context():
        assert users.get_by_external(get_db(), ENTRAID_KEY, "oid-juan")["username"] == "juan"
    monkeypatch.setattr(entraid_directory, "search_users", lambda section, text, limit=25: None)
    assert "No se pudo leer el directorio" in client.post("/admin/users/import", data={
        "_csrf": token, "q": "ju", "search_only": "1"}).get_data(as_text=True)


def test_not_available_without_entraid(make_app):
    app = make_app()
    client, _token = _admin(app)
    assert "Importar de" not in client.get("/admin/users/list").get_data(as_text=True)
    assert client.get("/admin/users/import").status_code == 302


def test_import_several_at_once(entraid_app, graph):
    app = entraid_app()
    client, token = _admin(app)
    page = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "q": "ju", "search_only": "1"}).get_data(as_text=True)
    assert 'form="import-bulk"' in page and 'id="import-bulk"' in page and "Importar las seleccionadas" in page
    resp = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY,
                                                    "external_ids": ["oid-juan", "oid-pedro", "oid-juan", "no-existe"]},
                       follow_redirects=True).get_data(as_text=True)
    assert "2 personas importadas" in resp and "No se encontró a esa persona" in resp
    with app.app_context():
        assert {u["username"] for u in users.list_all(get_db()) if u["source"] == ENTRAID_KEY} == {
            "juan@contoso.com", "pedro@contoso.com"}
    nothing = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY}, follow_redirects=True)
    assert "Selecciona al menos una persona" in nothing.get_data(as_text=True)


def test_show_all_page_by_page(entraid_app, graph):
    app = entraid_app()
    client, _token = _admin(app)
    first = client.get(f"/admin/users/import?method={ENTRAID_KEY}&all=1").get_data(as_text=True)
    assert "Juan Pérez" in first and "Pedro" not in first and 'id="import-more"' in first   # la primera página
    more = client.get(f"/admin/users/import?method={ENTRAID_KEY}&all=1&cursor=1&fragment=rows")
    assert "Pedro Ruiz" in more.get_data(as_text=True) and "<table" not in more.get_data(as_text=True)
    assert more.headers["X-StorageWeb-Next"] == ""                                                  # era la última


def test_people_not_assigned_to_the_application(entraid_app, graph):
    app = entraid_app()
    client, token = _admin(app)
    graph.assignment = {"required": True, "users": {"oid-pedro"}}         # solo Pedro (o un grupo suyo)
    page = client.get(f"/admin/users/import?method={ENTRAID_KEY}&all=1").get_data(as_text=True)
    assert "no podrá entrar" in page and "Asignación requerida" in page
    resp = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "external_id": "oid-juan"},
                       follow_redirects=True).get_data(as_text=True)
    assert "importada" in resp and "Sin asignar a la aplicación" in resp                # se importa, con el aviso
    graph.assignment = None                                                              # sin permiso para leerlo
    page = client.post("/admin/users/import", data={"_csrf": token, "method": ENTRAID_KEY, "q": "pe", "search_only": "1"}).get_data(as_text=True)
    assert "Application.Read.All" in page
