"""Los trabajos en segundo plano y las búsquedas cuando ya hay demasiados en marcha: esperan su turno, se ve que
esperan, se pueden cancelar y, si no caben ni esperando, se dice (core/workers.py, web/background.py)."""
from __future__ import annotations

import threading
import time

import pytest

from storageweb import workload
from storageweb.core import trash, workers
from storageweb.core.finder import engine, runs
from storageweb.settings.errors import ConfigError
from tests.helpers import api_token, basic_auth, signed_in


@pytest.fixture
def held(make_app, monkeypatch):
    """Los trabajos en su hilo, de uno en uno, y cada borrado espera a que se le deje seguir (``go``)."""
    app = make_app({"server": {"jobs_at_once": 1, "searches_at_once": 1},
                    "permissions": {"user": {"view_trash": True}}})
    app.config["SW_SYNC_JOBS"] = False
    go = threading.Event()
    real = trash.delete_item

    def slow(*args, **kwargs):
        assert go.wait(20)
        return real(*args, **kwargs)
    monkeypatch.setattr(trash, "delete_item", slow)
    yield app, go
    go.set()
    _until(lambda: not workers.JOBS.running and not workers.SEARCHES.running)
    workload.clear_cache()


def _until(done) -> None:
    deadline = time.monotonic() + 20
    while not done():
        assert time.monotonic() < deadline, "no llegó a pasar"
        time.sleep(0.01)


def _delete(app, tmp_path, name: str):
    """Una persona con un archivo, que pide borrarlo: su cliente, su token y la respuesta."""
    client, token = signed_in(app, name)
    (tmp_path / "data" / "homes" / name / "a.txt").write_text("a")
    answer = client.post("/jobs", json={"action": "delete", "address": "home", "items": ["a.txt"]},
                         headers={"X-CSRF-Token": token})
    return client, token, answer


def test_a_job_waits_for_its_turn(held, tmp_path):
    app, go = held
    ana, _token, first = _delete(app, tmp_path, "ana")
    luis, _token, second = _delete(app, tmp_path, "luis")
    assert first.status_code == second.status_code == 202
    _until(lambda: not ana.get(f"/jobs/{first.json['id']}").json["waiting"])
    waiting = luis.get(f"/jobs/{second.json['id']}").json
    assert (waiting["state"], waiting["waiting"], waiting["done"]) == ("running", True, 0)
    admin, _token = signed_in(app, "root", role="admin")
    page = admin.get("/admin/settings/maintenance?tab=background").get_data(as_text=True)
    assert "Esperando su turno" in page and "1 esperando" in page
    go.set()
    _until(lambda: luis.get(f"/jobs/{second.json['id']}").json["state"] == "done")
    done = luis.get(f"/jobs/{second.json['id']}").json
    assert not done["waiting"] and done["done"] == 1


def test_cancelling_one_that_waits(held, tmp_path):
    """Acaba en el momento, sin esperar a que le toque y sin haber tocado nada."""
    app, _go = held
    _delete(app, tmp_path, "ana")
    luis, token, second = _delete(app, tmp_path, "luis")
    luis.post(f"/jobs/{second.json['id']}/cancel", headers={"X-CSRF-Token": token})
    _until(lambda: luis.get(f"/jobs/{second.json['id']}").json["state"] == "cancelled")
    assert (tmp_path / "data" / "homes" / "luis" / "a.txt").exists() and workers.JOBS.running == 1


def test_when_not_even_waiting_fits(held, tmp_path, monkeypatch):
    app, _go = held
    monkeypatch.setattr(workers, "MAX_WAITING", 0)
    _delete(app, tmp_path, "ana")
    luis, _token, answer = _delete(app, tmp_path, "luis")
    assert answer.status_code == 503 and "inténtalo de nuevo" in answer.json["error"]
    assert luis.get("/jobs").json["jobs"] == [], "no queda como si estuviera en marcha"
    secret, program = api_token(app, "luis"), app.test_client()
    assert program.delete("/dav/home/a.txt", headers=basic_auth("luis", secret)).status_code == 204
    answer = program.post("/api/v1/trash/empty", json={}, headers={"Authorization": f"Bearer {secret}"})
    assert answer.status_code == 503
    assert workload.names() == ["delete"], "solo cuenta la de ana"


def test_closing_leaves_the_ones_that_wait(held, tmp_path):
    """Al parar el servidor, lo que esperaba no empieza."""
    app, go = held
    _delete(app, tmp_path, "ana")
    _delete(app, tmp_path, "luis")
    workload.close()
    go.set()
    _until(lambda: not workload.names())
    assert (tmp_path / "data" / "homes" / "luis" / "a.txt").exists()


def test_a_search_waits_for_its_turn(held, monkeypatch):
    app, go = held
    real = engine.search

    def slow(*args, **kwargs):
        assert go.wait(20)
        return real(*args, **kwargs)
    monkeypatch.setattr(engine, "search", slow)
    ana, ana_token = signed_in(app, "ana")
    luis, token = signed_in(app, "luis")
    first = ana.post("/search/runs", json={"q": "algo"}, headers={"X-CSRF-Token": ana_token})
    assert first.status_code == 201
    second = luis.post("/search/runs", json={"q": "algo"}, headers={"X-CSRF-Token": token})
    assert second.status_code == 201
    state = luis.get(f"/search/runs/{second.json['id']}").json
    assert (state["state"], state["waiting"]) == ("running", True)
    monkeypatch.setattr(workers, "MAX_WAITING", 1)
    third = luis.post("/search/runs", json={"q": "otra"}, headers={"X-CSRF-Token": token})
    assert third.status_code == 503 and len(runs._RUNS) == 2
    go.set()
    _until(lambda: luis.get(f"/search/runs/{second.json['id']}").json["state"] == "done")


def test_the_limits_come_from_the_settings(make_app):
    make_app({"server": {"jobs_at_once": 7, "searches_at_once": 2}})
    assert (workers.JOBS.at_once, workers.SEARCHES.at_once) == (7, 2)
    with pytest.raises(ConfigError, match="server.jobs_at_once"):
        make_app({"server": {"jobs_at_once": 0}})
