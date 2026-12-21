"""*Acceso → Carpetas compartidas* con el estilo nuevo: la banda, los filtros y la búsqueda de la Lista, la ficha de
una carpeta (la lista a la izquierda, las pestañas, «Lo que ha pasado», Clonar) y el estado de cada carpeta en la
cabecera de la Matriz."""
from __future__ import annotations

import pytest

from storageweb.core import audit
from storageweb.web.context import get_db
from tests.helpers import PU, S, visible


@pytest.fixture
def app(make_app, tmp_path):
    (tmp_path / "proyectos").mkdir()
    (tmp_path / "plantillas").mkdir()
    return make_app({"storage": {"shares": [
        {"uid": S("proyectos"), "name": "proyectos", "label": "Proyectos", "path": str(tmp_path / "proyectos"), "users": [PU("ana")]},
        {"uid": S("plantillas"), "name": "plantillas", "label": "Plantillas", "path": str(tmp_path / "plantillas"), "users": ["*"],
         "read_only": True},
        {"uid": S("obra"), "name": "obra", "label": "Obra 2025", "path": str(tmp_path / "no-esta"), "users": [PU("ana")]},
    ]}})


def test_the_list_has_its_band_filters_and_search(admin):
    client, _ = admin
    html = visible(client.get("/admin/access/folders?view=list").get_data(as_text=True))
    assert 'class="status-bar is-bad" id="shares-band"' in html
    assert "3 carpetas compartidas · 1 no existe en el servidor" in html and "Ver la que falla" in html
    assert "Con problemas · 1" in html and "Solo lectura · 1" in html and "Abiertas a todos · 1" in html
    assert "Casi llenas" not in html                                   # un filtro vacío no se enseña
    only = visible(client.get("/admin/access/folders?view=list&show=problems").get_data(as_text=True))
    assert "Obra 2025" in only and f'id="share-{S("proyectos")}"' not in only
    # El filtro se recuerda; la búsqueda mira también quién entra
    again = visible(client.get("/admin/access/folders?view=list").get_data(as_text=True))
    assert f'id="share-{S("proyectos")}"' not in again
    found = visible(client.get("/admin/access/folders?view=list&show=all&q=todos").get_data(as_text=True))
    assert f'id="share-{S("plantillas")}"' in found and f'id="share-{S("proyectos")}"' not in found
    none = visible(client.get("/admin/access/folders?view=list&q=zzz").get_data(as_text=True))
    assert "Ninguna carpeta coincide." in none


def test_the_record_has_the_list_tabs_and_what_happened(app, admin):
    client, _ = admin
    with app.app_context():
        audit.log(get_db(), "upload", "proyectos:/informe.pdf", username="ana")
    html = visible(client.get(f"/admin/access/folders/{S('proyectos')}").get_data(as_text=True))
    assert 'id="share-nav"' in html and f'href="/admin/access/folders/{S("obra")}"' in html     # todas, a la izquierda
    for key in ("summary", "who", "where", "settings", "story"):
        assert f'data-tab-key="{key}"' in html
    assert "informe.pdf" in html and "subió" in html                                  # Lo que ha pasado
    assert 'href="/f/proyectos/"' in html and f'href="/admin/access/folders/new?copy={S("proyectos")}"' in html
    assert 'form="share-delete-form"' in html
    # La que no existe: su pestaña Dónde está, en rojo
    missing = client.get(f"/admin/access/folders/{S('obra')}").get_data(as_text=True)
    assert 'data-tab-key="where" data-tab-state="err"' in missing


def test_clone_proposes_another_name_and_label(admin):
    client, _ = admin
    html = client.get(f"/admin/access/folders/new?copy={S('proyectos')}").get_data(as_text=True)
    assert 'name="name" value="proyectos-2"' in html and 'name="label" value="Proyectos (copia)"' in html
    assert f'name="entry_ref" value="{PU("ana")}"' in html                              # quién entra, también
    assert 'data-tab-key="summary"' not in html                                       # una nueva: sin Resumen


def test_the_matrix_shows_the_state_of_each_folder(admin):
    client, _ = admin
    client.post("/admin/groups/new", data={"_csrf": admin[1], "label": "Equipo"})
    html = client.get("/admin/groups/matrix").get_data(as_text=True)
    assert 'id="shares-band"' in html and "no existe" in html
    assert 'data-matrix-filter' in html and 'data-matrix-only' in html
