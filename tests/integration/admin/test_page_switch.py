"""Las páginas de ajustes con un interruptor que apaga toda su función (``nav.Page.switch``): el interruptor en la
cabecera, la marca del menú y, con las carpetas personales, que de verdad desaparecen y vuelven con sus archivos."""
from __future__ import annotations

import pytest

from storageweb import create_app
from storageweb.core import homes, people, quota
from storageweb.settings.defaults import DEFAULTS
from storageweb.web import nav
from storageweb.web.context import get_db, settings
from tests.helpers import (
    PU,
    S,
    add_user,
    api_token,
    basic_auth,
    signed_in,
    update_settings,
    visible,
)
from tests.helpers import settings_form as form_of

SWITCHES = {"links": "links.enabled", "homes": "storage.home_enabled", "trash": "trash.enabled",
            "preview": "preview.enabled", "monitoring": "metrics.enabled"}
SETTINGS_PAGES = sorted(k for k, p in nav.PAGES.items() if p.endpoint == "settings.page")


def _set(app, path: str, value: bool) -> None:
    section, key = path.split(".")
    update_settings(app, **{section: {key: value}})


def _menu_entry(html: str, key: str) -> str:
    """El enlace de la página ``key`` en el menú de su zona."""
    end = html.index("</a>", start := html.index(f'href="/admin/settings/{key}"', html.index("zone-link")))
    return html[html.rindex("<a ", 0, start):end]


def test_the_pages_with_a_switch_are_these():
    assert {k: p.switch for k, p in nav.PAGES.items() if p.switch} == SWITCHES
    for path in SWITCHES.values():
        section, key = path.split(".")
        assert isinstance(DEFAULTS[section][key], bool), path


@pytest.mark.parametrize("key", SETTINGS_PAGES)
def test_the_switch_is_in_the_header_and_only_once(admin, key):
    html = admin[0].get(f"/admin/settings/{key}").get_data(as_text=True)
    assert html.count("data-page-switch") == (1 if key in SWITCHES else 0)
    if key in SWITCHES:
        name = SWITCHES[key].replace(".", "_")
        assert html.count(f'name="{name}"') == 1                          # no queda otro dentro de la página
        assert html.index("page-switch") < html.index('id="settings-form"')


@pytest.mark.parametrize("key", sorted(SWITCHES))
def test_the_menu_says_which_ones_are_off(app, admin, key):
    client, _ = admin
    for value in (True, False):
        _set(app, SWITCHES[key], value)
        entry = _menu_entry(client.get(f"/admin/settings/{key}").get_data(as_text=True), key)
        assert ("is-off" in entry, "Apagado" in entry) == (not value, not value)


@pytest.mark.parametrize("key", sorted(SWITCHES))
def test_saving_with_the_switch_keeps_or_turns_off(app, admin, key):
    client, token = admin
    section, name = SWITCHES[key].split(".")
    for value in (True, False):
        form = {**form_of(client, key), "_csrf": token}
        form.pop(f"{section}_{name}", None)
        if value:
            form[f"{section}_{name}"] = "on"
        assert client.post(f"/admin/settings/{key}", data=form).status_code == 302
        with app.app_context():
            assert settings()[section][name] is value


def test_saving_links_keeps_them_on(app, admin):
    client, token = admin
    client.post("/admin/settings/links", data={
        "_csrf": token, "links_enabled": "on", "links_default_days": "7", "links_max_days": "90"})
    with app.app_context():
        assert settings()["links"]["enabled"] is True and settings()["links"]["max_days"] == 90


def test_a_switch_fixed_outside_the_web_cannot_be_moved(write_config):
    app = create_app(str(write_config({"links": {"enabled": False}})))
    app.testing = True
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/links").get_data(as_text=True)
    box = html[html.rindex("<input", 0, html.index("data-page-switch")):]
    assert "disabled" in box[:box.index(">")]


# --- Carpetas personales apagadas ---

@pytest.fixture
def shared_app(make_app, tmp_path):
    team = tmp_path / "equipo"
    team.mkdir()
    (team / "acta.txt").write_text("acta", encoding="utf-8")
    app = make_app({"storage": {"shares": [{"uid": S("equipo"), "address": "equipo", "label": "Equipo",
                                            "path": str(team), "users": [PU("ana")], "groups": []}]}})
    return app


PAGES = ("/", "/home", "/files", "/recent", "/trash", "/search?q=acta", "/profile")


def test_without_personal_folders_only_the_shared_ones_are_left(shared_app, home):
    app = shared_app
    update_settings(app, permissions={"user": {p: True for p in ("upload", "download", "share_links", "view_trash")}})
    client, token = signed_in(app, "ana")
    (home / "mio.txt").write_text("mío", encoding="utf-8")
    plain = api_token(app)
    bearer = {"Authorization": f"Bearer {plain}"}
    link = client.post("/links", data={"address": "home", "path": "mio.txt"},
                       headers={"X-CSRF-Token": token, "Accept": "application/json"})
    address = "/s/" + link.get_json()["url"].rsplit("/s/", 1)[1]
    assert app.test_client().get(address).status_code == 200
    assert client.get("/f/home/").status_code == 200
    assert "home" in str(app.test_client().get("/api/v1/roots", headers=bearer).get_json())

    _set(app, "storage.home_enabled", False)
    assert client.get("/f/home/").status_code == 404
    assert app.test_client().get("/api/v1/files/home/", headers=bearer).status_code == 404
    roots = app.test_client().get("/api/v1/roots", headers=bearer).get_json()
    assert "home" not in str(roots)
    listing = app.test_client().open("/dav/", method="PROPFIND", headers={**basic_auth("ana", plain), "Depth": "1"})
    assert listing.status_code == 207 and b"/dav/home" not in listing.data
    assert app.test_client().get(address).status_code == 404
    for url in PAGES:
        response = client.get(url, follow_redirects=True)
        assert response.status_code == 200, url
        assert 'href="/f/home' not in response.get_data(as_text=True), url
    assert (home / "mio.txt").read_text(encoding="utf-8") == "mío"        # no se borra nada

    _set(app, "storage.home_enabled", True)
    assert "mio.txt" in client.get("/f/home/").get_data(as_text=True)     # y vuelven


def test_without_any_folder_the_files_page_says_so(app):
    update_settings(app, permissions={"user": {"download": True, "view_trash": True}})
    client, _ = signed_in(app, "ana")
    _set(app, "storage.home_enabled", False)
    assert "Todavía no tienes ninguna carpeta" in client.get("/files").get_data(as_text=True)
    for url in PAGES:
        assert client.get(url, follow_redirects=True).status_code == 200, url


def test_the_page_says_how_many_are_left_without_folders(app, admin):
    client, _ = admin
    add_user(app, "ana")
    _set(app, "storage.home_enabled", False)
    html = visible(client.get("/admin/settings/homes").get_data(as_text=True))
    assert "Las carpetas personales están apagadas" in html
    assert "2 personas no entran en ninguna carpeta compartida" in html
    with app.app_context():
        assert homes.without_shares(people.list_all(get_db(), enabled=True), settings()) == 2


def test_quotas_and_records_say_they_are_off(app, admin):
    client, _ = admin
    add_user(app, "ana")
    _set(app, "storage.home_enabled", False)
    page = client.get("/admin/settings/quotas").get_data(as_text=True)
    assert "las carpetas personales están apagadas" in page and "De dónde sale la cuota de cada persona" not in page
    record = client.get(f"/admin/users/{PU('ana')}").get_data(as_text=True)
    assert "esta persona no ve la suya" in record
    with app.app_context():
        assert quota.levels(get_db(), settings(), {}) == []
