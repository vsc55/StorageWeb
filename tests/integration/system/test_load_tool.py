"""La prueba de carga (``tools/load.py``): arranca su servidor, mide y no deja nada detrás. Aquí se mira que va, no
las cifras: con otras pruebas en marcha no dicen nada."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def run(*args: str, temp: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "TMP": str(temp), "TEMP": str(temp), "TMPDIR": str(temp), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(ROOT / "tools" / "load.py"), *args], capture_output=True, text=True,
                          encoding="utf-8", env=env, timeout=240)


def test_every_operation_is_measured_without_errors(tmp_path):
    temp, report = tmp_path / "temp", tmp_path / "report.json"
    temp.mkdir()
    wanted = ["login", "explorer", "api", "propfind", "folder", "head", "get", "put", "copy", "move", "mixed", "slow"]
    done = run("--scenarios", ",".join(wanted), "--clients", "2", "--seconds", "0.5", "--entries", "20",
               "--large-mb", "2", "--slow", "3", "--json", str(report), temp=temp)
    assert done.returncode == 0, done.stderr
    found = json.loads(report.read_text(encoding="utf-8"))
    assert found["environment"]["threads"] == 8 and found["environment"]["python"]
    assert [row["scenario"] for row in found["results"]] == wanted
    for row in found["results"]:
        assert row["operations"] > 0 and not row["errors"] and not row["timeouts"], row
        assert row["p50_ms"] <= row["p95_ms"] <= row["p99_ms"] and row["memory_peak_mb"] > 0, row
    assert not list(temp.iterdir())            # ni el servidor, ni sus datos


def test_a_day_at_the_office(tmp_path):
    """Cada uno a lo suyo y con el mantenimiento en marcha: sale una fila por cosa que se hace."""
    temp, report = tmp_path / "temp", tmp_path / "report.json"
    temp.mkdir()
    done = run("--scenarios", "office", "--clients", "8", "--seconds", "2", "--large-mb", "1", "--processes", "2",
               "--json", str(report), temp=temp)
    assert done.returncode == 0 and "mantenimiento" not in done.stderr, done.stderr
    rows = json.loads(report.read_text(encoding="utf-8"))["results"]
    assert {"office: get-calm", "office: put-large", "office: tree"} <= {row["scenario"] for row in rows}
    assert all(not row["errors"] and not row["timeouts"] for row in rows), rows
    assert sum(row["operations"] for row in rows) > 0 and not list(temp.iterdir())


def test_an_installed_server_needs_a_user_and_a_token(tmp_path):
    done = run("--url", "http://127.0.0.1:9", temp=tmp_path)
    assert done.returncode == 2 and "LOAD_TOKEN" in done.stderr
