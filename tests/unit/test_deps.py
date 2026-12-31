"""Las dependencias fijadas (requirements/*.txt, tools/deps.py) cubren pyproject.toml: cada requisito está fijado con
una versión dentro de su rango, todo lleva hash y lo que solo usan algunos sistemas lleva su marcador. Sin red."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("deps", ROOT / "tools" / "deps.py")
deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deps)


def test_pinned_files_cover_pyproject(capsys):
    assert deps.cmd_check(None) == 0, capsys.readouterr().out


def test_every_line_is_an_exact_version_with_hashes():
    for target in ("dev", "app", "build"):
        pinned = deps.read(target)
        assert pinned, target
        for name, (version, _marker, hashes) in pinned.items():
            assert version and hashes >= 1, (target, name)
        text = (ROOT / "requirements" / f"{target}.txt").read_text(encoding="utf-8")
        assert ">=" not in text and "~=" not in text and "<" not in text.replace("<?", "")


def test_app_is_part_of_dev_with_the_same_versions():
    dev, app = deps.read("dev"), deps.read("app")
    for name, (version, _m, _h) in app.items():
        assert name in dev and dev[name][0] == version, name


def test_platform_only_packages_keep_their_marker():
    # python-pam no existe en Windows (pyproject: sys_platform == 'linux'): pip --require-hashes no debe pedirlo allí
    marker = deps.read("app")["python-pam"][1]
    assert marker == 'sys_platform == "linux"'


def test_who_asks_for_a_package_counts_the_extras_in_use():
    found = {"psycopg": {"requires": ['psycopg-binary==3.3.10; extra == "binary"', 'psycopg-pool; extra == "pool"']},
             "psycopg-binary": {"requires": []}, "psycopg-pool": {"requires": []}}
    roots = ["psycopg[binary]>=3.3,<4"]
    assert deps.via("psycopg-binary", found, found, roots) == ["psycopg"]
    assert deps.via("psycopg-pool", found, found, roots) == []           # ese extra no lo pide nadie
    assert deps.via("psycopg", found, found, roots) == ["pyproject.toml"]


def test_review_answers():
    rows = [{"recommended": True}, {"recommended": False}, {"recommended": True}]
    assert deps.chosen("r", rows) == [(1, False), (3, False)]   # las recomendadas (publicadas hace bastante)
    assert deps.chosen("T", rows) == [(1, False), (2, False), (3, False)]
    assert deps.chosen("", rows) == [] and deps.chosen("n", rows) == []
    assert deps.chosen("1, 3", rows) == [(1, False), (3, False)] and deps.chosen("2-3", rows) == [(2, False), (3, False)]
    assert deps.chosen("1,3+", rows) == [(1, False), (3, True)]      # «+»: la última aunque sea reciente
    assert deps.chosen("1-2+", rows) == [(1, True), (2, True)]
    assert deps.chosen("4", rows) is None and deps.chosen("x", rows) is None   # fuera de la lista o sin sentido
    assert deps.chosen("3++", rows) is None


def test_a_recent_newest_recommends_the_settled_one():
    """La última es de hoy y hay otra de hace un mes entre la fijada y ella: se fija la de hace un mes salvo «+»."""
    row = {"new": "3.3.0", "mature": "3.2.0"}
    assert deps.target_of(row, False) == "3.2.0" and deps.target_of(row, True) == "3.3.0"
    assert deps.target_of({"new": "3.3.0"}, False) == "3.3.0"


def test_an_old_version_that_only_fits_with_a_recent_one_is_not_recommended(monkeypatch):
    """python-dateutil 4.0.0 llevaba 49 días, pero solo cabía con una botocore de ayer: con la botocore recomendada
    no se podía fijar y «r» se paraba entero. Ahora no entra en «r» y dice quién lo impide."""
    newest = {"botocore": {"version": "1.45.5"}, "python-dateutil": {"version": "4.0.0"}}
    settled = {"botocore": {"version": "1.44.23"}, "python-dateutil": {"version": "2.9.0.post0"}}
    monkeypatch.setattr(deps, "targets", lambda proj: {"dev": ["boto3"]})
    monkeypatch.setattr(deps, "resolve_all", lambda proj, days, keep=None: (settled if days else newest, {}))
    monkeypatch.setattr(deps, "released_days", lambda name, version: {"1.45.5": 1}.get(version, 30))
    monkeypatch.setattr(deps, "newer", lambda proj, pinned: [])
    monkeypatch.setattr(deps, "limits", lambda proj, pins, name, version:
                        [f"botocore {pins['botocore']} pide python-dateutil<3.0.0,>=2.1"])
    rows, _blocked, _targets = deps.python_rows({}, {"botocore": "1.44.18", "python-dateutil": "2.9.0.post0"}, 7)
    by = {r["name"]: r for r in rows}
    assert by["botocore"]["recommended"] and by["botocore"]["mature"] == "1.44.23"
    assert not by["python-dateutil"]["recommended"]
    assert by["python-dateutil"]["held"] == "botocore 1.44.23 pide python-dateutil<3.0.0,>=2.1"
    assert deps.chosen("r", rows) == [(1, False)]                     # solo botocore


def test_markers_are_built_from_where_a_package_is_needed():
    every = {(p, v) for p in ("win32", "linux") for v in ("3.13", "3.14")}
    assert deps.marker_for(every, every) == ""
    assert deps.marker_for({("win32", "3.13"), ("win32", "3.14")}, every) == 'sys_platform == "win32"'
    assert deps.marker_for(every - {("win32", "3.13"), ("win32", "3.14")}, every) == 'sys_platform == "linux"'
    assert deps.marker_for({("linux", "3.13")}, every) == '(sys_platform == "linux" and python_version == "3.13")'
