"""Toda vista que recibe archivos se comprueba antes de recibirlos (web/receiving.py), y el sitio que se aparta."""
from __future__ import annotations

import ast
import re
from types import SimpleNamespace

import pytest

from storageweb.core.uploads import DISK_MARGIN, UploadError
from storageweb.web import receiving
from tests.unit.test_layers import SRC

READS = re.compile(r"request\.files\.getlist\(|request\.stream(?!\.read\(MAX_XML_BYTES)")
MB = 1024 * 1024


def test_whoever_reads_files_checks_before():
    """Cada función que lee archivos de la petición llama antes a ``before_body``."""
    found = []
    for path in (SRC / "web").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name == "receiving.py" or not READS.search(text):
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.FunctionDef):
                body = "\n".join(ast.unparse(line) for line in node.body)
                read = READS.search(body)
                if read:
                    found.append(node.name)
                    assert "before_body()" in body[:read.start()], f"{path.name}: {node.name} lee sin before_body()"
    assert sorted(found) == ["_upload_files", "public_upload", "put_chunk", "upload", "write_body"]


def test_every_view_that_receives_files_is_marked(app):
    marked = {name: sorted(view.takes_files) for name, view in app.view_functions.items() if hasattr(view, "takes_files")}
    assert marked == {"uploads.put_chunk": ["PUT"], "api_v1.uploads_chunk": ["PUT"], "api_v1.files": ["POST"], "files.upload": ["POST"],
                      "links.public_upload": ["POST"], "dav.root": ["PUT"], "dav.item": ["PUT"]}


@pytest.fixture
def held(tmp_path, monkeypatch):
    """100 MB que se pueden usar, y peticiones de hasta 80."""
    monkeypatch.setattr(receiving.shutil, "disk_usage", lambda _path: SimpleNamespace(free=100 * MB + DISK_MARGIN))
    return receiving.Receiving(tmp_path, 80 * MB)


def _ask(held, size, copies=1):
    check = held.check()
    held.accept(check, size, copies)
    return check


def _refused(held, size, copies=1) -> int:
    with pytest.raises(UploadError) as exc:
        _ask(held, size, copies)
    return exc.value.status


def test_the_space_is_shared_among_all(held):
    first = _ask(held, 70 * MB)
    assert _refused(held, 40 * MB) == 503            # cabría si no estuviera el otro
    assert _refused(held, 120 * MB) == 507           # no cabe de ninguna forma
    assert held.held() == 70 * MB                    # lo que se rechaza no aparta nada
    first.received = 60 * MB                         # lo que ya llegó se ve en el disco: no se cuenta dos veces
    _ask(held, 40 * MB)
    first.close()
    first.close()
    assert held.held() == 40 * MB


def test_a_form_takes_twice_its_size(held):
    assert _refused(held, 60 * MB, copies=2) == 507
    assert _ask(held, 40 * MB, copies=2).allowed == 40 * MB


def test_without_a_size_it_gets_half_of_what_is_left(held):
    assert _ask(held, None).allowed == 50 * MB
    assert _ask(held, None).allowed == 25 * MB
    held.max_bytes = 5 * MB
    assert _ask(held, None).allowed == 5 * MB
