"""Las piezas de ``db/sql.py`` y las consultas que se escribieron de otra manera para que valgan en cualquier motor."""
from __future__ import annotations

import pytest

from storageweb import uids
from storageweb.db import sql
from storageweb.db.connection import now_iso
from storageweb.db.repositories import favorites, groups, login_failures, one_time_values, recent, users


@pytest.fixture
def ana(db_conn) -> int:
    return users.create(db_conn, username="Ana", source="local", display_name="Ána Gárcía", email="ana_1@example.com")


def test_the_day_and_the_hour_are_those_of_the_zone(db_conn):
    late = "2026-06-30T23:30:00+00:00"
    pieces = f"{sql.day_of('at')} AS day, {sql.hour_of('at')} AS hour"
    row = db_conn.execute(f"SELECT {pieces} FROM (SELECT ? AS at) t", ("+120 minutes", "-60 minutes", late)).fetchone()
    assert tuple(row) == ("2026-07-01", "2026-06-30T22")


def test_the_number_at_the_start(db_conn):
    numbers = f"SELECT {sql.number_at_start('?')}, {sql.number_at_start('?')}"
    row = db_conn.execute(numbers, ("123 via=webdav", "7")).fetchone()
    assert tuple(row) == (123, 7)


def test_same_also_finds_what_has_no_value(db_conn):
    values = [None, 1, 2]
    db_conn.execute("CREATE TEMP TABLE t (v INTEGER)")
    db_conn.executemany("INSERT INTO t VALUES (?)", [(v,) for v in values])
    for value in values:
        where, args = sql.same("v", value)
        assert [r[0] for r in db_conn.execute(f"SELECT v FROM t WHERE {where}", args)] == [value]


def test_among_takes_as_many_as_needed(db_conn, ana):
    where, args = sql.among("id", [*range(100_000, 400_000), ana])       # más de los parámetros que admite SQLite
    assert len(args) == 1
    assert [r["id"] for r in db_conn.execute(f"SELECT id FROM users WHERE {where}", args)] == [ana]
    where, args = sql.among("id", [])
    assert db_conn.execute(f"SELECT id FROM users WHERE {where}", args).fetchall() == []


def test_insert_gives_the_id_of_the_new_row(db_conn, ana):
    other = users.create(db_conn, username="eva", source="local")
    assert users.get_by_id(db_conn, ana)["username"] == "Ana" and users.get_by_id(db_conn, other)["username"] == "eva"


@pytest.mark.parametrize("query, found", [
    ("garcia", True), ("ÁNA", True), ("ana_1", True), ("%", False), ("ana%1", False), ("ana-1", False)])
def test_people_and_groups_are_searched_without_accents_or_wildcards(db_conn, ana, query, found):
    groups.create(db_conn, label="Ána Gárcía", description="ana_1@example.com")
    assert [u["id"] for u in users.list_all(db_conn, query)] == ([ana] if found else [])
    assert [g["label"] for g in groups.list_all(db_conn, query)] == (["Ána Gárcía"] if found else [])


def test_a_group_is_found_by_its_label_in_any_case(db_conn):
    groups.create(db_conn, label="Ventas")
    assert groups.get_by_label(db_conn, "VENTAS")["label"] == "Ventas"
    assert groups.get_by_label(db_conn, "Venta") is None


def test_a_favourite_already_at_the_new_path_stays(db_conn, ana):
    eva = users.create(db_conn, username="eva", source="local")
    for user_id, rel in ((ana, "old"), (ana, "old/a.txt"), (ana, "new/a.txt"), (eva, "old/a.txt"), (ana, "older")):
        favorites.add(db_conn, user_id, "team", rel, False)
    kept = db_conn.execute("SELECT id FROM favorites WHERE user_id = ? AND rel = 'new/a.txt'", (ana,)).fetchone()["id"]
    favorites.moved(db_conn, "team", "old", "team", "new")
    rows = {(r["user_id"], r["rel"]): r["id"] for r in db_conn.execute("SELECT * FROM favorites")}
    assert set(rows) == {(ana, "new"), (ana, "new/a.txt"), (ana, "older"), (eva, "new/a.txt")}
    assert rows[ana, "new/a.txt"] == kept


def test_recent_items_of_the_same_second_go_by_when_they_were_touched(db_conn, ana):
    at = now_iso()
    for rel in ("a", "b", "c", "a"):                    # «a» se vuelve a tocar: la primera
        recent.touch(db_conn, ana, "home", rel, rel, "edit", at)
    assert [r["rel"] for r in recent.page(db_conn, ana, ["home"])] == ["a", "c", "b"]
    assert recent.remove_many(db_conn, ana, [("home", "a"), ("home", "b"), ("home", "nada")]) == 2
    assert [r["rel"] for r in recent.page(db_conn, ana, ["home"])] == ["c"]


def test_the_newest_of_two_recent_items_that_meet_stays(db_conn, ana):
    for rel, action, at in (("old/a", "edit", "2"), ("new/a", "upload", "1"), ("old/b", "edit", "1"),
                            ("new/b", "upload", "2"), ("old/c", "edit", "3")):
        recent.touch(db_conn, ana, "home", rel, rel, action, at)
    recent.moved(db_conn, "home", "old", "home", "new", str)
    assert [(r["rel"], r["action"]) for r in recent.page(db_conn, ana, ["home"])] == [
        ("new/c", "edit"), ("new/a", "edit"), ("new/b", "upload")]


def test_the_failures_of_an_address_are_forgotten_in_every_entrance(db_conn):
    keys = ["web:ip:10.0.0.1", "ip:10.0.0.1", "webdav:ip:10.0.0.11", "web:ip:110.0.0.1", "webdav:ip:10.0.0.1"]
    login_failures.add(db_conn, keys, 100.0)
    assert login_failures.forget_same(db_conn, "ip:10.0.0.1", 0) == 3
    assert set(login_failures.recent(db_conn, 0)) == {"webdav:ip:10.0.0.11", "web:ip:110.0.0.1"}


def test_only_the_last_one_time_values_are_kept(db_conn, ana):
    def put(kind, key, user_id=None):
        one_time_values.put(db_conn, kind=kind, key_hash=key, user_id=user_id, value_enc=uids.new(), expires_at="9999",
                            now=now_iso(), most=4, each=2)

    put("other", "x")
    for n in range(3):
        put("code", f"ana{n}", ana)
    for n in range(3):
        put("code", f"n{n}")
    left = {r["key_hash"] for r in db_conn.execute("SELECT key_hash FROM one_time_values")}
    assert left == {"x", "ana2", "n0", "n1", "n2"}
    assert one_time_values.take(db_conn, "code", "n0")["key_hash"] == "n0"
    assert one_time_values.take(db_conn, "code", "n0") is None
