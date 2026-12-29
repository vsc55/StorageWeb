"""Las reservas de las cuotas (``core/quota.py``): mirar si cabe y apartar el sitio es un solo paso, y una medida no
borra lo que se apunta mientras se hace ni da por vacía una ubicación que no responde."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext

import pytest

from storageweb.core import quota, quota_ledger
from storageweb.core.backends import BackendError
from storageweb.core.backends.local import LocalBackend

from tests.servers import one_of_many

CFG = {"quotas": {"enforce": True}}
MB = quota.MB


@pytest.fixture(autouse=True, params=["en memoria", "en el archivo común"])
def _clean(request, tmp_path):
    """Con un proceso y como si fuera uno de varios: la cuenta tiene que salir igual."""
    quota.clear_cache()
    several = request.param == "en el archivo común"
    with one_of_many(str(tmp_path / "sw.db")) if several else nullcontext() as shared:
        yield
        quota.clear_cache()
        left = [row for table in ("quota_reservations", "quota_measures", "folder_usage")
                for row in shared.execute(f"SELECT * FROM {table}")] if several else []
        assert not left and not quota_ledger._folders, "una reserva o una medida se quedó sin devolver"
    quota.configure(60)


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "carpeta"
    folder.mkdir()
    return {"address": "c", "key": "c", "label": "C", "quota_key": f"test:{folder}", "quota_mb": 1,
            "backend": LocalBackend(folder, tmp_path / "staging")}


def _wait(root):
    deadline = time.monotonic() + 5
    while quota.measuring(root) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not quota.measuring(root)


def _slow(monkeypatch, root):
    """Una medida que se para cuando ya ha recorrido la carpeta: ``(ha llegado, que siga)``."""
    reached, go_on = threading.Event(), threading.Event()
    walk = quota._walk

    def paused(*args, **kwargs):
        found = walk(*args, **kwargs)
        reached.set()
        assert go_on.wait(5)
        return found
    monkeypatch.setattr(quota, "_walk", paused)
    return reached, go_on


def test_only_what_fits_is_reserved_at_once(root):
    """Dieciséis a la vez, de 300 KB, en 1 MB: entran tres."""
    everyone = threading.Barrier(16)

    def write(_n):
        everyone.wait()
        try:
            with quota.reserve(root, CFG, 300 * 1024):
                time.sleep(0.05)
        except quota.QuotaExceeded:
            return False
        return True
    with ThreadPoolExecutor(16) as pool:
        assert sum(pool.map(write, range(16))) == 3
    assert quota.usage(root)[0] == 3 * 300 * 1024


def test_a_failed_write_gives_its_place_back(root):
    with pytest.raises(OSError):
        with quota.reserve(root, CFG, 900 * 1024):
            with pytest.raises(quota.QuotaExceeded):
                quota.check(root, CFG, 300 * 1024)            # lo apartado ya cuenta
            raise OSError("disco lleno")
    assert quota.usage(root)[0] == 0
    quota.check(root, CFG, 900 * 1024)


def test_the_reservation_follows_the_real_size(root):
    """Sin ``Content-Length`` se sabe cuánto es al acabar: se ajusta, y si no cabe se devuelve lo de antes."""
    with quota.reserve(root, CFG, 0) as room:
        room.resize(400 * 1024, freed=100 * 1024)
        assert list(quota_ledger.look(quota._key(root)).held.values()) == [300 * 1024]
    assert quota.usage(root)[0] == 300 * 1024
    with pytest.raises(quota.QuotaExceeded):
        with quota.reserve(root, CFG, 1024) as room:
            room.resize(2 * MB)
    assert quota.usage(root)[0] == 300 * 1024


def test_what_does_not_grow_is_never_refused(root):
    """Por encima de la cuota (la bajaron): mover dentro o guardar algo más pequeño encima no ocupa más."""
    quota._store(root, 5 * MB, True)
    with quota.reserve(root, CFG, 0):
        pass
    with quota.reserve(root, CFG, 1024, freed=2048):
        pass
    assert quota.usage(root)[0] == 5 * MB - 1024
    with pytest.raises(quota.QuotaExceeded):
        quota.check(root, CFG, 1)


@pytest.mark.parametrize("measured_first", [True, False], ids=["lo ve la medida", "no lo ve"])
def test_a_measure_keeps_what_is_noted_meanwhile(root, monkeypatch, measured_first):
    folder = root["backend"].base
    quota.usage(root)
    reached, go_on = _slow(monkeypatch, root)
    if measured_first:
        (folder / "a.bin").write_bytes(b"x" * 5000)
    quota.invalidate(root)
    assert reached.wait(5)
    if not measured_first:
        (folder / "a.bin").write_bytes(b"x" * 5000)
    with quota.reserve(root, CFG, 5000):
        pass
    go_on.set()
    _wait(root)
    assert quota.usage(root) == (5000, True)


def test_a_change_in_doubt_while_measuring_measures_again(root, monkeypatch):
    """Borrar una carpeta mientras se mide: esa medida puede contarla todavía."""
    folder = root["backend"].base
    (folder / "a.bin").write_bytes(b"x" * 5000)
    quota.usage(root)
    reached, go_on = _slow(monkeypatch, root)
    quota.invalidate(root)
    assert reached.wait(5)
    (folder / "a.bin").unlink()
    quota.invalidate(root)
    go_on.set()
    _wait(root)
    assert quota.usage(root)[0] == 5000                      # la de antes, y se mide otra vez
    _wait(root)
    assert quota.usage(root) == (0, True)


def test_a_storage_that_does_not_answer_keeps_the_last_measure(root, monkeypatch):
    quota._store(root, 900 * 1024, True)
    calls = []

    def fail(*_args, **_kwargs):
        calls.append(1)
        raise BackendError("no responde")
    monkeypatch.setattr(root["backend"], "listdir", fail)
    for _ in range(3):
        quota.invalidate(root)
        _wait(root)
    assert quota.usage(root) == (900 * 1024, True)
    assert len(calls) == 1                                   # no se insiste hasta pasado RETRY_SECONDS
    with pytest.raises(quota.QuotaExceeded):
        quota.check(root, CFG, 300 * 1024)
    with pytest.raises(BackendError):
        quota.usage(root, refresh=True)                      # la tarea sí sabe que no se midió


def test_a_folder_never_measured_is_tried_when_someone_writes(root, monkeypatch):
    (root["backend"].base / "a.bin").write_bytes(b"x" * 900 * 1024)
    with monkeypatch.context() as down:
        down.setattr(root["backend"], "listdir", lambda *_a, **_k: (_ for _ in ()).throw(BackendError("no responde")))
        assert quota.usage(root) == (0, False)
        assert quota.peek(root) is None and quota.measured_at(root) is None
    with pytest.raises(quota.QuotaExceeded):
        quota.check(root, CFG, 300 * 1024)


def test_a_folder_inside_that_fails_leaves_the_measure_incomplete(root, monkeypatch):
    backend = root["backend"]
    for name in ("bien", "falla", "sin-permiso"):
        (backend.base / name).mkdir()
        (backend.base / name / "a.bin").write_bytes(b"x" * 1000)
    listdir, errors = backend.listdir, {"sin-permiso": PermissionError("no")}

    def some(rel, *args, **kwargs):
        if rel in errors:
            raise errors[rel]
        return listdir(rel, *args, **kwargs)
    monkeypatch.setattr(backend, "listdir", some)
    assert quota.usage(root) == (2000, True)                 # lo que no se puede leer nunca, como hasta ahora
    errors["falla"] = BackendError("se cortó")
    quota._store(root, 3000, True)
    assert quota.usage(root, refresh=True) == (3000, False)  # «al menos» lo que ya se sabía


def test_a_folder_not_created_yet_is_empty_but_a_lost_one_is_not(root):
    root["backend"].base.rmdir()
    assert quota.usage(root) == (0, True)
    quota._store(root, 5000, True)
    with pytest.raises(OSError):
        quota.usage(root, refresh=True)
    assert quota.usage(root)[0] == 5000


def test_few_threads_measure_many_folders(tmp_path, monkeypatch):
    go_on, most = threading.Event(), []
    walk = quota._walk

    def slow(*args, **kwargs):
        most.append(sum(t.name == "storageweb-quota" for t in threading.enumerate()))
        go_on.wait(5)
        return walk(*args, **kwargs)
    monkeypatch.setattr(quota, "_walk", slow)
    roots = []
    for n in range(20):
        (tmp_path / str(n)).mkdir()
        roots.append({"address": str(n), "quota_key": f"many:{n}", "quota_mb": 1,
                      "backend": LocalBackend(tmp_path / str(n), tmp_path / "staging")})
        quota._store(roots[-1], 1, True)
    quota.invalidate(*roots)
    go_on.set()
    for each in roots:
        _wait(each)
    assert len(most) == 20 and max(most) <= quota.BACKGROUND_WORKERS
    assert all(quota.usage(each) == (0, True) for each in roots)
