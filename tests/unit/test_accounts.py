"""Lógica de cuentas y roles con una conexión SQLite directa, sin Flask."""
import pytest

from storageweb import providers
from storageweb.core import accounts
from storageweb.core.accounts import AccountError, resolve_role
from storageweb.db.repositories import audit, users
from storageweb.providers import AuthDenied
from storageweb.providers.entraid.method import identity_from_claims
from storageweb.providers.oidc import method as oidc
from storageweb.settings import load_config
from tests.sso_helpers import ENTRA_KEY, entra_item

ECFG = {"role_mappings": {"grp-admins": "admin", "storageweb.user": "user"},
        "default_role": "user", "sync_role_on_login": True}


@pytest.mark.parametrize("groups, current, sync, expected", [
    (["grp-admins"], None, True, "admin"),
    (["storageweb.user", "grp-admins"], None, True, "admin"),   # admin gana
    (["storageweb.user"], None, True, "user"),
    ([], None, True, "user"),                                    # default_role
    ([], "admin", True, "user"),                                 # sync: pierde admin
    ([], "admin", False, "admin"),                               # sin sync: se mantiene
    (["grp-admins"], "user", False, "user"),                     # sin sync: se mantiene
    (["grp-admins"], "user", True, "admin"),
])
def test_resolve_role(groups, current, sync, expected):
    assert resolve_role({**ECFG, "sync_role_on_login": sync}, groups, current) == expected


@pytest.mark.parametrize("app_roles, expected", [
    (["storageweb.user", "storageweb.none"], "user"),      # Sin permisos solo si es lo único que trae
    (["storageweb.none"], "none"),
    (["storageweb.none", "storageweb.admin"], "admin"),
    (["storageweb.none", "storageweb.user", "editores"], "editor"),     # un rol propio gana a Usuario
    ([], "user"),                                           # ninguno: el de por defecto
])
def test_resolve_role_order(app_roles, expected):
    section = {"role_mappings": {"storageweb.admin": "admin", "storageweb.user": "user", "storageweb.none": "none",
                                 "editores": "editor"}, "default_role": "user", "sync_role_on_login": True}
    assert resolve_role(section, app_roles, "admin") == expected


def test_resolve_role_ignores_capital_letters():
    """El mapeo se guarda como se escribió y Microsoft manda los App Roles en minúsculas: casan igual."""
    section = {"role_mappings": {"StorageWeb.Admin": "admin", "Lectores": "user"}, "default_role": "none",
               "sync_role_on_login": True}
    assert resolve_role(section, ["storageweb.admin"], "none") == "admin"
    assert resolve_role(section, ["LECTORES"], "none") == "user"
    assert resolve_role(section, ["otra"], "admin") == "none"


def test_resolve_role_default_admin():
    cfg = {"role_mappings": {}, "default_role": "admin", "sync_role_on_login": True}
    assert resolve_role(cfg, [], None) == "admin"
    assert resolve_role(cfg, [], "user") == "user"  # sin mapeos no se sincroniza


# --------------------------------------------------------------------------- con base de datos

def _entra(**extra) -> dict:
    """Los ajustes de un Entra ID de la lista OAuth2 / OIDC, validados (con sus valores de serie) y con ``extra``."""
    section = {"providers": [entra_item(**extra)]}
    oidc._validate(section, {})
    return section["providers"][0]


def _with(section: dict) -> dict:
    """Unos ajustes efectivos con solo ese Entra ID."""
    return {"auth": {"oidc": {"providers": [section]}}}


@pytest.fixture(autouse=True)
def entra_method():
    """Las cuentas de Entra ID (origen ``oidc-<uid>``) necesitan su forma de entrar registrada: la registra la lista
    de proveedores de los ajustes (``providers.sync``)."""
    providers.sync(_with(_entra()))
    yield
    providers.sync({"auth": {"oidc": {"providers": []}}})


@pytest.fixture
def cfg(tmp_path):
    return load_config(tmp_path / "no-existe.json")


def test_create_and_authenticate(db_conn, cfg):
    accounts.create_account(db_conn, username="ana", source="local", password="contraseña-larga")
    user = accounts.authenticate_password(db_conn, cfg, "ana", "contraseña-larga")
    assert user["username"] == "ana" and user["last_login"]
    assert accounts.authenticate_password(db_conn, cfg, "ana", "mala") is None
    assert accounts.authenticate_password(db_conn, cfg, "nadie", "x") is None


@pytest.mark.parametrize("kwargs, message", [
    ({"username": "../x", "source": "local", "password": "contraseña-larga"}, "no válido"),
    ({"username": "x", "source": "local", "password": "corta"}, "al menos"),
    ({"username": "x", "source": "ldap"}, "Origen"),
    ({"username": "x", "source": ENTRA_KEY, "role": "root"}, "Rol"),
])
def test_create_validation(db_conn, kwargs, message):
    with pytest.raises(AccountError, match=message):
        accounts.create_account(db_conn, **kwargs)


def test_entra_username_lowercased(db_conn):
    uid = accounts.create_account(db_conn, username="Juan@Contoso.com", source=ENTRA_KEY)
    assert users.get_by_id(db_conn, uid)["username"] == "juan@contoso.com"


def test_last_admin_guard(db_conn):
    a = users.get_by_id(db_conn, accounts.create_account(
        db_conn, username="a", source=ENTRA_KEY, role="admin"))
    b = users.get_by_id(db_conn, accounts.create_account(
        db_conn, username="b", source=ENTRA_KEY, role="admin"))
    fields = dict(enabled=True, display_name=None, email=None, groups=[], home_path=None)
    accounts.update_account(db_conn, a, b, role="user", **fields)         # b degrada a a
    with pytest.raises(AccountError, match="al menos un administrador"):
        accounts.delete_account(db_conn, users.get_by_id(db_conn, b["id"]), a)
    with pytest.raises(AccountError, match="propia cuenta"):
        accounts.delete_account(db_conn, b, b)


def test_login_sso_provisions(db_conn):
    ecfg = _entra(tenant_id="t1", role_mappings={"admins": "admin"})
    claims = {"tid": "t1", "oid": "o1", "preferred_username": "Eva@X.com", "groups": ["ADMINS"]}
    user = accounts.login_sso(db_conn, _with(ecfg), ENTRA_KEY, identity_from_claims(ecfg, claims), ip="1.2.3.4")
    assert user["username"] == "eva@x.com" and user["role"] == "admin" and user["source"] == ENTRA_KEY
    assert [r["action"] for r in audit.recent(db_conn, 5)] == ["user_provisioned"]
    with pytest.raises(AuthDenied) as exc:
        identity_from_claims(ecfg, {**claims, "tid": "otro"})
    assert exc.value.code == "tenant"
    # Un nombre de usuario que StorageWeb no admite: se rechaza al entrar, como en los demás proveedores (no al crear la
    # cuenta, con otro mensaje)
    for bad in ("ana mar@x.com", "ana.", "-ana@x.com"):
        with pytest.raises(AuthDenied) as exc:
            identity_from_claims(ecfg, {**claims, "preferred_username": bad})
        assert exc.value.code == "claims", bad


# --------------------------------------------------------------------------- una carpeta personal por cuenta

@pytest.mark.parametrize("name", ["ana.", "ana..", "a.b."])
def test_username_cannot_end_in_a_dot(db_conn, name):
    """La carpeta personal pierde el punto final («ana.» → «ana»): un nombre así no se acepta."""
    with pytest.raises(AccountError, match="sin un punto al final"):
        accounts.create_account(db_conn, username=name, source="local", password="contraseña-larga")


@pytest.mark.parametrize("first, second", [("a_b", "a+b"), ("a+b", "a_b"), ("Ana_B", "ana+b")])
def test_two_accounts_never_share_a_personal_folder(db_conn, first, second):
    """Dos nombres que dan la misma carpeta (``+`` → ``_``) no pueden ser de dos cuentas: una vería los archivos de la
    otra."""
    accounts.create_account(db_conn, username=first, source="local", password="contraseña-larga")
    with pytest.raises(AccountError):
        accounts.create_account(db_conn, username=second, source="local", password="contraseña-larga")
    assert accounts.folder_owner(db_conn, "a.b") is None   # nombres distintos con carpetas distintas: sin problema
    accounts.create_account(db_conn, username="a.b", source="local", password="contraseña-larga")


def test_sso_never_provisions_into_another_accounts_folder(db_conn):
    """El alta automática del SSO (el nombre lo pone el proveedor) tampoco crea una cuenta con la carpeta de otra."""
    accounts.create_account(db_conn, username="a_b@x.com", source="local", password="contraseña-larga")
    ecfg = _entra(tenant_id="t1")
    claims = {"tid": "t1", "oid": "o9", "preferred_username": "a+b@x.com"}
    with pytest.raises(AccountError) as exc:
        accounts.login_sso(db_conn, _with(ecfg), ENTRA_KEY, identity_from_claims(ecfg, claims))
    assert exc.value.code == "conflict" and users.get_by_username(db_conn, "a+b@x.com") is None


def test_rename_never_moves_into_another_accounts_folder(db_conn, cfg):
    """Un cambio de nombre en el proveedor (UPN) que daría la carpeta de otra cuenta no se aplica."""
    accounts.create_account(db_conn, username="a_b@x.com", source="local", password="contraseña-larga")
    uid = accounts.create_account(db_conn, username="eva@x.com", source=ENTRA_KEY)
    user = accounts.rename_account(db_conn, cfg, users.get_by_id(db_conn, uid), "a+b@x.com")
    assert user["username"] == "eva@x.com"
    assert audit.recent(db_conn, 1)[0]["action"] == "user_rename_failed"


def test_a_multi_tenant_sign_in_never_takes_over_an_account_made_by_hand(db_conn):
    """Con Entra ID de varias organizaciones (``organizations``/``common``), el nombre lo pone cada organización:
    alguien de otra con el mismo nombre no se queda con la cuenta dada de alta a mano (sin identificador). Con un solo
    tenant sí se vincula (el nombre es de esa organización)."""
    accounts.create_account(db_conn, username="juan@contoso.com", source=ENTRA_KEY, role="admin")
    multi = _entra(tenant_id="organizations")
    claims = {"tid": "otro-tenant", "oid": "oid-atacante", "preferred_username": "juan@contoso.com"}
    with pytest.raises(AccountError) as exc:
        accounts.login_sso(db_conn, _with(multi), ENTRA_KEY, identity_from_claims(multi, claims))
    assert exc.value.code == "conflict"
    assert users.get_by_username(db_conn, "juan@contoso.com")["external_id"] is None
    single = {**multi, "tenant_id": "t1"}
    user = accounts.login_sso(db_conn, _with(single), ENTRA_KEY,   # su App Role: sigue siendo admin
                              identity_from_claims(single, {**claims, "tid": "t1", "oid": "oid-juan",
                                                            "roles": ["StorageWeb.Admin"]}))
    assert user["external_id"] == "oid-juan" and user["role"] == "admin"


def test_two_admins_demoting_each_other_at_once_leave_one(tmp_path, monkeypatch):
    """La comprobación del último administrador y el cambio van juntos (``BEGIN IMMEDIATE``): si dos se quitan el rol
    el uno al otro a la vez, el segundo espera, cuenta otra vez y se rechaza. Se fuerza el peor orden con una pausa
    justo después de comprobar."""
    import threading
    import time

    from storageweb.core import groups as group_core
    from storageweb.db import connect, migrate

    path = str(tmp_path / "carrera.db")
    setup = connect(path)
    migrate(setup)
    a1 = accounts.create_account(setup, username="a1", source=ENTRA_KEY, role="admin")
    a2 = accounts.create_account(setup, username="a2", source=ENTRA_KEY, role="admin")
    setup.close()
    real = group_core.is_last_admin

    def slow(conn, user):
        found = real(conn, user)
        time.sleep(0.3)            # el otro hilo llega aquí mientras tanto (sin el bloqueo, los dos pasarían)
        return found
    monkeypatch.setattr(group_core, "is_last_admin", slow)
    results = {}

    def demote(me, other, key):
        conn = connect(path)
        try:
            accounts.set_role(conn, users.get_by_id(conn, other), users.get_by_id(conn, me), "user")
            results[key] = "ok"
        except AccountError:
            results[key] = "refused"
        finally:
            conn.close()
    threads = [threading.Thread(target=demote, args=(a1, a2, "a1->a2")),
               threading.Thread(target=demote, args=(a2, a1, "a2->a1"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    check = connect(path)
    assert users.count_admins(check) == 1 and sorted(results.values()) == ["ok", "refused"]
    check.close()
