# Añadir una función

De la tabla a la pantalla: qué se escribe, en qué archivo y qué prueba avisa si falta algo. Es para quien añade una página con sus datos, su formulario y su lista. Los cambios más pequeños (un ajuste, una tarea, un aviso, un comando…) tienen su receta en [Extender StorageWeb](extender.md).

El ejemplo es *Comunicados*, una página de la administración donde se escriben mensajes para todos. **No existe en StorageWeb**: se hizo entero en una copia del proyecto, con sus pruebas, para comprobar los pasos. Lo más parecido que hay de verdad son los roles: `core/roles.py`, `web/views/roles.py` y `web/templates/admin/roles/`.

Antes de empezar, lee las [Normas de código](CODING_STANDARDS.md) y, para lo que se ve, el [Sistema de diseño](DESIGN_SYSTEM.md). Aquí no se repiten.

## Qué se escribe y qué prueba avisa

Las rutas del código son dentro de `src/storageweb/`.

| Pieza | Dónde | Si falta, falla |
|---|---|---|
| La tabla | `db/migrations/NNN_descripcion.sql` | — |
| Qué es cada columna | `db/dictionary.py` | `test_dictionary.py` |
| Las consultas | `db/repositories/<tema>.py` | — |
| Quién y cuándo en cada escritura | El repositorio | `test_authorship.py` |
| Las reglas | `core/<tema>.py` | — |
| La puerta al repositorio | `DOORS` en `tests/unit/test_data_doors.py` | `test_data_doors.py` |
| La vista | `web/views/<tema>.py`, registrada en `web/__init__.py` | Todas las páginas de la administración |
| La página en el menú | `web/nav.py` (`ZONES`) | `test_docs.py`, si su ayuda ya está |
| Su icono | `web/nav.py` (`PAGE_ICONS`) | `test_page_header.py` |
| Su página de ayuda | `web/nav.py` (`HELP`) | `test_docs.py` |
| Las plantillas | `web/templates/admin/<tema>/` | — |
| La frase de cada acción | `core/audit/sentences.py` | `test_audit_sentences.py` |
| La fila de cada acción | `docs/referencia/auditoria.md` | `test_docs.py` |
| El nombre de cada clave del detalle, y su fila | `core/audit/detail_labels.py` y `docs/referencia/auditoria.md` | `test_audit_detail_labels.py` |
| El nombre de cada código del detalle | `core/audit/value_labels.py` | `test_audit_value_labels.py` |
| Los textos traducidos | `locale/es/…/messages.po` | `test_i18n.py` |
| La documentación | `docs/administracion/<zona>/` y `mkdocs.yml` | `test_docs.py` |
| Lo que se genera | `python tools/gen_docs.py` | `test_docs.py` |

Donde pone «—» no hay ninguna prueba que lo eche en falta: lo tiene que notar la tuya.

## 1. La tabla y su repositorio

La migración, con las columnas de quién y cuándo ([Añadir una migración](extender.md#anadir-una-migracion-de-base-de-datos) explica las reglas):

```sql
-- db/migrations/006_announcements.sql
CREATE TABLE announcements (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    label         TEXT NOT NULL,
    text          TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
```

El repositorio son funciones sueltas que reciben la conexión. Pone el `uid`, guarda `NULL` cuando no hay texto y no decide nada:

```python
# db/repositories/announcements.py
from ... import uids
from ..connection import created, updated_sql


def create(conn: Connection, label: str, text: str, enabled: bool) -> str:
    uid = uids.new()
    conn.execute("INSERT INTO announcements (uid, label, text, enabled, created_by, created_by_id) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (uid, label, text or None, int(enabled), *created().values()))
    conn.commit()
    return uid


def update(conn: Connection, uid: str, label: str, text: str, enabled: bool) -> None:
    stamp, values = updated_sql()
    conn.execute(f"UPDATE announcements SET label = ?, text = ?, enabled = ?, {stamp} WHERE uid = ?",
                 (label, text or None, int(enabled), *values, uid))
    conn.commit()
```

`created()` y `updated_sql()` saben quién hace la petición: no hay que pasarles a nadie.

## 2. Las reglas

El módulo de `core` es la única puerta al repositorio. Valida, decide y lanza un error que una persona entiende. No sabe nada de la web.

```python
# core/announcements.py
from ..db.repositories import announcements as repo
from ..i18n import _
from ..settings.errors import UserError
from ..text import fold

MAX_LABEL_CHARS = 80


class AnnouncementError(UserError):
    """Un comunicado que no se puede guardar."""


def listing(conn: Connection, query: str = "") -> list:
    """Los comunicados, el más nuevo primero; con ``query``, los que la llevan (sin mayúsculas ni tildes)."""
    wanted = fold(query)
    return [r for r in repo.list_all(conn) if wanted in fold(f"{r['label']} {r['text'] or ''}")]


def _clean(label: str, text: str) -> tuple[str, str]:
    label, text = " ".join(label.split()), text.strip()
    if not label:
        raise AnnouncementError(_("Write a title."), "label")
    …
    return label, text


def create(conn: Connection, label: str, text: str = "", enabled: bool = True) -> str:
    """Crea un comunicado y devuelve su uid; :class:`AnnouncementError` si algo no vale."""
    return repo.create(conn, *_clean(label, text), enabled)
```

El segundo argumento del error (`"label"`) es el **nombre del campo** del formulario: con él, la página lleva el error a su sitio.

Apunta la puerta en `DOORS`: `"announcements": "core/announcements.py"`. Desde entonces, usar el repositorio desde otro módulo hace fallar la prueba.

## 3. La vista

Un `Blueprint` por página. Cada ruta comprueba quién entra, llama a `core`, lo apunta en la auditoría y vuelve.

```python
# web/views/announcements.py
bp = Blueprint("announcements", __name__, url_prefix="/admin/announcements")
search.action("plus", _l("New announcement"), "announcements.new", words="comunicado nuevo announcement", order=80)


def _form() -> dict:
    return {"label": request.form.get("label", ""), "text": request.form.get("text", ""), "enabled": checked("enabled")}


def _render(row, form, error: Exception | None = None):
    """La ficha; con ``error``, lo que impidió guardarla (400, con lo escrito)."""
    return render_template("admin/announcements/edit.html", announcement=row, form=form, error=error), 400 if error else 200


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def new():
    if request.method == "GET":
        return _render(None, {"label": "", "text": "", "enabled": True})
    form = _form()
    try:
        announcements.create(get_db(), **form)
    except announcements.AnnouncementError as exc:
        return _render(None, form, exc)
    audit_event("announcement_created", form["label"])
    flash(_("Announcement «%(name)s» created.", name=form["label"]), "ok")
    return redirect(url_for("announcements.index"))
```

- **`@admin_required` en cada ruta**, también en las que solo reciben un `POST`: esconder el botón no protege nada.
- **Lo que no se guarda responde 400** con la misma página, lo escrito y el error. Nunca un `flash` y una redirección: se perdería lo que se escribió.
- **Lo que no existe es un 404**, con una función `_<cosa>_or_404`.
- La vista se registra en `register_blueprints`, en `web/__init__.py`: el `import` y la lista. Si se olvida, abrir cualquier página de la administración falla, porque el menú enlaza con una ruta que no hay.

## 4. La página en el menú

En `web/nav.py`, dentro de su zona de `ZONES`:

```python
Page("announcements", _l("Announcements"), "announcements.index", kind="op",
     hint=_l("What everyone should know"), also=("announcements.*",), words="comunicados tablón announcements"),
```

- La **clave** es la misma en la URL, la vista y la carpeta de plantillas.
- `also` son las demás rutas de la página: con ellas abiertas, el menú sigue marcándola.
- `words` son los sinónimos con los que la encuentra el buscador (Ctrl+K), en los dos idiomas.
- `kind="op"` es para las páginas con las que se trabaja; las de ajustes llevan `config`.

Añade también su icono en `PAGE_ICONS` (uno de `_icons.html`) y su página de esta documentación en `HELP`: es adonde lleva el botón de ayuda.

### Si es una página de ajustes

Una página que solo cambia ajustes no lleva vista propia: las comparte todas `web/views/settings/`. Antes hay que [añadir el ajuste](extender.md#anadir-una-opcion-de-configuracion). Después:

1. En `web/nav.py`, `_settings("<clave>", …)` en vez de `Page(…)`, con su `HELP` y su icono.
2. En `web/views/settings/forms.py`, la clave en `PAGES` y su descripción en `PAGE_DESCRIPTIONS`.
3. La función que lee el formulario, en `access_forms.py`, `security_forms.py` o `system_forms.py`, según la zona, y su clave en el `PARSERS` del mismo archivo:

    ```python
    def _board() -> dict:
        return {"board": {"max_shown": form_int("board_max_shown", "board.max_shown", _("Announcements shown at once"))}}
    ```

4. La plantilla `admin/settings/<clave>.html`:

    ```jinja
    {% extends "admin/settings/_layout.html" %}
    {% from "admin/settings/_macros.html" import origin, err_class, field_error, form_start, save_bar, lock with context %}
    {% block section %}
    {{ form_start() }}
      <div class="card form-grid">
        <h3 class="card-title span2">{{ _("Board") }}</h3>
        <label class="{{ err_class('board.max_shown') }}"><span class="label-row">{{ _("Announcements shown at once") }} {{ origin('board.max_shown') }}</span>
          <input{{ lock('board.max_shown') }} type="number" name="board_max_shown" value="{{ cfg.board.max_shown }}" min="1" max="10">
          <small class="muted">{{ _("From 1 to 10.") }}</small>
          {{ field_error('board.max_shown') }}</label>
      </div>
      {{ save_bar() }}
    </form>
    {% endblock %}
    ```

Guardar, enseñar el error junto a su campo, marcar de dónde sale cada valor y apuntarlo en la auditoría (`settings_updated`, con `section=<clave>`) ya está hecho. Si la página necesita más datos que los ajustes, se los da un `context()` en `web/views/settings/<clave>.py`, al que llama `forms.py` (como hace con `vulnerabilities`).

## 5. El formulario

```jinja
{# admin/announcements/edit.html #}
{{ page_header(title, back=(url_for('announcements.index'), _("Announcements"))) }}
{{ form_error(error) }}
<form method="post" class="card stack">
  <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
  <div class="form-grid">
    <label class="span2">{{ _("Title") }}
      <input type="text" name="label" value="{{ form.label }}" maxlength="80" required></label>
    <label class="check span2"><input type="checkbox" name="enabled" data-switch{% if form.enabled %} checked{% endif %}>
      <span>{{ _("Shown") }}</span></label>
  </div>
  {{ form_actions(_("Save changes") if announcement else _("Create"), icon='save' if announcement else 'plus', cancel=url_for('announcements.index')) }}
</form>
```

- **Los valores salen de `form`**, no de la fila: al abrir son lo mismo y, tras un error, `form` lleva lo escrito.
- **Todo `POST` lleva su `_csrf`.**
- `form_error` enseña el mensaje y lleva a su campo.
- **Una casilla no lleva `value`**: `checked()` solo da por marcada la que llega como `on`, que es lo que envía el navegador cuando no se le dice otra cosa.
- `maxlength` y `required` ayudan a quien escribe, pero el límite de verdad es el de `core`.
- Eliminar va aparte, en la zona de peligro, con las macros `danger_zone`, `danger_row` y `post_button(…, confirm=…)`.

## 6. La lista

La vista busca, cuenta y corta la página:

```python
@bp.route("/")
@admin_required
def index():
    query = query_arg()
    rows = announcements.listing(get_db(), query)
    size, sizes = per_page("announcements_per_page")
    page, pages = page_of(len(rows), size)
    return render_template("admin/announcements/index.html", rows=rows[(page - 1) * size:page * size], query=query,
                           total=len(rows), page=page, pages=pages, size=size, sizes=sizes)
```

Y la plantilla usa las piezas comunes:

```jinja
{{ panels.search_form('announcements.index', query, _('Search by title or text'), query) }}
{{ pager('top', 'announcements.index', page, pages, total, size, sizes, keep={'q': query}) }}
<div class="table-scroll">
<table class="files" data-plain>
  <thead><tr><th>{{ _("Title") }}</th><th>{{ _("Status") }}</th>{{ stamp_heads() }}</tr></thead>
  <tbody>
    {% for r in rows %}
    <tr>
      <td class="name"><a href="{{ url_for('announcements.edit', announcement_uid=r.uid) }}"><strong>{{ r.label }}</strong></a></td>
      <td>{{ _("Shown") if r.enabled else _("Hidden") }}</td>
      {{ stamp_cells(r) }}
    </tr>
    {% else %}
    <tr class="row-empty"><td colspan="6">{{ empty_state('search' if query else 'list', _("No announcement matches.") if query else _("There are no announcements yet."), None, compact=True) }}</td></tr>
    {% endfor %}
  </tbody>
</table>
</div>
```

- `stamp_heads` y `stamp_cells` son las columnas de quién y cuándo, iguales en todas las tablas.
- **Una lista vacía y una búsqueda sin resultados dicen cosas distintas.**
- `keep` es lo que se conserva al cambiar de página: aquí, lo buscado.
- Leer todas las filas y cortar vale para una tabla que nunca será larga. Una que crece sola (la auditoría, los enlaces) se corta en la consulta, con `LIMIT`.

## 7. La auditoría

Cada acción que cambia algo se apunta: `announcement_created`, `announcement_updated` y `announcement_deleted`. Los pasos están en [Añadir una acción auditada](extender.md#anadir-una-accion-auditada). Para que salgan al filtrar por tema, añade `"announcement_*"` al suyo en `TOPICS` (`core/audit/page.py`); eso no lo echa en falta ninguna prueba.

## 8. La API, el permiso y la notificación

Solo si la función los necesita:

- Lo que se puede hacer en la web y sirve a un programa: [Añadir un endpoint de la API](extender.md#anadir-un-endpoint-de-la-api).
- Algo que unas personas pueden hacer y otras no, sin ser administradoras: [Añadir un permiso](extender.md#anadir-un-permiso).
- Algo de lo que alguien quiere enterarse: [Añadir una notificación](extender.md#anadir-una-notificacion).

## 9. La prueba

Una prueba de integración entra por HTTP, como el navegador. Las *fixtures* `app`, `admin` (una sesión de administrador, con su `_csrf`) y `make_app` están en `tests/conftest.py`; las ayudas, en `tests/helpers.py`.

```python
# tests/integration/admin/test_announcements.py
def test_what_is_wrong_comes_back_with_what_was_written(admin):
    client, token = admin
    response = client.post("/admin/announcements/new", data={"_csrf": token, "label": " ", "text": "Lo escrito"})
    page = response.get_data(as_text=True)
    assert response.status_code == 400 and 'data-form-error="label"' in page and "Lo escrito" in page


def test_only_administrators(app):
    client, token = signed_in(app, "ana")
    assert client.get("/admin/announcements/").status_code == 403
    assert client.post("/admin/announcements/new", data={"_csrf": token, "label": "x"}).status_code == 403
```

Lo mínimo para una página:

- [ ] El camino entero: crear, encontrar, cambiar y eliminar, con lo que queda en la base de datos y en la auditoría.
- [ ] Un error: 400, junto a su campo y con lo escrito.
- [ ] Quién no entra: 403.
- [ ] Si lleva JavaScript propio, una prueba de navegador en `tests/browser/`.

Las pruebas de dentro de `core`, sin web, van en `tests/unit/` con la *fixture* `db_conn`. Cómo están montadas, en [Tests](index.md#tests).

## 10. Los textos y la documentación

```bash
python tools/i18n.py update      # y traducir las entradas vacías de messages.po
python tools/gen_docs.py         # la tabla nueva en la referencia de la base de datos, la API, los ajustes
```

Escribe la página en `docs/administracion/<zona>/` y ponla en el menú de `mkdocs.yml`, y añade la entrada en `CHANGELOG.md`, en *Sin publicar*. Cómo se escribe, en [Documentación](documentacion.md).

## Antes de darla por terminada

```bash
ruff check
python -m pytest -q tests/unit                          # las normas, la documentación y las traducciones
python -m pytest -q tests/integration/admin             # la zona que has tocado
python tools/i18n.py check
python tools/gen_docs.py --check
mkdocs build --strict
```

Y ábrela: en claro y en oscuro, en una pantalla estrecha y con el teclado. La lista de lo que hay que mirar está en el [Sistema de diseño](DESIGN_SYSTEM.md#antes-de-dar-por-buena-una-pantalla).
