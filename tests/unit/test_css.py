"""Las hojas de estilo: cada una de static/css/ está enlazada en base.html (ninguna se queda sin cargar ni se enlaza una
que no existe), y las de administración (css/admin/) van todas y en su orden: a igual especificidad gana la regla de
después, así que el orden es parte del diseño."""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "storageweb" / "web"
CSS = WEB / "static" / "css"
NOT_LINKED = {"debug.css"}          # la carga debug.js, solo en desarrollo


def _linked() -> list[str]:
    html = (WEB / "templates" / "base.html").read_text(encoding="utf-8")
    return re.findall(r"filename='css/([^']+\.css)'", html)


def test_every_stylesheet_is_linked_and_exists():
    linked = _linked()
    files = sorted(p.relative_to(CSS).as_posix() for p in CSS.rglob("*.css")
                   if p.name not in NOT_LINKED and "vendor" not in p.parts)
    assert sorted(linked) == files
    assert len(linked) == len(set(linked)), "una hoja enlazada dos veces"


def test_admin_stylesheets_in_their_order_after_the_others():
    linked = _linked()
    admin = [name for name in linked if name.startswith("admin/")]
    assert admin == sorted(admin), "las de css/admin/, por su número"
    assert linked[:3] == ["base.css", "layout.css", "files.css"] and linked[3:] == admin
    numbers = [int(Path(name).name.split("-")[0]) for name in admin]
    assert numbers == list(range(1, len(admin) + 1)), "numeradas seguidas, sin huecos ni repetidas"
