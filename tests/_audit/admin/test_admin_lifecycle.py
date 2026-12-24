"""Un administrador desactivado, degradado o borrado deja de administrar (sesión y tokens), y el último
administrador activo no se puede quitar por ninguna vía (web, API, en bloque, grupo de serie)."""
from __future__ import annotations

import json
import threading

import pytest

from tests._audit.admin.conftest import bearer, snapshot
from tests.helpers import get_user, signed_in

A = "/api/v1/admin"


def _set(app, username, **fields):
    from storageweb.db.repositories import users
    from storageweb.web.context import get_db
    with app.app_context():
        users.update(get_db(), get_user(app, username)["id"], **fields)


def test_disabled_admin_loses_session_and_tokens(world):
    w = world
    assert w.root.get("/admin/").status_code == 200
    assert w.app.test_client().get(A + "/users", headers=bearer(w.tokens["root_admin"])).status_code == 200
    _set(w.app, "root", enabled=False)
    resp = w.root.get("/admin/")
    assert resp.status_code == 302 and "/login" in resp.location
    resp = w.app.test_client().get(A + "/users", headers=bearer(w.tokens["root_admin"]))
    assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "account_disabled"
    # ni escribiendo con la sesión antigua
    w.root.post(f"/admin/users/{w.uid['ana']}", data={"_csrf": w.root_csrf, "role": "admin"})
    assert get_user(w.app, "ana")["role"] == "user"


def test_demoted_admin_loses_everything_admin(world):
    w = world
    _set(w.app, "root", role="user")
    assert w.root.get("/admin/").status_code == 403
    resp = w.app.test_client().get(A + "/users", headers=bearer(w.tokens["root_admin"]))
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "no_permission"
    # No puede rotar su token de administración (sería uno nuevo de administración)
    before = snapshot(w.app)["api_tokens"]
    resp = w.root.post(f"/profile/tokens/{w.root_token_id}/rotate", data={"_csrf": w.root_csrf})
    assert resp.status_code == 404
    assert snapshot(w.app)["api_tokens"] == before
    # Ni crear uno
    w.root.post("/profile/tokens", data={"_csrf": w.root_csrf, "label": "n", "scope": "admin", "days": "30"})
    assert snapshot(w.app)["api_tokens"] == before
    # Ni cambiarse el rol por la API con su sesión
    resp = w.root.patch(f"{A}/users/{w.uid['root']}", data=json.dumps({"role": "admin"}),
                        content_type="application/json", headers={"X-CSRF-Token": w.root_csrf})
    assert resp.status_code == 403 and get_user(w.app, "root")["role"] == "user"


def test_admin_token_off_switch_and_network(world):
    from tests.helpers import update_settings
    w = world
    c = w.app.test_client()
    update_settings(w.app, security={"admin_tokens_enabled": False})
    assert c.get(A + "/users", headers=bearer(w.tokens["root_admin"])).status_code == 403
    update_settings(w.app, security={"admin_tokens_enabled": True, "admin_token_allowed_networks": ["10.0.0.0/8"]})
    resp = c.get(A + "/users", headers=bearer(w.tokens["root_admin"]))
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "network_not_allowed"


# --------------------------------------------------------------------------- último administrador

@pytest.fixture
def lone(make_app):
    """Un solo administrador (root) con sesión y token de administración, y ana."""
    from tests.helpers import add_user, api_token
    app = make_app({"security": {"admin_tokens_enabled": True}})
    root, csrf = signed_in(app, "root", role="admin")
    add_user(app, "ana")
    tok = api_token(app, "root", scope="admin", days=30)
    return app, root, csrf, tok


def test_last_admin_cannot_be_removed_any_way(lone):
    app, root, csrf, tok = lone
    uid = get_user(app, "root")["uid"]
    c = app.test_client()
    h = bearer(tok)
    from storageweb.web.context import get_db
    with app.app_context():
        admins_uid = get_db().execute("SELECT uid FROM groups WHERE builtin=1").fetchone()[0]
    js = "application/json"
    attempts = [
        c.patch(f"{A}/users/{uid}", headers=h, data=json.dumps({"role": "user"}), content_type=js),
        c.patch(f"{A}/users/{uid}", headers=h, data=json.dumps({"enabled": False}), content_type=js),
        c.delete(f"{A}/users/{uid}", headers=h),
        c.delete(f"{A}/groups/{admins_uid}/members/{uid}", headers=h),
        c.put(f"{A}/groups/{admins_uid}/members", headers=h, data=json.dumps({"users": []}), content_type=js),
        c.patch(f"{A}/groups/{admins_uid}", headers=h, data=json.dumps({"enabled": False}), content_type=js),
        root.post(f"/admin/users/{uid}", data={"_csrf": csrf, "role": "user"}),
        root.post(f"/admin/users/{uid}/status", data={"_csrf": csrf, "enabled": "0"}),
        root.post(f"/admin/users/{uid}/delete", data={"_csrf": csrf}),
        root.post("/admin/users/bulk", data={"_csrf": csrf, "action": "role_user", "user_uids": [uid]}),
        root.post("/admin/users/bulk", data={"_csrf": csrf, "action": "role:none", "user_uids": [uid]}),
        root.post("/admin/users/bulk", data={"_csrf": csrf, "action": "disable", "user_uids": [uid]}),
        root.post(f"/admin/groups/{admins_uid}/members/{uid}/remove", data={"_csrf": csrf}),
    ]
    row = get_user(app, "root")
    assert row is not None and row["role"] == "admin" and row["enabled"], [a.status_code for a in attempts]


def test_positive_admin_can_promote_and_demote_others(lone):
    app, _root, _csrf, tok = lone
    c, h = app.test_client(), bearer(tok)
    ana = get_user(app, "ana")["uid"]
    assert c.patch(f"{A}/users/{ana}", headers=h, data=json.dumps({"role": "admin"}),
                   content_type="application/json").status_code == 200
    assert get_user(app, "ana")["role"] == "admin"
    assert c.patch(f"{A}/users/{ana}", headers=h, data=json.dumps({"role": "user"}),
                   content_type="application/json").status_code == 200
    assert get_user(app, "ana")["role"] == "user"


def test_two_admins_demoting_each_other_concurrently_keep_one_admin(make_app, monkeypatch):
    """Se fuerza el entrelazado (las dos comprobaciones antes de las dos escrituras) con una barrera tras la
    comprobación real del último administrador; las dos peticiones van en hilos con su propia conexión."""
    from storageweb.core import accounts
    from tests.helpers import add_user, api_token
    app = make_app({"security": {"admin_tokens_enabled": True}})
    add_user(app, "a1", role="admin")
    add_user(app, "a2", role="admin")
    t1, t2 = api_token(app, "a1", scope="admin", days=30), api_token(app, "a2", scope="admin", days=30)
    u1, u2 = get_user(app, "a1")["uid"], get_user(app, "a2")["uid"]
    import time
    real = accounts._guard_last_admin

    def guarded(*args, **kw):
        real(*args, **kw)          # la comprobación de verdad (pasa: el otro sigue siendo admin)
        time.sleep(0.5)            # sin el bloqueo, la otra petición comprobaría aquí antes de esta escritura
    from storageweb.core.accounts import manage as accounts_manage
    monkeypatch.setattr(accounts_manage, "_guard_last_admin", guarded)   # donde lo llaman (update_account…)
    codes = {}

    def demote(token, target, key):
        resp = app.test_client().patch(f"{A}/users/{target}", headers=bearer(token),
                                       data=json.dumps({"role": "user"}), content_type="application/json")
        codes[key] = resp.status_code
    th = [threading.Thread(target=demote, args=(t1, u2, "a1->a2")),
          threading.Thread(target=demote, args=(t2, u1, "a2->a1"))]
    for t in th:
        t.start()
    for t in th:
        t.join(30)
    print("códigos:", codes, "roles:", get_user(app, "a1")["role"], get_user(app, "a2")["role"])
    from storageweb.db.repositories import users
    from storageweb.web.context import get_db
    with app.app_context():
        assert users.count_admins(get_db()) >= 1
