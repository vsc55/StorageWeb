"""Los archivos a medio recibir de un servidor que se cortó (``core/backends/leftovers.py``)."""
from __future__ import annotations

import os

import pytest

from storageweb.core.backends import leftovers
from storageweb.core.backends.local import LocalBackend
from storageweb.core.safe_paths import UPLOAD_TMP_PREFIX

OLD = 1_700_000_000


@pytest.fixture
def places(tmp_path, monkeypatch):
    """La zona de las subidas y una carpeta donde se ha preparado un archivo; el servidor se ha reiniciado después."""
    monkeypatch.setattr(leftovers, "_noted", set())
    staging, base = tmp_path / "uploads", tmp_path / "base"
    base.mkdir()
    left = LocalBackend(base, staging).staging_file("")
    monkeypatch.setattr(leftovers, "_noted", set())
    return staging, base, left


def _left(path, ts: float = OLD):
    path.write_bytes(b"medio")
    os.utime(path, (ts, ts))
    return path


def test_what_was_left_is_removed_and_nothing_else(places):
    staging, base, left = places
    _left(left)
    names = ("informe.part", f"{UPLOAD_TMP_PREFIX}notas.txt", f"{UPLOAD_TMP_PREFIX}corto.part")
    mine = [_left(base / name) for name in names]
    assert leftovers.clean(staging, set()) == 1
    assert not left.exists() and all(p.exists() for p in mine)
    assert (staging / leftovers.JOURNAL).read_text(encoding="utf-8") == "", "esa carpeta ya no hay que mirarla"


def test_an_upload_that_can_go_on_is_kept(places):
    staging, base, _unused = places
    upload = "0123456789abcdef0123456789abcdef"
    part = _left(base / f"{UPLOAD_TMP_PREFIX}{upload}.part")
    assert leftovers.clean(staging, {upload}) == 0 and part.exists()
    assert leftovers.clean(staging, set()) == 1, "se vuelve a mirar cuando ya no se puede seguir"


def test_what_is_being_received_is_kept(places):
    """Lo de hace un momento puede ser de este servidor o de otro que comparte la carpeta."""
    import time
    staging, _base, left = places
    _left(left, time.time())
    assert leftovers.clean(staging, set()) == 0 and left.exists()


def test_a_folder_is_noted_once(places):
    staging, base, _left_path = places
    backend = LocalBackend(base, staging)
    for _n in range(3):
        backend.staging_file("")
    lines = (staging / leftovers.JOURNAL).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2, "la del corte y la de ahora"


def test_a_broken_last_line_and_a_missing_folder(places, tmp_path):
    staging, base, left = places
    _left(left)
    with open(staging / leftovers.JOURNAL, "a", encoding="utf-8") as file:
        file.write(f'"{(tmp_path / "gone").as_posix()}"\n"D:/a med')
    assert leftovers.clean(staging, set()) == 1
    assert (staging / leftovers.JOURNAL).read_text(encoding="utf-8") == ""
