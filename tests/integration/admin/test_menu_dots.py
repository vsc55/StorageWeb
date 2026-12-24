"""El punto de cada página en el menú de la zona sale de los avisos del Resumen: rojo (necesita atención) o ámbar (un
informativo con ``mark``), en su página y en las que enseñan lo mismo (``also``); y lo que lo pone se ve en la página."""
from __future__ import annotations

import re

from storageweb.core import blocking, maintenance
from storageweb.web.context import get_db, settings
from tests.helpers import S, signed_in


def _dots(html: str) -> dict[str, str]:
    """Cada enlace del menú de la zona con su punto: ``danger``, ``warn`` o ``""``."""
    start = html.index('class="zone-nav"')
    menu = html[start:html.index("</nav>", start)]
    out = {}
    for href, chunk in re.findall(r'<a class="zone-link[^"]*" href="([^"]+)"(.*?)</a></li>', menu, re.S):
        out[href] = "danger" if "dot-danger" in chunk else "warn" if "dot-warn" in chunk else ""
    return out


def test_a_fresh_install_marks_what_its_pages_show(make_app):
    app = make_app({})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    dots = _dots(client.get("/admin/settings/general").get_data(as_text=True))
    # El disco del servidor sin carpetas permitidas y la papelera que solo ven los administradores: ámbar
    assert dots["/admin/locations/"] == "warn" and dots["/admin/settings/trash"] == "warn"
    assert dots["/admin/settings/network"] == "warn"                       # sin dirección pública
    assert dots["/admin/settings/preview"] == ""                           # las miniaturas, con Pillow (dev)


def test_settings_that_turn_a_page_amber_mark_it(make_app):
    app = make_app({"security": {"password_reject_common": False, "ip_ban_enabled": False}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    zone = _dots(client.get("/admin/settings/passwords").get_data(as_text=True))       # la zona Seguridad
    assert zone["/admin/settings/passwords"] == "warn"                     # las comunes, sin comprobar
    assert zone["/admin/settings/blocking"] == "warn"                      # el bloqueo automático apagado


def test_a_missing_share_marks_every_page_that_shows_it(make_app, tmp_path):
    app = make_app({"storage": {"allowed_folders": [str(tmp_path)],
                                "shares": [{"uid": S("obra"), "address": "obra", "path": str(tmp_path / "no-esta"), "users": ["*"]}]}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    system = _dots(client.get("/admin/settings/general").get_data(as_text=True))
    access = _dots(client.get("/admin/settings/quotas").get_data(as_text=True))
    assert access["/admin/access/shares"] == "danger"                     # su página
    assert system["/admin/settings/files"] == "danger" and system["/admin/locations/"] == "danger"   # ``also``


def test_a_closed_service_marks_blocking_and_maintenance(make_app):
    app = make_app({})
    with app.app_context():
        blocking.close(get_db(), "webdav", by="root")
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    dots = _dots(client.get("/admin/settings/general").get_data(as_text=True))
    assert dots["/admin/settings/maintenance"] == "warn"


def test_a_task_to_review_marks_maintenance_and_its_tab(make_app):
    app = make_app({})
    with app.app_context():
        task = next(t for t in maintenance.tasks() if t.hours(settings()))
        maintenance.put_state(get_db(), maintenance.RESULTS_KEY, {task.name: {"error": "falló"}})
    client, _ = signed_in(app, "root", role="admin", csrf_url=None)
    html = client.get("/admin/settings/maintenance?tab=tasks").get_data(as_text=True)
    assert _dots(html)["/admin/settings/maintenance"] == "warn"
    assert 'data-tab-key="tasks"' in html and 'data-tab-state-text="1 tarea que revisar"' in html
