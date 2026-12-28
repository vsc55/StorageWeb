"""Integración con el directorio de Entra ID: revisión periódica de las cuentas, usuarios con más de 200 grupos,
cierre de sesión de canal frontal, cambio de UPN y datos de los grupos dados de alta (Microsoft simulado)."""
from __future__ import annotations

from pathlib import Path

import pytest

from storageweb.core import accounts, tokens
from storageweb.core.accounts import login_state
from storageweb.core.accounts import directory as directory_core
from storageweb.core import groups as gc
from storageweb.db.repositories import audit, sessions, users
from storageweb.db.repositories import groups as group_repo
from storageweb.providers.entraid import directory as entraid_directory
from storageweb.web.context import get_db, settings
from tests.helpers import S, add_user, update_settings, U, G
from tests.sso_helpers import ENTRAID_KEY, entraid_auth, entraid_cfg, sso_login

G_SALES, G_IT = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def directory(monkeypatch):
    """Directorio simulado: ``states[oid]`` = lo que devuelve ``user_state``; ``groups`` = getMemberGroups."""
    class Directory:
        states: dict = {}
        groups: list | None = None
        details: dict = {}
        asked: list = []

    d = Directory()
    d.states, d.details, d.asked = {}, {}, []
    monkeypatch.setattr(entraid_directory, "user_state", lambda section, oid: (d.asked.append(oid), d.states.get(oid))[1])
    monkeypatch.setattr(entraid_directory, "member_groups", lambda section, oid: d.groups)
    monkeypatch.setattr(entraid_directory, "info_for", lambda section, ids: {i: d.details[i] for i in ids if i in d.details})
    return d


def _actions(app, n=20):
    with app.app_context():
        return [(r["action"], r["detail"]) for r in audit.recent(get_db(), n)]


def _user(app, oid="oid-juan"):
    with app.app_context():
        return users.get_by_external(get_db(), ENTRAID_KEY, oid)


def _sync(app):
    with app.app_context():
        return directory_core.sync_directory(get_db(), settings())


# --------------------------------------------------------------------------- revisión periódica (1)

def test_accounts_with_access_are_checked_and_disabled(entraid_app, token_endpoint, directory):
    app = entraid_app(role_mappings={G_IT: "admin"})
    browser = app.test_client()
    sso_login(browser, token_endpoint, groups=[G_SALES])
    juan = _user(app)
    with app.app_context():
        plain, _id = tokens.create(get_db(), juan, label="vscode", scope="write", days=0)
    idle = add_user(app, "ana@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-ana")  # sin acceso

    # Sigue en Entra ID: cambian sus grupos (y con ellos el rol)
    directory.states["oid-juan"] = {"exists": True, "enabled": True, "groups": [G_IT]}
    summary = _sync(app)[ENTRAID_KEY]
    assert directory.asked == ["oid-juan"]                      # la cuenta sin sesión ni token no se consulta
    assert summary["checked"] == 1 and summary["updated"] == 1
    juan = _user(app)
    assert gc.split(juan["external_groups"]) == {G_IT} and juan["role"] == "admin"
    assert ("role_changed", f'from="none" to="admin" method={ENTRAID_KEY} reason=directory') in _actions(app)

    # La desactivan en Entra ID: fuera sesiones y tokens
    directory.states["oid-juan"] = {"exists": True, "enabled": False}
    assert _sync(app)[ENTRAID_KEY]["disabled"] == 1
    juan = _user(app)
    assert not juan["enabled"] and juan["disabled_reason"] == "directory"
    with app.app_context():
        assert sessions.count_for_user(get_db(), juan["id"]) == 0
        assert tokens.authenticate(get_db(), plain) is None
    assert browser.get("/f/home/").status_code == 302
    assert any(a == "user_disabled" and d.startswith(f"source={ENTRAID_KEY} reason=disabled") for a, d in _actions(app))
    html = _admin_page(app, f"/admin/users/{U(juan['id'])}")
    assert "Desactivada automáticamente" in html

    # La vuelven a activar: se reactiva sola y el token vuelve a valer
    directory.states["oid-juan"] = {"exists": True, "enabled": True, "groups": [G_IT]}
    assert _sync(app)[ENTRAID_KEY]["enabled"] == 1
    with app.app_context():
        assert tokens.authenticate(get_db(), plain) is not None
    assert idle and _user(app, "oid-ana")["enabled"]


def _admin_page(app, url):
    if not users_exists(app, "root"):
        add_user(app, "root", role="admin")
    admin = app.test_client()
    from tests.helpers import login
    login(admin, "root")
    return admin.get(url).get_data(as_text=True)


def users_exists(app, name):
    with app.app_context():
        return users.get_by_username(get_db(), name) is not None


def test_deleted_or_not_allowed_accounts_and_unknown_state(entraid_app, token_endpoint, directory):
    app = entraid_app(allowed_groups=[G_SALES])
    sso_login(app.test_client(), token_endpoint, groups=[G_SALES])
    directory.states["oid-juan"] = None                          # Graph no responde: no se toca nada
    assert _sync(app)[ENTRAID_KEY]["unknown"] == 1 and _user(app)["enabled"]
    directory.states["oid-juan"] = {"exists": True, "enabled": True, "groups": [G_IT]}   # fuera del grupo permitido
    _sync(app)
    assert not _user(app)["enabled"]
    assert any(a == "user_disabled" and d.startswith(f"source={ENTRAID_KEY} reason=not_allowed") for a, d in _actions(app))
    directory.states["oid-juan"] = {"exists": False}             # borrada en Entra ID
    _sync(app)
    assert not _user(app)["enabled"] and _user(app)["disabled_reason"] == "directory"


def test_directory_disabled_account_comes_back_on_sign_in_but_not_a_manual_one(entraid_app, token_endpoint, directory):
    app = entraid_app()
    client = app.test_client()
    sso_login(client, token_endpoint)
    with app.app_context():
        users.update(get_db(), _user(app)["id"], enabled=False, disabled_reason="directory")
    client = app.test_client()
    assert sso_login(client, token_endpoint).status_code == 302 and client.get("/f/home/").status_code == 200
    assert _user(app)["enabled"] and _user(app)["disabled_reason"] is None
    with app.app_context():                                     # desactivada por un admin: no entra
        accounts.set_enabled(get_db(), _user(app), {"id": -1}, False)
    client = app.test_client()
    sso_login(client, token_endpoint)
    assert client.get("/f/home/").status_code == 302 and not _user(app)["enabled"]


def test_sync_is_a_maintenance_task_like_the_others(entraid_app, make_app):
    """Cada cuánto, en Mantenimiento → Programación (cada hora de serie); sin un método que pueda revisar sus
    cuentas, apagada."""
    from storageweb.core import maintenance
    task = maintenance.find_task("directory_sync")
    assert task.configurable and task.minutes == 60
    app = entraid_app()
    with app.test_request_context():
        assert task.hours(settings()) == 1
    app = make_app({"network": {"public_url": "https://files.ejemplo.com"}, "auth": entraid_auth(**entraid_cfg()),
                    "maintenance": {"schedule": {"directory_sync": 30}}})
    with app.test_request_context():
        assert task.hours(settings()) == 0.5
    app = make_app()                                            # sin Entra ID
    with app.test_request_context():
        assert not task.available(settings()) and task.hours(settings()) == 0


# --------------------------------------------------------------------------- más de 200 grupos (2)

def test_groups_overage_reads_them_from_graph(entraid_app, token_endpoint, directory):
    app = entraid_app()
    overage = {"_claim_names": {"groups": "src1"}, "_claim_sources": {"src1": {"endpoint": "https://graph"}}}
    directory.groups = [G_SALES, G_IT]
    sso_login(app.test_client(), token_endpoint, roles=["StorageWeb.User"], **overage)
    assert gc.split(_user(app)["external_groups"]) == {G_SALES, G_IT, "storageweb.user"}
    directory.groups = None                                      # no se pueden leer: se conservan los de antes
    sso_login(app.test_client(), token_endpoint, **overage)
    assert gc.split(_user(app)["external_groups"]) == {G_SALES, G_IT, "storageweb.user"}


def test_groups_overage_with_allowed_groups_and_no_graph_is_denied(entraid_app, token_endpoint, directory):
    app = entraid_app(allowed_groups=[G_SALES])
    client = app.test_client()
    directory.groups = None
    sso_login(client, token_endpoint, hasgroups=True)
    assert _user(app) is None
    assert ("login_denied", f"method={ENTRAID_KEY} reason=groups_unknown") in _actions(app)
    assert "No se pudieron leer tus grupos" in client.get("/login?show_page=1").get_data(as_text=True)
    directory.groups = [G_SALES]
    sso_login(client, token_endpoint, hasgroups=True)
    assert _user(app) is not None


# --------------------------------------------------------------------------- cierre de sesión de canal frontal (3)

def test_frontchannel_logout_closes_the_sessions_of_that_microsoft_session(entraid_app, token_endpoint):
    app = entraid_app()
    browser = app.test_client()
    sso_login(browser, token_endpoint, sid="ms-session-1")
    other = app.test_client()
    sso_login(other, token_endpoint, sid="ms-session-2")
    with app.app_context():
        assert {r["provider_sid"] for r in sessions.list_all(get_db())} == {"ms-session-1", "ms-session-2"}
    entraid = app.test_client()                                    # el marco de Microsoft: sin la cookie
    resp = entraid.get(f"/auth/{ENTRAID_KEY}/frontchannel-logout?sid=ms-session-1&iss=x")
    assert resp.status_code == 200 and "X-Frame-Options" not in resp.headers
    assert "frame-ancestors https://login.microsoftonline.com" in resp.headers["Content-Security-Policy"]
    assert browser.get("/f/home/").status_code == 302           # cerrada
    assert other.get("/f/home/").status_code == 200             # la otra sesión de Microsoft sigue
    assert ("logout", f"method={ENTRAID_KEY} flow=frontchannel") in _actions(app)
    assert entraid.get(f"/auth/{ENTRAID_KEY}/frontchannel-logout").status_code == 200           # sin sid: nada
    assert entraid.get("/auth/local/frontchannel-logout?sid=x").status_code == 404     # no es SSO
    assert app.test_client().get("/login").headers["X-Frame-Options"] == "DENY"     # el resto, como siempre


def test_signin_records_whether_the_token_has_sid(entraid_app, token_endpoint):
    from storageweb.providers.entraid import check
    app = entraid_app()
    token_endpoint.response = None
    sso_login(app.test_client(), token_endpoint)
    with app.app_context():
        last = login_state.last_login_scopes(get_db(), ENTRAID_KEY)
    # El token del endpoint simulado no trae «scope»: no se apunta nada; con él, sí
    assert last is None or last.get("claims") == []
    last = {"at": "2026-11-15T10:00:00+00:00", "scopes": ["openid"], "source": "login", "claims": []}
    result = check._login_claims(last)
    assert result["ok"] is False and result["fixable"] and "sid" in result["message"]
    assert check._login_claims({**last, "claims": ["sid"]})["ok"] is True
    assert check._login_claims({**last, "source": "consent"}) is None


# --------------------------------------------------------------------------- datos de los grupos (5)

def test_registered_groups_follow_the_directory(entraid_app, token_endpoint, directory, make_app):
    app = entraid_app()
    with app.app_context():
        gid = gc.create_group(get_db(), label="Ventas", description="", source=ENTRAID_KEY, external_id=G_SALES)
    directory.details[G_SALES] = {"label": "Ventas España", "description": "Equipo comercial"}
    sso_login(app.test_client(), token_endpoint, groups=[G_SALES])         # al entrar
    with app.app_context():
        group = group_repo.get_by_id(get_db(), gid)
    assert (group["label"], group["description"]) == ("Ventas España", "Equipo comercial")
    assert group["uid"] == G(gid)                                          # el identificador (su uid) no cambia

    directory.details[G_SALES] = {"label": "Ventas", "description": "Comercial"}
    directory.states["oid-juan"] = {"exists": True, "enabled": True, "groups": [G_SALES]}
    with app.app_context():
        tokens.create(get_db(), _user(app), label="t", scope="read", days=30)
    assert _sync(app)[ENTRAID_KEY]["groups"] == 1                             # en la revisión periódica

    directory.details[G_SALES] = {"label": "Ventas Iberia", "description": "Comercial"}
    html = _admin_page(app, f"/admin/groups/{G(gid)}")                        # y al abrir su ficha, de solo lectura
    assert 'value="Ventas Iberia" maxlength="200" required' in html and "readonly" in html
    assert "se actualizan solos" in html


# --------------------------------------------------------------------------- cambio de UPN (6)

def test_upn_change_renames_the_account_its_home_and_shares(make_app, token_endpoint, tmp_path):
    app = make_app({"auth": entraid_auth(**entraid_cfg()), "storage": {"create_shares": True}})
    client = app.test_client()
    sso_login(client, token_endpoint)
    juan = _user(app)
    # La carpeta nombra a la persona por su uid: el nombre de su cuenta puede cambiar
    update_settings(app, storage={"create_shares": True, "shares": [
        {"uid": S("obra"), "address": "obra", "label": "Obra", "path": str(tmp_path / "obra"),
         "users": [juan["uid"]], "read_only_users": [juan["uid"]], "groups": []}]})
    with app.app_context():
        from storageweb.core.storage import home_path_for
        old_home = Path(home_path_for(juan, settings()))
    old_home.mkdir(parents=True, exist_ok=True)
    (old_home / "nota.txt").write_text("hola", encoding="utf-8")

    sso_login(app.test_client(), token_endpoint, preferred_username="Juan.Perez@Contoso.com")
    juan = _user(app)
    assert juan["username"] == "juan.perez@contoso.com" and juan["home_path"] is None
    with app.app_context():
        new_home = Path(home_path_for(juan, settings()))
        share = settings()["storage"]["shares"][0]
    assert (new_home / "nota.txt").read_text(encoding="utf-8") == "hola" and not old_home.exists()
    assert juan["uid"] == share["users"][0] and share["read_only_users"] == [juan["uid"]]     # nada que cambiar en ella
    with app.app_context():
        from storageweb.core.storage import available_roots
        assert "obra" in {r["address"] for r in available_roots(juan, settings())}             # y sigue entrando
    assert ("user_renamed", 'from="juan@contoso.com" to="juan.perez@contoso.com" home=moved') in _actions(app)
    with app.app_context():
        assert users.count_admins(get_db()) == 0 and len(users.list_all(get_db())) == 1   # la misma cuenta


def test_upn_change_keeps_an_existing_home_and_skips_a_taken_name(entraid_app, token_endpoint):
    app = entraid_app()
    sso_login(app.test_client(), token_endpoint)
    juan = _user(app)
    with app.app_context():
        from storageweb.core.storage import home_path_for
        old_home = Path(home_path_for(juan, settings()))
        new_home = Path(home_path_for({**dict(juan), "username": "jp@contoso.com"}, settings()))
    old_home.mkdir(parents=True, exist_ok=True)
    new_home.mkdir(parents=True, exist_ok=True)                 # la nueva ya existe: se conserva la antigua
    sso_login(app.test_client(), token_endpoint, preferred_username="jp@contoso.com")
    juan = _user(app)
    assert juan["username"] == "jp@contoso.com" and juan["home_path"] == str(old_home)

    add_user(app, "otro@contoso.com", password=None, source=ENTRAID_KEY, external_id="oid-otro")
    sso_login(app.test_client(), token_endpoint, preferred_username="otro@contoso.com")
    assert _user(app)["username"] == "jp@contoso.com"           # el nombre ya es de otra cuenta: no se cambia
    assert any(a == "user_rename_failed" for a, _d in _actions(app))


def test_the_check_never_takes_the_role_from_the_only_administrator(entraid_app, token_endpoint, directory, caplog):
    """La revisión no le quita el rol al único administrador, y lo apunta una vez (cuando cambian sus grupos), no cada
    hora. A quien ya no está en el directorio sí se le desactiva, aunque no quede ninguno: el log dice cómo seguir."""
    app = entraid_app(role_mappings={G_IT: "admin"})
    sso_login(app.test_client(), token_endpoint, groups=[G_IT])
    directory.states["oid-juan"] = {"exists": True, "enabled": True, "groups": [G_SALES]}
    assert _sync(app)[ENTRAID_KEY]["updated"] == 1               # sus grupos, sí
    assert _sync(app)[ENTRAID_KEY]["updated"] == 0
    juan = _user(app)
    assert juan["role"] == "admin" and gc.split(juan["external_groups"]) == {G_SALES}
    assert [a for a, _d in _actions(app)].count("role_kept") == 1
    directory.states["oid-juan"] = {"exists": False}
    _sync(app)
    assert not _user(app)["enabled"] and "No active administrator is left" in caplog.text
