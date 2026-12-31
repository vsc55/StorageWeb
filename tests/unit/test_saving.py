"""Guardar con otros guardando a la vez (``Backend.save``, ``save_new``, ``claim``): nada se pisa ni se pierde. El cruce
se fuerza en un punto concreto, sin depender de quién llegue antes."""
from __future__ import annotations

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path

import pytest

from storageweb.core import backends, claims, uploads
from storageweb.core.backends import base
from storageweb.core.backends.local import LocalBackend
from storageweb.core.backends.smb import SMBBackend

from tests.fakes import FakeSMB
from tests.servers import one_of_many

SRC = Path(__file__).resolve().parents[2] / "src" / "storageweb"


@pytest.fixture(params=["local", "smb"])
def backend(request, tmp_path):
    staging = tmp_path / "staging"
    if request.param == "smb":
        (tmp_path / "smb" / "nas" / "files").mkdir(parents=True)
        return SMBBackend(FakeSMB(tmp_path / "smb"), "nas", "files", "", staging)
    (tmp_path / "files").mkdir()
    return LocalBackend(tmp_path / "files", staging)


@pytest.fixture(autouse=True, params=["en memoria", "en el archivo común"])
def nothing_stays_claimed(request, tmp_path):
    """Con un proceso y como si fuera uno de varios."""
    several = request.param == "en el archivo común"
    with one_of_many(str(tmp_path / "sw.db")) if several else nullcontext() as shared:
        yield
        assert claims._held == {}
        assert not several or not shared.execute("SELECT * FROM claims").fetchall()


def _staged(backend, text: str) -> Path:
    path = backend.staging_file("")
    path.write_text(text)
    return path


def _read(backend, rel: str) -> str:
    return backends.read_at(backend, rel).decode()


def _together(count: int, action) -> list:
    """Lo que devuelve (o lanza) ``action(i)`` en ``count`` hilos que salen a la vez."""
    gate = threading.Barrier(count)

    def run(i):
        gate.wait()
        try:
            return action(i)
        except Exception as exc:  # noqa: BLE001 (se mira qué ha pasado)
            return exc
    with ThreadPoolExecutor(count) as pool:
        return list(pool.map(run, range(count)))


def test_the_same_name_at_once_keeps_every_file(backend):
    staged = [_staged(backend, f"de {i}") for i in range(40)]
    found = _together(40, lambda i: backend.save_new(staged[i], "", "informe.pdf"))
    assert len(set(found)) == 40 and "informe.pdf" in found
    assert [_read(backend, rel) for rel in found] == [f"de {i}" for i in range(40)]


def test_of_two_that_know_the_same_version_only_one_is_saved(backend):
    backend.save_new(_staged(backend, "original"), "", "a.txt")
    seen = backend.stat("a.txt")

    def unchanged(current):
        if (current.size, current.mtime) != (seen.size, seen.mtime):
            raise ValueError("cambió")
    staged = [_staged(backend, f"versión número {i}") for i in range(8)]
    found = _together(8, lambda i: backend.save(staged[i], "a.txt", check=unchanged))
    winner = [i for i, result in enumerate(found) if isinstance(result, backends.Saved)]
    assert len(winner) == 1 and sum(isinstance(r, ValueError) for r in found) == 7
    assert _read(backend, "a.txt") == f"versión número {winner[0]}"
    assert found[winner[0]].before == seen and found[winner[0]].after == backend.stat("a.txt")


def test_who_waits_too_long_is_told_so(backend, monkeypatch):
    monkeypatch.setattr(base, "CLAIM_SECONDS", .05)
    staged = _staged(backend, "nuevo")
    with backend.claim("a.txt"):
        with ThreadPoolExecutor(1) as pool:
            with pytest.raises(backends.BusyError) as error:
                pool.submit(backend.save, staged, "a.txt").result()
            assert error.value.status == 503 and backend.stat("a.txt") is None
            assert pool.submit(backend.save_new, staged, "", "a.txt").result() == "a (1).txt"   # otro: no espera


def test_a_file_is_the_same_from_two_folders(tmp_path):
    (tmp_path / "all" / "team").mkdir(parents=True)
    whole, inside = LocalBackend(tmp_path / "all", tmp_path), LocalBackend(tmp_path / "all" / "team", tmp_path)
    assert whole.place_key("team/a.txt") == inside.place_key("a.txt") != inside.place_key("b.txt")
    smb = FakeSMB(tmp_path)
    whole, inside = SMBBackend(smb, "nas", "files", "", tmp_path), SMBBackend(smb, "nas", "files", "team", tmp_path)
    assert whole.place_key("Team/a.txt") == inside.place_key("A.txt")


def test_two_files_moved_to_the_same_place(backend):
    """En Linux, renombrar encima de otro lo sustituye: el que llega segundo tiene que verlo ocupado."""
    for i in range(6):
        backend.save_new(_staged(backend, f"de {i}"), "", f"{i}.txt")
    found = _together(6, lambda i: backend.move(f"{i}.txt", "final.txt"))
    assert found.count("final.txt") == 1 and sum(isinstance(r, FileExistsError) for r in found) == 5
    assert len(backend.listdir("")) == 6


def test_a_copy_never_replaces(backend, monkeypatch):
    backend.save_new(_staged(backend, "origen"), "", "a.txt")

    def meanwhile(_backend, _rel, path):
        path.write_text("origen")
        backend.save_new(_staged(backend, "de otro"), "", "b.txt")
    monkeypatch.setattr(base, "download_to", meanwhile)
    with pytest.raises(FileExistsError):
        backends.copy_between(backend, "a.txt", backend, "b.txt")
    assert _read(backend, "b.txt") == "de otro"


def test_the_same_chunk_twice_is_added_once(tmp_path):
    part = uploads.part_path(tmp_path, "x")
    part.touch()

    class Slow(io.BytesIO):
        def read(self, size=-1):
            both.wait(timeout=.3) if not both.broken else None
            return super().read(size)
    both = threading.Barrier(2)

    def add(_i):
        try:
            return uploads.append(part, Slow(b"12345"), 0, 10)
        except threading.BrokenBarrierError:      # la otra espera su turno: es lo que se quiere
            return uploads.append(part, io.BytesIO(b"12345"), 0, 10)
    found = _together(2, add)
    refused = [r for r in found if isinstance(r, uploads.UploadError)]
    assert found.count(5) == 1 and len(refused) == 1
    assert refused[0].status == 409 and refused[0].extra == {"received": 5}
    assert part.read_bytes() == b"12345"


def test_an_upload_is_finished_once(backend, tmp_path):
    part = uploads.part_path(backend.staging_dir(""), "x")
    part.write_text("todo")
    found = _together(6, lambda _i: uploads.finalize(part, backend, "", "a.txt", 4))
    assert found.count("a.txt") == 1 and sum(getattr(r, "status", 0) == 404 for r in found) == 5
    assert [e.name for e in backend.listdir("")] == ["a.txt"]


def test_every_file_is_saved_through_the_backend():
    """``store`` no mira nada: fuera de ``core/backends/`` se guarda con ``save`` o ``save_new``."""
    wrong = [path.relative_to(SRC).as_posix() for path in SRC.rglob("*.py")
             if ".store(" in path.read_text(encoding="utf-8") and path.parent.name != "backends"]
    assert not wrong, f"Guardan sin reservar la ruta: {wrong}"
