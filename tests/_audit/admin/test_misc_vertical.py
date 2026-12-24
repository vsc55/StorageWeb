"""Otras comprobaciones verticales: la política de verificación para administradores al ascender a alguien con la
sesión abierta, enlaces de otros, y restablecer un ajuste fijado en config.json."""
from __future__ import annotations

import json

import pytest

from storageweb import create_app
from tests._audit.admin.conftest import bearer, snapshot
from tests.helpers import add_user, api_token, get_user, login, signed_in

A = "/api/v1/admin"


def test_promotion_with_mfa_policy_does_not_skip_second_step(make_app):
    app = make_app({"security": {"mfa_required": "admins", "admin_tokens_enabled": True}})
    add_user(app, "root", role="admin")
    tok = api_token(app, "root", scope="admin", days=30)
    ana, _csrf = signed_in(app, "ana")                      # usuaria: entra sin segundo paso
    resp = app.test_client().patch(f"{A}/users/{get_user(app, 'ana')['uid']}", headers=bearer(tok),
                                   data=json.dumps({"role": "admin"}), content_type="application/json")
    assert resp.status_code == 200
    # Un inicio de sesión nuevo de ana ahora exige dar de alta el segundo paso (no da sesión)...
    fresh = app.test_client()
    r = login(fresh, "ana")
    assert "/login/mfa/enrol" in (r.location or ""), r.location
    assert fresh.get("/admin/").status_code != 200
    # ...pero la sesión que ya tenía administra sin él
    code = ana.get("/admin/").status_code
    print("sesión antigua de ana en /admin/ tras ascender:", code)
    assert code != 200


def test_links_of_others_are_not_reachable_by_non_admins(make_app):
    app = make_app({"permissions": {"user": {"upload": True, "download": True, "share_links": True}}})
    add_user(app, "root", role="admin")
    root_tok = api_token(app, "root", scope="write")
    c = app.test_client()
    c.put("/api/v1/content/home/r.txt", data=b"x", headers=bearer(root_tok))
    link = c.post("/api/v1/links", json={"address": "home", "path": "r.txt", "days": 7}, headers=bearer(root_tok))
    assert link.status_code == 201, link.get_data(as_text=True)
    uid = link.get_json()["uid"]
    ana, csrf = signed_in(app, "ana")
    ana_tok = api_token(app, "ana", scope="write")
    before = snapshot(app)["share_links"]
    assert ana.get(f"/links/{uid}/activity").status_code in (403, 404)
    assert ana.get(f"/links/{uid}/activity.csv").status_code in (403, 404)
    assert ana.post(f"/links/{uid}/revoke", data={"_csrf": csrf}).status_code in (403, 404)
    for m, u in (("GET", f"/api/v1/links/{uid}"), ("DELETE", f"/api/v1/links/{uid}"),
                 ("GET", f"/api/v1/links/{uid}/activity")):
        assert c.open(u, method=m, headers=bearer(ana_tok)).status_code == 404
    assert snapshot(app)["share_links"] == before


def test_reset_field_cannot_unlock_config_values(write_config, tmp_path):
    allowed = tmp_path / "permitida"
    allowed.mkdir()
    app = create_app(str(write_config({"storage": {"allowed_folders": [str(allowed)],
                                                   "home_template": str(allowed / "{username}")},
                                       "security": {"admin_tokens_enabled": False}})))
    app.testing = True
    root, csrf = signed_in(app, "root", role="admin")
    for path in ("storage.allowed_folders", "security.admin_tokens_enabled", "database", "data_dir"):
        root.post("/admin/settings/reset-field", data={"_csrf": csrf, "field": path, "section": "files"})
    root.post("/admin/settings/reset", data={"_csrf": csrf, "section": "server_folders"})
    with app.app_context():
        from storageweb.web.context import settings
        cfg = settings()
        assert cfg["storage"]["allowed_folders"] == [str(allowed)]
        assert cfg["security"]["admin_tokens_enabled"] is False
