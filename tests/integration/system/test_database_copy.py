"""``db-copy``: la base de datos, a otro archivo o a un servidor, con todo y sin tocar la de antes."""
from __future__ import annotations

import pytest

from storageweb.core import database_copy
from storageweb.databases import POSTGRESQL
from storageweb.db import connect, copies, init_db
from storageweb.db.repositories import audit, favorites, users
from storageweb.settings import load_config, loader

from tests import other_engine
from tests.helpers import run_cli


@pytest.fixture
def source(write_config, tmp_path):
    """Una base de datos con algo de cada clase: textos con tildes, vacíos, números y lo que cuentan los disparadores."""
    config = write_config({"database": "here.db"})
    database = load_config(str(config))["database"]
    init_db(database)
    conn = connect(database)
    ana = users.create(conn, username="Ana", source="local")
    favorites.add(conn, ana, "home", "Año/informe.pdf", False)
    conn.execute("INSERT INTO trash_items (uid, root_key, location_uid, base, rel, name, size, deleted_at) "
                 "VALUES ('t', 'home', 'l', 'ana', 'a', 'a', 7, '2026')")
    conn.commit()
    conn.close()
    return config


@pytest.fixture(params=["file", "server"])
def target(request, tmp_path) -> dict:
    """``args`` e ``input`` de la orden, y ``database`` para abrirla después."""
    if request.param == "file":
        path = str(tmp_path / "other" / "there.db")
        return {"args": [path], "input": None, "database": path}
    if not other_engine.URL:
        pytest.skip("sin un servidor (STORAGEWEB_TEST_DATABASE)")
    made = other_engine.new_database()
    return {"args": [made["database"], "--password-stdin"], "input": made["database_password"] + "\n",
            "database": loader.place_of_database(made["database"], made["database_password"], tmp_path / "data")}


def _users(database: str) -> list[str]:
    conn = connect(database)
    try:
        return sorted(row["username"] for row in users.list_all(conn))
    finally:
        conn.close()


def test_it_copies_everything_and_leaves_the_first_as_it_was(source, target, tmp_path):
    here = load_config(str(source))["database"]
    before = tmp_path / "before.db"
    copies.copy(here, before)
    tried = run_cli(source, "db-copy", *target["args"], "--dry-run", input=target["input"], ok=True).stdout
    assert "Se puede copiar" in tried and "No se ha cambiado nada" in tried
    assert not (tmp_path / "other" / "there.db").exists()

    done = run_cli(source, "db-copy", *target["args"], input=target["input"], ok=True).stdout
    assert "Copiadas y comprobadas" in done and target["database"] in done
    assert copies.different_tables(before, here) == []
    assert copies.different_tables(before, target["database"]) == ["audit_log"]          # lo que apunta la orden
    conn = connect(target["database"])
    assert audit.recent(conn, 1)[0]["action"] == "database_copied"
    assert users.create(conn, username="eva", source="local") > 1                        # se puede seguir trabajando
    conn.commit()
    conn.close()

    again = run_cli(source, "db-copy", *target["args"], input=target["input"])
    assert again.returncode != 0 and "ya tiene cuentas" in again.stderr
    assert _users(target["database"]) == ["Ana", "eva"] and _users(here) == ["Ana"]


def test_there_and_back_gives_the_same(source, target, tmp_path):
    here = load_config(str(source))["database"]
    database_copy.run(here, target["database"], str(tmp_path))
    back = str(tmp_path / "back.db")
    database_copy.run(target["database"], back, str(tmp_path))
    middle = tmp_path / "middle.db"
    copies.copy(target["database"], middle)
    assert copies.different_tables(middle, back) == ["audit_log"] and _users(back) == ["Ana"]


def test_a_copy_that_is_not_the_same_is_said(source, tmp_path, monkeypatch):
    here, there = load_config(str(source))["database"], str(tmp_path / "there.db")
    real = copies.overwrite

    def loses_one(path, database):
        real(path, database)
        conn = connect(database)
        conn.execute("DELETE FROM favorites")
        conn.commit()
        conn.close()
    monkeypatch.setattr(copies, "overwrite", loses_one)
    with pytest.raises(database_copy.CopyError, match="favorites"):
        database_copy.run(here, there, str(tmp_path))


@pytest.mark.skipif(not other_engine.URL, reason="sin un servidor (STORAGEWEB_TEST_DATABASE)")
def test_an_account_that_cannot_create_tables_is_said_before(source, tmp_path):
    made = other_engine.new_database()
    if other_engine.ENGINE == POSTGRESQL:
        nowhere = made["database"].partition("search_path%3D")[0] + "search_path%3Dnone_here"
    else:
        nowhere = made["database"].rpartition("/")[0] + "/information_schema"
    there = loader.place_of_database(nowhere, made["database_password"], tmp_path / "data")
    with pytest.raises(database_copy.CopyError, match="no puede crear tablas"):
        database_copy.check(load_config(str(source))["database"], there)


def test_what_cannot_be_copied_says_why(source, tmp_path):
    here = load_config(str(source))["database"]
    for args, text in (([here], "ya está ahí"), (["oracle://bd/x"], "postgresql://"),
                       (["postgresql://ana:clave@bd.example.com/x", "--password-stdin"], "contraseña")):
        res = run_cli(source, "db-copy", *args, input="clave\n")
        assert res.returncode != 0 and text in res.stderr and "Traceback" not in res.stderr, res.stderr
