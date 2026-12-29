"""Los tokens de API (core/tokens.py, sin Flask): su vida, la caducidad y su validación, el alcance que recorta los
permisos y la renovación que respeta la política de caducidad."""
import pytest

from storageweb.core import tokens
from storageweb.db.repositories import api_tokens, users
from tests.helpers import db_user


def test_token_lifecycle(db_conn):
    user = db_user(db_conn)
    plain, tid = tokens.create(db_conn, user, label="script", scope="read", days=30)
    assert plain.startswith("sw_") and api_tokens.get_by_id(db_conn, tid)["token_hash"] != plain
    found_user, token = tokens.authenticate(db_conn, plain, "192.0.2.1")
    assert found_user["id"] == user["id"] and token["scope"] == "read"
    assert api_tokens.get_by_id(db_conn, tid)["last_ip"] == "192.0.2.1"
    assert tokens.authenticate(db_conn, plain + "x") is None
    assert tokens.authenticate(db_conn, "otro") is None
    users.update(db_conn, user["id"], enabled=False)
    assert tokens.authenticate(db_conn, plain) is None


def test_token_expired_and_validation(db_conn):
    user = db_user(db_conn)
    plain, tid = tokens.create(db_conn, user, label="viejo", scope="write", days=0)
    assert api_tokens.get_by_id(db_conn, tid)["expires_at"] is None
    db_conn.execute("UPDATE api_tokens SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (tid,))
    assert tokens.authenticate(db_conn, plain) is None
    for kwargs in ({"label": "", "scope": "read", "days": 30}, {"label": "x", "scope": "admin", "days": 30},
                   {"label": "x", "scope": "read", "days": 7}):
        with pytest.raises(tokens.TokenError):
            tokens.create(db_conn, user, **kwargs)


def test_token_scope_restricts_permissions():
    perms = frozenset({"upload", "download", "mkdir"})
    assert tokens.restrict(perms, None) == perms
    assert tokens.restrict(perms, {"scope": "write"}) == perms
    assert tokens.restrict(perms, {"scope": "read"}) == {"download"}


def test_token_rotation_keeps_expiry_policy(db_conn):
    from storageweb.core import tokens
    from storageweb.db.repositories import api_tokens
    from storageweb.db.repositories import users as users_repo
    users_repo.create(db_conn, username="ana", source="local")
    user = db_conn.execute("SELECT * FROM users WHERE username = 'ana'").fetchone()
    for days in (30, 90, 365, 0):
        _plain, tid = tokens.create(db_conn, user, label=f"t{days}", scope="write", days=days)
        assert tokens.original_days(api_tokens.get_by_id(db_conn, tid)) == days
        _new, new_id = tokens.rotate(db_conn, user, api_tokens.get_by_id(db_conn, tid))
        old = api_tokens.get_by_id(db_conn, tid)
        assert tokens.ending(old)["reason"] == "rotated" and not tokens.valid(old)
        rotated = api_tokens.get_by_id(db_conn, new_id)
        assert tokens.original_days(rotated) == days and rotated["label"] == f"t{days}"



def test_an_admin_acting_with_a_file_token_keeps_its_files_but_not_the_administration(db_conn):
    """``permissions.without_admin``: con un token de lectura o escritura, la cuenta de un admin conserva sus permisos
    sobre los archivos (y sus carpetas), pero no los poderes de administrador; ``tokens.administers`` dice cuándo
    un token sí los da."""
    from storageweb.core import tokens
    from storageweb.core.permissions import WithoutAdmin, is_admin, permissions_for, without_admin
    from storageweb.db.repositories import users
    from storageweb.settings.defaults import PERMISSIONS

    admin = users.get_by_id(db_conn, users.create(db_conn, username="root", source="local", role="admin"))
    person = users.get_by_id(db_conn, users.create(db_conn, username="ana", source="local"))
    acting = without_admin(admin)
    assert isinstance(acting, WithoutAdmin) and not is_admin(acting) and is_admin(admin)
    # todos los de los archivos (los que solo da un rol, como el de cuarentena, no: ser administrador no los da)
    assert permissions_for(acting, {}) == frozenset(PERMISSIONS) - {"download_quarantined"} and acting["username"] == "root"
    assert without_admin(person) is person and without_admin(acting) is acting and without_admin(None) is None
    on, off = {"security": {"admin_tokens_enabled": True}}, {"security": {"admin_tokens_enabled": False}}
    assert tokens.administers(on, {"scope": "admin"}) and not tokens.administers(off, {"scope": "admin"})
    assert not tokens.administers(on, {"scope": "write"}) and not tokens.administers(on, None)


def test_one_validity_for_every_page():
    """Lo que vale un token (Inicio, *API y WebDAV*, la fecha que enseñan las páginas) aplica a uno de
    administración su límite propio aunque la política general no ponga ninguno."""
    old = {"scope": "admin", "expires_at": None, "created_at": "2000-01-01T00:00:00+00:00",
           "expired_at": None, "revoked_at": None}
    assert tokens.expiry(old, 0) == "2000-01-31T00:00:00+00:00"
    assert not tokens.valid(old, 0)
    assert tokens.valid({**old, "scope": "write"}, 0)                       # sin política: no caduca
    assert not tokens.valid({**old, "scope": "write"}, 90)


def test_the_last_use_is_written_once_a_minute(db_conn, monkeypatch):
    """La unidad de red presenta el token en cada petición: solo se escribe si cambia algo de lo que se enseña."""
    plain, tid = tokens.create(db_conn, db_user(db_conn), label="unidad", scope="read", days=30)
    now = ["2026-12-30T10:00:05+00:00"]
    monkeypatch.setattr(tokens, "now_iso", lambda: now[0])
    monkeypatch.setattr(api_tokens, "now_iso", lambda: now[0])

    def used(ip: str = "192.0.2.1", program: str | None = "rclone") -> bool:
        before = db_conn.total_changes
        assert tokens.check(db_conn, plain, ip, user_agent=program)[0]
        return db_conn.total_changes > before

    assert used() and not used()
    now[0] = "2026-12-30T10:00:59+00:00"
    assert not used() and not used(program=None)          # sin decir el programa, se queda el de antes
    assert used(ip="192.0.2.2") and used(ip="192.0.2.2", program="Explorer")
    now[0] = "2026-12-30T10:01:00+00:00"
    assert used(ip="192.0.2.2", program="Explorer")
    token = api_tokens.get_by_id(db_conn, tid)
    assert (token["last_used_at"], token["last_ip"], token["last_user_agent"]) == (now[0], "192.0.2.2", "Explorer")
