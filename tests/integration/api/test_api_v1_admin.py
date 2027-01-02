"""API v1 de administración (``/api/v1/admin``) y los tokens de alcance administración (docs/uso/api.md, ADR 0020)."""
import json

import pytest

from storageweb import create_app, uids
from storageweb.core import tokens
from tests.helpers import P, S, add_user, api_token, get_user, last_audit, signed_in, update_settings, U

A = "/api/v1/admin"


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def api(make_app):
    """Un administrador (``root``) con un token de administración; ``call(method, url, js=..., token=...)``."""
    app = make_app({"security": {"admin_tokens_enabled": True}})
    add_user(app, "root", role="admin")
    add_user(app, "ana")
    client = app.test_client()
    token = api_token(app, "root", scope="admin", name="automatizar", days=30)

    def call(method, url, js=None, token=token, **kw):
        if js is not None:
            kw.update(data=json.dumps(js), content_type="application/json")
        return client.open(A + url, method=method, headers=_bearer(token) if token else {}, **kw)
    call.app, call.token = app, token
    return call


# --------------------------------------------------------------------------- quién entra

def test_only_admin_tokens_of_admins_enter(make_app):
    app = make_app()
    add_user(app, "root", role="admin")
    add_user(app, "ana")
    client = app.test_client()
    files_token = api_token(app, "root", scope="write")
    admin_token = api_token(app, "root", scope="admin", days=30)
    # Apagados de serie: ni el de administración entra; uno de archivos, nunca
    for token in (files_token, admin_token):
        resp = client.get(A + "/users", headers=_bearer(token))
        assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "admin_token_required"
    assert client.get(A + "/users").status_code == 401
    update_settings(app, security={"admin_tokens_enabled": True})
    assert client.get(A + "/users", headers=_bearer(admin_token)).status_code == 200
    assert client.get(A + "/users", headers=_bearer(files_token)).status_code == 403
    # El de administración vale también para los archivos (como uno de escritura)
    assert client.get("/api/v1/roots", headers=_bearer(admin_token)).status_code == 200
    # Solo los administradores lo crean; si deja de serlo, no entra
    with app.app_context():
        from storageweb.web.context import get_db
        with pytest.raises(tokens.TokenError):
            tokens.create(get_db(), get_user(app, "ana"), label="x", scope="admin", days=30)
        with pytest.raises(tokens.TokenError):            # 30 días como mucho
            tokens.create(get_db(), get_user(app, "root"), label="x", scope="admin", days=90)
        get_db().execute("UPDATE users SET role = 'user' WHERE username = 'root'")
        get_db().commit()
    resp = client.get(A + "/users", headers=_bearer(admin_token))
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "no_permission"


def test_admin_session_needs_csrf_and_non_admins_are_out(make_app):
    app = make_app()
    client, csrf = signed_in(app, "root", role="admin")
    assert client.get(A + "/users").status_code == 200       # con la sesión, aunque los tokens estén apagados
    resp = client.post(A + "/roles", data=json.dumps({"label": "Sin CSRF"}), content_type="application/json")
    assert resp.status_code in (400, 403)
    resp = client.post(A + "/roles", data=json.dumps({"label": "Con CSRF", "permissions": ["download"]}),
                       content_type="application/json", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 201
    other, _csrf = signed_in(app, "ana")
    resp = other.get(A + "/users")
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "no_permission"


def test_admin_token_networks_and_expiry(make_app):
    app = make_app({"security": {"admin_tokens_enabled": True, "admin_token_allowed_networks": ["10.0.0.0/8"]}})
    add_user(app, "root", role="admin")
    client = app.test_client()
    token = api_token(app, "root", scope="admin", days=30)
    resp = client.get(A + "/users", headers=_bearer(token))                 # el cliente de pruebas es 127.0.0.1
    assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "network_not_allowed"
    update_settings(app, security={"admin_tokens_enabled": True, "admin_token_allowed_networks": ["127.0.0.0/8"]})
    assert client.get(A + "/users", headers=_bearer(token)).status_code == 200
    # Uno de antes de que existiera el límite (o con la fecha tocada): caduca a los 30 días de crearlo
    with app.app_context():
        from storageweb.web.context import get_db
        get_db().execute("UPDATE api_tokens SET created_at = '2020-01-01T00:00:00+00:00', expires_at = NULL")
        get_db().commit()
    resp = client.get(A + "/users", headers=_bearer(token))
    assert resp.status_code == 401 and resp.headers["X-StorageWeb-Reason"] == "token_expired"


def test_overview_warns_while_an_admin_token_is_valid(make_app):
    app = make_app({"security": {"admin_tokens_enabled": True}})
    client, _csrf = signed_in(app, "root", role="admin")
    with app.test_request_context():
        from storageweb.web.context import admin_alerts
        assert "admin_tokens" not in {a["key"] for a in admin_alerts()}
    api_token(app, "root", scope="admin", days=30)
    with app.test_request_context():
        from storageweb.web.context import admin_alerts
        assert "admin_tokens" in {a["key"] for a in admin_alerts()}


def test_profile_creates_admin_tokens_only_when_allowed(make_app):
    app = make_app()
    client, csrf = signed_in(app, "root", role="admin", csrf_url="/profile/tokens")
    assert 'value="admin"' not in client.get("/profile/tokens").get_data(as_text=True)    # apagados: ni se ofrece
    form = {"_csrf": csrf, "label": "auto", "scope": "admin", "days": "90"}
    client.post("/profile/tokens", data=form)
    with app.app_context():
        from storageweb.web.context import get_db
        assert get_db().execute("SELECT COUNT(*) FROM api_tokens").fetchone()[0] == 0
    update_settings(app, security={"admin_tokens_enabled": True})
    assert 'value="admin"' in client.get("/profile/tokens").get_data(as_text=True)
    client.post("/profile/tokens", data=form)                     # 90 días pedidos: se queda en 30
    with app.app_context():
        from storageweb.web.context import get_db
        row = get_db().execute("SELECT scope, created_at, expires_at FROM api_tokens").fetchone()
    assert row["scope"] == "admin" and row["expires_at"][:10] > row["created_at"][:10]
    from datetime import datetime
    assert (datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["created_at"])).days == 30
    # Quien no es administrador no lo ve ni lo crea
    other, other_csrf = signed_in(app, "ana", csrf_url="/profile/tokens")
    assert 'value="admin"' not in other.get("/profile/tokens").get_data(as_text=True)
    other.post("/profile/tokens", data={**form, "_csrf": other_csrf})
    with app.app_context():
        from storageweb.web.context import get_db
        assert get_db().execute("SELECT COUNT(*) FROM api_tokens WHERE scope = 'admin'").fetchone()[0] == 1


def test_profile_admin_token_asks_for_the_second_step(make_app):
    from tests.mfa_helpers import code, enroll
    app = make_app({"security": {"admin_tokens_enabled": True}})
    client, csrf = signed_in(app, "root", role="admin", csrf_url="/profile/tokens")
    secret, _codes = enroll(app, "root")
    assert 'name="code"' in client.get("/profile/tokens").get_data(as_text=True)
    form = {"_csrf": csrf, "label": "auto", "scope": "admin", "days": "30"}
    client.post("/profile/tokens", data=form)                      # sin código: no
    with app.app_context():
        from storageweb.web.context import get_db
        assert get_db().execute("SELECT COUNT(*) FROM api_tokens").fetchone()[0] == 0
    client.post("/profile/tokens", data={**form, "code": code(secret, 1)})
    with app.app_context():
        from storageweb.web.context import get_db
        assert get_db().execute("SELECT COUNT(*) FROM api_tokens WHERE scope = 'admin'").fetchone()[0] == 1


def test_connect_never_offers_admin(make_app):
    app = make_app({"security": {"admin_tokens_enabled": True}})
    client, _csrf = signed_in(app, "root", role="admin", csrf_url=None)
    page = client.get("/connect/vscode", query_string={
        "redirect_uri": "vscode://storageweb.storageweb-sync/auth", "challenge": "a" * 43,
        "state": "estado-de-prueba-123", "device": "PORTATIL-01"}).get_data(as_text=True)
    assert 'value="write"' in page and 'value="admin"' not in page


# --------------------------------------------------------------------------- personas

def test_users(api):
    resp = api("POST", "/users", js={"username": "beto", "password": "Una-clave-larga-9", "role": "user",
                                     "email": "beto@example.com", "groups": ["obra"]})
    assert resp.status_code == 201, resp.get_json()
    beto = resp.get_json()
    site = api("GET", f"/users/{beto['uid']}").get_json()["memberships"]
    found = api("GET", f"/users?group_uid={site[0]['uid']}").get_json()["users"]
    assert [u["username"] for u in found] == ["beto"]
    assert [m["label"] for m in site] == ["obra"]                       # el grupo que no existía, creado con ese nombre
    assert beto["source"] == "local" and beto["groups"] == [site[0]["uid"]] and beto["has_mfa"] is False
    assert resp.headers["Location"].endswith(f"/users/{beto['uid']}")
    detail = last_audit(api.app, "user_created")
    assert detail["username"] == "root" and "automatizar" in detail["detail"]           # el nombre del token
    assert api("POST", "/users", js={"username": "beto", "password": "Una-clave-larga-9"}).status_code == 400
    listing = api("GET", "/users?q=bet").get_json()
    assert listing["total"] == 1 and listing["users"][0]["username"] == "beto"
    resp = api("PATCH", f"/users/{beto['uid']}", js={"display_name": "Beto B.", "home_quota_mb": 50, "enabled": False})
    assert resp.status_code == 200
    assert resp.get_json()["display_name"] == "Beto B." and resp.get_json()["home_quota_mb"] == 50
    assert resp.get_json()["enabled"] is False and last_audit(api.app, "user_disabled") is not None
    assert api("PATCH", f"/users/{beto['uid']}", js={"enabled": "no"}).status_code == 400
    # El último administrador no se quita a sí mismo
    root = U(get_user(api.app, "root"))
    resp = api("PATCH", f"/users/{root}", js={"role": "user"})
    assert resp.status_code == 400 and resp.get_json()["error"]
    # Contraseña de otro: cierra sus sesiones; la propia, no aquí
    assert api("PUT", f"/users/{beto['uid']}/password", js={"password": "Otra-clave-larga-7"}).get_json() == \
        {"sessions_closed": 0}
    assert api("PUT", f"/users/{root}/password", js={"password": "Otra-clave-larga-7"}).status_code == 400
    assert api("PUT", f"/users/{beto['uid']}/password", js={"password": "corta"}).status_code == 400
    assert api("DELETE", f"/users/{beto['uid']}/mfa").get_json() == {"removed": False}
    assert api("GET", f"/users/{beto['uid']}/sessions").get_json() == {"sessions": []}
    assert api("GET", f"/users/{root}/tokens").get_json()["tokens"][0]["is_current"] is True
    assert api("DELETE", f"/users/{root}").status_code == 400                      # a sí mismo, no
    assert api("DELETE", f"/users/{beto['uid']}").status_code == 204
    assert api("GET", f"/users/{beto['uid']}").status_code == 404


def test_groups(api):
    assert api("POST", "/groups", js={"description": "sin nombre"}).status_code == 400   # el nombre es obligatorio
    resp = api("POST", "/groups", js={"label": "Obra", "role": "none", "home_quota_mb": 200})
    assert resp.status_code == 201, resp.get_json()
    site = resp.get_json()
    assert site["role"] == "none" and site["home_quota_mb"] == 200 and site["builtin"] is False
    assert "name" not in site and site["label"] == "Obra"           # el identificador es el uid, que pone StorageWeb
    uid = site["uid"]
    assert resp.headers["Location"].endswith(f"/groups/{uid}")
    assert api("POST", f"/groups/{uid}/members", js={"user": "ana"}).status_code == 201
    assert [m["username"] for m in api("GET", f"/groups/{uid}/members").get_json()["members"]] == ["ana"]
    add_user(api.app, "beto")
    result = api("PUT", f"/groups/{uid}/members", js={"users": ["beto"]}).get_json()
    assert result == {"added": ["beto"], "removed": ["ana"], "errors": []}
    beto = U(get_user(api.app, "beto"))
    assert api("DELETE", f"/groups/{uid}/members/{beto}").status_code == 204
    resp = api("PATCH", f"/groups/{uid}", js={"label": "Obra nueva", "enabled": False, "home_quota_mb": None})
    assert resp.get_json()["label"] == "Obra nueva" and resp.get_json()["enabled"] is False
    assert resp.get_json()["home_quota_mb"] is None
    assert api("PATCH", f"/groups/{uid}", js={"role": "admin"}).status_code == 400   # un grupo no hace admins
    admins = next(g for g in api("GET", "/groups").get_json()["groups"] if g["builtin"])
    assert admins["uid"] == uids.GROUP_ADMINS                          # el de serie, con su uid fijo
    assert api("DELETE", f"/groups/{admins['uid']}").status_code == 400
    assert api("DELETE", f"/groups/{uid}").status_code == 204
    assert api("GET", f"/groups/{uid}").status_code == 404


def test_group_access_to_shares(api, tmp_path):
    (tmp_path / "comun").mkdir()
    ana = U(get_user(api.app, "ana"))
    assert api("POST", "/shares", js={"uid": S("comun"), "address": "comun", "label": "Común", "path": str(tmp_path / "comun"),
                                      "access": [{"kind": "user", "ref": ana, "access_level": "write"}]}).status_code == 201
    uid = api("POST", "/groups", js={"label": "obra"}).get_json()["uid"]
    resp = api("PUT", f"/groups/{uid}/access", js={"shares": {S("comun"): "read"}})        # cada carpeta, por su uid
    assert resp.status_code == 200 and [(s["address"], s["access_level"]) for s in resp.get_json()["shares"]] == \
        [("comun", "read")]
    assert set(resp.get_json()["shares"][0]) == {"uid", "address", "label", "access_level"}
    assert last_audit(api.app, "group_access_updated")["detail"].startswith('access="obra@comun:read"')
    assert {"kind": "group", "ref": uid, "access_level": "read"} in api("GET", f"/shares/{S('comun')}").get_json()["access"]
    assert api("PUT", f"/groups/{uid}/access", js={"shares": {S("comun"): "mucho"}}).status_code == 400
    assert api("PUT", f"/groups/{uid}/access", js={"shares": {"comun": "read"}}).status_code == 404   # su nombre, no
    assert api("PUT", f"/groups/{uid}/access", js={"shares": {S("otra"): "read"}}).status_code == 404


def test_roles(api):
    resp = api("POST", "/roles", js={"label": "Lectores", "permissions": ["download"]})
    assert resp.status_code == 201
    key = resp.get_json()["key"]
    assert api("POST", "/roles", js={"label": "X", "permissions": ["volar"]}).status_code == 400
    changed = api("PATCH", f"/roles/{key}", js={"permissions": ["download", "upload"]}).get_json()
    assert set(changed["permissions"]) == {"download", "upload"}
    assert api("PATCH", "/roles/admin", js={"permissions": []}).status_code == 400
    resp = api("PATCH", "/roles/user", js={"permissions": ["download"]})                # el de serie: un ajuste
    assert resp.status_code == 200 and resp.get_json()["permissions"] == ["download"]
    assert api("PUT", "/roles/default", js={"key": key}).get_json() == {"default_role": key}
    listed = api("GET", "/roles").get_json()
    assert listed["default_role"] == key
    dates = {r["key"]: r["created_at"] for r in listed["roles"]}
    assert dates["admin"] is None and dates[key]                       # los de serie, sin fecha; los propios, la suya
    assert api("PUT", "/roles/default", js={"key": "no-existe"}).status_code == 404
    api("PATCH", f"/users/{U(get_user(api.app, 'ana'))}", js={"role": key})
    assert api("DELETE", f"/roles/{key}").get_json() == {"moved": {"user_count": 1, "group_count": 0}}
    assert api("DELETE", "/roles/user").status_code == 400


def test_shares(api, tmp_path):
    (tmp_path / "obra").mkdir()
    ana = U(get_user(api.app, "ana"))
    body = {"address": "obra", "label": "Obra", "path": str(tmp_path / "obra"), "quota_mb": 100,
            "access": [{"kind": "user", "ref": ana, "access_level": "read"}]}               # una persona, por su uid
    resp = api("POST", "/shares", js=body)
    assert resp.status_code == 201, resp.get_json()
    share = resp.get_json()
    uid = share["uid"]                                                                 # sin uid, uno nuevo
    assert share["access"] == [{"kind": "user", "ref": ana, "access_level": "read"}] and share["origin"] == "web"
    assert resp.headers["Location"].endswith(f"/shares/{uid}")
    assert api("POST", "/shares", js=body).status_code == 409                          # la misma dirección
    assert api("POST", "/shares", js={**body, "uid": uid, "address": "otra"}).status_code == 409    # el mismo uid
    resp = api("POST", "/shares", js={**body, "access": [{"kind": "user", "ref": "ana", "access_level": "read"}],
                                      "address": "nombre"})                            # por su nombre, no
    assert resp.status_code == 400
    resp = api("POST", "/shares", js={**body, "address": "mala", "path": "relativa/sin/sentido", "quota_mb": -3})
    assert resp.status_code == 400 and resp.get_json()["error"]
    resp = api("PATCH", f"/shares/{uid}", js={"label": "Obra 2026", "access": [{"kind": "all", "ref": "*",
                                                                                  "access_level": "write"}]})
    assert resp.get_json()["label"] == "Obra 2026" and resp.get_json()["access"][0]["kind"] == "all"
    assert last_audit(api.app, "share_updated")["target"] == "obra"
    resp = api("PATCH", f"/shares/{uid}", js={"address": "obra-2026"})                    # otra dirección, la misma
    assert resp.status_code == 200 and resp.get_json()["address"] == "obra-2026" and resp.get_json()["uid"] == uid
    assert api("GET", "/shares/obra").status_code == 404                               # por su nombre, no
    assert api("DELETE", f"/shares/{uid}").status_code == 204
    assert api("GET", "/shares").get_json() == {"shares": []}
    # Sin dirección, la de su nombre visible (como en la web), con -2 si ya la tiene otra
    (tmp_path / "rrhh").mkdir()
    first = api("POST", "/shares", js={"label": "RR. HH.", "path": str(tmp_path / "rrhh")}).get_json()
    second = api("POST", "/shares", js={"label": "RR. HH.", "path": str(tmp_path / "rrhh")}).get_json()
    assert (first["address"], second["address"]) == ("rr-hh", "rr-hh-2")


def test_shares_from_config_json_are_locked(write_config, tmp_path):
    (tmp_path / "fija").mkdir()
    app = create_app(str(write_config({"security": {"admin_tokens_enabled": True}, "storage": {"shares": [
        {"uid": S("fija"), "address": "fija", "label": "Fija", "path": str(tmp_path / "fija")}]}})))
    app.testing = True
    add_user(app, "root", role="admin")
    token = api_token(app, "root", scope="admin", days=30)
    client = app.test_client()
    share = client.get(A + f"/shares/{S('fija')}", headers=_bearer(token)).get_json()
    assert share["origin"] == "file" and share["locked"] is True
    for method, js in (("PATCH", {"label": "Otra"}), ("DELETE", None)):
        resp = client.open(A + f"/shares/{S('fija')}", method=method, headers=_bearer(token),
                           data=json.dumps(js) if js else None, content_type="application/json")
        assert resp.status_code == 409 and resp.headers["X-StorageWeb-Reason"] == "locked"


def test_links_of_everyone(api):
    # ana comparte un archivo con su token de archivos (por /api/v1/links, el suyo)
    update_settings(api.app, permissions={"user": {"upload": True, "download": True, "share_links": True}})
    ana = _bearer(api_token(api.app, "ana"))
    client = api.app.test_client()
    client.put("/api/v1/content/home/c.txt", data=b"x", headers=ana)
    row = client.post("/api/v1/links", json={"address": "home", "path": "c.txt", "days": 7}, headers=ana).get_json()
    assert client.get("/api/v1/admin/links", headers=ana).status_code == 403          # su token no administra
    listing = api("GET", "/links").get_json()["links"]
    assert [(link["uid"], link["owner"]) for link in listing] == [(row["uid"], "ana")] and "url" not in listing[0]
    assert api("GET", "/links?user=ana").get_json()["links"][0]["uid"] == row["uid"]
    assert api("GET", "/links?user=root").get_json() == {"links": []}
    assert api("GET", "/links?state=revoked").get_json() == {"links": []}
    assert "url" not in api("GET", f"/links/{row['uid']}").get_json()                 # la dirección es de su dueño
    assert api("GET", f"/links/{row['uid']}/activity").get_json()["events"][0]["event"] == "created"
    # el administrador no la ve tampoco por la API de cada persona: allí solo están los suyos
    assert api.app.test_client().get(f"/api/v1/links/{row['uid']}", headers=_bearer(api.token)).status_code == 404
    assert api("DELETE", f"/links/{row['uid']}").status_code == 204
    assert api("GET", f"/links/{row['uid']}").get_json()["state"] == "revoked"
    assert api("DELETE", f"/links/{row['uid']}").status_code == 409
    assert last_audit(api.app, "link_revoked")["detail"].startswith("owner=ana via=api")
    assert api("GET", "/links/no-existe").status_code == 404


# --------------------------------------------------------------------------- seguridad

def test_sessions_and_tokens(api):
    client, _csrf = signed_in(api.app, "ana", create=False)
    sessions = api("GET", "/sessions").get_json()["sessions"]
    assert [s["username"] for s in sessions] == ["ana"]
    assert api("DELETE", f"/sessions/{sessions[0]['id']}").status_code == 204
    assert client.get("/f/home/").status_code == 302                                  # fuera
    assert api("DELETE", "/sessions/no-existe").status_code == 404
    other = api_token(api.app, "ana", name="portatil")
    listing = api("GET", "/tokens").get_json()["tokens"]
    mine = next(t for t in listing if t["label"] == "portatil")
    assert mine["username"] == "ana" and mine["scope"] == "write"
    hers = api("GET", "/users/" + U(get_user(api.app, "ana")) + "/tokens").get_json()["tokens"]
    assert [(t["label"], t["username"]) for t in hers] == [("portatil", "ana")]
    assert (mine["state"], mine["ended_at"], mine["note"]) == ("ok", None, None)
    assert api("DELETE", f"/tokens/{mine['id']}", js={"note": "Portátil  perdido"}).status_code == 204
    assert api("DELETE", f"/tokens/{mine['id']}").status_code == 404                   # ya había terminado
    assert api.app.test_client().get("/api/v1/roots", headers=_bearer(other)).status_code == 401
    assert last_audit(api.app, "api_token_revoked")["detail"].split(" ", 2)[2].startswith('owner=ana scope=write reason=admin note="Portátil perdido"')
    who = "/users/" + U(get_user(api.app, "ana")) + "/tokens"
    assert not any(t["label"] == "portatil" for path in ("/tokens", who) for t in api("GET", path).get_json()["tokens"])
    for path in ("/tokens?history=1", who + "?history=1"):                                 # el histórico, si se pide
        old = next(t for t in api("GET", path).get_json()["tokens"] if t["label"] == "portatil")
        assert (old["state"], old["end_reason"], old["note"], old["username"]) == ("revoked", "admin", "Portátil perdido", "ana")
        assert old["ended_at"] and old["ended_by"]
    assert api("DELETE", "/users/" + U(get_user(api.app, "ana")) + "/sessions").get_json() == {"sessions_closed": 0}


def test_ip_rules(api):
    resp = api("POST", "/ip-rules", js={"kind": "ban", "network": "203.0.113.0/24", "note": "pruebas",
                                        "minutes": 60})
    assert resp.status_code == 201
    rule = resp.get_json()
    assert rule["network"] == "203.0.113.0/24" and rule["expires_at"] and rule["automatic"] is False
    assert api("POST", "/ip-rules", js={"kind": "ban", "network": "127.0.0.1"}).status_code == 400  # la propia
    assert api("POST", "/ip-rules", js={"kind": "nada", "network": "10.0.0.1"}).status_code == 400
    only = api("POST", "/ip-rules", js={"kind": "ban", "network": "203.0.113.5", "services": ["webdav"]})
    assert only.status_code == 201 and only.get_json()["services"] == ["webdav"]
    assert api("POST", "/ip-rules", js={"kind": "ban", "network": "203.0.113.6", "services": ["nada"]}).status_code == 400
    mine = api("POST", "/ip-rules", js={"kind": "ban", "network": "127.0.0.1", "services": ["webdav"]})
    assert mine.status_code == 201                                       # la propia, fuera de la web: sí
    assert api("DELETE", f"/ip-rules/{mine.get_json()['id']}").status_code == 204
    assert api("POST", "/ip-rules", js={"kind": "allow", "network": "10.1.2.3"}).status_code == 201
    assert {r["kind"] for r in api("GET", "/ip-rules").get_json()["rules"]} == {"ban", "allow"}
    assert [r["kind"] for r in api("GET", "/ip-rules?kind=allow").get_json()["rules"]] == ["allow"]
    assert api("DELETE", f"/ip-rules/{rule['id']}").status_code == 204
    assert api("DELETE", f"/ip-rules/{rule['id']}").status_code == 404
    assert last_audit(api.app, "ip_unbanned")["target"] == "203.0.113.0/24"


def test_audit(api):
    api("POST", "/roles", js={"label": "Para auditar", "permissions": []})
    page = api("GET", "/audit?action=role_created").get_json()
    assert page["total"] == 1 and page["events"][0]["username"] == "root"
    assert api("GET", "/audit?min_level=fatal").status_code == 400
    assert api("GET", "/audit?sort=nada").status_code == 400
    assert api("GET", "/audit?limit=1").get_json()["events"].__len__() == 1
    csv = api("GET", "/audit/export?action=role_created")
    assert csv.status_code == 200 and "role_created" in csv.get_data(as_text=True)
    assert last_audit(api.app, "audit_exported") is not None
    update_settings(api.app, maintenance={"audit_keep_days": 0})
    assert api("POST", "/audit/cleanup").status_code == 400
    update_settings(api.app, maintenance={"audit_keep_days": 30})
    assert api("POST", "/audit/cleanup").get_json() == {"removed_count": 0}


# --------------------------------------------------------------------------- sistema

def test_maintenance(api):
    tasks = {t["name"]: t for t in api("GET", "/maintenance/tasks").get_json()["tasks"]}
    assert "session_cleanup" in tasks and tasks["session_cleanup"]["running"] is False
    resp = api("POST", "/maintenance/runs", js={"tasks": ["session_cleanup"]})
    assert resp.status_code == 202, resp.get_json()
    job = resp.get_json()
    followed = api.app.test_client().get(f"/api/v1/jobs/{job['id']}", headers=_bearer(api.token))
    assert followed.status_code == 200 and followed.get_json()["state"] == "done"
    runs = api("GET", "/maintenance/tasks/session_cleanup/history").get_json()["runs"]
    assert runs and runs[0]["by_hand"] is True and runs[0]["created_by"] == "root"
    assert runs[0]["created_by_uid"] == U(get_user(api.app, "root")) and "created_by_id" not in runs[0]     # fuera de la base, el uid
    assert api("POST", "/maintenance/runs", js={"tasks": ["no-existe"]}).status_code == 404
    assert api("GET", "/maintenance/tasks/no-existe/history").status_code == 404
    vacuum = api("POST", "/maintenance/vacuum").get_json()
    assert set(vacuum) == {"before", "after"}


def test_backups(api):
    resp = api("POST", "/backups")
    assert resp.status_code == 201, resp.get_json()
    name = resp.get_json()["name"]
    assert last_audit(api.app, "backup_created")["detail"].startswith("trigger=api")
    assert [b["name"] for b in api("GET", "/backups").get_json()["backups"]] == [name]
    assert api("DELETE", "/backups/..%2Fstorageweb.db").status_code in (403, 404)
    assert api("DELETE", f"/backups/{name}").status_code == 204
    assert api("GET", "/backups").get_json() == {"backups": []}


def test_settings(api):
    update_settings(api.app, metrics={"enabled": True, "token": "secreto-de-metricas"})
    data = api("GET", "/settings").get_json()
    assert data["settings"]["metrics"]["token"] == "********" and data["settings"]["security"]["admin_tokens_enabled"]
    assert data["origins"]["security.admin_tokens_enabled"] == "web"
    resp = api("PATCH", "/settings", js={"app_name": "Archivo", "metrics": {"token": "********"}})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["settings"]["app_name"] == "Archivo"
    with api.app.test_request_context():
        from storageweb.web.context import settings
        assert settings()["metrics"]["token"] == "secreto-de-metricas"          # el tapado no se guarda
    detail = last_audit(api.app, "settings_updated")["detail"]
    assert detail.startswith("section=general,monitoring") and detail.split(" token=")[0].endswith(" via=api")
    resp = api("PATCH", "/settings", js={"security": {"ip_max_failures": -1}})
    assert resp.status_code == 400 and resp.get_json()["field"] == "security.ip_max_failures"
    assert api("PATCH", "/settings", js={"storage": {"shares": []}}).status_code == 400


def test_masked_secrets_in_lists_survive(api):
    """Los secretos dentro de una lista (un proveedor de inicio de sesión, una credencial) vuelven tapados: devolverla
    tal cual los conserva, y uno nuevo tapado se rechaza (no hay nada que conservar)."""
    from tests import ldap_fake
    directory = ldap_fake.item(P("empresa"))
    credential = {"uid": P("nas"), "label": "NAS", "kind": "password", "username": "svc", "password": "clave-del-nas"}
    update_settings(api.app, auth={"ldap": {"providers": [directory]}}, security={"admin_tokens_enabled": True,
                                                                                  "credentials": [credential]})
    got = api("GET", "/settings").get_json()["settings"]
    providers, credentials = got["auth"]["ldap"]["providers"], got["security"]["credentials"]
    assert providers[0]["bind_password"] == credentials[0]["password"] == "********"
    providers[0]["label"] = "Directorio nuevo"
    credentials[0]["label"] = "NAS nuevo"
    resp = api("PATCH", "/settings", js={"auth": {"ldap": {"providers": providers}},
                                         "security": {"credentials": credentials}})
    assert resp.status_code == 200, resp.get_json()
    with api.app.test_request_context():
        from storageweb.web.context import settings
        saved = settings()["auth"]["ldap"]["providers"][0], settings()["security"]["credentials"][0]
    assert (saved[0]["label"], saved[0]["bind_password"]) == ("Directorio nuevo", ldap_fake.SERVICE_PASSWORD)
    assert (saved[1]["label"], saved[1]["password"]) == ("NAS nuevo", "clave-del-nas")
    resp = api("PATCH", "/settings", js={"security": {"credentials": [*credentials, {**credentials[0], "uid": P("otra")}]}})
    assert resp.status_code == 400 and "va tapado" in resp.get_json()["error"]


def test_locked_settings_are_refused(write_config):
    app = create_app(str(write_config({"security": {"admin_tokens_enabled": True}, "app_name": "Fijo"})))
    app.testing = True
    add_user(app, "root", role="admin")
    token = api_token(app, "root", scope="admin", days=30)
    client = app.test_client()
    assert client.get(A + "/settings", headers=_bearer(token)).get_json()["locked_by"]["app_name"] == "file"
    resp = client.patch(A + "/settings", headers=_bearer(token), data=json.dumps({"app_name": "Otro"}),
                        content_type="application/json")
    assert resp.status_code == 400 and resp.get_json()["field"] == "app_name"


def test_a_token_cannot_lift_its_own_limits(api):
    """Con un token no se cambian los ajustes que limitan a los propios tokens de administración ni la verificación en
    dos pasos (403 ``session_required``, sin guardar nada); el resto sí. Con la sesión de la web, todo."""
    app = api.app
    update_settings(app, security={"admin_tokens_enabled": True, "admin_token_allowed_networks": ["127.0.0.0/8"]})
    for change in ({"admin_token_allowed_networks": []}, {"admin_tokens_enabled": False}, {"mfa_required": "off"},
                   {"ip_max_failures": 9, "admin_token_allowed_networks": ["0.0.0.0/0"]}):
        resp = api("PATCH", "/settings", js={"security": change})
        assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "session_required", change
    sec = api("GET", "/settings").get_json()["settings"]["security"]
    assert sec["admin_token_allowed_networks"] == ["127.0.0.0/8"] and sec["admin_tokens_enabled"] is True
    assert sec["ip_max_failures"] != 9
    assert api("PATCH", "/settings", js={"security": {"ip_max_failures": 9}}).status_code == 200
    root, csrf = signed_in(app, "root", create=False, csrf_url="/admin/")
    resp = root.patch(A + "/settings", json={"security": {"admin_token_allowed_networks": []}}, headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200 and resp.get_json()["settings"]["security"]["admin_token_allowed_networks"] == []


def test_an_admin_token_as_a_network_drive_password_respects_its_networks(make_app):
    """Un token de administración como contraseña de la unidad de red (``Basic usuario:token``) solo vale desde sus
    redes, como con ``Bearer``."""
    from tests.helpers import basic_auth
    app = make_app({"security": {"admin_tokens_enabled": True, "admin_token_allowed_networks": ["10.20.30.0/24"]}})
    add_user(app, "root", role="admin")
    token = api_token(app, "root", scope="admin", days=30)
    client = app.test_client()
    for method in ("PROPFIND", "PUT"):
        resp = client.open("/dav/home/x.txt" if method == "PUT" else "/dav/", method=method, data=b"x",
                           headers={**basic_auth("root", token), "Depth": "1"})
        assert resp.status_code == 403 and resp.headers["X-StorageWeb-Reason"] == "network_not_allowed", method
    assert last_audit(app, "login_failed")["detail"] == "reason=network_not_allowed via=webdav"
    inside = {"REMOTE_ADDR": "10.20.30.4"}
    resp = client.open("/dav/", method="PROPFIND", headers={**basic_auth("root", token), "Depth": "1"},
                       environ_base=inside)
    assert resp.status_code == 207
