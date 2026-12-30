"""Las páginas con una fila por persona hacen las mismas consultas con pocas que con muchas."""
from __future__ import annotations

import re

import pytest

from storageweb.core import blocking
from storageweb.core.uploads import part_path
from storageweb.db.repositories import groups, mfa, share_links, uploads
from storageweb.web.context import get_db
from tests.helpers import add_user

STEP = 6


def _people(app, tmp_path, start: int) -> None:
    """:data:`STEP` personas más, cada una con su enlace, su subida a medias, su app de códigos y su llave."""
    ids = [add_user(app, f"p{n:03d}") for n in range(start, start + STEP)]
    with app.app_context():
        conn = get_db()
        for n in ids:
            share_links.create(conn, owner_id=n, token_hash=f"h{n}", token_enc="", root_key="home", rel="a.txt",
                               is_dir=False, mode="download", password_hash=None, expires_at=None, max_downloads=None,
                               note=None)
            uploads.create(conn, upload_id=f"u{n}", user_id=n, root_key="home", dir_rel="", staging_dir=str(tmp_path),
                           name="a.bin", size=10)
            part_path(tmp_path, f"u{n}").write_bytes(b"x")
            mfa.begin(conn, n, "x")
            mfa.confirm(conn, n, 1)
            mfa.add_passkey(conn, n, credential_id=f"c{n}", public_key="k", alg=-7, sign_count=0, label="Llave",
                            aaguid="")


def _queries(app, ask) -> list[str]:
    """Las consultas de ``ask()``, con la conexión de las peticiones. Las reglas de IP se recuerdan un tiempo: se leen
    siempre, o saldría una de más si caducan entre dos medidas."""
    seen: list[str] = []
    blocking.invalidate()
    pool = app.extensions["storageweb.db_pool"]
    conn = pool.take()
    conn.set_trace_callback(seen.append)
    pool.give_back(conn)                        # la siguiente petición coge esta: la última que se devolvió
    try:
        ask()
    finally:
        conn.set_trace_callback(None)
    assert seen
    return seen


@pytest.mark.parametrize("path, shows", [("/admin/settings/auth", "p001"), ("/admin/settings/links?state=all", "a.txt"),
                                         ("/admin/settings/files", "a.bin")])
def test_the_queries_do_not_grow_with_the_people(app, admin, tmp_path, path, shows):
    client, _token = admin

    def ask():
        page = client.get(path)
        assert page.status_code == 200 and shows in page.get_data(as_text=True)
    _people(app, tmp_path, 1)
    ask()                                       # lo que se recuerda entre peticiones, ya calculado
    few = _queries(app, ask)
    _people(app, tmp_path, 1 + STEP)
    many = _queries(app, ask)
    # Solo las que leen: la última actividad de la sesión se apunta como mucho una vez por minuto
    few, many = (sorted(re.sub(r"'[^']*'|\d+", "?", q) for q in found if q.startswith("SELECT"))
                 for found in (few, many))
    assert len(many) == len(few), {q for q in many if many.count(q) > few.count(q)}


def test_disabling_a_group_is_one_step_for_everyone(app, tmp_path):
    """Las mismas consultas y un solo guardado, haya las cuentas que haya; y solo se escribe a quien le cambia algo."""
    from storageweb.core import groups as core
    from storageweb.db.repositories import users
    with app.app_context():
        conn = get_db()
        group = core.get_by_id(conn, core.create_group(conn, label="Obra"))
        for n in range(4):
            core.add_member(conn, group, users.get_by_id(conn, add_user(app, f"m{n}")))

    def switch(enabled: bool):
        with app.app_context():
            assert core.set_enabled(get_db(), groups.get_by_id(get_db(), group["id"]), enabled)
    few = _queries(app, lambda: switch(False))
    _people(app, tmp_path, 1)
    many = _queries(app, lambda: switch(True))
    assert len(few) == len(many) and few.count("COMMIT") == many.count("COMMIT") == 1
    assert sum(q.startswith("UPDATE users") for q in many) == 4          # sus miembros; a los demás no se les toca


def test_a_group_is_not_left_half_disabled(app, monkeypatch):
    """Si algo falla al quitárselo a la gente, el grupo sigue como estaba: o las dos cosas o ninguna."""
    from storageweb.core import groups as core, people
    from storageweb.db.repositories import users
    user_id = add_user(app, "ana")
    with app.app_context():
        conn = get_db()
        group = core.get_by_id(conn, core.create_group(conn, label="Obra"))
        core.add_member(conn, group, users.get_by_id(conn, user_id))

        def fails(*_args):
            raise RuntimeError("corte")
        with monkeypatch.context() as patch:
            patch.setattr(people, "set_effective_groups", fails)
            with pytest.raises(RuntimeError):
                core.set_enabled(conn, group, False)
        assert groups.get_by_id(conn, group["id"])["enabled"]
        assert users.groups_of(users.get_by_id(conn, user_id)) == {group["uid"]}
        assert core.set_enabled(conn, group, False)
        assert users.groups_of(users.get_by_id(conn, user_id)) == set()
