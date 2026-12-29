"""«Una carpeta y lo que tiene dentro» en SQL (``db/connection.subtree`` e ``inside``)."""
from __future__ import annotations

import pytest

from storageweb.db.connection import inside, subtree

RELS = ["docs", "docs/a.txt", "docs/sub/b.txt", "Docs", "Docs/b.txt", "docs-viejos", "docs-viejos/c.txt", "docs0",
        "docs.txt", "otra/docs/a.txt", "100%/a", "100x/a", "a_b/c", "axb/c", "ñandú/é.txt", "ñandú/\U0001f600.txt"]


@pytest.mark.parametrize("rel, expected", [
    ("docs", {"docs", "docs/a.txt", "docs/sub/b.txt"}),
    ("Docs", {"Docs", "Docs/b.txt"}),
    ("docs/sub", {"docs/sub/b.txt"}),
    ("100%", {"100%/a"}),
    ("a_b", {"a_b/c"}),
    ("ñandú", {"ñandú/é.txt", "ñandú/\U0001f600.txt"}),
    ("nada", set()),
])
def test_what_is_inside(db_conn, rel, expected):
    db_conn.execute("CREATE TEMP TABLE paths (rel TEXT NOT NULL)")
    db_conn.executemany("INSERT INTO paths VALUES (?)", [(r,) for r in RELS])
    for fn, wanted in ((subtree, expected), (inside, expected - {rel})):
        cond, args = fn("rel", rel)
        assert {r["rel"] for r in db_conn.execute(f"SELECT rel FROM paths WHERE {cond}", args)} == wanted


def test_it_uses_the_index(db_conn):
    db_conn.execute("CREATE TEMP TABLE paths (rel TEXT NOT NULL)")
    db_conn.execute("CREATE INDEX temp.paths_rel ON paths (rel)")
    cond, args = subtree("rel", "docs")
    rows = db_conn.execute(f"EXPLAIN QUERY PLAN SELECT rel FROM paths WHERE {cond}", args)
    plan = " ".join(r["detail"] for r in rows)
    assert "SEARCH" in plan and "SCAN" not in plan
