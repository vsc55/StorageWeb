"""Las marcas de lo modificado hace poco (``storage.recent_hours``): «Reciente» en el explorador y en Recientes, y
«Modificado después» en Recientes cuando alguien cambió el archivo tras usarlo la persona."""
from __future__ import annotations

import os
import re
import time

from tests.helpers import signed_in

DAY = 24 * 3600


def _marks(html: str) -> dict[str, str]:
    """Nombre → marca de cada fila (las filas sin marca no salen)."""
    out = {}
    for row in re.findall(r"<tr[^>]*>.*?</tr>|<li class=\"recent-row[^>]*>.*?</li>", html, re.S):
        mark = re.search(r'class="mark mark-(\w+)"', row)
        name = re.search(r'data-name="([^"]+)"', row) or re.search(r'<a href="[^"]*">([^<]+)</a>', row)
        if mark and name:
            out[name.group(1)] = mark.group(1)
    return out


def _age(path, seconds: float) -> None:
    then = time.time() - seconds
    os.utime(path, (then, then))


def test_the_browser_marks_files_modified_lately(make_app, home):
    app = make_app()
    client, _token = signed_in(app, "ana")
    home.mkdir(parents=True, exist_ok=True)
    (home / "nuevo.txt").write_text("hoy")
    (home / "viejo.txt").write_text("hace días")
    _age(home / "viejo.txt", 3 * DAY)
    (home / "Carpeta").mkdir()
    marks = _marks(client.get("/f/home/").get_data(as_text=True))
    assert marks == {"nuevo.txt": "recent"}                 # ni lo viejo ni las carpetas
    rows = client.get("/f/home/?fragment=rows").get_data(as_text=True)          # las filas que se cargan al bajar, igual
    assert _marks(rows) == {"nuevo.txt": "recent"}


def test_no_marks_when_off(make_app, home):
    app = make_app({"storage": {"recent_hours": 0}})
    client, _token = signed_in(app, "ana")
    home.mkdir(parents=True, exist_ok=True)
    (home / "nuevo.txt").write_text("hoy")
    assert _marks(client.get("/f/home/").get_data(as_text=True)) == {}


def test_recent_says_what_changed_after_you_used_it(make_app, home):
    app = make_app()
    client, _token = signed_in(app, "ana")
    home.mkdir(parents=True, exist_ok=True)
    for name in ("hoy.txt", "antiguo.txt", "cambiado.txt"):
        (home / name).write_text(name)
    _age(home / "antiguo.txt", 3 * DAY)
    _age(home / "cambiado.txt", 3 * DAY)
    for name in ("hoy.txt", "antiguo.txt", "cambiado.txt"):
        assert client.get(f"/download/home/{name}").status_code == 200       # queda en Recientes
    # Alguien lo cambia después de que ana lo descargara
    later = time.time() + 60
    os.utime(home / "cambiado.txt", (later, later))
    marks = _marks(client.get("/recent").get_data(as_text=True))
    assert marks == {"hoy.txt": "recent", "cambiado.txt": "changed"}
