"""El historial de las comprobaciones de vulnerabilidades (core/advisories/history.py, pestaña Estado): lo que se guarda
de cada una, las cifras de arriba, los gráficos por día y lo que ha pasado entre una comprobación y la siguiente."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from storageweb.core import advisories
from storageweb.core.advisories import history as hist

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


def _iso(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat()


def _row(name, installed, state="current", latest="", latest_at="", vulns=(), **more):
    return {"name": name, "ecosystem": "PyPI", "installed": installed, "state": state, "latest": latest or installed,
            "latest_at": latest_at, "url": "", "vulns": list(vulns), **more}


def _check(days_ago, rows):
    return {"at": _iso(days_ago), "min_days": 7, "vulns_ok": True, "rows": rows}


def _record(conn, days_ago, rows, keep=365):
    hist.record(conn, _check(days_ago, rows), keep, now=NOW - timedelta(days=days_ago))


VULN = {"id": "GHSA-aaaa", "severity": "high"}


def test_record_status_and_events(db_conn):
    # Hace 20 días: flask con una 3.2.0 de hace 10 días (lista), pyspnego con una vulnerabilidad
    _record(db_conn, 20, [_row("flask", "3.1.0", "behind", "3.2.0", _iso(30)),
                          _row("pyspnego", "0.12.3", vulns=[VULN])])
    # Hace 17 días: la vulnerabilidad sigue; sale idna 3.21 (de hace 5 días: espera)
    _record(db_conn, 17, [_row("flask", "3.1.0", "behind", "3.2.0", _iso(30)),
                          _row("pyspnego", "0.12.3", vulns=[VULN]),
                          _row("idna", "3.20", "behind", "3.21", _iso(22))])
    # Hace 15 días: pyspnego actualizada (sin la vulnerabilidad), flask actualizada, idna ya lista
    _record(db_conn, 15, [_row("flask", "3.2.0"), _row("pyspnego", "0.12.4"),
                          _row("idna", "3.20", "behind", "3.21", _iso(22))])
    # Hoy: idna sigue lista; sale bcrypt 5.1.0 de hoy (espera)
    today = [_row("flask", "3.2.0"), _row("pyspnego", "0.12.4"),
             _row("idna", "3.20", "behind", "3.21", _iso(22)),
             _row("bcrypt", "5.0.0", "behind", "5.1.0", _iso(0))]
    _record(db_conn, 0, today)
    current = advisories.with_ripeness({"min_days": 7, "rows": today}, NOW)
    st = hist.status(db_conn, current, 30, now=NOW)
    f = st["figures"]
    assert (f["vulnerable"], f["ready"], f["waiting"]) == (0, 1, 1)
    assert f["clean_days"] == 15                                     # sin vulnerabilidades desde hace 15 días
    assert f["ready_days"] == 15                                     # idna, lista desde hace 15 días
    assert f["next_ready_day"]                                       # bcrypt, lista dentro de 7 días
    assert f["mean_update_days"] == 5.0 and f["updated_count"] == 2  # flask: lista desde hacía 5 días; pyspnego: nunca
    kinds = [(e["kind"], e["name"]) for e in st["events"]]
    assert ("published", "bcrypt") in kinds and ("ready", "idna") in kinds and ("published", "idna") in kinds
    assert ("vuln_fixed", "pyspnego") in kinds and ("updated", "flask") in kinds and ("updated", "pyspnego") in kinds
    fixed = next(e for e in st["events"] if e["kind"] == "vuln_fixed")
    assert fixed["days"] == 5 and fixed["group"] == "vulns"          # abierta 5 días (de hace 20 a hace 15)
    assert st["events"][0]["at"] >= st["events"][-1]["at"]           # lo más nuevo primero
    first = st["events"][-1]                                         # y, al final, desde dónde se cuenta
    assert first["kind"] == "first" and first["packages"] == 2 and first["vulnerable"] == 1 and first["group"] == ""
    # Una columna por día; sin comprobación ese día, lo de la anterior; antes de la primera, vacío
    assert len(st["series"]["days"]) == 30 and st["series"]["vulnerable"][-21] == 1 and st["series"]["vulnerable"][-22] is None
    assert st["series"]["vulnerable"][-19] == 1 and not st["series"]["checked"][-19]   # sin comprobar: lo de antes
    assert st["series"]["waiting"][-1] == 1 and st["checks"] == 4


def test_vulnerability_open_now_and_retention(db_conn):
    rows = [_row("pyspnego", "0.12.3", vulns=[VULN])]
    _record(db_conn, 400, rows)                    # fuera de lo que se guarda: se borra al apuntar otra
    _record(db_conn, 3, rows)
    _record(db_conn, 0, rows)
    assert len(hist.checks(db_conn, 3650, now=NOW)) == 2
    st = hist.status(db_conn, advisories.with_ripeness({"min_days": 7, "rows": rows}, NOW), 30, now=NOW)
    assert st["figures"]["vulnerable"] == 1 and st["figures"]["open_days"] == 3
    # Sin la base de vulnerabilidades no se apunta (diría «ninguna»); con 0 días, sin historial
    hist.record(db_conn, {**_check(0, rows), "vulns_ok": False}, 365, now=NOW)
    assert len(hist.checks(db_conn, 3650, now=NOW)) == 2
    hist.record(db_conn, _check(0, rows), 0, now=NOW)
    assert hist.checks(db_conn, 3650, now=NOW) == []
    assert hist.status(db_conn, None, 90, now=NOW)["empty"]


def test_added_and_removed_libraries(db_conn):
    _record(db_conn, 2, [_row("flask", "3.2.0"), _row("six", "1.17.0")])
    _record(db_conn, 1, [_row("flask", "3.2.0"), _row("pillow", "12.0.0")])
    kinds = {(e["kind"], e["name"]) for e in hist.events(hist.checks(db_conn, 30, now=NOW)) if e["kind"] != "first"}
    assert kinds == {("added", "pillow"), ("removed", "six")}
