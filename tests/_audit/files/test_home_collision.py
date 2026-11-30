"""Dos cuentas distintas con la MISMA carpeta personal (``home_template`` con ``{username}``).

``security.safe_username_for_path`` pasa a minúsculas, cambia lo que no es ``[A-Za-z0-9._@-]`` por ``_`` y quita los
puntos de los extremos; ``accounts.USERNAME_RE`` admite ``+`` y un punto final. Así «ana.» → «ana» y «a+b» → «a_b»."""
from __future__ import annotations

import pytest

from storageweb.core import accounts, storage
from storageweb.web.context import get_db, settings
from tests.helpers import PASSWORD, add_user, login


def _create(world, username):
    with world.app.app_context():
        accounts.create_account(get_db(), username=username, source="local", role="user", password=PASSWORD)


def test_colliding_usernames_are_refused(world):
    """CORREGIDO (V1): el alta rechaza los nombres que darían la carpeta de otra cuenta, y el punto final."""
    _create(world, "a_b")
    for name in ("ana.", "ana..", "a+b", "ANA"):
        with pytest.raises(accounts.AccountError):
            _create(world, name)


def test_trailing_dot_account_cannot_exist(world):
    """CORREGIDO (V1): «ana.» no se puede crear, así que no entra ni ve la carpeta de ana."""
    with pytest.raises(accounts.AccountError):
        _create(world, "ana.")
    c = world.app.test_client()
    assert login(c, "ana.").status_code != 302 or c.get("/download/home/secreto.txt").status_code == 404


def test_plus_and_underscore_never_coexist(world):
    """CORREGIDO (V1): «a+b» no se crea si existe «a_b» (y al revés)."""
    _create(world, "a_b")
    with pytest.raises(accounts.AccountError):
        _create(world, "a+b")
    with world.app.app_context():
        from storageweb.db.repositories import users
        assert users.get_by_username(get_db(), "a+b") is None
