"""Asignación masiva en la API de administración: campos no previstos en POST/PATCH no llegan a la base de datos;
valores que darían más de lo permitido (rol admin a un grupo, claves de rol reservadas, carpetas fuera de las
permitidas fijadas en config.json, ajustes de arranque, ajustes fijados) se rechazan."""
from __future__ import annotations

import json

import pytest

from storageweb import create_app, uids
from tests._audit.admin.conftest import STAMPS, bearer, diff, snapshot
from tests.helpers import S, add_user, api_token, get_user
from tests.sso_helpers import ENTRAID_KEY

A = "/api/v1/admin"
JS = "application/json"


@pytest.fixture
def api(make_app):
    app = make_app({"security": {"admin_tokens_enabled": True}})
    add_user(app, "root", role="admin")
    add_user(app, "ana")
    token = api_token(app, "root", scope="admin", days=30)
    client = app.test_client()

    def call(method, url, js=None):
        return client.open(A + url, method=method, headers=bearer(token),
                           data=json.dumps(js) if js is not None else None, content_type=JS)
    call.app = app
    return call


def test_user_patch_ignores_unexpected_columns(api):
    ana = get_user(api.app, "ana")
    resp = api("PATCH", f"/users/{ana['uid']}", {
        "display_name": "Ana", "source": ENTRAID_KEY, "username": "root", "uid": "00000000-0000-4000-8000-000000000000",
        "id": 1, "password_hash": "pbkdf2:x", "external_id": "x", "external_groups": "admins", "groups_effective": "x",
        "disabled_reason": "directory", "created_at": "2000", "last_login_at": "2000", "mfa": False, "locale": "en",
        "theme": "dark", "home_widgets": "[]"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    after = get_user(api.app, "ana")
    changed = {k for k in after.keys() if after[k] != ana[k]}
    assert changed - STAMPS <= {"display_name"}, changed


def test_user_create_ignores_unexpected_columns(api):
    resp = api("POST", "/users", {"username": "nuevo", "password": "Una-contraseña-larga-2026", "role": "none",
                                  "uid": "11111111-1111-4111-8111-111111111111", "id": 1,
                                  "password_hash": "x", "external_id": "x", "external_groups": "admins",
                                  "disabled_reason": "directory", "home_quota_mb": 5})
    assert resp.status_code == 201, resp.get_data(as_text=True)
    row = get_user(api.app, "nuevo")
    assert row["uid"] != "11111111-1111-4111-8111-111111111111" and row["id"] != 1
    assert row["password_hash"] != "x" and not row["external_id"] and not row["external_groups"]
    assert row["role"] == "none" and row["disabled_reason"] is None


@pytest.mark.parametrize("role", ["ADMIN", "Admin", " admin", "admin ", "root", "superuser", "", None, 1, ["admin"]])
def test_user_patch_role_only_existing(api, role):
    ana = get_user(api.app, "ana")
    resp = api("PATCH", f"/users/{ana['uid']}", {"role": role})
    assert get_user(api.app, "ana")["role"] in ("user",), (role, resp.status_code)


def test_groups_never_get_admin_role_or_builtin(api):
    resp = api("POST", "/groups", {"label": "equipo", "role": "admin", "builtin": True,
                                   "uid": uids.GROUP_ADMINS, "id": 1})
    rows = api("GET", "/groups").get_json()["groups"]
    eq = next(g for g in rows if g["label"] == "equipo")
    assert eq["uid"] != uids.GROUP_ADMINS                       # el uid lo pone StorageWeb, nunca el que se mande
    assert eq["role"] is None and eq["builtin"] is False, resp.get_data(as_text=True)
    for role in ("admin", "ADMIN", "Admin", " admin "):
        r = api("PATCH", f"/groups/{eq['uid']}", {"role": role, "builtin": True, "uid": uids.GROUP_ADMINS})
        assert r.status_code == 400, (role, r.status_code)
    row = api("GET", f"/groups/{eq['uid']}").get_json()
    assert row["role"] is None and row["builtin"] is False and row["uid"] == eq["uid"]
    admins = next(g for g in rows if g["builtin"])
    assert api("PATCH", f"/groups/{admins['uid']}", {"role": "user"}).status_code == 400


@pytest.mark.parametrize("key", ["admin", "user", "none", "new", "list", "panel", "ADMIN", "Admin"])
def test_roles_cannot_take_builtin_or_reserved_keys(api, key):
    before = snapshot(api.app)["roles"]
    resp = api("POST", "/roles", {"label": f"Rol {key}", "key": key, "permissions": ["download"]})
    assert resp.status_code == 400, (key, resp.status_code, resp.get_data(as_text=True))
    assert snapshot(api.app)["roles"] == before


def test_roles_permissions_only_known(api):
    for perms in (["admin"], ["download", "administer"], "download", [{"x": 1}]):
        assert api("POST", "/roles", {"label": "R", "permissions": perms}).status_code == 400
    assert api("PATCH", "/roles/admin", {"permissions": []}).status_code == 400
    assert api("PATCH", "/roles/none", {"permissions": ["download"]}).status_code == 400


def test_settings_patch_drops_unknown_and_boot_keys(api):
    before = snapshot(api.app)
    eff_before = api("GET", "/settings").get_json()["settings"]
    resp = api("PATCH", "/settings", {"database": "C:/evil.db", "data_dir": "C:/", "secret_key": "x",
                                      "roles": {"poder": {"label": "P", "permissions": ["delete"]}},
                                      "group_roles": {"equipo": "admin"}, "server": {"host": "0.0.0.0", "behind_proxy": False},
                                      "settings_profile": "otro", "inventado": {"x": 1}})
    print("PATCH desconocidos:", resp.status_code, resp.get_data(as_text=True)[:300])
    after = snapshot(api.app)
    changed = diff(before, after)
    # nada de eso puede quedar guardado como ajuste web
    rows = " ".join(after.get("settings_values", []))
    for word in ("evil.db", "secret_key", "group_roles", "0.0.0.0", "behind_proxy", "inventado", "settings_profile"):
        assert word not in rows, (word, changed)
    eff_after = api("GET", "/settings").get_json()["settings"]
    assert "group_roles" not in eff_after and eff_after.get("roles") == eff_before.get("roles")


@pytest.mark.parametrize("body", [{"storage": {"shares": {}}}, {"storage": {"locations": {}}},
                                  {"storage": {"shares": {"x": {"path": "C:/"}}}},
                                  {"storage": {"locations": {"x": {"type": "smb"}}}},
                                  {"storage.shares": []}, {"quotas": {"group_quotas": {"equipo": 1}}}])
def test_settings_patch_cannot_touch_shares_or_locations(make_app, tmp_path, body):
    """NOT_HERE se mira sobre las rutas «aplanadas»: un dict vacío o con otra forma no deja ruta que comparar."""
    (tmp_path / "d").mkdir()
    app = make_app({"security": {"admin_tokens_enabled": True},
                    "storage": {"shares": [{"uid": S("docs"), "address": "docs", "label": "Docs", "path": str(tmp_path / "d")}]}})
    add_user(app, "root", role="admin")
    tok = api_token(app, "root", scope="admin", days=30)
    c = app.test_client()
    before = snapshot(app)
    resp = c.patch(A + "/settings", headers=bearer(tok), data=json.dumps(body), content_type=JS)
    print(body, "->", resp.status_code, resp.get_data(as_text=True)[:200])
    after = snapshot(app)
    assert not diff(before, after).get("shares") and not diff(before, after).get("share_access")
    assert not diff(before, after).get("locations")
    assert resp.status_code == 400 or not diff(before, after), diff(before, after)


def test_locked_allowed_folders_bound_admin_tokens(write_config, tmp_path):
    """Con storage.allowed_folders fijado en config.json, ni una carpeta compartida, ni una carpeta personal, ni el
    propio ajuste salen de ahí por la API (es el límite para los administradores web)."""
    allowed = tmp_path / "permitida"
    allowed.mkdir()
    outside = tmp_path / "fuera"
    outside.mkdir()
    app = create_app(str(write_config({"security": {"admin_tokens_enabled": True},
                                       "storage": {"allowed_folders": [str(allowed)],
                                                   "home_template": str(allowed / "{username}")}})))
    app.testing = True
    add_user(app, "root", role="admin")
    add_user(app, "ana")
    tok = api_token(app, "root", scope="admin", days=30)
    c = app.test_client()
    h = bearer(tok)
    r1 = c.post(A + "/shares", headers=h, data=json.dumps({"uid": S("fuera"), "address": "fuera", "label": "F", "path": str(outside)}),
                content_type=JS)
    r1b = c.post(A + "/shares", headers=h, data=json.dumps({"address": "trav", "label": "T",
                                                           "path": str(allowed) + "/../fuera"}), content_type=JS)
    r2 = c.patch(A + f"/users/{get_user(app, 'ana')['uid']}", headers=h,
                 data=json.dumps({"home_path": str(outside)}), content_type=JS)
    r2b = c.post(A + "/users", headers=h, data=json.dumps({"username": "eva", "password": "Una-contraseña-larga-2026",
                                                          "home_path": str(allowed) + "\\..\\fuera"}), content_type=JS)
    r3 = c.patch(A + "/settings", headers=h, data=json.dumps({"storage": {"allowed_folders": [str(outside)]}}),
                 content_type=JS)
    codes = [r.status_code for r in (r1, r1b, r2, r2b, r3)]
    assert codes == [400, 400, 400, 400, 400], (codes, r1b.get_data(as_text=True)[:200], r2b.get_data(as_text=True)[:200])
    assert get_user(app, "ana")["home_path"] is None and get_user(app, "eva") is None
