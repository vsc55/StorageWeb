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
        {"uid": S("proyectos"), "address": "proyectos", "label": "Proyectos", "path": str(tmp_path / "proyectos"), "users": [PU("ana")]},
        {"uid": S("plantillas"), "address": "plantillas", "label": "Plantillas", "path": str(tmp_path / "plantillas"), "users": ["*"],
         "read_only": True},
        {"uid": S("obra"), "address": "obra", "label": "Obra 2025", "path": str(tmp_path / "no-esta"), "users": [PU("ana")]},
    ]}})


def test_the_list_has_its_band_filters_and_search(admin):
    client, _ = admin
    html = visible(client.get("/admin/access/shares?view=list").get_data(as_text=True))
    assert 'class="status-bar is-bad" id="shares-band"' in html
    assert "3 carpetas compartidas · 1 no existe en el servidor" in html and "Ver la que falla" in html
    assert "Con problemas · 1" in html and "Solo lectura · 1" in html and "Abiertas a todos · 1" in html
    assert "Casi llenas" not in html                                   # un filtro vacío no se enseña
    # A la izquierda están siempre todas, con «Todas» marcada, también con un filtro puesto
    only = visible(client.get("/admin/access/shares?view=list&state=problems").get_data(as_text=True))
    side = only.split('aria-label="Carpetas compartidas">')[1].split("</nav>")[0]
    assert side.count('class="tab is-sub"') == 3 and "is-sub is-active" not in side
    assert '<a class="tab is-active" href="/admin/access/shares?view=list" aria-current="page"' in side
    assert "3 carpetas" in side and f'href="/admin/access/shares/{S("proyectos")}"' in side
    assert "Obra 2025" in only and f'id="share-{S("proyectos")}"' not in only
    # El filtro se recuerda; la búsqueda mira también quién entra
    again = visible(client.get("/admin/access/shares?view=list").get_data(as_text=True))
    assert f'id="share-{S("proyectos")}"' not in again
    found = visible(client.get("/admin/access/shares?view=list&state=all&q=todos").get_data(as_text=True))
    assert f'id="share-{S("plantillas")}"' in found and f'id="share-{S("proyectos")}"' not in found
    none = visible(client.get("/admin/access/shares?view=list&q=zzz").get_data(as_text=True))
    assert "Ninguna carpeta coincide." in none


def test_the_record_has_the_list_tabs_and_what_happened(app, admin):
    client, _ = admin
    with app.app_context():
        audit.log(get_db(), "upload", "proyectos:/informe.pdf", username="ana")
        audit.log(get_db(), "integrity_mismatch", "proyectos:/plano.dwg", username="system")
        audit.log(get_db(), "favorite_added", "proyectos:/informe.pdf", username="ana")
        audit.log(get_db(), "integrity_downloaded", "proyectos:/informe.pdf", username="ana")
    html = visible(client.get(f"/admin/access/shares/{S('proyectos')}").get_data(as_text=True))
    side = html.split('aria-label="Carpetas compartidas">')[1].split("</nav>")[0]               # todas, a la izquierda
    assert f'href="/admin/access/shares/{S("obra")}"' in side
    assert '<a class="tab" href="/admin/access/shares?view=list"' in side
    opened = f'href="/admin/access/shares/{S("proyectos")}" aria-current="page"'
    assert f'<a class="tab is-sub is-active" {opened}' in side
    for key in ("summary", "who", "where", "settings", "history"):
        assert f'data-tab-key="{key}"' in html
    assert "<strong>ana</strong> subió <code>informe.pdf</code>" in html                # Lo que ha pasado
    assert "<code>plano.dwg</code> ya no coincide con su huella" in html and '<li class="is-bad">' in html
    assert "integrity_" not in html and "favorite_" not in html                        # ningún código, tampoco sin icono propio
    listed = visible(client.get("/admin/access/shares?view=list").get_data(as_text=True))
    assert "· ana</span>" in listed                                                    # de quién es lo último
    assert 'href="/f/proyectos/"' in html and f'href="/admin/access/shares/new?copy={S("proyectos")}"' in html
    assert 'form="share-delete-form"' in html
    # La que no existe: su pestaña Dónde está, en rojo
    missing = client.get(f"/admin/access/shares/{S('obra')}").get_data(as_text=True)
    assert 'data-tab-key="where" data-tab-state="bad"' in missing


def test_clone_proposes_another_address_and_label(admin):
    client, _ = admin
    html = client.get(f"/admin/access/shares/new?copy={S('proyectos')}").get_data(as_text=True)
    assert 'name="address" value="proyectos-copia"' in html and 'name="label" value="Proyectos (copia)"' in html
    assert f'name="entry_ref" value="{PU("ana")}"' in html                              # quién entra, también
    assert 'data-tab-key="summary"' not in html                                       # una nueva: sin Resumen
    assert ('<span class="tab is-sub is-active" aria-current="page">Nueva carpeta compartida'
            '<span class="tab-note">sin guardar todavía') in html


def test_searching_from_a_record_goes_to_the_list(admin):
    """El buscador de la izquierda busca en todas al pulsar Intro: en la Lista, aunque la última fuera la Matriz."""
    client, _ = admin
    client.get("/admin/access/shares/matrix")
    assert client.get("/admin/access/shares").status_code == 302
    client.get("/admin/access/shares/matrix")
    found = client.get("/admin/access/shares?q=obra")
    assert found.status_code == 200 and f'id="share-{S("obra")}"' in found.get_data(as_text=True)


def test_the_matrix_shows_the_state_of_each_folder(admin):
    client, _ = admin
    client.post("/admin/groups/new", data={"_csrf": admin[1], "label": "Equipo"})
    html = client.get("/admin/access/shares/matrix").get_data(as_text=True)
    assert 'id="shares-band"' in html and "no existe" in html
    assert 'data-matrix-filter' in html and 'data-matrix-only' in html


def test_a_new_folder_takes_its_address_from_the_label(app, admin, tmp_path):
    """Al crear una carpeta, su dirección sale del nombre visible si no se escribe (sin JavaScript, el servidor; con él,
    share-address.js la va rellenando con las ocupadas de data-taken); al editarla, el campo es obligatorio."""
    from storageweb.web.context import settings
    client, token = admin
    page = client.get("/admin/access/shares/new").get_data(as_text=True)
    assert 'data-address-from="label"' in page and 'data-taken="home,obra,plantillas,proyectos"' in page
    assert "share-address.js" in page and "/dav/…" in page                       # dónde quedará, también sin JS
    (tmp_path / "rrhh").mkdir()
    form = {"_csrf": token, "label": "Proyectos", "address": "", "path": str(tmp_path / "rrhh"), "location_uid": "",
            "add_kind": "all", "add_ref": "*", "add_access_level": "write"}
    assert client.post("/admin/access/shares/new", data=form).status_code == 302
    with app.app_context():
        made = [s["address"] for s in settings()["storage"]["shares"] if s["label"] == "Proyectos"]
    assert sorted(made) == ["proyectos", "proyectos-2"]                            # la de antes, y la nueva con -2
    record = client.get(f"/admin/access/shares/{S('proyectos')}").get_data(as_text=True)
    assert 'name="address" value="proyectos" required' in record and "data-address-from" not in record
