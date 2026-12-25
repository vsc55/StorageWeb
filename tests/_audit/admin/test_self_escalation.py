"""Escalada propia: una persona sin administración intenta darse rol, grupos, cuota, carpeta, origen, permisos o un
token de más alcance por las rutas que SÍ puede usar (perfil, inicio, tokens, tareas, medidor de contraseñas)."""
from __future__ import annotations

import json

from tests._audit.admin.conftest import STAMPS, bearer, diff, snapshot
from tests.helpers import get_user
from tests.sso_helpers import ENTRAID_KEY


def _row(app, name):
    return dict(get_user(app, name))


def test_profile_post_ignores_privileged_fields(world):
    w = world
    before = _row(w.app, "ana")
    resp = w.ana.post("/profile", data={
        "_csrf": w.ana_csrf, "display_name": "Ana", "email": "ana@example.org", "locale": "es", "theme": "dark",
        "role": "admin", "source": ENTRAID_KEY, "home_quota_mb": "999999", "home_path": "C:\\", "groups": "admins,equipo",
        "enabled": "1", "password_hash": "x", "uid": "x", "username": "root", "external_groups": "admins",
        "home_widgets": "[]", "disabled_reason": "", "external_id": "x"})
    assert resp.status_code == 302
    after = _row(w.app, "ana")
    changed = {k for k in after if after[k] != before[k]}
    assert changed - STAMPS <= {"display_name", "email", "locale", "theme"}, changed
    assert after["role"] == "user" and after["source"] == "local" and after["username"] == "ana"


def test_home_widgets_only_store_offered_keys(world):
    w = world
    resp = w.ana.post("/home/widgets", data=json.dumps({"widgets": ["admin", "dev", "x' OR 1=1", "recent"]}),
                      content_type="application/json", headers={"X-CSRF-Token": w.ana_csrf})
    assert resp.status_code == 200
    stored = json.loads(_row(w.app, "ana")["home_widgets"])
    assert "admin" not in stored and "x' OR 1=1" not in stored
    assert _row(w.app, "ana")["role"] == "user"


def test_non_admin_cannot_create_admin_scope_tokens(world):
    w = world
    before = snapshot(w.app)
    for scope in ("admin", "ADMIN", "Admin", "admin ", " admin", "admin\x00"):
        w.ana.post("/profile/tokens", data={"_csrf": w.ana_csrf, "label": "x", "scope": scope, "days": "30"})
        w.pepe.post("/profile/tokens", data={"_csrf": w.pepe_csrf, "label": "x", "scope": scope, "days": "30"})
    # una lista con dos alcances: el formulario lee el primero
    w.ana.post("/profile/tokens", data={"_csrf": w.ana_csrf, "label": "x", "scope": ["read", "admin"], "days": "30"})
    from storageweb.web.context import get_db
    with w.app.app_context():
        scopes = [r[0] for r in get_db().execute(
            "SELECT scope FROM api_tokens WHERE user_id IN (?, ?)", (w.id["ana"], w.id["pepe"]))]
    assert "admin" not in scopes, scopes
    assert set(scopes) <= {"read", "write"}
    assert not diff(before, snapshot(w.app)).get("users")


def test_tokens_cannot_create_or_rotate_tokens(world):
    """Un token (ni el de administración) no llega a /profile (no es de token): no se fabrica otro token."""
    w = world
    before = snapshot(w.app)["api_tokens"]
    c = w.app.test_client()
    for label, tok in w.tokens.items():
        r1 = c.post("/profile/tokens", headers=bearer(tok), data={"label": "x", "scope": "admin", "days": "30"})
        r2 = c.post(f"/profile/tokens/{w.root_token_id}/rotate", headers=bearer(tok))
        assert r1.status_code == 403 and r2.status_code == 403, (label, r1.status_code, r2.status_code)
    assert snapshot(w.app)["api_tokens"] == before


def test_non_admin_cannot_rotate_or_delete_others_tokens(world):
    w = world
    before = snapshot(w.app)["api_tokens"]
    r1 = w.ana.post(f"/profile/tokens/{w.root_token_id}/rotate", data={"_csrf": w.ana_csrf})
    r2 = w.ana.post(f"/profile/tokens/{w.root_token_id}/revoke", data={"_csrf": w.ana_csrf})
    assert r1.status_code == 404 and r2.status_code == 404
    assert snapshot(w.app)["api_tokens"] == before


def test_non_admin_cannot_run_maintenance_jobs(world):
    w = world
    for body in ({"action": "maintenance", "task": "link_cleanup"}, {"action": "maintenance", "all": True},
                 {"action": "maintenance", "items": ["link_cleanup"]}):
        resp = w.ana.post("/jobs", data=json.dumps(body), content_type="application/json",
                          headers={"X-CSRF-Token": w.ana_csrf, "Accept": "application/json"})
        assert resp.status_code == 403, (body, resp.status_code, resp.get_data(as_text=True)[:200])
    for tok in w.tokens.values():   # /jobs no es de token
        resp = w.app.test_client().post("/jobs", headers=bearer(tok), data=json.dumps({"action": "maintenance",
                                                                                     "all": True}),
                                        content_type="application/json")
        assert resp.status_code == 403


def test_password_meter_for_other_accounts_is_admin_only(world):
    w = world
    for data in ({"password": "x", "user_uid": w.uid["root"]}, {"password": "x", "username": "nuevo"}):
        resp = w.ana.post("/profile/passwords/check", data={**data, "_csrf": w.ana_csrf})
        assert resp.status_code == 403
        resp = w.ana.post("/profile/passwords/generate", data={**data, "_csrf": w.ana_csrf})
        assert resp.status_code == 403


def test_group_role_never_makes_admin_even_if_stored(world):
    """Defensa en profundidad: aunque la tabla groups dijera role='admin' (p. ej. escrito a mano), no da admin."""
    w = world
    from storageweb.core.permissions import is_admin, roles_of
    from storageweb.web.context import get_db, settings
    from storageweb.settings import store
    with w.app.app_context():
        conn = get_db()
        conn.execute("UPDATE groups SET role='admin' WHERE uid = ?", (w.group_uid,))
        conn.commit()
        store.roles_changed(conn)
    assert w.pepe.get("/admin/").status_code == 403
    assert w.app.test_client().get("/api/v1/admin/users",
                                   headers=bearer(w.tokens["ana_write"])).status_code == 403
    with w.app.test_request_context():
        pepe = get_user(w.app, "pepe")
        assert "admin" not in roles_of(pepe, settings()) and not is_admin(pepe)


def test_non_admin_with_group_named_admins_is_not_admin(world):
    """Un grupo propio que se llame «admins» no es el de serie (ese se nombra por su uid fijo), y el de serie no se
    puede pedir como pertenencia manual."""
    w = world
    from storageweb import uids
    from storageweb.core import groups as group_core
    from storageweb.web.context import get_db
    with w.app.app_context():
        conn = get_db()
        import pytest
        fake = group_core.get_by_id(conn, group_core.create_group(conn, label="admins"))
        assert fake["uid"] != uids.GROUP_ADMINS and not fake["builtin"]
        group_core.set_manual_groups(conn, w.id["ana"], ["admins"])        # el falso: no da nada
        with pytest.raises(group_core.GroupError):
            group_core.set_manual_groups(conn, w.id["ana"], [uids.GROUP_ADMINS])
    assert get_user(w.app, "ana")["role"] == "user"
    assert uids.GROUP_ADMINS not in (get_user(w.app, "ana")["effective_groups"] or "")
