"""«Mi actividad» (core/activity y db/repositories/audit.mine): qué filas son de una persona, cómo se cuentan, las
frases, lo que se junta en la línea de tiempo y la exportación."""
import csv
import io

import pytest

from storageweb.core import activity
from storageweb.core.audit import details
from storageweb.db.repositories import audit, users
from storageweb.settings import DEFAULTS
from storageweb.text import csv_text

ANA = None      # la cuenta de ana (lo de una persona va por su cuenta: audit.Mine, por su uid)


@pytest.fixture(autouse=True)
def accounts(db_conn):
    """Las cuentas de las que hablan las pruebas (la auditoría las reconoce por su nombre al escribir)."""
    global ANA
    for name in ("ana", "beto", "root", "anabel"):
        users.create(db_conn, username=name, source="local", role="admin" if name == "root" else "user")
    ANA = users.get_by_username(db_conn, "ana")


def cfg(**storage):
    import copy
    out = copy.deepcopy(DEFAULTS)
    out["timezone"] = "UTC"
    out["storage"].update(storage)
    return out


def log(conn, action, target=None, username="ana", detail=None, ip="10.0.0.1"):
    audit.log(conn, action, target, username=username, detail=detail, ip=ip)


def actions(conn, kind="all", query="", c=None):
    return [e["action"] for e in activity.entries(conn, c or cfg(), ANA, kind, "all", query, limit=100)]


def test_only_what_belongs_to_the_person(db_conn):
    log(db_conn, "upload", "home:/Informe.pdf")
    log(db_conn, "upload", "home:/De-otro.pdf", username="beto")                 # de otra persona
    log(db_conn, "user_disabled", "ana", username="root")                         # un admin sobre su cuenta
    log(db_conn, "user_disabled", "beto", username="root")                        # sobre otra cuenta
    log(db_conn, "group_member_added", "Ventas", username="root", detail="member=ana")   # la metieron en un grupo
    log(db_conn, "group_member_added", "Ventas", username="root", detail="member=anabel")
    log(db_conn, "link_downloaded", "home:/Foto.jpg", username=None, detail="link=abcd1234 owner=ana")
    log(db_conn, "link_downloaded", "home:/Foto.jpg", username=None, detail="link=abcd1234 owner=anabel")
    log(db_conn, "settings_saved", None, username="ana")                          # no es de «Mi actividad»
    got = actions(db_conn)
    assert sorted(got) == ["group_member_added", "link_downloaded", "upload", "user_disabled"]
    assert activity.count(db_conn, cfg(), ANA, "all", "all") == 4


def test_kinds_and_search(db_conn):
    log(db_conn, "upload", "home:/Año/Informe.pdf")
    log(db_conn, "link_created", "home:/Foto.jpg")
    log(db_conn, "login")
    assert actions(db_conn, "files") == ["upload"]
    assert actions(db_conn, "links") == ["link_created"]
    assert actions(db_conn, "account") == ["login"]
    assert actions(db_conn, query="ano") == ["upload"]           # sin tildes ni mayúsculas
    assert actions(db_conn, query="100%") == []                   # comodines de LIKE, como texto


def test_admin_actions_never_name_the_admin(db_conn):
    log(db_conn, "user_disabled", "ana", username="root")
    log(db_conn, "user_enabled", "ana", username="system")
    log(db_conn, "user_updated", "ana", username="root", detail="role=editor")
    items = activity.entries(db_conn, cfg(), ANA, "all", "all", limit=10)
    texts = [activity.plain(e) for e in items]
    assert all("root" not in t for t in texts)
    assert {e["actor_kind"] for e in items} == {"admin", "system"}
    assert any("editor" in t for t in texts)


def test_sentences_put_names_apart(db_conn):
    log(db_conn, "rename", "home:/Docs/a.txt", detail=details.pair("to", "b.txt"))
    log(db_conn, "delete", "home:/Docs/c.txt", detail="mode=trash")
    log(db_conn, "login_failed", "ana", ip="203.0.113.9")
    by_action = {e["action"]: e for e in activity.entries(db_conn, cfg(), ANA, "all", "all", limit=10)}
    rename = by_action["rename"]
    assert ("a.txt", True) in rename["parts"] and ("b.txt", True) in rename["parts"]
    assert rename["where"].endswith("/ Docs") and rename["parent_rel"] == "Docs"
    assert by_action["delete"]["to_trash"]
    assert by_action["login_failed"]["hint"] == "failed"


def test_hidden_paths_are_left_out(db_conn):
    log(db_conn, "upload", "home:/.git/config")
    log(db_conn, "upload", "home:/visible.txt")
    assert actions(db_conn, c=cfg(hidden_patterns=[".git"])) == ["upload"]
    assert [e["name"] for e in activity.entries(db_conn, cfg(hidden_patterns=[".git"]), ANA, "all", "all")] == ["visible.txt"]


def test_runs_join_the_same_action_in_the_same_folder(db_conn):
    for name in ("a.txt", "b.txt", "c.txt"):
        log(db_conn, "upload", f"home:/Fotos/{name}")
    log(db_conn, "upload", "home:/Otra/d.txt")
    log(db_conn, "login")
    log(db_conn, "login")
    grouped = activity.joined(activity.entries(db_conn, cfg(), ANA, "all", "all", limit=10))
    assert [(g["action"], len(g["rows"])) for g in grouped] == [("login", 1), ("login", 1), ("upload", 1),
                                                                ("upload", 3)]
    joined = grouped[-1]
    assert "3" in activity.plain(joined)
    days = activity.days(grouped, cfg())
    assert len(days) == 1 and days[0][1] == "Hoy" and len(days[0][0]) == 10


def test_summary_counts_the_week(db_conn):
    log(db_conn, "upload", "home:/a.txt")
    log(db_conn, "upload", "home:/b.txt")
    log(db_conn, "login")
    log(db_conn, "login_failed", "ana", ip="203.0.113.9")
    sm = activity.summary(db_conn, cfg(), ANA)
    figures = {f["key"]: f["value"] for f in sm["figures"]}
    assert figures["upload"] == 2 and figures["login"] == 1 and figures["failed"] == 1
    assert len(sm["bars"]) == 7 and sm["bars"][-1]["count"] == 4 and sm["bars"][-1]["percent"] == 100
    assert sm["last_failed"]["ip"] == "203.0.113.9"


def test_export_rows(db_conn):
    log(db_conn, "upload", "home:/=HYPERLINK(1).txt")
    rows = activity.export(db_conn, cfg(), ANA, "all", "all", "")
    assert len(rows) == 1 and activity.EXPORT_COLUMNS[:4] == ["at", "action", "topic", "text"]
    record = dict(zip(activity.EXPORT_COLUMNS, rows[0], strict=True))
    assert record["action"] == "upload" and record["actor_kind"] == "you" and record["text"].endswith("=HYPERLINK(1).txt")
    text = csv_text(activity.EXPORT_COLUMNS, rows)            # lo que da la descarga en CSV: sin fórmulas
    assert not list(csv.reader(io.StringIO(text.lstrip("﻿"))))[1][3].startswith("=")


def test_timeline_comes_in_chunks_without_splitting_runs(db_conn):
    for i in range(70):                                   # carpetas alternas: nada se junta
        log(db_conn, "upload", f"home:/{'AB'[i % 2]}/f{i:02d}.txt")
    first, following = activity.timeline(db_conn, cfg(), ANA, "all", "all", limit=50)
    assert sum(len(g["rows"]) for g in first) == 50 and following == 50
    rest, following = activity.timeline(db_conn, cfg(), ANA, "all", "all", offset=50, limit=50)
    assert sum(len(g["rows"]) for g in rest) == 20 and following is None
    names = [i["name"] for g in first + rest for i in g["rows"]]
    assert len(set(names)) == 70


def test_timeline_keeps_a_run_whole(db_conn):
    for i in range(8):
        log(db_conn, "upload", f"home:/Otra/o{i}.txt")
    for i in range(30):                                   # lo más nuevo: 30 seguidas en la misma carpeta
        log(db_conn, "upload", f"home:/Fotos/f{i:02d}.txt")
    groups, following = activity.timeline(db_conn, cfg(), ANA, "all", "all", limit=10)
    assert len(groups) == 1 and len(groups[0]["rows"]) == 30 and following == 30


def test_timeline_skips_hidden_rows_without_repeating(db_conn):
    for i in range(6):
        log(db_conn, "upload", f"home:/{'AB'[i % 2]}/v{i}.txt")
        log(db_conn, "upload", f"home:/.git/h{i}")
    c = cfg(hidden_patterns=[".git"])
    seen, offset = [], 0
    while offset is not None:
        groups, offset = activity.timeline(db_conn, c, ANA, "all", "all", offset=offset, limit=2)
        seen += [i["name"] for g in groups for i in g["rows"]]
    assert sorted(seen) == [f"v{i}.txt" for i in range(6)]
