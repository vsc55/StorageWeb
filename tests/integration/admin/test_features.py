"""La vista *Funciones* del Resumen: cada función con su estado y su interruptor, que se aplica al momento con la misma
validación que su página de ajustes."""
from __future__ import annotations

import re

import pytest

from storageweb import create_app
from storageweb.core.features import BY_PATH, FEATURES
from storageweb.settings.defaults import DEFAULTS
from storageweb.settings.layers import get_path
from storageweb.web import nav
from storageweb.web.context import settings
from tests.helpers import (
    last_audit,
    last_detail,
    signed_in,
    update_settings,
    visible,
)
from tests.sso_helpers import ENTRAID_KEY, entraid_auth

VIEW = "/admin/?view=features"


def _value(app, path: str):
    with app.app_context():
        return get_path(settings(), path)


def _switch(client, csrf, feature: str, state: str):
    """Lo que manda el interruptor con JavaScript: ``{ok, message}``."""
    return client.post("/admin/features", data={"_csrf": csrf, "feature": feature, "state": state},
                       headers={"Accept": "application/json"})


def _row(client, key: str) -> str:
    html = client.get(VIEW).get_data(as_text=True)
    start = html.index(f'data-key="{key}"')
    return html[start:html.index("</li>", start)]


@pytest.mark.parametrize("feature", FEATURES, ids=lambda f: f.path)
def test_each_feature_is_a_setting_with_its_page(feature):
    assert get_path(DEFAULTS, feature.path) in feature.values
    assert nav.page_for_path(feature.path) in nav.PAGES
    assert feature.zone in [zone.key for zone in nav.ZONES]
    assert not feature.needs or feature.needs in BY_PATH


def test_every_page_with_a_switch_is_in_the_view():
    assert {page.switch for page in nav.PAGES.values() if page.switch} <= set(BY_PATH)


def test_the_links_open_their_setting(admin):
    client, _csrf = admin
    html = client.get(VIEW).get_data(as_text=True)
    urls = set(re.findall(r'<a class="small" href="(/admin/settings/[^"#]+)#([^"]+)"', html))
    assert len(urls) == html.count('class="switch-button"')
    pages = {url: client.get(url).get_data(as_text=True) for url in {url for url, _anchor in urls}}
    assert [(url, anchor) for url, anchor in urls if f'id="{anchor}"' not in pages[url]] == []


@pytest.mark.parametrize("path", ["links.enabled", "storage.home_enabled", "trash.enabled", "metrics.enabled",
                                  "finder.engine", "audit.own_activity_enabled"])
def test_a_switch_changes_only_its_setting(app, admin, path):
    client, csrf = admin
    off, on = BY_PATH[path].values
    with app.app_context():
        before = {f.path: f.is_on(settings()) for f in FEATURES}
    for state, value in (("on", on), ("off", off), ("on", on)):
        answer = _switch(client, csrf, path, state).get_json()
        assert answer["ok"], answer
        assert _value(app, path) == value
        assert f'aria-checked="{"true" if state == "on" else "false"}"' in _row(client, path)
    with app.app_context():
        after = {f.path: f.is_on(settings()) for f in FEATURES}
    assert after == {**before, path: True}


def test_the_change_is_audited_once(app, admin):
    client, csrf = admin
    _switch(client, csrf, "trash.enabled", "off")
    detail, row = last_detail(app, "settings_updated"), last_audit(app, "settings_updated")
    assert "section=trash" in detail and "fields=trash.enabled" in detail and "enabled=no" in detail
    assert _switch(client, csrf, "trash.enabled", "off").get_json() == {"ok": True, "message": ""}   # ya lo estaba
    assert last_audit(app, "settings_updated")["id"] == row["id"]


def test_turning_off_asks_first_and_turning_on_does_not(admin):
    client, csrf = admin
    row = _row(client, "trash.enabled")
    assert "js-confirm" in row and "Eliminar es para siempre" in row and "¿Apagar «Papelera»?" in row
    _switch(client, csrf, "trash.enabled", "off")
    assert "js-confirm" not in _row(client, "trash.enabled")


def test_personal_folders_say_who_would_have_none(app, admin):
    client, _csrf = admin
    assert "no entran en ninguna carpeta compartida" in _row(client, "storage.home_enabled") \
        or "no entra en ninguna carpeta compartida" in _row(client, "storage.home_enabled")


def test_without_javascript_it_goes_back_to_the_view(app, admin):
    client, csrf = admin
    data = {"_csrf": csrf, "feature": "trash.enabled", "state": "off"}
    resp = client.post("/admin/features", data=data)
    assert resp.status_code == 302 and resp.headers["Location"].endswith(VIEW)
    assert "«Papelera»: apagada." in visible(client.get(VIEW).get_data(as_text=True))


def test_what_is_fixed_outside_the_web_cannot_be_moved(write_config):
    app = create_app(str(write_config({"links": {"enabled": False}})))
    app.testing = True
    client, csrf = signed_in(app, "root", role="admin", csrf_url="/admin/")
    row = _row(client, "links.enabled")
    assert "disabled" in row and "config.json" in row
    assert _switch(client, csrf, "links.enabled", "on").get_json()["ok"] is False
    assert _value(app, "links.enabled") is False


def test_a_feature_that_needs_another_waits_for_it(app, admin):
    client, csrf = admin
    update_settings(app, finder={"engine": "live"}, integrity={"verify_enabled": False})
    assert "Necesita «Índice de búsqueda»" in _row(client, "integrity.verify_enabled")
    answer = _switch(client, csrf, "integrity.verify_enabled", "on").get_json()
    assert answer == {"ok": False, "message": "Necesita «Índice de búsqueda»."}
    _switch(client, csrf, "finder.engine", "on")
    assert _switch(client, csrf, "integrity.verify_enabled", "on").get_json()["ok"]


def test_a_channel_without_its_data_says_what_is_missing(app, admin):
    client, csrf = admin
    answer = _switch(client, csrf, "notifications.webhook.enabled", "on").get_json()
    assert answer["ok"] is False and "«Dirección del webhook»" in answer["message"]
    assert _value(app, "notifications.webhook.enabled") is False


def test_your_own_sign_in_method_cannot_be_turned_off(app, admin):
    client, csrf = admin
    row = _row(client, "auth:local")
    assert "Encendido. Tu cuenta entra con este método" in row and "#i-lock" in row and 'aria-checked="true"' in row
    assert "#i-lock" not in _row(client, "trash.enabled")          # el candado, solo en lo que no se puede cambiar
    assert _switch(client, csrf, "auth:local", "off").get_json()["ok"] is False
    assert _value(app, "auth.local.enabled") is True


def test_a_provider_keeps_its_data_when_turned_off_and_on(app, admin):
    client, csrf = admin
    update_settings(app, auth=entraid_auth(enabled=True, tenant_id="contoso.onmicrosoft.com", client_id="app-1",
                                           client_secret="s"))
    with app.app_context():
        before = settings()["auth"]["oidc"]["providers"]
    for state in ("off", "on"):
        assert _switch(client, csrf, f"auth:{ENTRAID_KEY}", state).get_json()["ok"]
        with app.app_context():
            now = settings()["auth"]["oidc"]["providers"]
        assert now == [{**before[0], "enabled": state == "on"}]


def test_unknown_or_malformed_requests(app, admin):
    client, csrf = admin
    assert _switch(client, csrf, "links.max_days", "on").status_code == 404      # un ajuste, pero no una función
    assert _switch(client, csrf, "trash.enabled", "maybe").status_code == 400
    other, other_csrf = signed_in(app, "ana")
    assert _switch(other, other_csrf, "trash.enabled", "off").status_code == 403
    assert _value(app, "trash.enabled") is True
