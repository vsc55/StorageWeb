"""Versiones nuevas y vulnerabilidades conocidas (core/advisories/) con la red simulada: la aritmética de CVSS, que
OSV contesta en el orden preguntado, una vulnerabilidad con varios nombres cuenta una vez, y nada lanza."""
from __future__ import annotations

import json

import pytest

from storageweb.core import advisories as adv
from storageweb.providers import npm, osv, pypi
from tests.helpers import fake_http


@pytest.mark.parametrize("vector, score", [
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 9.8),
    ("CVSS:3.1/AV:N/AC:L/PR:L/UI:R/S:U/C:H/I:H/A:H", 8.0),
    ("CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:N/I:H/A:N", 5.5),
    ("CVSS:3.1/AV:P/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N", 1.6),
    ("CVSS:3.1/AV:N/AC:H/PR:H/UI:R/S:U/C:N/I:N/A:N", 0.0),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", 10.0),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:C/C:L/I:L/A:N", 6.1),
    ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:N/A:N", 8.6),
    ("CVSS:3.1/AV:L/AC:L/PR:N/UI:N/S:C/C:L/I:L/A:L", 6.8),
    ("CVSS:3.0/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H", 7.5),
])
def test_cvss_scores_as_the_specification_says(vector, score):
    assert osv.cvss_score(vector) == score


@pytest.mark.parametrize("vector", ["CVSS:2.0/AV:N/AC:L/Au:N/C:P/I:P/A:P", "CVSS:3.1/AV:N/AC:L",
                                    "CVSS:3.1/AV:Z/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", "nada", "", None])
def test_what_is_not_a_vector_scores_nothing(vector):
    assert osv.cvss_score(vector) is None


@pytest.mark.parametrize("score, band", [(0.0, "none"), (3.9, "low"), (4.0, "moderate"), (7.0, "high"),
                                         (9.0, "critical"), (None, "")])
def test_bands(score, band):
    assert osv.rating_of(score) == band


def test_versions_compare_and_unknown_is_not_a_verdict():
    assert adv.compare("3.1.0", "3.2.0") == "behind" and adv.compare("3.2.0", "3.2.0") == "current"
    assert adv.compare("1.0", "") == "unknown" and adv.compare("x", "y") == "unknown"


def test_links_are_built_here():
    assert osv.advisory_url("GHSA-abcd-1234") == "https://osv.dev/vulnerability/GHSA-abcd-1234"
    assert osv.advisory_url("javascript:alert(1)") == "" and osv.advisory_url("../x") == ""
    assert adv.project_url("npm", "mermaid", "12.3.0") == "https://www.npmjs.com/package/mermaid/v/12.3.0"
    assert adv.latest_version(("PyPI", "../../etc"))["error"] == "bad_name"


def test_aliases_count_once():
    details = {"GHSA-1": {"ok": True, "published": True, "aliases": ["PYSEC-9", "CVE-2026-1"]},
               "PYSEC-9": {"ok": True, "published": False, "aliases": ["GHSA-1"]}}
    under = adv.collapse_aliases(["PYSEC-9", "GHSA-1"], details)
    assert under == {"GHSA-1": "GHSA-1", "PYSEC-9": "GHSA-1"}


@pytest.fixture
def network(monkeypatch):
    """Respuestas por URL (en el transporte de storageweb.httpclient: lo que usan los proveedores); lo que no está,
    inalcanzable."""
    from storageweb.httpclient import HTTPFailure
    answers: dict = {}
    asked: list = []

    def answer(method, url, body):
        asked.append((url, json.loads(body) if body else None))
        got = answers.get(url)
        return HTTPFailure("unreachable") if got is None else (200, got)

    fake_http(monkeypatch, answer)
    return answers, asked


def test_full_check(network):
    answers, asked = network
    answers[pypi.JSON_URL.format(name="flask")] = {"info": {"version": "3.2.0"}}
    answers[pypi.JSON_URL.format(name="waitress")] = {"info": {"version": "3.0.2"}}
    answers[npm.DOC_URL.format(name="mermaid")] = {"dist-tags": {"latest": "12.3.0"},
                                                    "versions": {"12.3.0": {}}, "time": {}}
    answers[osv.BATCH_URL] = {"results": [{"vulns": [{"id": "GHSA-aaaa-1111"}, {"id": "PYSEC-2026-1"}]},
                                              {}, {"vulns": [{"id": "<script>"}]}]}
    answers[osv.VULN_API.format(advisory_id="GHSA-aaaa-1111")] = {
        "aliases": ["PYSEC-2026-1"], "summary": "Algo grave", "database_specific": {"severity": "HIGH"},
        "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}]}
    answers[osv.VULN_API.format(advisory_id="PYSEC-2026-1")] = {"aliases": ["GHSA-aaaa-1111"]}
    rows = [{"name": "flask", "installed": "3.1.0", "ecosystem": "PyPI", "group": "required"},
            {"name": "waitress", "installed": "3.0.2", "ecosystem": "PyPI", "group": "required"},
            {"name": "mermaid", "installed": "12.3.0", "ecosystem": "npm", "group": "javascript"},
            {"name": "raro", "installed": "1", "ecosystem": "Maven", "group": "other"}]        # otro ecosistema: fuera
    result = adv.check(rows)
    assert result["vulns_ok"] and result["checked_count"] == 3
    flask = result["rows"][0]                                    # el vulnerable, primero
    assert flask["name"] == "flask" and flask["state"] == "behind" and flask["latest"] == "3.2.0"
    assert [v["id"] for v in flask["vulns"]] == ["GHSA-aaaa-1111"]          # un fallo, dos nombres: una vez
    assert flask["vulns"][0]["aliases"] == ["PYSEC-2026-1"] and flask["vulns"][0]["severity"] == "high"
    assert flask["vulns"][0]["score"] == 9.8 and flask["url"] == "https://pypi.org/project/flask/3.2.0/"
    mermaid = next(r for r in result["rows"] if r["name"] == "mermaid")
    assert mermaid["vulns"] == [] and mermaid["state"] == "current"         # «<script>» no es un identificador
    assert (flask["kind"], mermaid["kind"]) == ("Python", "JavaScript")     # la columna Tipo
    assert result["vuln_total"] == 1 and result["vulnerable_count"] == 1 and result["worst"] == "high"
    batch = next(body for url, body in asked if url == osv.BATCH_URL)
    assert {"package": {"name": "mermaid", "ecosystem": "npm"}, "version": "12.3.0"} in batch["queries"]


def _ago(days: int) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) - timedelta(days=days, hours=1)).isoformat().replace("+00:00", "Z")


def test_a_brand_new_version_recommends_the_newest_mature_one(network):
    """La más nueva salió hoy, pero entre la instalada y ella hay otra de hace un mes: con vulnerabilities.min_days se
    enseña la de hoy (con su fecha) y se recomienda la de hace un mes; una madura que no es más nueva que la instalada
    no se recomienda; y sin plazo, nada que recomendar."""
    answers, _asked = network
    answers[pypi.JSON_URL.format(name="flask")] = {"info": {"version": "3.3.0"}, "releases": {
        "3.1.0": [{"upload_time_iso_8601": _ago(200)}],
        "3.2.0": [{"upload_time_iso_8601": _ago(30)}],
        "3.2.1": [{"upload_time_iso_8601": _ago(3), "yanked": True}],          # retirada: no cuenta
        "3.3.0": [{"upload_time_iso_8601": _ago(0)}]}}
    answers[pypi.JSON_URL.format(name="waitress")] = {"info": {"version": "3.0.3"}, "releases": {
        "3.0.2": [{"upload_time_iso_8601": _ago(90)}], "3.0.3": [{"upload_time_iso_8601": _ago(1)}]}}
    answers[npm.DOC_URL.format(name="mermaid")] = {
        "dist-tags": {"latest": "12.4.1"},
        "versions": {"12.3.0": {}, "12.4.0": {}, "12.4.1": {}, "12.5.0-beta.1": {}, "12.3.5": {"deprecated": "no"}},
        "time": {"12.3.0": _ago(100), "12.3.5": _ago(40), "12.4.0": _ago(20), "12.4.1": _ago(1),
                 "12.5.0-beta.1": _ago(30)}}
    answers[osv.BATCH_URL] = {"results": [{}, {}, {}]}
    rows = [{"name": "flask", "installed": "3.1.0", "ecosystem": "PyPI", "group": "required"},
            {"name": "waitress", "installed": "3.0.2", "ecosystem": "PyPI", "group": "required"},
            {"name": "mermaid", "installed": "12.3.0", "ecosystem": "npm", "group": "javascript"}]
    by = {r["name"]: r for r in adv.check(rows, min_days=7)["rows"]}
    assert by["flask"]["latest"] == "3.3.0" and by["flask"]["latest_at"]                 # la de hoy, con su fecha
    assert by["flask"]["mature"] == "3.2.0" and by["flask"]["mature_url"].endswith("/flask/3.2.0/")
    assert by["waitress"]["mature"] == ""                    # la madura (3.0.2) es la instalada: nada que recomendar
    assert by["mermaid"]["mature"] == "12.4.0"               # ni la previa ni la desaconsejada
    assert adv.check(rows, min_days=7)["min_days"] == 7
    assert all(r["mature"] == "" for r in adv.check(rows)["rows"])                       # sin plazo: nada


def test_osv_down_or_answering_the_wrong_length(network):
    answers, _asked = network
    rows = [{"name": "flask", "installed": "3.1.0", "ecosystem": "PyPI"}]
    result = adv.check(rows)                                     # nada contesta: valores, no excepciones
    assert not result["vulns_ok"] and result["vulns_error"] == "unreachable" and result["vuln_total"] == 0
    assert result["rows"][0]["state"] == "unknown" and result["rows"][0]["error"] == "unreachable"
    answers[osv.BATCH_URL] = {"results": []}
    assert adv.check(rows)["vulns_error"] == "length_mismatch"


def test_what_was_known_stays_when_osv_does_not_answer():
    """Una comprobación que no puede preguntar no borra las vulnerabilidades que se conocían: siguen, con su fecha, las
    de las bibliotecas que están en la misma versión."""
    from types import SimpleNamespace

    def row(name, installed, vulns=()):
        return {"name": name, "ecosystem": "PyPI", "installed": installed, "state": "current",
                "risk": 4001 if vulns else 0, "vulns": [{"id": i, "severity": "critical"} for i in vulns]}

    good = {"at": "2026-11-20T10:00:00+00:00", "vulns_ok": True, "vulns_error": "",
            "rows": [row("flask", "3.1.0", ["GHSA-1"]), row("jinja2", "3.0", ["GHSA-2"]),
                     row("quitada", "1", ["GHSA-3"])]}
    rows = [row("click", "8.0"), row("flask", "3.1.0"), row("jinja2", "3.1")]              # jinja2, actualizada
    failed = {"at": "2026-11-21T10:00:00+00:00", "vulns_ok": False, "vulns_error": "unreachable", "rows": rows,
              **adv.totals(rows)}
    kept = adv.keep_known(failed, good)
    assert [(r["name"], [v["id"] for v in r["vulns"]], r["risk"]) for r in kept["rows"]] == [
        ("flask", ["GHSA-1"], 4001), ("click", [], 0), ("jinja2", [], 0)]
    assert (kept["vuln_total"], kept["vulnerable_count"], kept["worst"]) == (1, 1, "critical")
    assert not kept["vulns_ok"] and kept["at"] == failed["at"] and adv.asked_at(kept) == good["at"]
    # Falla otra vez: siguen, con la fecha de cuando se preguntó
    again = adv.keep_known({**failed, "at": "2026-11-22T10:00:00+00:00"}, kept)
    assert again["vuln_total"] == 1 and adv.asked_at(again) == good["at"]
    found = adv._vulnerable_packages(SimpleNamespace(maint_state={adv.RESULT_KEY: again}))
    assert found[0]["key"].endswith("vulnerable_packages") and found[0]["tone"] == "bad"
    assert "2026-11-20" in found[0]["detail"]
    # Contesta: vale lo que diga; y sin nada anterior, no se sabe nada
    assert adv.keep_known({**failed, "vulns_ok": True}, good)["vuln_total"] == 0
    assert adv.keep_known(failed, None) is failed and adv.asked_at(failed) == ""


def test_the_overview_alert():
    from types import SimpleNamespace
    assert adv._vulnerable_packages(SimpleNamespace(maint_state={})) == []
    found = adv._vulnerable_packages(SimpleNamespace(maint_state={"advisories_result": {
        "vuln_total": 2, "worst": "critical", "vulns_ok": True, "at": "2026-11-21T10:00:00+00:00"}}))
    assert found[0]["tone"] == "bad" and found[0]["page"] == "vulnerabilities" and "2026-11-21" in found[0]["detail"]
    moderate = adv._vulnerable_packages(SimpleNamespace(maint_state={"advisories_result": {"vuln_total": 1,
                                                                                     "worst": "moderate"}}))
    assert moderate[0]["tone"] == "warn"


def test_ripeness_ready_waiting_or_ready_with_the_settled_one():
    """Si la versión nueva ya se puede poner, con el plazo con el que se comprobó: la de hoy espera (su barra y el día
    en que estará lista); con una intermedia madura, lista con esa (y la de hoy, aparte); sin plazo, todo listo."""
    from datetime import datetime, timezone

    from storageweb import versions
    now = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
    row = {"state": "behind", "latest": "3.3.0", "latest_at": "2026-12-04T10:00:00Z", "url": "u-3.3.0"}
    wait = adv.ripeness(row, 7, now)
    assert wait["ripe"] == "wait" and wait["to"] == "3.3.0" and wait["to_url"] == "u-3.3.0" and wait["days"] == 2
    assert wait["ready_on"] == "2026-12-11" and wait["maturity"] == {"of": 7, "full": 2} and wait["later_version"] == ""
    ready = adv.ripeness({**row, "mature": "3.2.0", "mature_at": "2026-11-06T10:00:00Z", "mature_url": "u-3.2.0"}, 7, now)
    assert ready["ripe"] == "ready" and ready["to"] == "3.2.0" and ready["to_url"] == "u-3.2.0" and ready["days"] == 30
    assert ready["later_version"] == "3.3.0" and ready["ready_on"] == "2026-12-11"
    assert adv.ripeness(row, 0, now)["ripe"] == "ready" and adv.ripeness(row, 2, now)["ripe"] == "ready"
    assert adv.ripeness({**row, "latest_at": ""}, 7, now)["ripe"] == "ready"        # sin fecha: no se espera
    assert adv.ripeness({**row, "state": "current"}, 7, now)["ripe"] == ""
    # Un plazo largo: como mucho MAX_BARS rayas, cada una de varios días
    long = adv.ripeness({**row, "latest_at": "2026-11-16T10:00:00Z"}, 30, now)
    assert long["maturity"] == {"of": adv.BARS_SHOWN, "full": 20 // 3}
    assert versions.settles_on("2026-12-04T23:30:00Z", 7) == "2026-12-11" and versions.settles_on("x", 7) == ""
    # El resultado guardado, con el plazo con el que se comprobó
    got = adv.with_ripeness({"min_days": 7, "rows": [row]}, now)
    assert got["rows"][0]["ripe"] == "wait" and "ripe" not in row and adv.with_ripeness(None) is None


def test_pending_libraries_mark_the_page_without_a_warning():
    """Sin vulnerabilidades pero con bibliotecas por actualizar (listas o esperando al plazo): un aviso informativo (no
    cuenta en el Resumen ni se notifica) con su punto en el menú de la zona (``mark``); con vulnerabilidades, el de
    siempre."""
    from types import SimpleNamespace

    from storageweb import clock
    ready = {"name": "flask", "ecosystem": "PyPI", "installed": "3.1.0", "state": "behind", "latest": "3.2.0",
             "latest_at": clock.iso_ago(days=30), "url": "", "vulns": []}
    waiting = {**ready, "name": "idna", "latest_at": clock.iso_ago(days=1)}
    state = {adv.RESULT_KEY: {"at": clock.now_iso(), "min_days": 7, "vuln_total": 0, "rows": [ready, waiting]}}
    [found] = adv._vulnerable_packages(SimpleNamespace(maint_state=state))
    assert found["tone"] == "info" and found["mark"] and found["page"] == "vulnerabilities"
    assert "1 biblioteca lista para actualizar" in found["title"]
    state[adv.RESULT_KEY]["rows"] = [waiting]                                   # solo esperando: también, con el día
    [found] = adv._vulnerable_packages(SimpleNamespace(maint_state=state))
    assert found["key"] == "waiting_to_update" and found["mark"] and "esperando" in found["title"]
    state[adv.RESULT_KEY]["rows"] = []                                          # nada por actualizar: nada
    assert adv._vulnerable_packages(SimpleNamespace(maint_state=state)) == []
    state[adv.RESULT_KEY].update(vuln_total=2, worst="high")
    [found] = adv._vulnerable_packages(SimpleNamespace(maint_state=state))
    assert found["tone"] == "bad" and not found["mark"]


def test_rows_by_state_as_the_page_shows_them():
    """Los grupos de la tabla (cada fila en uno: primero las vulnerables) y las cifras de la banda (las de versión
    nueva, listas y esperando cuentan también las vulnerables)."""
    from storageweb.core.advisories.vulns import by_state
    rows = [{"name": "a", "vulns": [{"id": "X"}], "state": "behind", "ripe": "ready"},
            {"name": "b", "vulns": [], "state": "behind", "ripe": "ready"},
            {"name": "c", "vulns": [], "state": "behind", "ripe": "wait"},
            {"name": "d", "vulns": [], "state": "unknown"},
            {"name": "e", "vulns": [], "state": "current"}]
    found = by_state(rows)
    assert [(key, [r["name"] for r in items]) for key, _label, items in found["groups"]] == [
        ("vulns", ["a"]), ("ready", ["b"]), ("wait", ["c"]), ("unknown", ["d"]), ("ok", ["e"])]
    assert found["counts"] == {"behind": 3, "ready": 2, "wait": 1, "unknown": 1, "vulnerable": 1}
