"""Uso de las cuotas (core/quota.py): se cuenta lo que escribe StorageWeb, se reconcilia en segundo plano con lo que
cambien otros (storage.quota_refresh_minutes), «medido hace X», y ubicaciones que no cuentan para la cuota."""
from __future__ import annotations

import json
import time

import pytest

from storageweb.core import backends, quota, quota_ledger, storage
from storageweb.core.backends.local import LocalBackend
from storageweb.i18n import set_locale
from storageweb.settings import load_config
from tests.fakes import FakeS3
from tests.helpers import S, L


S3 = {"uid": L("bucket"), "label": "bucket", "type": "s3", "bucket": "bucket", "prefix": "", "access_key": "AK", "secret_key": "S",
      "quota_exempt": True}


@pytest.fixture
def root(tmp_path):
    quota.clear_cache()
    folder = tmp_path / "carpeta"
    folder.mkdir()
    (folder / "a.bin").write_bytes(b"x" * 1000)
    yield {"address": "c", "key": "c", "label": "C", "quota_key": f"test:{folder}", "quota_mb": 1,
           "backend": LocalBackend(folder, tmp_path / "staging")}, folder
    quota.clear_cache()
    quota.configure(60)


def _wait(r, seconds=5.0):
    deadline = time.monotonic() + seconds
    while quota.measuring(r) and time.monotonic() < deadline:
        time.sleep(0.02)


def _age(r, seconds):
    """Hace como si la medida tuviera ``seconds`` segundos."""
    with quota_ledger.change(quota._key(r)) as folder:
        folder.usage.measured_mono -= seconds
        folder.usage.measured_at -= seconds


def test_counts_writes_and_reconciles_in_the_background(root):
    r, folder = root
    assert quota.usage(r) == (1000, True)                      # la primera vez, en el momento
    quota.record(r, 500)                                       # lo que escribe StorageWeb, al momento
    assert quota.usage(r) == (1500, True)
    (folder / "de-otro.bin").write_bytes(b"y" * 4000)          # otro programa escribe directamente
    assert quota.usage(r)[0] == 1500                           # todavía no: no se recorre en la petición
    _age(r, 3601)                                              # más vieja que storage.quota_refresh_minutes (60)
    assert quota.usage(r)[0] == 1500                           # se devuelve la que hay y se mide en segundo plano
    _wait(r)
    assert quota.usage(r) == (5000, True)


def test_invalidate_keeps_the_value_until_measured(root):
    r, folder = root
    quota.usage(r)
    (folder / "a.bin").unlink()                                # p. ej. al borrar una carpeta: no se sabe cuánto
    quota.invalidate(r)
    _wait(r)
    assert quota.usage(r) == (0, True)
    quota.configure(1)                                         # cada minuto
    _age(r, 61)
    (folder / "b.bin").write_bytes(b"z" * 10)
    quota.usage(r)
    _wait(r)
    assert quota.usage(r)[0] == 10


def test_status_says_when_it_was_measured(root):
    r, _folder = root
    set_locale("es")
    quota.usage(r)
    _age(r, 300)
    status = quota.status(r)
    assert status["measured_text"] == "hace 5 minutos" and status["measured_at"]
    _wait(r)


def test_locations_that_do_not_count(tmp_path, monkeypatch):
    monkeypatch.setitem(backends.CLIENT_FACTORIES, "s3", lambda loc: FakeS3())
    backends.clear_cache()
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"storage": {"locations": [S3, {**S3, "uid": L("otro"), "label": "otro", "quota_exempt": False}]}}),
                    encoding="utf-8")
    cfg = load_config(path)
    assert [loc["quota_exempt"] for loc in cfg["storage"]["locations"]] == [True, False]
    assert storage.make_root(cfg, "s", "S", S3["uid"], "x", quota_mb=50, key="s")["quota_mb"] == 0
    assert storage.make_root(cfg, "s", "S", L("otro"), "x", quota_mb=50, key="s")["quota_mb"] == 50
    backends.clear_cache()


def test_the_refresh_follows_the_task(tmp_path):
    """Cuándo una medida es vieja: cada cuánto va la tarea «Uso de las cuotas» (de serie, cada hora); en «Nunca»,
    una hora (se sigue volviendo a medir al pedirla)."""
    path = tmp_path / "config.json"
    for schedule, minutes in (({}, 60), ({"quota_measure": 30}, 30), ({"quota_measure": 0}, 60)):
        path.write_text(json.dumps({"maintenance": {"schedule": schedule}}), encoding="utf-8")
        assert quota.refresh_minutes(load_config(path)) == minutes


def test_the_task_measures_every_folder_with_a_quota(make_app, tmp_path):
    """La tarea mide las carpetas con cuota (la compartida que la tiene y la personal de quien tiene cuota), las que
    llevan más sin medirse primero, y cuenta las que están cerca o por encima."""
    from storageweb.core import maintenance
    from storageweb.web.context import get_db, settings
    from tests.helpers import add_user
    shared = tmp_path / "equipo"
    shared.mkdir()
    (shared / "a.bin").write_bytes(b"x" * (2 * 1024 * 1024))          # 2 MB de una cuota de 1: por encima
    app = make_app({"storage": {"shares": [
        {"uid": S("equipo"), "address": "equipo", "label": "Equipo", "path": str(shared), "users": ["*"], "groups": [], "quota_mb": 1},
        {"uid": S("libre"), "address": "libre", "label": "Libre", "path": str(tmp_path / "libre"), "users": ["*"], "groups": []}]}, "quotas": {"home_quota_mb": 0}})
    ana = add_user(app, "ana")
    add_user(app, "luis")                                               # sin cuota: no se mide
    quota.clear_cache()
    with app.test_request_context():
        from storageweb.db.repositories import users
        users.update(get_db(), ana, home_quota_mb=5)
        names = sorted(str(r["label"]) for r in quota.quota_roots(get_db(), settings()))
        assert names == ["Equipo", "ana"]
        run = maintenance.run_task(get_db(), settings(), maintenance.find_task("quota_measure"))
    figures = {f["key"]: f["value"] for f in run.figures}
    assert figures["measured"] == 2 and figures["pending"] == 0 and figures["over"] == 1
    assert quota.peek({"quota_key": f":{shared}"}) is not None                  # medida y guardada para la web



def test_quota_warning_threshold(monkeypatch):
    monkeypatch.setattr(quota, "usage", lambda root, **kw: (80 * quota.MB, True))
    root = {"quota_mb": 100, "quota_key": "x"}
    try:
        quota.configure(60, 90)
        assert quota.status(root)["tone"] == "ok"
        quota.configure(60, 75)
        assert quota.status(root)["tone"] == "warn"
    finally:
        quota.configure(60, quota.WARN_PERCENT)
