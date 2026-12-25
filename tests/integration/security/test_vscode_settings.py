"""*Seguridad → VS Code*: lo que el servidor propone y obliga a la extensión (``vscode.proposed``,
``vscode.required``) y, por encima, a algunos grupos (``vscode.groups``); cómo se guarda, se valida y se entrega, ya
resuelto para cada persona, por la API (``GET /api/v1/clients/vscode/settings``)."""
from __future__ import annotations

import json

import pytest

from storageweb import vsix
from storageweb.core import groups as group_core
from storageweb.db.repositories import users
from storageweb.settings import ConfigError, vscode_client
from storageweb.web.context import get_db, settings
from tests.helpers import add_user, api_token, get_csrf, get_user, signed_in

PAGE = "/admin/settings/vscode"
API = "/api/v1/clients/vscode/settings"


def _group(app, label: str, *members: str) -> str:
    with app.app_context():
        group_id = group_core.create_group(get_db(), label=label)
        group = group_core.get_by_id(get_db(), group_id)
        for name in members:
            group_core.add_member(get_db(), group, users.get_by_username(get_db(), name))
        return group["uid"]


def _api(app, username: str) -> dict:
    token = api_token(app, username, scope="read")
    got = app.test_client().get(API, headers={"Authorization": f"Bearer {token}"})
    assert got.status_code == 200
    return got.get_json()


def test_only_folder_settings_of_the_extension_come_from_it():
    """Lo que se puede proponer u obligar se lee de la propia extensión (su package.json, la única fuente): los ajustes
    de cada carpeta, con el tema de su categoría; nunca el registro ni la vinculación de la carpeta."""
    pkg = json.loads((vsix.SOURCE / "package.json").read_text(encoding="utf-8"))
    props = {k: v for cat in pkg["contributes"]["configuration"] for k, v in cat["properties"].items()}
    wanted = [k[len("storageweb."):] for k, s in props.items()
              if s.get("scope") == "resource" and k[len("storageweb."):] not in pkg["storageweb"]["folderLink"]]
    found = vscode_client.settings()
    assert list(found) == wanted
    assert not set(found) & {"logLevel", "logFile", "refreshSeconds", "server", "user", "remoteFolder"}
    assert {k: v for k, v in found["pollSeconds"].items() if k != "_topic"} == props["storageweb.pollSeconds"]
    assert found["pollSeconds"]["_topic"] == "%cfg.group.sync%"             # su tema, el de su categoría


def test_read_from_the_vsix_of_an_installation(tmp_path, monkeypatch):
    """En un paquete instalado no hay clients/vscode: se lee del .vsix que trae; sin él, no se sabe y no se comprueba."""
    built = vsix.build(tmp_path / "dist")
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    built.replace(downloads / built.name)
    monkeypatch.setattr(vsix, "SOURCE", tmp_path / "no-hay")
    monkeypatch.setattr(vsix, "BUNDLED", downloads)
    vsix._read.clear()
    try:
        rows = {row["key"]: row for row in vscode_client.items({"proposed": {}, "required": {}, "groups": []})}
        assert rows["pollSeconds"]["title"] == "Segundos entre sincronizaciones completas"   # policies.nls, en el .vsix
        assert rows["pollSeconds"]["topic"] == "Sincronizar"
        assert dict(rows["previewOnResume"]["choices"])["risky"] == "Si es arriesgado"     # enumItemLabels
        monkeypatch.setattr(vsix, "BUNDLED", tmp_path / "nada")
        vsix._read.clear()
        assert not vscode_client.known()
        assert vscode_client.clean_values({"loquesea": 1}, "vscode.required") == {"loquesea": 1}
    finally:
        vsix._read.clear()


@pytest.mark.parametrize("raw, why", [
    ({"logLevel": "trace"}, "no es un ajuste de la extensión"),
    ({"pollSeconds": 5}, "como poco 15"),
    ({"pollSeconds": "60"}, "un número"),
    ({"autoSync": 1}, "true o false"),
    ({"conflictWinner": "yo"}, "uno de estos"),
    ({"exclude": "dist/"}, "una lista de textos"),
    ([1], "un objeto"),
])
def test_values_that_do_not_fit_are_refused(raw, why):
    with pytest.raises(ConfigError) as exc:
        vscode_client.clean_values(raw, "vscode.proposed")
    assert why in str(exc.value) and exc.value.field == "vscode.proposed"


def test_clean_and_resolve():
    a, b = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    with pytest.raises(ConfigError, match="proponer y obligar"):
        vscode_client.clean({"proposed": {"pollSeconds": 60}, "required": {"pollSeconds": 90}, "groups": []})
    with pytest.raises(ConfigError, match="dos veces"):
        vscode_client.clean({"proposed": {}, "required": {}, "groups": [{"group_uid": a}, {"group_uid": a.upper()}]})
    with pytest.raises(ConfigError, match="uid de su grupo"):
        vscode_client.clean({"proposed": {}, "required": {}, "groups": [{"group_uid": "desarrollo"}]})
    vs = vscode_client.clean({
        "proposed": {"pollSeconds": 120.0, "exclude": [" dist/ ", ""]}, "required": {"autoSync": False},
        "groups": [{"group_uid": a, "required": {"pollSeconds": 300}, "free": ["autoSync"]},
                   {"group_uid": b, "proposed": {"pollSeconds": 30}, "required": {"conflictWinner": "server"}}]})
    assert vs["proposed"] == {"pollSeconds": 120, "exclude": ["dist/"]}
    # Sin grupos: lo de todo el mundo
    assert vscode_client.resolve(vs, set()) == ({"pollSeconds": 120, "exclude": ["dist/"]}, {"autoSync": False})
    # En el grupo a (el primero): obliga 300 y deja autoSync a cada persona; lo demás, como para todo el mundo
    assert vscode_client.resolve(vs, {a}) == ({"exclude": ["dist/"]}, {"pollSeconds": 300})
    # En los dos: por cada ajuste, el de más arriba que diga algo (pollSeconds el a; conflictWinner solo el b)
    assert vscode_client.resolve(vs, {a, b}) == ({"exclude": ["dist/"]}, {"pollSeconds": 300, "conflictWinner": "server"})
    assert vscode_client.resolve(vs, {b}) == ({"pollSeconds": 30, "exclude": ["dist/"]},
                                              {"autoSync": False, "conflictWinner": "server"})
    assert vscode_client.revision({"a": 1}) == vscode_client.revision({"a": 1}) != vscode_client.revision({})


def test_everyone_and_a_group_from_the_page_and_what_each_person_gets(app):
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    add_user(app, "ana", "Secreta-1234")
    add_user(app, "bea", "Secreta-1234")
    page = admin.get(PAGE).get_data(as_text=True)
    assert 'data-vsc-count="server">0<' in page and 'data-vsc-count="free">9<' in page    # quién manda, arriba
    assert 'name="vscode_pollSeconds_mode" value="required"' in page and "storageweb.conflictWinner" in page
    assert 'value="inherit"' not in page                                      # «como para todo el mundo»: solo un grupo
    # Todo el mundo: propone 120 s, obliga a no subir con cada cambio y las exclusiones
    form = {"_csrf": get_csrf(admin, PAGE), "vscode_group_uid": "",
            "vscode_pollSeconds_mode": "proposed", "vscode_pollSeconds": "120",
            "vscode_exclude_mode": "required", "vscode_exclude": "*.tmp\n\ndist/\n",
            "vscode_autoSync_mode": "required",                                 # casilla de valor apagada: false
            "vscode_conflictWinner_mode": "free", "vscode_conflictWinner": "server"}   # libre: no se guarda
    assert admin.post(PAGE, data=form).status_code == 302
    with app.app_context():
        vs = settings()["vscode"]
    assert vs["proposed"] == {"pollSeconds": 120}
    assert vs["required"] == {"exclude": ["*.tmp", "dist/"], "autoSync": False}
    page = admin.get(PAGE + "?setting=exclude").get_data(as_text=True)
    assert 'data-vsc-count="server">3<' in page and 'data-vsc-row="exclude" data-mode="required" class="is-current"' in page
    # Un grupo: se añade en la pantalla Grupos (sin recargar) y aparece en «Ajustes para»
    dev = _group(app, "Desarrollo", "ana")
    page = admin.get(PAGE).get_data(as_text=True)
    picker = page[page.index('id="vsc-profile"'):]
    assert f'value="{dev}"' not in picker[:picker.index("</select>")]        # en «Ajustes para», uno sin añadir, no
    assert admin.get(f"{PAGE}?group_uid={dev}").get_data(as_text=True).count('value="inherit"') == 0   # ?group_uid= de uno fuera: todo el mundo
    groups = admin.get(PAGE + "?view=groups").get_data(as_text=True)
    assert "Ningún grupo tiene ajustes propios" in groups and f'<option value="{dev}">Desarrollo (1 persona)' in groups
    added = admin.post("/admin/settings/vscode/groups/add", data={"_csrf": get_csrf(admin, PAGE), "group_uid": dev},
                       headers={"Accept": "application/json"})
    assert added.status_code == 200 and added.get_json()["ok"]
    page = admin.get(f"{PAGE}?group_uid={dev}").get_data(as_text=True)
    assert f'<option value="{dev}" selected>1 · Desarrollo' in page and 'value="inherit"' in page
    assert _api(app, "ana")["proposed"] == {"pollSeconds": 120}               # vacío: como para todo el mundo
    form = {"_csrf": get_csrf(admin, f"{PAGE}?group_uid={dev}"), "vscode_group_uid": dev,
            "vscode_pollSeconds_mode": "required", "vscode_pollSeconds": "300",
            "vscode_autoSync_mode": "free", "vscode_exclude_mode": "inherit", "vscode_inherit": "on"}
    assert admin.post(f"{PAGE}?group_uid={dev}", data=form).status_code == 302
    with app.app_context():
        assert settings()["vscode"]["groups"] == [{"group_uid": dev, "proposed": {}, "required": {"pollSeconds": 300},
                                                   "free": ["autoSync"], "inherit": True}]
    groups = admin.get(PAGE + "?view=groups").get_data(as_text=True)
    assert "Obliga 1" in groups and "Cada persona 1" in groups                 # lo que dice, en cifras, en Grupos
    assert 'title="Segundos entre sincronizaciones completas"' in groups      # y cuáles, al pasar por encima
    # Lo que recibe cada una, ya resuelto
    ana, bea = _api(app, "ana"), _api(app, "bea")
    assert (ana["proposed"], ana["required"]) == ({}, {"pollSeconds": 300, "exclude": ["*.tmp", "dist/"]})
    assert (bea["proposed"], bea["required"]) == ({"pollSeconds": 120}, {"exclude": ["*.tmp", "dist/"], "autoSync": False})
    assert ana["revision"] != bea["revision"]
    assert app.test_client().get("/api/v1/clients/otro/settings").status_code in (401, 404)
    assert app.test_client().get(API).status_code == 401
    # Un valor que no vale
    bad = admin.post(f"{PAGE}?group_uid={dev}", data={**form, "vscode_pollSeconds": "5"})
    assert bad.status_code == 400 and "como poco 15" in bad.get_data(as_text=True)


def test_group_priority_and_removal_do_not_reload(app):
    """Pestaña Grupos: el orden (arrastrado: los campos vscode_group_order, uno por fila) y la herencia se guardan con
    su formulario; quitar un grupo, sin recargar."""
    admin, csrf = signed_in(app, "root", role="admin", csrf_url=PAGE)
    add_user(app, "ana", "Secreta-1234")
    a, b = _group(app, "Uno", "ana"), _group(app, "Dos", "ana")
    with app.app_context():
        from storageweb.settings import runtime_view
        from storageweb.web.context import runtime
        runtime().save(get_db(), {**runtime().current(get_db()), "vscode": {"proposed": {}, "required": {}, "groups": [
            {"group_uid": a, "required": {"pollSeconds": 300}}, {"group_uid": b, "required": {"pollSeconds": 30}}]}},
            "root", base=runtime_view(settings()))
    assert _api(app, "ana")["required"] == {"pollSeconds": 300}                 # manda el de más arriba
    page = admin.get(PAGE).get_data(as_text=True)
    assert page.count('name="vscode_group_order"') == 2 and 'data-dirty="order"' in page and "data-grip" in page
    form = {"_csrf": csrf, "vscode_part": "groups", "vscode_group_order": [b, a],
            f"vscode_inherit_{a}": "on", f"vscode_inherit_{b}": "on"}
    assert admin.post(PAGE, data=form).status_code == 302
    with app.app_context():
        assert [g["group_uid"] for g in settings()["vscode"]["groups"]] == [b, a]
        assert settings()["vscode"]["groups"][0]["required"] == {"pollSeconds": 30}      # el orden, sin tocar lo demás
    assert _api(app, "ana")["required"] == {"pollSeconds": 30}
    gone = admin.post("/admin/settings/vscode/groups/remove", data={"_csrf": csrf, "group_uid": b},
                      headers={"Accept": "application/json"})
    assert gone.get_json()["ok"]
    assert _api(app, "ana")["required"] == {"pollSeconds": 300}


def test_set_in_config_json_is_locked(write_config):
    """Fijado en config.json: la página lo enseña bloqueado y lo que se envíe no lo cambia."""
    from storageweb import create_app
    path = write_config({"vscode": {"required": {"pollSeconds": 300}}})
    app = create_app(str(path))
    app.testing = True
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    page = admin.get(PAGE).get_data(as_text=True)
    assert 'name="vscode_pollSeconds_mode" value="required" disabled checked' in page
    admin.post(PAGE, data={"_csrf": get_csrf(admin, PAGE), "vscode_autoSync_mode": "required"})
    with app.app_context():
        assert settings()["vscode"]["required"] == {"pollSeconds": 300}


def test_only_this_server_by_identifier(app):
    """Pestaña Servidores: solo este servidor o solo con otros, por su identificador (nunca su dirección); la API lo da
    con el identificador de este. Guardarla no toca los ajustes de la pestaña Ajustes."""
    admin, _ = signed_in(app, "root", role="admin", csrf_url=None)
    add_user(app, "ana", "Secreta-1234")
    with app.app_context():
        from storageweb.core import server_id
        own = server_id.server_id(get_db(), settings())
    page = admin.get(PAGE).get_data(as_text=True)
    assert f'value="{own}"' in page and 'name="vscode_servers_mode" value="any" checked' in page
    assert 'id="vsc-band"' in page and "Cada persona decide en su VS Code" in page    # la banda: no dice nada
    admin.post(PAGE, data={"_csrf": get_csrf(admin, PAGE), "vscode_part": "settings",
                           "vscode_pollSeconds_mode": "proposed", "vscode_pollSeconds": "90"})
    form = {"_csrf": get_csrf(admin, PAGE), "vscode_part": "servers", "vscode_servers_mode": "list",
            "vscode_allowed_server_ids": "otro-servidor-1\n\notro-servidor-1\nnas.oficina_2"}
    assert admin.post(PAGE, data=form).status_code == 302
    with app.app_context():
        vs = settings()["vscode"]
    assert (vs["exclusive"], vs["allowed_server_ids"]) == (True, ["otro-servidor-1", "nas.oficina_2"])
    band = admin.get(PAGE).get_data(as_text=True)
    assert "Este servidor gestiona la extensión" in band and "1 ajuste propuesto" in band and "este servidor y 2 de la lista" in band
    assert vs["proposed"] == {"pollSeconds": 90}                              # lo de Ajustes, intacto
    got = _api(app, "ana")
    assert got["server_id"] == own and got["servers"] == {"exclusive": True, "allowed_ids": ["otro-servidor-1", "nas.oficina_2"]}
    with app.app_context():                         # y la cuenta, por su uid (la extensión la guarda con su conexión)
        assert got["user"] == {"uid": get_user(app, "ana")["uid"], "username": "ana"}
    bad = admin.post(PAGE, data={**form, "vscode_allowed_server_ids": "https://files.empresa.es"})
    assert bad.status_code == 400 and "identificador de un servidor" in bad.get_data(as_text=True)
    admin.post(PAGE, data={**form, "vscode_servers_mode": "any"})
    assert _api(app, "ana")["servers"] == {"exclusive": False, "allowed_ids": []}


def test_a_group_can_stop_inheriting(app):
    """Un grupo sin herencia: lo que no dice no es lo de todo el mundo sino de cada persona (y, por prioridad, gana a
    los de debajo en todo). Es un ajuste más de su formulario en la pestaña Ajustes (se guarda con él)."""
    admin, _csrf = signed_in(app, "root", role="admin", csrf_url=PAGE)
    add_user(app, "ana", "Secreta-1234")
    dev = _group(app, "Desarrollo", "ana")
    with app.app_context():
        from storageweb.settings import runtime_view
        from storageweb.web.context import runtime
        runtime().save(get_db(), {**runtime().current(get_db()), "vscode": {
            "proposed": {"pollSeconds": 120}, "required": {"autoSync": False},
            "groups": [{"group_uid": dev, "required": {"confirmDeletesOver": 3}}]}}, "root", base=runtime_view(settings()))
    assert _api(app, "ana")["required"] == {"autoSync": False, "confirmDeletesOver": 3}     # hereda
    page = admin.get(f"{PAGE}?group_uid={dev}").get_data(as_text=True)
    assert 'name="vscode_inherit" data-switch checked' in page
    form = {"_csrf": get_csrf(admin, f"{PAGE}?group_uid={dev}"), "vscode_part": "settings", "vscode_group_uid": dev,
            "vscode_confirmDeletesOver_mode": "required", "vscode_confirmDeletesOver": "3",
            "vscode_autoSync_mode": "inherit"}                    # sin herencia, «como para todos» no cuenta
    assert admin.post(f"{PAGE}?group_uid={dev}", data=form).status_code == 302          # sin vscode_inherit: apagada
    with app.app_context():
        assert settings()["vscode"]["groups"][0]["inherit"] is False
    got = _api(app, "ana")
    assert (got["proposed"], got["required"]) == ({}, {"confirmDeletesOver": 3})              # lo demás, de cada persona
    page = admin.get(f"{PAGE}?group_uid={dev}").get_data(as_text=True)
    assert "Desarrollo · no hereda" in page and 'name="vscode_inherit" data-switch>' in page
    assert "No hereda" in admin.get(PAGE).get_data(as_text=True)                         # en la tabla de Grupos
    admin.post(f"{PAGE}?group_uid={dev}", data={**form, "vscode_inherit": "on"})
    assert _api(app, "ana")["proposed"] == {"pollSeconds": 120}
