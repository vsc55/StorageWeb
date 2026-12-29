"""Lo que se confirma está en el disco (``durability``, ADR 0027): los archivos que se guardan y la base de datos."""
from __future__ import annotations

import os

import pytest

from storageweb import fsutil
from storageweb.core.backends.local import LocalBackend
from storageweb.db import connect
from storageweb.settings import ConfigError, load_config


@pytest.fixture
def synced(monkeypatch):
    """Los nombres de lo que se pide llevar al disco, en orden."""
    found: list[str] = []
    real = fsutil.os.fsync
    monkeypatch.setattr(fsutil.os, "fsync", lambda fd: (found.append("disk"), real(fd)))
    monkeypatch.setattr(fsutil, "_durable", True)
    return found


def test_a_file_is_on_the_disk_before_its_name(tmp_path, synced, monkeypatch):
    backend = LocalBackend(tmp_path / "base", tmp_path / "uploads")
    backend.ensure_root()
    replace = os.replace
    monkeypatch.setattr(os, "replace", lambda *a: (synced.append("name"), replace(*a)))
    staging = backend.staging_file("")
    staging.write_bytes(b"x")
    backend.save(staging, "a.txt")
    assert synced[:2] == ["disk", "name"]
    if os.name != "nt":
        assert synced[2:] == ["disk"], "la carpeta también"


def test_atomic_write_and_keys_are_on_the_disk(tmp_path, synced):
    fsutil.atomic_write(tmp_path / "a.json", "{}")
    assert synced
    synced.clear()
    fsutil.write_private(tmp_path / "key", "secreta")
    assert synced


def test_normal_does_not_wait(tmp_path, synced):
    fsutil.configure("normal")
    fsutil.atomic_write(tmp_path / "a.json", "{}")
    assert synced == [] and (tmp_path / "a.json").read_text() == "{}"
    with connect(str(tmp_path / "a.db")) as conn:
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1
    conn.close()
    fsutil.configure("full")
    with connect(str(tmp_path / "a.db")) as conn:
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2
    conn.close()


def test_the_setting(write_config):
    assert load_config(str(write_config()))["durability"] == "full"
    assert load_config(str(write_config({"durability": "normal"})))["durability"] == "normal"
    with pytest.raises(ConfigError, match="durability"):
        load_config(str(write_config({"durability": "a veces"})))
