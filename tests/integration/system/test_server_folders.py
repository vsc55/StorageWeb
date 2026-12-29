"""Sistema → Carpetas del servidor (``storage.allowed_folders``): en qué carpetas del disco puede haber carpetas
compartidas y personales. Se comprueba al guardar (ajustes, carpetas compartidas, cuentas, CLI), al abrir la carpeta
(una que ya estaba fuera no se abre) y en el selector de rutas (solo lista dentro)."""
from __future__ import annotations

import json
import os
import re

import pytest

from storageweb.core import accounts, pathpicker, server_folders, storage
from storageweb.core.backends import UnavailableBackend
from storageweb.db.repositories import users
from storageweb.settings import ConfigError, server_paths
from storageweb.settings.loader import normalize
from storageweb.web.context import get_db, settings
from tests.helpers import S, L, U, add_user, page_form, visible, signed_in


def test_inside_compares_the_real_path(tmp_path):
    base = tmp_path / "datos"
    (base / "a").mkdir(parents=True)
    (tmp_path / "datos-otro").mkdir()
    allowed = [str(base)]
    assert server_paths.is_allowed_path(str(base), allowed)
    assert server_paths.is_allowed_path(str(base / "a" / "aún-no-existe"), allowed)
    assert not server_paths.is_allowed_path(str(tmp_path / "datos-otro"), allowed)       # no basta con el prefijo
    assert not server_paths.is_allowed_path(str(base / ".." / "datos-otro"), allowed)
    assert server_paths.is_allowed_path("/donde/sea", [])                                 # sin lista, cualquiera
    if os.name == "nt":
        assert server_paths.is_allowed_path(str(base).upper(), allowed)
    try:
        os.symlink(tmp_path / "datos-otro", base / "enlace", target_is_directory=True)
    except OSError:
        pytest.skip("sin permiso para crear enlaces simbólicos")
    assert not server_paths.is_allowed_path(str(base / "enlace"), allowed)              # el enlace sale de ella
    assert not server_paths.is_allowed_path(str(base / "enlace" / "x"), allowed)


def _normalize(tmp_path, storage_cfg):
    return normalize({"storage": {"home_template": str(tmp_path / "homes" / "{username}"), **storage_cfg}},
                     tmp_path / "config.json")


def test_saving_checks_the_folders(tmp_path):
    base = str(tmp_path / "datos")
    cfg = _normalize(tmp_path, {"allowed_folders": [str(tmp_path / "homes"), base, base + os.sep, "  "],
                                "shares": [{"uid": S("obra"), "address": "obra", "path": str(tmp_path / "datos" / "obra")}]})
    assert cfg["storage"]["allowed_folders"] == [str(tmp_path / "homes"), base]       # sin repetir ni vacías
    assert _normalize(tmp_path, {"allowed_folders": f"relativa\n{tmp_path / 'homes'}"})["storage"][
        "allowed_folders"] == [str(tmp_path / "relativa"), str(tmp_path / "homes")]   # respecto al config.json
    with pytest.raises(ConfigError) as exc:
        _normalize(tmp_path, {"allowed_folders": [str(tmp_path / "homes")],
                              "shares": [{"uid": S("obra"), "address": "obra", "path": str(tmp_path / "fuera")}]})
    assert exc.value.field == "storage.shares" and "obra" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        _normalize(tmp_path, {"allowed_folders": [base]})                            # las carpetas personales
    assert exc.value.field == "storage.home_template"
    # En una ubicación no es el disco del servidor: no se mira
    _normalize(tmp_path, {"allowed_folders": [base], "home_location": L("nas"),
                          "home_template": str(base) + "/homes/{username}", "home_location_template": "homes/{username}",
                          "locations": [{"uid": L("nas"), "label": "nas", "type": "smb", "host":"nas", "share": "x"}],
                          "shares": [{"uid": S("obra"), "address": "obra", "location_uid": L("nas"), "path": "/obra"}]})
    with pytest.raises(ConfigError):
        _normalize(tmp_path, {"allowed_folders": ["/tmp\x00x"]})


def test_a_folder_already_outside_does_not_open(make_app, tmp_path, home):
    (tmp_path / "fuera").mkdir()
    app = make_app({"storage": {"shares": [{"uid": S("vieja"), "address": "vieja", "path": str(tmp_path / "fuera"), "users": ["*"]}]}})
    add_user(app, "ana")
    with app.app_context():
        get_db().execute("UPDATE users SET home_path = ? WHERE username = 'ana'", (str(tmp_path / "fuera"),))
        get_db().commit()
        ana = users.get_by_username(get_db(), "ana")
        cfg = settings()
        cfg = {**cfg, "storage": {**cfg["storage"], "allowed_folders": [str(tmp_path / "data")],
                                  "shares": []}}
        root = storage.available_roots(ana, cfg)[0]
        assert isinstance(root["backend"], UnavailableBackend)
        assert "permitidas" in root["backend"].message
        listed = storage.disk_folders(get_db(), settings(), [str(tmp_path / "data")])
    by_kind = {(f["kind"], f["label"]): f for f in listed}
    assert by_kind[("home", "Carpetas personales")]["base"] == str(tmp_path / "data")
    assert by_kind[("user", "ana")]["base"] is None and by_kind[("share", "vieja")]["base"] is None


def test_the_picker_lists_only_inside(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "uno").mkdir(parents=True)
    (b / "dos").mkdir(parents=True)
    (tmp_path / "otra").mkdir()
    both = [str(a), str(b)]
    top = pathpicker.browse_disk("", allowed=both)                     # el principio: ellas
    assert top["top"] and [e["path"] for e in top["entries"]] == both and top["error"] == ""
    inside = pathpicker.browse_disk(str(a), allowed=both)
    assert [e["name"] for e in inside["entries"]] == ["uno"] and inside["parent"] == ""   # arriba, el principio
    assert pathpicker.browse_disk(str(a / "uno"), allowed=both)["parent"] == str(a)
    out = pathpicker.browse_disk(str(tmp_path / "otra"), allowed=both)
    assert out["top"] and "permitidas" in out["error"]
    assert pathpicker.browse_disk(str(tmp_path), allowed=both)["top"]          # tampoco subiendo
    # El punto de partida (la base de las carpetas personales) fuera: en silencio, la única que hay
    one = pathpicker.browse_disk("", start=str(tmp_path / "otra"), allowed=[str(a)])
    assert one["path"] == str(a) and one["parent"] is None and one["error"] == ""


def test_the_page_and_the_route(make_app, tmp_path):
    app = make_app()
    client, _ = signed_in(app, "jefa", role="admin", csrf_url=None)
    data = page_form(client, "/admin/locations/server")
    # Lo que queda fuera se ve antes de guardar, y no deja guardar una lista que deja fuera las personales
    page = visible(client.get("/admin/locations/server").get_data(as_text=True))
    assert "Carpetas personales" in page and "Sin restricción" in page
    data["storage_allowed_folders"] = [str(tmp_path / "otra")]
    response = client.post("/admin/locations/server", data=data)
    assert response.status_code == 400 and "fuera de las carpetas del servidor permitidas" in \
        response.get_data(as_text=True)
    data["storage_allowed_folders"] = [f"{tmp_path / 'data'}\n{tmp_path / 'datos'}"]
    assert client.post("/admin/locations/server", data=data).status_code == 302
    with app.app_context():
        assert settings()["storage"]["allowed_folders"] == [str(tmp_path / "data"), str(tmp_path / "datos")]
    page = client.get("/admin/locations/server").get_data(as_text=True)
    # En uso, agrupadas por la carpeta permitida que las contiene (la de datos tiene las personales; la otra, nada)
    assert f"<code>{tmp_path / 'data'}</code>" in page and "sin usar" in page and "Dentro de las permitidas" in page
    assert 'data-tab-state="ok" data-tab-state-text="2 carpetas · 1 sin usar"' in page
    assert "data-allow-all" not in page                                     # con lista, no se propone ninguna
    # Una carpeta compartida nueva fuera
    (tmp_path / "fuera").mkdir()
    form = page_form(client, "/admin/access/shares/new")
    form.update({"address": ["obra"], "label": ["Obra"], "path": [str(tmp_path / "fuera")], "add_kind": ["all"],
                 "add_ref": [""], "add_access_level": ["write"]})
    response = client.post("/admin/access/shares/new", data=form)
    assert response.status_code == 400 and "permitidas" in response.get_data(as_text=True)
    form["path"] = [str(tmp_path / "datos" / "obra")]
    assert client.post("/admin/access/shares/new", data=form).status_code == 302
    # Una carpeta personal propia fuera
    add_user(app, "ana")
    with app.app_context():
        ana = users.get_by_username(get_db(), "ana")
        with pytest.raises(accounts.AccountError):
            accounts.update_account(get_db(), ana, ana, role="user", enabled=True, display_name=None, email=None,
                                    home_path=str(tmp_path / "fuera"), cfg=settings())
    page = client.post(f"/admin/users/{U(ana)}", data={"_csrf": data["_csrf"][0], "role": "user",
                                                        "home_path": str(tmp_path / "fuera")},
                       follow_redirects=True).get_data(as_text=True)
    assert "permitidas" in page
    with app.app_context():
        assert users.get_by_username(get_db(), "ana")["home_path"] is None
    # El selector, con la lista
    h = {"X-CSRF-Token": data["_csrf"][0]}
    got = client.get(f"/admin/browse?where=location&path={tmp_path / 'fuera'}", headers=h).get_json()
    assert got["top"] and got["error"]


def test_locked_from_config_json(write_config, tmp_path):
    from storageweb import create_app
    path = write_config({"storage": {"allowed_folders": [str(tmp_path / "data")]}})
    app = create_app(str(path))
    client, _ = signed_in(app, "jefa", role="admin", csrf_url=None)
    html = client.get("/admin/locations/server").get_data(as_text=True)
    assert 'name="storage_allowed_folders" rows="5" class="mono" spellcheck="false"' not in html or "disabled" in html
    data = page_form(client, "/admin/locations/server")
    assert "storage_allowed_folders" not in data                                      # bloqueado: el navegador no lo envía
    assert json.loads(path.read_text(encoding="utf-8"))["storage"]["allowed_folders"]


def test_the_audit_file(tmp_path):
    """``audit.file``: el servidor añade líneas a ese fichero. Nunca en la carpeta de datos ni el config.json; con
    carpetas permitidas, dentro de ellas; una ruta de red, solo si está en ellas."""
    def norm(file, allowed=()):
        return normalize({"data_dir": "data", "audit": {"file": file},
                          "storage": {"home_template": str(tmp_path / "homes" / "{username}"),
                                      "allowed_folders": list(allowed)}}, tmp_path / "config.json")
    assert norm(str(tmp_path / "logs" / "audit.jsonl"))["audit"]["file"] == str(tmp_path / "logs" / "audit.jsonl")
    for bad in (str(tmp_path / "data" / "storageweb.db"), str(tmp_path / "data" / "encryption.key"),
                str(tmp_path / "data" / "x" / ".." / "storageweb.db-wal"), str(tmp_path / "config.json"),
                r"\\equipo\recurso\audit.jsonl", "//equipo/recurso/audit.jsonl"):
        with pytest.raises(ConfigError) as exc:
            norm(bad)
        assert exc.value.field == "audit.file", bad
    allowed = [str(tmp_path / "homes"), str(tmp_path / "logs")]
    norm(str(tmp_path / "logs" / "audit.jsonl"), allowed)
    with pytest.raises(ConfigError) as exc:
        norm(str(tmp_path / "otra" / "audit.jsonl"), allowed)
    assert exc.value.field == "audit.file" and "permitidas" in str(exc.value)
    norm(r"\\nas\logs\audit.jsonl", allowed + [r"\\nas\logs"])               # en una permitida, sí


def test_network_paths_only_inside_an_allowed_folder(tmp_path):
    r"""Una carpeta compartida o personal en ``\\equipo\recurso`` (sin ubicación) haría que el servidor se conectara
    a ese equipo con su cuenta: solo dentro de una carpeta permitida, aunque no haya lista."""
    unc = r"\\nas\datos\obra"
    for path in (unc, "//nas/datos/obra"):
        with pytest.raises(ConfigError) as exc:
            _normalize(tmp_path, {"shares": [{"uid": S("obra"), "address": "obra", "path": path}]})
        assert exc.value.field == "storage.shares" and "ruta de red" in str(exc.value) and "SMB" in str(exc.value)
    with pytest.raises(ConfigError) as exc:
        normalize({"storage": {"home_template": r"\\nas\homes\{username}"}}, tmp_path / "config.json")
    assert exc.value.field == "storage.home_template"
    _normalize(tmp_path, {"allowed_folders": [str(tmp_path / "homes"), r"\\nas\datos"],
                          "shares": [{"uid": S("obra"), "address": "obra", "path": unc}]})                 # dentro de una permitida
    # La carpeta personal propia y una que ya estaba (al abrirla)
    cfg = {"storage": {"home_location": "", "allowed_folders": []}}
    with pytest.raises(accounts.AccountError, match="ruta de red"):
        accounts.check_home_path(cfg, r"\\nas\homes\ana")
    accounts.check_home_path({"storage": {"home_location": "", "allowed_folders": [r"\\nas\homes"]}},
                             r"\\nas\homes\ana")
    root = storage.make_root({"storage": {"allowed_folders": [], "locations": []}, "data_dir": str(tmp_path)},
                             "obra", "Obra", "", unc, key="obra")
    assert isinstance(root["backend"], UnavailableBackend) and "ruta de red" in root["backend"].message


def test_without_a_list_it_offers_the_ones_in_use(make_app, tmp_path):
    app = make_app({"storage": {"shares": [{"uid": S("obra"), "address": "obra", "path": str(tmp_path / "obra"), "users": ["*"]}]}})
    (tmp_path / "obra").mkdir()
    client, _ = signed_in(app, "jefa", role="admin", csrf_url=None)
    page = client.get("/admin/locations/server").get_data(as_text=True)
    assert 'data-tab-state="warn" data-tab-state-text="Sin restricción"' in page
    assert "Permitir solo las 2 que están en uso" in page and "data-allow-all=" in page
    with app.app_context():
        view = server_folders.overview(get_db(), settings())
    assert view["unrestricted"] and str(tmp_path / "obra") in view["suggested"]
    # Sin lista, agrupadas bajo la carpeta común de las del mismo disco, que se puede permitir de un clic
    assert len(view["groups"]) == 1 and view["groups"][0]["real_path"] == os.path.realpath(tmp_path)
    assert {r["label"] for r in view["groups"][0]["rows"]} >= {"Carpetas personales", "obra"}
    assert f'data-allow-one="{os.path.realpath(tmp_path)}"' in page and "Permitir esta carpeta" in page


def test_the_ones_outside_are_said_and_can_be_allowed(make_app, tmp_path):
    # Lo que puede quedar fuera: la carpeta personal propia de alguien, puesta antes de la lista
    (tmp_path / "fuera").mkdir()
    app = make_app({"storage": {"allowed_folders": [str(tmp_path / "data")],
                                "shares": [{"uid": S("perdida"), "address": "perdida", "path": str(tmp_path / "data" / "no-existe"),
                                            "users": ["*"]}]}})
    add_user(app, "ana")
    with app.app_context():
        get_db().execute("UPDATE users SET home_path = ? WHERE username = 'ana'", (str(tmp_path / "fuera"),))
        get_db().commit()
    client, _ = signed_in(app, "jefa", role="admin", csrf_url=None)
    page = client.get("/admin/locations/server").get_data(as_text=True)
    assert "Fuera de las permitidas" in page
    # Las vistas de Permitidas (allowed-folders.js) la ponen fuera, con su «Permitir»: les llega entre las que se usan
    used = json.loads(re.search(r'id="allowed-info">(.*?)</script>', page).group(1))["used"]
    assert str(tmp_path / "fuera") in [u["path"] for u in used]
    assert "no existe" in page                                               # la compartida que ya no está
    assert re.findall(r'data-tab-key="used" data-tab-state="(\w+)" data-tab-state-text="([^"]*)"', page)[0] == ("bad", "1 fuera · 1 con problemas")
    # Examinar para añadir una permitida recorre todo el disco (no solo dentro de las permitidas)
    h = {"X-CSRF-Token": page_form(client, "/admin/locations/server")["_csrf"][0]}
    got = client.get(f"/admin/browse?where=allowed&path={tmp_path}", headers=h).get_json()
    assert not got["error"] and "fuera" in [e["name"] for e in got["entries"]]


def test_browsing_the_whole_disk_needs_an_editable_list(write_config, tmp_path):
    from storageweb import create_app
    path = write_config({"storage": {"allowed_folders": [str(tmp_path / "data")]}})
    app = create_app(str(path))
    client, _ = signed_in(app, "jefa", role="admin", csrf_url=None)
    h = {"X-CSRF-Token": page_form(client, "/admin/locations/server").get("_csrf", [""])[0]}
    assert client.get(f"/admin/browse?where=allowed&path={tmp_path}", headers=h).status_code == 403


def test_the_suggestion_keeps_only_the_outermost(tmp_path):
    rows = [{"real_path": str(tmp_path / "a")}, {"real_path": str(tmp_path / "a" / "b")}, {"real_path": str(tmp_path / "c")},
            {"real_path": str(tmp_path / "a")}]
    assert server_folders.suggest(rows) == [str(tmp_path / "a"), str(tmp_path / "c")]


@pytest.mark.parametrize("restricted", [False, True])
def test_the_folders_are_not_compared_by_resolving_them_again(tmp_path, monkeypatch, restricted):
    """El menú de un administrador lo calcula en cada página: resolver una ruta va al disco, y con cada carpeta se hace
    las mismas veces, sean las que sean."""
    resolve, calls = os.path.realpath, []
    monkeypatch.setattr(os.path, "realpath", lambda path, **kw: (calls.append(path), resolve(path, **kw))[1])

    def resolved(count: int) -> int:
        paths = [str(tmp_path / f"c{i:02}") for i in range(count)]
        cfg = {"storage": {"home_location": "nas", "allowed_folders": paths if restricted else [],
                           "shares": [{"uid": path, "address": f"c{i}", "path": path} for i, path in enumerate(paths)]}}
        calls.clear()
        view = server_folders.overview(None, cfg)
        assert view["counts"]["used"] == count and not view["outside"] and view["suggested"] == paths
        return len(calls)
    assert resolved(30) - resolved(20) == resolved(20) - resolved(10)


def test_the_server_disk_is_the_first_location(make_app):
    app = make_app()
    client, _ = signed_in(app, "jefa", role="admin", csrf_url=None)

    page = client.get("/admin/locations/").get_data(as_text=True)
    assert 'id="loc-server"' in page and "Disco del servidor" in page


def test_exploring_the_server_disk(make_app, tmp_path):
    # Explorar: solo dentro de las permitidas, sin salir (ni por una ruta fuera ni por una de red)
    (tmp_path / "data" / "shared" / "obra").mkdir(parents=True)
    (tmp_path / "data" / "shared" / "nota.txt").write_text("hola", encoding="utf-8")
    (tmp_path / "fuera").mkdir()
    app = make_app({"storage": {"allowed_folders": [str(tmp_path / "data")],
                                "shares": [{"uid": S("obra"), "address": "obra", "path": str(tmp_path / "data" / "shared" / "obra"),
                                            "users": ["*"]}]}})
    client, _ = signed_in(app, "jefa", role="admin", csrf_url=None)
    top = client.get("/admin/locations/server?tab=explore").get_data(as_text=True)
    assert f"<code>{tmp_path / 'data'}</code>" in top
    page = visible(client.get(f"/admin/locations/server?tab=explore&path={tmp_path / 'data' / 'shared'}").get_data(as_text=True))
    assert "carpeta compartida «obra»" in page and "nota.txt" in page
    page = visible(client.get(f"/admin/locations/server?tab=explore&path={tmp_path / 'data'}").get_data(as_text=True))
    assert "contiene 1 carpeta de StorageWeb" in page
    page = visible(client.get(f"/admin/locations/server?tab=explore&path={tmp_path / 'fuera'}").get_data(as_text=True))
    assert "fuera de las que se pueden explorar" in page
    page = visible(client.get("/admin/locations/server?tab=explore&path=\\\\nas\\datos").get_data(as_text=True))
    assert "ruta de red no se abre" in page
