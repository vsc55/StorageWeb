"""``db/sql.folded_like``: «contiene, sin tildes ni mayúsculas» igual que ``sw_fold(...) LIKE``, pero solo
pasando por ``sw_fold`` (Python, lento) las filas que llevan algo fuera de ASCII."""
from __future__ import annotations

from storageweb.db.connection import connect
from storageweb.db.sql import contains, folded_like
from storageweb.text import fold


def test_it_finds_the_same_as_folding_every_row(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    conn.execute("CREATE TABLE t (v TEXT)")
    rows = ["Acción de García", "LOGIN de ana", "Straße 5", "informe.TXT", "niño", "plain ascii", None]
    conn.executemany("INSERT INTO t (v) VALUES (?)", [(r,) for r in rows])
    for text in ("accion", "GARCÍA", "login", "strasse", "Straße", "txt", "nino", "ñ", "zzz", "de"):
        pattern = contains(fold(text))
        fast = {r[0] for r in conn.execute(f"SELECT v FROM t WHERE {folded_like('v')}", (pattern, pattern))}
        slow = {r[0] for r in conn.execute("SELECT v FROM t WHERE sw_fold(v) LIKE ? ESCAPE '\\'", (pattern,))}
        assert fast == slow, text
    assert {r[0] for r in conn.execute(f"SELECT v FROM t WHERE {folded_like('v')}", (contains("accion"),) * 2)} == {
        "Acción de García"}
