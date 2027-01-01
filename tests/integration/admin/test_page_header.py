"""La cabecera común de la administración (admin/_page.page_header): en todas las páginas de la navegación, con su icono,
su título y Ayuda; volver, siempre la flecha de la izquierda; Importar, uno para varios directorios; las franjas."""
from __future__ import annotations

import re

from flask import render_template_string

from storageweb.web import nav
from tests.helpers import PU, add_user, signed_in, visible

PAGES = [nav.OVERVIEW, *nav.PAGES.values()]


def _head(html: str) -> str:
    assert html.count("page-head-card") == 1, "una cabecera, y solo una"
    return html[html.index('<header class="page-head-card'):html.index("</header>")]


def test_every_admin_page_has_the_same_head(admin, app):
    """Todas con la misma aplicación (arrancar una por página tardaría más que mirarlas); el fallo dice cuál."""
    client, _ = admin
    for page in PAGES:
        with app.test_request_context():
            url, help_url = page.url(), nav.help_url(page.key)
        html = client.get(url, follow_redirects=True).get_data(as_text=True)
        head = _head(html)
        assert html.count("<h1") == 1 and "<h1>" in head, page.key
        assert f'<use href="#i-{nav.PAGE_ICONS[page.key]}">' in head, page.key
        assert f'href="{help_url}"' in head and "Ayuda</a>" in head, page.key
        assert ("Solo lectura" in head) == (page.kind == "info"), page.key
        assert "back-link" not in head, page.key                      # las del menú no cuelgan de otra


def test_a_page_under_another_goes_back_with_the_arrow(admin, app):
    client, _ = admin
    add_user(app, "ana")
    for url, back in ((f"/admin/users/{PU('ana')}/password", f"/admin/users/{PU('ana')}"),
                      ("/admin/settings/sessions/tokens/new", "/admin/settings/sessions?tab=tokens")):
        head = _head(client.get(url).get_data(as_text=True))
        link = re.search(r'<a class="back-link" href="([^"]+)"', head)
        assert link and link.group(1).rstrip("/") == back, url
        assert head.index("back-link") < head.index("<h1>") and "Volver</a>" not in head, url


NEW_PAGES = (("/admin/credentials/new", "Credenciales", "Nueva credencial"),
             ("/admin/locations/new", "Almacenamiento", "Nueva ubicación de almacenamiento"),
             ("/admin/users/new", "Usuarios", "Nuevo usuario"), ("/admin/groups/new", "Grupos", "Nuevo grupo"),
             ("/admin/access/roles/new", "Roles", "Nuevo rol"))


def test_what_is_new_is_created_next_to_the_list(admin):
    """Crear es como abrir una ficha: la cabecera de la página, la lista a la izquierda con lo nuevo marcado, y la
    cabecera de la ficha con su nombre; sin flecha, que no es otra página."""
    client, _ = admin
    for url, page_title, title in NEW_PAGES:
        html = client.get(url).get_data(as_text=True)
        assert f"<h1>{page_title}</h1>" in _head(html) and "back-link" not in _head(html), url
        entry = html.split('<span class="tab is-sub is-active" aria-current="page">')[1].split("</nav>")[0]
        assert entry.startswith(title) and "sin guardar todavía" in entry, url
        assert f'<h2 id="record-title">{title}</h2>' in html, url


def test_one_import_button_for_several_directories(app):
    def menu(*options):
        with app.test_request_context("/admin/users/list"):
            return render_template_string('{% import "admin/_panels.html" as panels with context %}{{ panels.import_menu(options) }}',
                                          options=list(options))
    assert not menu().strip()
    one = menu(("Oficina", "/uno"))
    assert "<details" not in one and "Importar de Oficina" in one and 'href="/uno"' in one
    two = menu(("Oficina", "/uno"), ("Entra ID", "/dos"))
    assert two.count("<details") == 1 and "Importar de" not in two
    assert 'href="/uno">Oficina</a>' in two and 'href="/dos">Entra ID</a>' in two


def test_sessions_say_how_many_there_are(admin, app):
    client, _ = admin

    def band():
        page = visible(client.get("/admin/settings/sessions").get_data(as_text=True))
        return page.split('id="sessions-band"')[1].split('class="js-tabs"')[0]
    alone = band()
    assert "1 sesión abierta" in alone and "1 de un administrador" in alone and "Cerrar todas menos la mía" not in alone
    signed_in(app, "ana")
    both = band()
    assert "2 sesiones abiertas" in both and "2 personas" in both and "Cerrar todas menos la mía" in both
