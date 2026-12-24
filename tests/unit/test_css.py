"""Las hojas de estilo: cada una de static/css/ está enlazada en base.html (ninguna se queda sin cargar ni se enlaza una
que no existe), y las de archivos (css/files/) y administración (css/admin/) van todas y en su orden: a igual especificidad gana la regla de
después, así que el orden es parte del diseño."""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "storageweb" / "web"
CSS = WEB / "static" / "css"
NOT_LINKED = {"debug.css"}          # la carga debug.js, solo en desarrollo (su dirección va en data-css-url de su <script>)


def _linked() -> list[str]:
    html = (WEB / "templates" / "base.html").read_text(encoding="utf-8")
    return [name for name in re.findall(r"filename='css/([^']+\.css)'", html) if name not in NOT_LINKED]


def test_every_stylesheet_is_linked_and_exists():
    linked = _linked()
    files = sorted(p.relative_to(CSS).as_posix() for p in CSS.rglob("*.css")
                   if p.name not in NOT_LINKED and "vendor" not in p.parts)
    assert sorted(linked) == files
    assert len(linked) == len(set(linked)), "una hoja enlazada dos veces"


def test_stylesheets_in_their_order():
    """base y layout; luego las de archivos (css/files/) y las de administración (css/admin/), cada carpeta por su
    número, seguidas y sin huecos: a igual especificidad gana la regla de después."""
    linked = _linked()
    files = [name for name in linked if name.startswith("files/")]
    admin = [name for name in linked if name.startswith("admin/")]
    assert linked == ["base.css", "layout.css", *files, *admin]
    for group, where in ((files, "css/files/"), (admin, "css/admin/")):
        assert group == sorted(group), f"las de {where}, por su número"
        numbers = [int(Path(name).name.split("-")[0]) for name in group]
        assert numbers == list(range(1, len(group) + 1)), f"{where}: numeradas seguidas, sin huecos ni repetidas"
