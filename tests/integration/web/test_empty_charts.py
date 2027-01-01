"""Las gráficas sin nada que dibujar: en vez de quedarse en blanco, con la leyenda a cero, dicen que no hay datos (las
pestañas *Ahora*, *Resumen → Tendencias* y la actividad de un enlace); en cuanto hay algo, se dibujan."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.helpers import signed_in

TEMPLATES = Path(__file__).resolve().parents[3] / "src" / "storageweb" / "web" / "templates" / "admin" / "settings"

# Lo que dice la gráfica de cada página de ajustes, vacía
PAGES = {
    "apps": "No hubo operaciones en este periodo",
    "audit?summary=1": "No hay entradas en este periodo",
    "auth": "Nadie inició sesión en este periodo",
    "backups": "No se hizo ninguna copia en este periodo",
    "blocking": "Ningún intento fallido en este periodo",
    "files": "No se subió nada en este periodo",
    "finder": "La tarea no se ejecutó en este periodo",
    "integrity": "En este periodo no cambió nada fuera de StorageWeb",
    "links": "No pasó nada con los enlaces en este periodo",
    "monitoring": "Nadie las ha leído en este periodo",
    "notifications": "No se avisó de nada en este periodo",
    "preview": "No se abrió nada en este periodo",
    "sessions": "No se inició ninguna sesión ni se creó ningún token en este periodo",
    "trash": "No entró ni salió nada en este periodo",
    "vscode": "La extensión no hizo nada en este periodo",
}


@pytest.fixture
def admin(make_app):
    from storageweb.web.context import get_db
    app = make_app({"finder": {"engine": "index"}, "metrics": {"enabled": True}})
    client, _token = signed_in(app, "jefa", role="admin")
    with app.app_context():                       # la propia entrada también se cuenta
        get_db().execute("DELETE FROM audit_log")
        get_db().commit()
    return client


def _figure(client, page_key: str) -> str:
    return _chart(client.get(f"/admin/settings/{page_key}").get_data(as_text=True))


def _chart(page: str) -> str:
    start = page.index('<figure class="mini-chart chart-card')
    return page[start:page.index("</figure>", start)]


@pytest.mark.parametrize("page_key", PAGES)
def test_a_chart_with_nothing_says_so(admin, page_key):
    figure = _figure(admin, page_key)
    assert PAGES[page_key] in figure
    assert "chart-bars" not in figure and "chart-legend" not in figure and "mini-chart-axis" not in figure


def test_every_settings_page_with_a_chart_is_here():
    """Una página nueva con gráfica entra en ``PAGES``. Mantenimiento no: sin vueltas, su *Ahora* entero es el aviso."""
    pages = {p.parent.name for p in TEMPLATES.glob("*/_*.html") if 'chart-card' in p.read_text(encoding="utf-8")}
    assert pages - {"maintenance"} == {key.partition("?")[0] for key in PAGES}


def test_a_chart_with_something_is_drawn(admin):
    """Con un solo intento fallido vuelve la gráfica entera, aunque lo demás siga a cero."""
    from storageweb.web.context import get_db
    with admin.application.app_context():
        from storageweb.core import audit
        audit.log(get_db(), "login_failed", username="nadie", ip="203.0.113.9", detail="reason=password")
        get_db().commit()
    figure = _figure(admin, "auth")
    assert "chart-bars" in figure and "chart-legend" in figure and PAGES["auth"] not in figure


def test_trends_say_that_nothing_happened(admin):
    """*Tendencias*, en sus dos vistas: una frase en lugar de unos ejes sin nada."""
    one = admin.get("/admin/?view=trends&layout=one&measure=downloads").get_data(as_text=True)
    one = one[one.index('id="tr-chart"'):]
    assert "ov-chart-plot" not in one and "Nada en este periodo" in one[:one.index("</section>")]
    each = admin.get("/admin/?view=trends&layout=each").get_data(as_text=True)
    assert "chart-bars" not in each and "ov-day-bars" not in each
