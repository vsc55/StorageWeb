"""SSO (Entra ID, oauth2): state, open redirect por ``next``, cierre de sesión de canal frontal y vinculación de
cuentas dadas de alta a mano."""
from urllib.parse import urlsplit

import pytest

from storageweb.db.repositories import users
from storageweb.web.context import get_db

from tests.helpers import add_user, signed_in
from tests.sso_helpers import ENTRAID, ENTRAID_KEY, finish_login, sso_login, start_login

FOREIGN_TENANT = "99999999-8888-7777-6666-555555555555"


def _sessions(app) -> int:
    with app.app_context():
        return get_db().execute("SELECT COUNT(*) FROM sessions").fetchone()[0]


@pytest.mark.parametrize("target", ["//evil.example/", "https://evil.example/", "/\\evil.example"])
def test_sso_next_stays_on_site(entraid_app, token_endpoint, target):
    app = entraid_app()
    resp = sso_login(app.test_client(), token_endpoint, next_url=target)
    assert resp.status_code == 302 and not urlsplit(resp.location).netloc.endswith("evil.example"), resp.location


def test_callback_needs_own_flow(entraid_app, token_endpoint):
    """Login CSRF: la vuelta con el state del flujo de OTRO navegador (el del atacante) no abre sesión."""
    app = entraid_app()
    attacker = app.test_client()
    _url, q = start_login(attacker, token_endpoint)
    victim = app.test_client()
    start_login(victim, token_endpoint)                       # la víctima tiene su propio flujo
    resp = finish_login(victim, q["state"])                   # le llega la vuelta del atacante
    assert "/login" in resp.location and _sessions(app) == 0
    fresh = app.test_client()                                 # o ningún flujo
    assert "/login" in finish_login(fresh, q["state"]).location and _sessions(app) == 0


def test_flow_cookie_spent_on_callback(entraid_app, token_endpoint):
    """El flujo se quita de la cookie en la vuelta: repetir la misma vuelta no abre otra sesión."""
    app = entraid_app()
    client = app.test_client()
    _url, q = start_login(client, token_endpoint)
    assert finish_login(client, q["state"]).status_code == 302 and _sessions(app) == 1
    again = finish_login(client, q["state"])
    assert "/login" in again.location and _sessions(app) == 1


def test_frontchannel_logout_only_that_provider_session(entraid_app, token_endpoint):
    app = entraid_app()
    sso_client = app.test_client()
    sso_login(sso_client, token_endpoint, sid="sid-de-entra")
    local_client, _ = signed_in(app, "ana")                   # sesión local, provider_sid NULL
    assert _sessions(app) == 2
    anon = app.test_client()
    # sin sid, con sid vacío o con otro: nada
    for query in ("", "?sid=", "?sid=otro"):
        anon.get(f"/auth/{ENTRAID_KEY}/frontchannel-logout{query}")
    assert _sessions(app) == 2
    resp = anon.get(f"/auth/{ENTRAID_KEY}/frontchannel-logout?sid=sid-de-entra")
    assert resp.status_code == 200 and _sessions(app) == 1
    assert local_client.get("/f/home/").status_code == 200
    assert "frame-ancestors https://login.microsoftonline.com" in resp.headers["Content-Security-Policy"]


def test_sso_never_links_local_account(entraid_app, token_endpoint):
    app = entraid_app()
    add_user(app, "juan@contoso.com")                         # local, mismo nombre
    resp = sso_login(app.test_client(), token_endpoint)
    assert "/login" in resp.location and _sessions(app) == 0


def test_same_tenant_links_precreated_account(entraid_app, token_endpoint):
    """Control: el alta a mano de una cuenta de Entra se vincula en su primer inicio de sesión (mismo tenant)."""
    app = entraid_app(strip_domain=True)
    add_user(app, "juan", password=None, source=ENTRAID_KEY)
    resp = sso_login(app.test_client(), token_endpoint)
    assert resp.status_code == 302 and "/login" not in resp.location
    with app.app_context():
        assert users.get_by_username(get_db(), "juan")["external_id"] == "oid-juan"


def test_foreign_tenant_cannot_claim_precreated_account(entraid_app, token_endpoint, tmp_path):
    """CORREGIDO (V5): ``strip_domain`` con varias organizaciones ya no se admite, y sin él, alguien de otra
    organización con el mismo nombre tampoco se queda con la cuenta dada de alta a mano."""
    import pytest
    from storageweb.settings import ConfigError, load_config
    from tests.helpers import config_file
    from tests.sso_helpers import entraid_auth
    with pytest.raises(ConfigError) as err:
        load_config(config_file(tmp_path, {"auth": entraid_auth(tenant_id="organizations", strip_domain=True)}))
    assert err.value.field == f"auth.oidc.providers.{ENTRAID}.strip_domain"
    app = entraid_app(tenant_id="organizations")
    add_user(app, "juan@contoso.com", password=None, source=ENTRAID_KEY, role="admin")
    resp = sso_login(app.test_client(), token_endpoint, tid=FOREIGN_TENANT,
                     iss=f"https://login.microsoftonline.com/{FOREIGN_TENANT}/v2.0", oid="oid-atacante",
                     preferred_username="juan@contoso.com")
    with app.app_context():
        linked = users.get_by_username(get_db(), "juan@contoso.com")["external_id"]
    assert linked is None and _sessions(app) == 0, (resp.location, linked)
