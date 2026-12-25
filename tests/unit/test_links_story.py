"""La actividad de un enlace (core/links/story): lo repetido seguido, en una línea."""
from __future__ import annotations

from storageweb.core.links import story as link_story


def _ev(at, event, ip="203.0.113.5", ua="Firefox", detail=None, rel=None):
    return {"at": at, "event": event, "ip": ip, "user_agent": ua, "detail": detail, "rel": rel}


def test_the_same_thing_in_a_row_from_the_same_visitor_is_one_line():
    events = [_ev("2026-12-05T17:32:00+00:00", "opened"), _ev("2026-12-05T17:31:00+00:00", "opened"),
              _ev("2026-12-05T17:29:00+00:00", "opened"),
              _ev("2026-12-05T17:20:00+00:00", "opened", ip="198.51.100.7"),          # otra persona: otra línea
              _ev("2026-12-05T16:02:00+00:00", "download", detail="size=1000"),
              _ev("2026-12-05T16:01:00+00:00", "download", detail="size=500"),
              _ev("2026-12-05T15:58:00+00:00", "created", detail="days=7")]
    lines = link_story.joined(events)
    assert [(line["kind"], line["count"]) for line in lines] == [("opened", 3), ("opened", 1), ("download", 2), ("created", 1)]
    first = lines[0]
    assert first["first_at"] == "2026-12-05T17:29:00+00:00" and first["last_at"] == "2026-12-05T17:32:00+00:00"
    assert lines[2]["size"] == 1500


def test_a_long_gap_or_another_kind_splits_the_line():
    events = [_ev("2026-12-05T18:30:00+00:00", "opened"), _ev("2026-12-05T17:00:00+00:00", "opened"),   # 90 min
              _ev("2026-12-05T16:59:00+00:00", "password_failed"), _ev("2026-12-05T16:58:00+00:00", "opened")]
    assert [line["count"] for line in link_story.joined(events)] == [1, 1, 1, 1]


def test_creating_or_removing_never_joins_and_refusals_join_by_reason():
    events = [_ev("2026-12-05T10:03:00+00:00", "refused", detail="reason=expired"),
              _ev("2026-12-05T10:02:00+00:00", "refused", detail="reason=expired"),
              _ev("2026-12-05T10:01:00+00:00", "refused", detail="reason=used_up"),
              _ev("2026-12-05T10:00:00+00:00", "updated"), _ev("2026-12-05T09:59:00+00:00", "updated")]
    lines = link_story.joined(events)
    assert [(line["kind"], line["count"]) for line in lines] == [("refused", 2), ("refused", 1), ("updated", 1), ("updated", 1)]
    assert lines[0]["why"]                                          # el motivo, en palabras


def test_many_visits_in_very_little_time_look_like_a_program():
    many = [_ev(f"2026-12-05T17:{m:02d}:00+00:00", "opened") for m in range(9, -1, -1) for _ in range(3)]
    line = link_story.joined(many)[0]
    assert line["count"] == 30 and line["program"]
    assert not link_story.joined(many[:5])[0]["program"]


def test_the_filter_keeps_only_its_kinds():
    events = [_ev("2026-12-05T10:03:00+00:00", "opened"), _ev("2026-12-05T10:02:00+00:00", "download"),
              _ev("2026-12-05T10:01:00+00:00", "password_failed")]
    assert [line["kind"] for line in link_story.joined(events, "downloads")] == ["download"]
    assert [line["kind"] for line in link_story.joined(events, "refused")] == ["password_failed"]
    assert link_story.topic_of("nope") == "all"


def test_what_was_done_to_the_link_is_said_in_words(app):
    with app.test_request_context():
        who, parts = link_story.said("created", "mode=download days=7 password=yes max_downloads=50 by=ana")
        assert who == "ana" and len(parts) == 4 and "50" in parts[3]
        assert link_story.said("updated", "by=ana") == ("ana", [])
        assert link_story.said("updated", "days=0 password=no by=ana")[1] == ["no caduca", "contraseña quitada"]
        who, parts = link_story.said("revoked", "reason=admin by=jefa")
        assert who == "jefa" and parts == ["por un administrador"]
