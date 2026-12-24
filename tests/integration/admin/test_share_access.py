"""«Quién entra» de una carpeta compartida: el buscador de grupos y personas, quiénes entran por cada vía y
«Comprobar a una persona» (admin/share-access.js habla con estas rutas)."""
import pytest

from storageweb.core import groups as gc
from storageweb.db.repositories import groups as group_repo
from storageweb.db.repositories import users
from storageweb.web.context import get_db, settings
from tests.helpers import PU, S, add_user, store_settings, stored_settings, visible


@pytest.fixture
def app(make_app, tmp_path):
    return make_app({"storage": {"create_shares": True, "shares": [
        {"uid": S("proyectos"), "address": "proyectos", "label": "Proyectos", "path": str(tmp_path / "pro"), "users": [PU("ana")], "groups": [],
         "read_only_groups": []}]}})


@pytest.fixture
def people(app):
    """ana y luis en el grupo Diseño (que lee «proyectos»); pedro, deshabilitado; marta, sin nada. Devuelve el uid de
    cada grupo: es lo que guardan las carpetas."""
    add_user(app, "ana", display_name="Ana García", email="ana@ejemplo.com")
    add_user(app, "luis", display_name="Luis Martín")
    add_user(app, "pedro", display_name="Pedro Sanz", enabled=False)
    add_user(app, "marta", display_name="Marta Ruiz")
    with app.app_context():
        group = group_repo.get_by_id(get_db(), gc.create_group(get_db(), label="Diseño"))
        for name in ("ana", "luis"):
            gc.add_member(get_db(), group, users.get_by_username(get_db(), name))
        support = group_repo.get_by_id(get_db(), gc.create_group(get_db(), label="Soporte"))
        gc.set_enabled(get_db(), support, False)
    current = stored_settings(app)
    current["storage"]["shares"][0].update(groups=[group["uid"]], read_only_groups=[group["uid"]])
    store_settings(app, current)
    return {"diseno": group["uid"], "soporte": support["uid"]}


def _json(client, url, token, body):
    return client.post(url, json=body, headers={"X-CSRF-Token": token, "Accept": "application/json"})


def test_the_table_says_who_enters_by_each_way(admin, people):
    client, _token = admin
    page = client.get(f"/admin/access/folders/{S('proyectos')}").get_data(as_text=True)
    # ana entra en persona (escritura) y por Diseño (lectura); luis, por Diseño: 2 personas, 1 con escritura
    assert "Entran 2 personas" in page and "1 con escritura, 1 solo lectura" in page
    assert f'data-kind="group" data-ref="{people["diseno"]}"' in page and "2 personas" in page and "Luis Martín" in page
    assert "ana@ejemplo.com" in page and 'id="who-row"' in page and 'id="who-search"' in page


def test_everyone_is_not_shown_as_disabled(app, admin):
    client, _token = admin
    current = stored_settings(app)
    current["storage"]["shares"][0]["users"] = ["*"]
    store_settings(app, current)
    page = client.get(f"/admin/access/folders/{S('proyectos')}").get_data(as_text=True)
    row = page.split('data-kind="all"')[0].rsplit("<tr", 1)[1] + page.split('data-kind="all"')[1].split("</tr>")[0]
    assert "Todos los usuarios" in row and "is-off" not in row and "avatar-ban" not in row


def test_search_by_name_user_or_email_without_accents(admin, people):
    client, token = admin
    found = _json(client, "/admin/access/candidates", token, {"q": "garcia"}).get_json()
    assert [p["uid"] for p in found["people"]] == [PU("ana")] and found["people"][0]["label"] == "Ana García"   # su uid
    found = _json(client, "/admin/access/candidates", token, {"q": "DISEÑO"}).get_json()
    assert [g["ref"] for g in found["groups"]] == [people["diseno"]] and "2 miembros" in found["groups"][0]["detail"]
    found = _json(client, "/admin/access/candidates", token, {"q": "sopor"}).get_json()
    assert found["groups"][0]["enabled"] is False and "no da acceso" in found["groups"][0]["detail"]
    found = _json(client, "/admin/access/candidates", token, {"q": "pedro"}).get_json()
    assert found["people"][0]["enabled"] is False
    assert _json(client, "/admin/access/candidates", token, {"q": "todos"}).get_json()["all"] is True
    # Sin directorio configurado, la búsqueda en el directorio no devuelve nada
    assert _json(client, "/admin/access/candidates", token, {"q": "dir", "scope": "directory"}).get_json()["groups"] == []


def test_check_a_person_with_the_current_entries(admin, people):
    client, token = admin
    entries = [{"kind": "user", "ref": PU("ana"), "access_level": "write"},
               {"kind": "group", "ref": people["diseno"], "access_level": "read"}]
    got = _json(client, "/admin/access/check", token, {"user_uid": PU("ana"), "entries": entries}).get_json()
    assert got["access_level"] == "write" and "Ana García entra con lectura y escritura" in got["text"] and "Diseño" in got["text"]
    got = _json(client, "/admin/access/check", token, {"user_uid": PU("luis"), "entries": entries}).get_json()
    assert got["access_level"] == "read"
    assert _json(client, "/admin/access/check", token, {"user_uid": PU("marta"), "entries": entries}).get_json()["access_level"] == "none"
    assert "deshabilitada" in _json(client, "/admin/access/check", token, {"user_uid": PU("pedro"), "entries": entries}).get_json()["text"]
    assert _json(client, "/admin/access/check", token, {"user_uid": PU("nadie"), "entries": []}).status_code == 404
    assert _json(client, "/admin/access/check", token, {"user_uid": "ana", "entries": []}).status_code == 404   # su nombre, no


def test_rows_added_by_the_search_are_saved(app, admin, people):
    """Lo que añade el buscador son filas más de la tabla (entry_kind/entry_ref/entry_access_level): se guardan como siempre."""
    client, token = admin
    form = {"_csrf": token, "label": "Proyectos", "address": "proyectos", "location_uid": "", "path": "pro", "trash_enabled": "on",
            "quota_mb": "0", "entry_kind": ["user", "group", "user"], "entry_ref": [PU("ana"), people["diseno"], PU("marta")],
            "entry_access_level": ["write", "read", "read"]}
    assert client.post(f"/admin/access/folders/{S('proyectos')}", data=form).status_code == 302
    with app.app_context():
        share = next(s for s in settings()["storage"]["shares"] if s["address"] == "proyectos")
    assert sorted(share["users"]) == sorted([PU("ana"), PU("marta")]) and share["read_only_users"] == [PU("marta")]
    assert share["groups"] == share["read_only_groups"] == [people["diseno"]]


def test_only_for_administrators(logged):
    client, token = logged
    assert _json(client, "/admin/access/candidates", token, {"q": "a"}).status_code == 403
    assert _json(client, "/admin/access/check", token, {"user_uid": "ana", "entries": []}).status_code == 403
    assert "Quién entra" not in visible(client.get(f"/admin/access/folders/{S('proyectos')}").get_data(as_text=True))
