"""Qué copias de seguridad se quedan y cuáles se eliminan solas (``core/backups/retention.py``): los escalones, las que
quedan aparte, el espacio y los días, y lo que se tendrá con el tiempo."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from storageweb.core.backups import archive, retention
from storageweb.core.backups.retention import Policy

UTC = timezone.utc
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)          # un sábado


def _name(at: datetime, label: str = "") -> str:
    return f"{archive.PREFIX}{label + '-' if label else ''}{at:%Y%m%d-%H%M%S}{archive.SUFFIX}"


def _copy(days: float, label: str = "", **more) -> retention.Copy:
    at = NOW - timedelta(days=days)
    return retention.Copy(_name(at, label), at, **{"size": 10, **more})


def _kept(copies, rule, zone=UTC) -> dict[str, str]:
    """El día de cada una que se queda → por qué."""
    fates = retention.plan(copies, rule, NOW, zone)
    return {f"{c.at:%m-%d}": fates[c.name].reason for c in copies if fates[c.name].keep}


@pytest.mark.parametrize("name, found", [
    ("storageweb-backup-20261226-020000.tar.gz", "auto"),
    ("storageweb-backup-20261226-020000-1.tar.gz", "auto"),
    ("storageweb-backup-manual-20261226-020000.tar.gz", "manual"),
    ("storageweb-backup-antes-de-restaurar-20261226-020000.tar.gz", "safety"),
    ("storageweb-backup-subida-20261226-020000.tar.gz", "uploaded"),
    ("storageweb-backup-la-buena.tar.gz", "uploaded"),                      # con otro nombre: no la hizo StorageWeb
])
def test_the_name_says_what_kind_of_backup_it_is(name, found):
    assert archive.class_of(name) == found


def test_each_step_keeps_the_newest_of_each_period():
    daily = [_copy(d) for d in range(60)]
    assert _kept(daily, Policy((3, 0, 0, 0, 0))) == {"12-26": "latest", "12-25": "latest", "12-24": "latest"}
    kept = _kept(daily, Policy((1, 3, 3, 3, 0)))
    assert kept == {"12-26": "latest", "12-25": "daily", "12-24": "daily",       # tres días, contando hoy
                    "12-20": "weekly", "12-13": "weekly",                        # los domingos, el último día de su semana
                    "11-30": "monthly", "10-31": "monthly"}                      # y el último de su mes


def test_two_backups_the_same_day_leave_the_newest():
    morning, evening = _copy(3.2), _copy(3.0)
    fates = retention.plan([_copy(0), morning, evening], Policy((1, 7, 0, 0, 0)), NOW, UTC)
    assert fates[evening.name].keep and fates[morning.name] == retention.Fate(False, "daily")


def test_the_days_are_those_of_the_time_zone():
    """Las 23:30 del 24 en UTC ya son el 25 en Madrid: compite con las de ese día, no con las del 24."""
    late = retention.Copy(_name(datetime(2026, 12, 24, 23, 30, tzinfo=UTC)), datetime(2026, 12, 24, 23, 30, tzinfo=UTC))
    noon = retention.Copy(_name(datetime(2026, 12, 25, 12, 0, tzinfo=UTC)), datetime(2026, 12, 25, 12, 0, tzinfo=UTC))
    rule = Policy((1, 5, 0, 0, 0))
    assert retention.plan([_copy(0), late, noon], rule, NOW, UTC)[late.name].keep
    assert not retention.plan([_copy(0), late, noon], rule, NOW, ZoneInfo("Europe/Madrid"))[late.name].keep


def test_it_says_until_when():
    copies = [_copy(d) for d in range(40)]
    fates = {f"{c.at:%m-%d}": retention.plan(copies, Policy((2, 7, 4, 3, 0)), NOW, UTC)[c.name] for c in copies}
    assert fates["12-23"].until == date(2026, 12, 29)                # siete días, contando el suyo
    assert fates["12-20"].until == date(2027, 1, 10)                 # la semana del 14, y tres más
    assert fates["11-30"].until == date(2027, 1, 31)                 # noviembre, diciembre y enero
    only = retention.plan([_copy(0)], Policy((2, 0, 4, 0, 0)), NOW, UTC)[_copy(0).name]
    assert only.reason == "latest" and only.until is None            # la semana no ha acabado: otra puede ocupar su sitio


def test_the_ones_made_by_hand_are_left_out_or_follow_the_steps():
    auto, hand = [_copy(d) for d in range(3)], [_copy(d + 0.1, "manual") for d in range(3)]
    left_out = retention.plan([*auto, *hand], Policy((1, 0, 0, 0, 0)), NOW, UTC)
    assert all(left_out[c.name] == retention.Fate(True, "manual") for c in hand)
    assert [left_out[c.name].keep for c in auto] == [True, False, False]          # ni cuentan para los escalones
    inside = retention.plan([*auto, *hand], Policy((2, 0, 0, 0, 0), rotate_manual=True), NOW, UTC)
    assert {name for name, fate in inside.items() if fate.keep} == {auto[0].name, hand[0].name}


def test_protected_and_uploaded_ones_always_stay():
    old, uploaded = _copy(900, protected=True), _copy(800, "subida")
    fates = retention.plan([_copy(0), old, uploaded], Policy((1, 0, 0, 0, 0), max_bytes=1), NOW, UTC)
    assert fates[old.name].reason == "protected" and fates[uploaded.name].reason == "uploaded"


def test_the_ones_that_are_no_use_go_after_their_days_and_take_no_place():
    broken = _copy(1, compatibility="damaged", unusable_since=NOW - timedelta(days=10))
    good = _copy(1.1)
    rule = Policy((1, 7, 0, 0, 0), unusable_days=30)
    fates = retention.plan([_copy(0), broken, good], rule, NOW, UTC)
    assert fates[broken.name] == retention.Fate(True, "unusable", date(2027, 1, 15))
    assert fates[good.name].reason == "daily"                        # la dañada, más nueva, no le quita el día
    late = _copy(1, compatibility="older", unusable_since=NOW - timedelta(days=31))
    assert retention.plan([_copy(0), late], rule, NOW, UTC)[late.name] == retention.Fate(False, "unusable")
    assert not retention.plan([_copy(0), broken], Policy((1, 0, 0, 0, 0)), NOW, UTC)[broken.name].keep    # 0 días


def test_the_ones_from_before_restoring_go_after_their_days():
    old = _copy(91, "antes-de-restaurar")
    assert not retention.plan([_copy(0), old], Policy((1, 0, 0, 0, 0), safety_days=90), NOW, UTC)[old.name].keep
    assert retention.plan([_copy(0), old], Policy((1, 0, 0, 0, 0)), NOW, UTC)[old.name].keep


def test_over_the_space_the_oldest_go_first_but_never_the_newest_good_one():
    copies = [_copy(d) for d in range(5)]
    fates = retention.plan(copies, Policy((5, 0, 0, 0, 0), max_bytes=25), NOW, UTC)
    assert [fates[c.name].keep for c in copies] == [True, True, False, False, False]
    assert fates[copies[4].name].reason == "space"
    tight = retention.plan(copies, Policy((5, 0, 0, 0, 0), max_bytes=1), NOW, UTC)
    assert [tight[c.name].keep for c in copies] == [True, False, False, False, False]


def test_there_is_always_one_that_can_be_restored():
    safety = _copy(200, "antes-de-restaurar")
    broken = _copy(1, compatibility="damaged", unusable_since=NOW)
    rule = Policy((1, 0, 0, 0, 0), unusable_days=30, safety_days=90)
    assert retention.plan([safety, broken], rule, NOW, UTC)[safety.name] == retention.Fate(True, "last_usable")


def test_after_the_next_one_counts_the_one_to_come():
    copies = [_copy(d) for d in range(3)]
    fates = retention.after_next(copies, Policy((3, 0, 0, 0, 0)), NOW + timedelta(hours=15), UTC)
    assert [fates[c.name].keep for c in copies] == [True, True, False] and len(fates) == 3


@pytest.mark.parametrize("preset, count", [("simple", 7), ("balanced", 32), ("long", 82)])
def test_the_forecast_of_the_ready_made_policies(preset, count):
    found = retention.forecast(Policy(retention.PRESETS[preset]), 24, 10, NOW, UTC)
    assert len(found) == count and [at for at, _step in found] == sorted((at for at, _step in found), reverse=True)


def test_the_forecast_with_several_a_day():
    found = retention.forecast(Policy((8, 3, 0, 0, 0)), 6, 10, NOW, UTC)
    assert [step for _at, step in found].count("latest") == 8 and found[1][0] == NOW - timedelta(hours=6)


# --------------------------------------------------------------------------- en la carpeta

CFG = {"timezone": "UTC"}


def _put(folder, name: str, manifest: dict | None = None):
    path = folder / name
    path.write_bytes(b"x" * 10)
    archive.write_info(path, {"schema_version": 1, "storageweb_version": "0.10.0", **(manifest or {})})
    return path


def test_prune_deletes_the_backup_and_its_details(tmp_path):
    made = [_put(tmp_path, f"storageweb-backup-2026010{n}-000000.tar.gz") for n in (1, 2, 3)]
    for name in ("storageweb-backup-manual-20250101-000000.tar.gz", "storageweb-backup-subida-y.tar.gz"):
        _put(tmp_path, name)
    assert sorted(retention.prune(tmp_path, Policy((1, 0, 0, 0, 0)), CFG)) == [p.name for p in made[:2]]
    left = {p.name for p in tmp_path.iterdir()}
    assert len(left) == 6 and not any(p.name in left or archive.info_path(p).name in left for p in made[:2])


def test_prune_never_deletes_the_one_just_made(tmp_path):
    """Con el reloj atrasado, la recién hecha parece más antigua que las demás."""
    made = _put(tmp_path, "storageweb-backup-20200101-000000.tar.gz")
    _put(tmp_path, "storageweb-backup-20260101-000000.tar.gz")
    assert retention.prune(tmp_path, Policy((1, 0, 0, 0, 0)), CFG, made=made) == [] and made.exists()


def test_prune_notes_since_when_a_backup_is_no_use(tmp_path):
    good = _put(tmp_path, "storageweb-backup-20260102-000000.tar.gz")
    old = _put(tmp_path, "storageweb-backup-20260101-000000.tar.gz", {"schema_version": 999, "storageweb_version": "0.1.0"})
    rule = Policy((5, 0, 0, 0, 0), unusable_days=30)
    assert retention.prune(tmp_path, rule, CFG) == []
    noted = archive.marks(old)[retention.UNUSABLE_SINCE]
    assert archive.marks(good) == {} and archive.info(old)["saved"]
    retention.prune(tmp_path, rule, CFG)
    assert archive.marks(old)[retention.UNUSABLE_SINCE] == noted              # la primera vez que se vio
    archive.mark(old, retention.UNUSABLE_SINCE, "2020-01-01T00:00:00+00:00")
    assert retention.prune(tmp_path, rule, CFG) == [old.name]


def test_marks_stay_when_the_details_are_written_again(tmp_path):
    path = _put(tmp_path, "storageweb-backup-20260101-000000.tar.gz")
    archive.mark(path, retention.PROTECTED, True)
    archive.write_info(path, {"schema_version": 2})
    assert archive.marks(path) == {retention.PROTECTED: True} and archive.info(path)["manifest"] == {"schema_version": 2}
    archive.mark(path, retention.PROTECTED, None)
    assert archive.marks(path) == {}


def test_marking_a_backup_without_details_does_not_give_it_any(tmp_path):
    path = tmp_path / "storageweb-backup-20260101-000000.tar.gz"
    path.write_bytes(b"x")
    archive.mark(path, retention.PROTECTED, True)
    assert archive.marks(path) and "manifest" not in archive.info_path(path).read_text(encoding="utf-8")
    archive.mark(path, retention.PROTECTED, None)
    assert not archive.info_path(path).exists()


def test_a_backup_that_goes_says_which_step_has_a_newer_one():
    """Hoy es sábado 26: la del 19 cae en una semana que ya tiene otra; la de hace dos años, más atrás que todos los escalones."""
    copies = [_copy(d) for d in (0, 0.2, 6, 7, 40, 41, 700)]
    fates = retention.plan(copies, Policy((1, 2, 3, 3, 0)), NOW, UTC)
    assert [fates[c.name].reason for c in copies if not fates[c.name].keep] == ["daily", "weekly", "monthly", "steps"]


def test_the_places_of_each_step_from_today_back():
    """*Ahora*: un sitio por copia que puede guardar cada escalón, con la que lo ocupa; las que quedan aparte no cuentan."""
    copies = [_copy(0), _copy(0.1), _copy(2), _copy(20), _copy(1, archive.MANUAL_LABEL), _copy(1, protected=True),
              _copy(1, compatibility="older")]
    places = retention.coverage(copies, Policy((2, 3, 0, 2, 0)), NOW, UTC)
    assert {step: [f"{c.at:%m-%d}" if c else "" for c in found] for step, found in places.items()} == {
        "latest": ["12-26", "12-26"], "daily": ["12-26", "", "12-24"], "monthly": ["12-26", ""]}
    assert places["daily"][0] is copies[0]                                       # de un día, la más nueva
    assert retention.coverage(copies, Policy((1, 2, 0, 0, 0), rotate_manual=True), NOW, UTC)["daily"][1] is copies[4]


def test_when_each_one_will_go():
    """*Lo que viene*: haciendo una al día, el lunes se van la de hace dos lunes y la de la semana que sale."""
    daily = [_copy(d) for d in range(14)] + [_copy(d) for d in (20, 27)]         # los domingos 6 de diciembre y 29 de noviembre
    runs = [NOW + timedelta(days=d) for d in range(1, 10)]
    found = retention.upcoming(daily, Policy((1, 14, 5, 0, 0)), runs, UTC, limit=2)
    assert [(f"{at:%m-%d}", sorted(n[-22:-14] for n in gone)) for at, gone in found] == [
        ("12-28", ["20261129", "20261214"]), ("12-29", ["20261215"])]
    assert retention.upcoming([], Policy((1, 0, 0, 0, 0)), runs, UTC, limit=2) == []
