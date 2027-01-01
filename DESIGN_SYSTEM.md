# Sistema de diseño

Cómo se ve y cómo se comporta la web de StorageWeb: colores, medidas, piezas comunes, formularios, tablas, avisos y textos. Es para quien añade o cambia una pantalla, sea una persona o un agente. El código está en `CODING_STANDARDS.md`; las palabras, en `docs/desarrollo/TERMINOLOGY.md`.

## El principio

**Lo que significa lo mismo se ve igual, se llama igual y responde igual en toda la web.** Antes de dibujar algo, busca una página que ya lo haga y usa su pieza. Si la pieza se queda corta, se amplía para todos.

- El color, el icono y la palabra dicen qué clase de cosa es. No se eligen porque quede bien.
- Dos piezas parecidas para lo mismo son un error, aunque las dos funcionen.
- Lo que es distinto se ve distinto: una pestaña no es una vista, y desactivar no es eliminar.

Estas diferencias son a propósito. No se «arreglan»:

- El explorador de archivos y *Buscar* tienen su propia disposición: son herramientas de trabajo, no fichas.
- La página pública de un enlace es oscura en los dos temas, sobre una imagen.
- La papelera dice «Eliminar para siempre»: ahí «Eliminar» a secas no diría que no hay vuelta atrás.
- En una pregunta que destruye, el foco empieza en *Cancelar*, para no aceptar sin querer.
- En el editor, Esc suelta el tabulador: sin eso, quien usa el teclado no podría salir.

Páginas de referencia, para mirar cómo queda todo junto:

| Qué | Dónde |
|---|---|
| Una página de ajustes con pestañas | *Acceso → Cuotas* (`admin/settings/quotas.html` y `quotas/`) |
| Una pestaña *Ahora* | *Seguridad → API y WebDAV* (`admin/settings/apps/_now.html`) |
| Una lista con fichas | *Seguridad → Credenciales* (`admin/credentials/`) |
| Una ficha que sale en dos sitios | *Personas → Usuarios* (`admin/users/_record.html`) |
| Una lista personal con filtros | *Recientes* (`files/recent.html`) |

Todas las rutas de plantillas de esta página cuelgan de `src/storageweb/web/templates/`; las de CSS y JavaScript, de `src/storageweb/web/static/`.

## Colores

Siempre una variable de `css/base.css`, que ya tiene su valor en el tema claro y en el oscuro. Nunca un color escrito a mano.

| Variables | Qué significan |
|---|---|
| `--primary`, `--primary-solid`, `--primary-soft`, `--primary-ink` | La acción principal, los enlaces y lo elegido. `--primary` es para letra; `--primary-solid`, para un fondo con letra blanca (`--primary-fg`) |
| `--ok-fg`, `--ok-bg`, `--ok-dot` | Correcto, activo, hecho |
| `--warn-fg`, `--warn-bg`, `--warn-bar` | Hay algo que mirar, o se puede deshacer. `--warn-fg` es para letra; `--warn-bar`, para barras, puntos, bordes e iconos |
| `--danger`, `--danger-bg`, `--danger-line`, `--danger-solid` | Falla, destruye o corta |
| `--pending`, `--pending-fg` | Un cambio sin guardar |
| `--review` | Por revisar (Integridad) |
| `--fg`, `--muted` | El texto y el texto secundario |
| `--bg`, `--bg-soft`, `--bg-hover` | El fondo, el fondo suave y lo que está bajo el ratón |
| `--surface`, `--surface-head`, `--surface-hover`, `--surface-sunk` | Una tarjeta, su cabecera, su fila bajo el ratón y una tarjeta hundida |
| `--line`, `--line-soft` | Los bordes y las separaciones |
| `--series-1` … `--series-6` | Las series de un gráfico (`is-series-1`…), siempre en ese orden |
| `--mark-bg`, `--star-fill`, `--folder-fill`, `--rail-*`, `--backdrop`, `--shadow` | Lo encontrado, la estrella, la carpeta, el menú lateral, el fondo de una ventana y la sombra |

- El tono de algo es `ok`, `info`, `warn`, `bad` u `off`, y su clase, `is-ok`, `is-warn`, `is-bad`, `is-off`. **Siempre con su icono o su texto**: el color solo no basta.
- A mano solo lo que no cambia con el tema: la página pública de un enlace, la foto del inicio de sesión, las miniaturas de los temas, las muestras de color y el fondo de un QR (`FIXED_COLORS` en `tests/unit/test_css.py`).

```css
/* Mal */                                    /* Bien */
.badge-warn { color: #7a4100; }             .badge-warn { color: var(--warn-fg); }
.meter.is-warn > span { background: #f79009; }   .meter.is-warn > span { background: var(--warn-bar); }
.muted { opacity: .6; }                      .muted { color: var(--muted); }
```

## Letra

La fuente es la de `body` (Inter y, si no está, la del sistema). El código y las claves, `--font-mono`; el editor y el visor, `--font-code`.

| Tamaño | Para qué |
|---|---|
| 26 px | El título del inicio de sesión y de una página de estado |
| 22 px | El `h1` de una página; una cifra grande |
| 18 y 20 px | La marca; un código que hay que copiar |
| 16 px | El título de una tarjeta (`.card-title`) |
| 15 px | Un `h3`, el texto de una ventana, un botón grande |
| 14 px | El texto normal y los campos |
| 13 px | La etiqueta de un campo, el dato secundario |
| 12 px | `small` y `.small`, un botón pequeño, la ayuda bajo un campo |
| 11 px | Una insignia, el menú lateral |

No hay otros tamaños, tampoco en `em` ni en %: dan medidas con decimales. El código dentro de un texto (`code`) lleva un punto menos que él. Solo el número de una página de estado es más grande.

## Medidas y espacios

- **Radio**: 8 px (`--radius`) en campos y botones, 12 px en tarjetas y ventanas, 999 px en lo que es una pastilla. También valen 4, 6 y 10 (2 y 3, solo en una barra fina). 18 px, solo en la página pública de un enlace (`.links-public-*`).
- **Hueco** (`gap`): 1, 2, 4, 6, 8, 10, 12, 14, 16, 20 o 24 px.
- **Una línea, una altura**: los campos, los desplegables y los botones de la misma línea miden `--control-h` (36 px); los pequeños de tablas y paginación, 28 px; el grande del inicio de sesión, 44 px.
- **Una tarjeta** (`.card`) lleva 24 px por dentro. Dentro de `.settings-form` la separación la pone el formulario.
- **Un campo de una línea** no pasa de 800 px: más ancho cuesta leerlo.
- **`!important` no se usa** (solo `[hidden]`): sube la especificidad del selector.

`tests/unit/test_css.py` falla con cualquier otro valor.

## Iconos

Los del sprite `_icons.html`, con `<svg class="icon"><use href="#i-…">`, la macro `icon(name)` de `_ui.html` o `SW.icon(name)`. Un icono sin texto al lado necesita `aria-label` en su botón; con texto, `aria-hidden="true"`.

**Un icono por verbo** (`tests/unit/test_action_buttons.py`):

| Verbo | Icono | Verbo | Icono |
|---|---|---|---|
| Añadir, crear, nuevo | `plus` | Copiar | `copy` |
| Eliminar | `delete` | Guardar | `save` |
| Editar, renombrar | `rename` | Aplicar | `check` |
| Probar | `check-circle` | Ejecutar | `sync` |
| Descargar | `download` | Restaurar | `restore` |

- El icono de una página es uno solo, en `nav.PAGE_ICONS`; el de una tarea o un tipo de ubicación lo declara ella.
- Un icono en su cuadro es `<span class="icon-box">`, con `is-small`, `is-big`, `is-round` y su tono.
- Una cuenta o un grupo desactivado enseña su avatar en gris con `#i-ban`, nunca el nombre tachado.

## La estructura de una página

1. **La cabecera**, `page_header(title, text, back=, marks=, icon=)` de `admin/_page.html`: el icono, el título (el único `h1`), qué hace la página y, a la derecha, sus botones y **Ayuda**, que sale de `nav.HELP`. Las páginas de ajustes ya la traen.
2. **La franja de estado**, `status_band`, solo si la página tiene un estado que contar.
3. **Las pestañas**. La que cuenta cómo va todo se llama *Ahora* y es la primera; si lo habitual es abrir otra, esa lleva `data-tab-default`.
4. **Las tarjetas**. Un tema, una tarjeta sin título (ya lo dice la pestaña). Varios temas, una tarjeta por tema y todas con su `h3.card-title`. Lo que se cambia en otra página es una `.settings-note` debajo, no una tarjeta.

**Volver** (`back=(dirección, a dónde)`) es la flecha a la izquierda del título, y solo en las páginas que cuelgan de otra. Fuera de la administración, `back_button` de `_ui.html`.

```jinja
{# Mal: una cabecera a mano, sin icono, sin Ayuda y con el botón debajo #}
<h1>{{ _("Credentials") }}</h1><p>…</p><a class="btn" href="…">{{ _("New") }}</a>

{# Bien: admin/credentials/_base.html #}
{{ page_header(_("Credentials"), _("Users, passwords, keys and secrets StorageWeb uses…")) }}
```

### Pestañas, vistas y fichas

| Dibujo | Qué es | Pieza |
|---|---|---|
| En columna, a la izquierda | Las partes de una **página**, o la lista de cosas de la página | `.js-tabs` + `fieldset.tab-panel`; `.side-tabs` |
| En fila, subrayadas | Las partes de **una** cosa: un usuario, una carpeta, un proveedor | `.record-tabs` |
| Segmento | Otra **vista** de lo mismo (*Lista · Paneles*), u otra forma de dibujarla. No es una pestaña | `.segmented`, `view_switch`; en el Resumen, `layout_switch` |

- La **ficha** de una cosa tiene siempre lo mismo: a la izquierda, la lista de todas (`record_list`, `record_item` de `admin/_panels.html`, con su filtro `[data-record-filter]`, `js/admin/forms/record-list.js`); la cabecera `.record-head`, con el nombre a 18 px y sin *Eliminar*; las pestañas en fila con `data-tab-param="tab"`, y la barra `record_save_bar`.
- **Crear una cosa es su ficha, aún vacía**: la misma cabecera de la página y la misma lista a la izquierda, con *Nuevo…* al final y elegido (`new_label=` de `record_list`); a la derecha, `new_head` (qué es y qué se podrá cambiar después), las tarjetas y, fuera de ellas, `form_actions`.
- **Lo que ha pasado** con algo va suelto, no en una tarjeta: *Qué ha pasado* como título de sección, con sus filtros o *Registro de auditoría →* a la derecha, y la cronología común debajo (`activity_timeline`). En una ficha, en su pestaña *Historial*, la última. Solo *Actividad* de un enlace, que tiene encima sus cifras y su gráfica, la lleva en una tarjeta hundida (`--surface-sunk`).
- Si la misma ficha sale en dos sitios, es **una sola plantilla** incluida en los dos.
- El nombre de una pestaña son una o dos palabras: tienen que caber en una fila.
- Una lista larga no se pinta entera al lado: `forms.around(filas, abierta)` da las 100 que rodean a la abierta.
- La pestaña abierta va en la dirección (`?tab=`), para que F5 y los enlaces abran la misma.

## Piezas comunes

| Para | Pieza | Dónde |
|---|---|---|
| La cabecera | `page_header` | `admin/_page.html` |
| La franja de estado | `status_band(id, tone)` | `admin/settings/_macros.html` |
| Una cifra con su nombre | `stat_tile(label, value, detail, state=, icon=)`, dentro de `.stat-grid` | `_ui.html` |
| La cabecera de la ficha de algo que aún no existe | `new_head(title, text, icon)` | `admin/_page.html` |
| Una cifra en una ficha | `record_fig(label, value)` | `admin/_page.html` |
| No hay nada | `empty_state(kind, title, text, compact=)` | `_ui.html` |
| Un botón que envía | `post_button(…)`, `form_button(…)` | `_forms.html` |
| Los botones de un formulario | `form_actions(label, icon=, cancel=)` | `_forms.html` |
| La barra de guardar | `save_bar` (ajustes), `record_save_bar(form_id)` (fichas) | `admin/settings/_macros.html`, `admin/_page.html` |
| La zona de eliminar | `danger_zone`, `danger_row` | `admin/_page.html` |
| Una lista de cosas de personas (seguida o por persona) | `list_tools`, `list_pager`, `state_pill`, `open_button`, `detail_row` | `admin/settings/_people_list.html` |
| Cerrar una sesión, revocar un token | `close_session`, `revoke_token` | `_forms.html` |
| Contraseña nueva | `new_password_fields` | `_forms.html` |
| Un valor que se copia | `copy_field`, `copy_icon` | `_forms.html` |
| Paginar | `pager` | `_pager.html` |
| Filtrar por fechas | `date_filter` | `_date_filter.html` |
| Elegir un periodo | `period_segments`, `period_head` | `admin/settings/_macros.html` |
| Exportar | `export_menu(options)` | `_ui.html` |
| Importar de directorios | `import_menu(options)` | `admin/_panels.html` |
| Lo que ha pasado | `activity_timeline(groups, icons)` | `admin/settings/_timeline.html` |
| Columnas apiladas por hora o día | `stacked_column` | `_ui.html` |
| Cuándo caduca un secreto, el resultado de una prueba | `secret_meter`, `check_summary`, `check_dialog` | `admin/settings/_state.html` |
| Marca de cambiado, ⓘ y bloqueo de un ajuste | `origin(campo)`, `lock(campo)`, `field_error(campo)` | `admin/settings/_macros.html` |
| Quién | `who(p)` | `_ui.html` |

Las macros que usan la sesión o la petición se importan con `with context`. Y estas son solo HTML:

- **Cuánto**: `<span class="meter"><span data-percent="…"></span></span>`, con `is-thick`, `is-warn`, `is-bad`, o `is-split` si se reparte en varios tramos. El ancho lo pone el JavaScript: la CSP no deja `style=`.
- **Una insignia** es `.badge` (`badge-ok`, `badge-warn`, `badge-err`); una etiqueta con acción, `.chip`.
- **La cabecera de una tarjeta** es `.card-head`, con `is-baseline`, `is-start`, `is-top` o `is-tight`.
- **Elegir o soltar un archivo** es `label.drop-zone.is-strip` con `data-dropzone`; el campo del navegador no se ve.
- **Algo que está llegando**: `<span class="spinner"></span>` con «Cargando…» al lado, en el sitio donde saldrá. Nunca un hueco vacío; si falla, se dice ahí mismo.
- **Un texto que puede no caber** lleva `data-clip`: sale un «…» que lo enseña entero. Nunca solo un `title`.
- **Los gráficos** usan las clases `chart-*` y `timeline-*`; las pestañas *Ahora*, `now-*` (`css/admin/36-now.css`).

## Botones y acciones

| Clase | Cuándo |
|---|---|
| `btn btn-primary` | La acción principal. Una por formulario o ventana |
| `btn` | Las demás, y *Cancelar* |
| `btn btn-danger` | Destruye o corta: eliminar, revocar, cerrar sesiones |
| `btn btn-danger-solid` | Rojo entero: solo el que confirma algo que destruye, dentro de su ventana (`SW.confirm` ya lo pone) |
| `btn btn-warn` | Se puede deshacer: desactivar, vaciar un índice |
| `btn btn-ghost`, `btn-icon`, `btn-small` | Sin caja, solo el icono, en una fila de tabla |
| `btn-lg`, `btn-block`, `btn-sso` | El grande del inicio de sesión, el que ocupa todo el ancho (el panel de detalles) y el de un proveedor |

- **Guardar**: en ajustes y en una ficha con pestañas, la barra que sale al cambiar algo. En cualquier otro formulario de una página, `form_actions`: la acción y, después, *Cancelar*, a la izquierda. En una ventana, al revés y a la derecha (`.sw-modal-actions`).
- ***Cancelar*** es un botón normal, sin color ni icono. Solo va en rojo si corta algo en marcha, como una subida.
- ***Eliminar*** lo que se está viendo va al final de la pestaña donde se configura, en su `danger_zone` (la de un proveedor de inicio de sesión, `item_delete` de `auth/_item_fields.html`), que dice qué se pierde y qué se queda, o por qué no se puede. Nunca en la cabecera.
- **El color del botón es el de su pregunta.**
- **Ninguna acción recarga la página**: `quiet='#a, #b'` en `post_button`, o `data-quiet` y `data-quiet-swap` en el formulario. La vista contesta con `action_done(...)` y sale un aviso.

```jinja
{# Mal: rojo para algo que se puede deshacer, y recarga la página #}
{{ post_button(url, _("Disable"), btn='btn btn-danger', confirm=pregunta) }}

{# Bien #}
{{ post_button(url, _("Disable"), btn='btn btn-warn', confirm=pregunta, tone='warn', quiet='#cred-head') }}

{# Eliminar, en su zona: admin/credentials/edit.html #}
{% call danger_row(_("Delete the credential"), post_button(url_for('credentials.delete', uid=original_uid), _("Delete"),
                   btn='btn btn-danger', icon='delete', confirm=…)) %}…{% endcall %}
```

## Formularios y validación

- Los campos van en una `.form-grid` de dos columnas (`span2` ocupa las dos), cada uno con su `<label>`, su ayuda en `small.muted` y su error debajo.
- **Un ajuste** lleva `origin('ruta')` junto a su nombre (la marca de cambiado, ↺ y ⓘ) y `lock('ruta')` en el control (fijado en `config.json` o en el entorno).
- **Encender y apagar es un interruptor**: `<label class="check">` con `data-field` (un ajuste) o `data-switch` (lo demás), o `<label class="switch">` en la cabecera de una tarjeta. Las casillas quedan para elegir filas de una lista, casillas de una tabla o detalles de una acción que se hace una vez.
- **Un campo que depende de otro** lleva `data-needs="<nombre>"`: se atenúa y dice qué necesita.
- **Lo que no está guardado** se marca solo (`.is-dirty`). El botón de guardar y su barra salen al cambiar algo.
- **Elegir una de varias** es siempre un radio de verdad, dibujado de tres formas:

| Forma | Cuándo | Pieza |
|---|---|---|
| Lista | Lo normal. Una opción con campos suyos los enseña solo si está elegida | `.choices > label.choice`; `div.choice.has-more` |
| Botones | De dos a cuatro opciones de pocas palabras | `.segmented.is-radio > label.segment` |
| Tarjetas | Las opciones tienen icono o dibujo | `.choice-card` |

**Cuando no se guarda**, nada de avisos que se van. La vista responde 400 con la misma página, lo escrito en sus campos y `error=exc`; la plantilla pone `{{ form_error(error) }}` encima. Si el error lleva `form_field`, sale además junto a su campo, con su pestaña abierta (`[data-form-error]`, `js/common.js`). La franja de estado y la pestaña *Ahora* siguen diciendo lo que hay guardado, no lo escrito.

```jinja
{# Un ajuste: admin/settings/quotas.html #}
<label class="{{ err_class('quotas.home_quota_mb') }}">
  <span class="label-row">{{ _("Quota of personal folders (MB)") }} {{ origin('quotas.home_quota_mb') }}</span>
  <input{{ lock('quotas.home_quota_mb') }} type="number" name="quotas_home_quota_mb" value="{{ cfg.quotas.home_quota_mb }}" min="0">
  <small class="muted">{{ _("0 = no quota. …") }}</small>
  {{ field_error('quotas.home_quota_mb') }}</label>
```

## Tablas, filtros y paginación

- **`table.files`** se ordena al pulsar su cabecera, deja elegir columnas y se recarga sola (`js/tables.js`); `data-plain` lo quita. Una tabla con páginas se ordena en el servidor (`th[data-sort-server]`).
- **Va dentro de `.table-scroll`**, o de `.table-fit` con `data-resize` si es una lista con acciones: `th[data-fill][data-fill-min]` es la columna del nombre y `th[data-keep-width]`, las que no se encogen (estado, fecha). Las acciones quedan pegadas a la derecha.
- **Una lista se busca al escribir**: `<input type="search" name="q" data-autosubmit="typing">` en un formulario `GET`; sus desplegables y sus fechas, `data-autosubmit`. El botón *Buscar* solo sale sin JavaScript, en `<noscript>`. Si la lista entera está en la página, se filtra allí.
- **Con botón queda lo que hace más que filtrar**: buscar en todas las carpetas, probar con una persona, traer a alguien de un directorio.
- **Los periodos salen de `core/periods.py`**: 24 horas, 7 días, 30 días y todo (`PERIODS`) o 30 días, 6 meses, 1 año y todo (`LONG_PERIODS`). Una página puede ofrecer menos, nunca otros. Las listas de cada persona van por fechas, con `date_filter`.
- **Filtros, vista y periodo se recuerdan** (`forms.remembered`).
- **Páginas** con `pager`, arriba y abajo. Una lista que sigue al bajar es `[data-more-list]`.
- **Vacía**: la tabla o la lista entera, `empty_state(…, compact=True)` (en una tabla, en su `tr.row-empty`); una página entera, `empty_state` con su botón; un dato dentro de una tarjeta, `p.muted.small`. Una gráfica sin nada que dibujar lleva `empty_state(…, compact=True)` en el sitio de las barras, las fechas y la leyenda; en una tarjeta pequeña, `p.muted.small`.

```jinja
{# Mal: una tabla que se queda en blanco, o un texto distinto en cada página #}
{# Bien: admin/access/folder.html #}
<tr class="row-empty"><td colspan="4">{{ empty_state('users', _("Nobody has access yet."), None, compact=True) }}</td></tr>
```

## Ventanas y preguntas

- Siempre las de la aplicación: `SW.confirm`, `SW.prompt`, `SW.alert`, `SW.show` o `SW.dialog` (`js/common.js`). Nunca las del navegador.
- **Una ventana que ya viene en la página** puede ser un `<dialog>` de la plantilla, si lleva la clase común (`class="sw-modal"`, con su tono y su anchura), su cabecera con `modal_head` (su `id`, en `aria-labelledby`) y sus botones en `.sw-modal-actions`. La abre un botón con `data-open-dialog`, o su script. Lo que se monta en JavaScript va siempre con `SW.dialog`.
- **Todas se montan igual**, de arriba abajo:
    - La raya corta y la cabecera: un icono del color de la raya, el título y, si hace falta, una línea que lo explica (de qué archivo, de quién). Es `modal_head(icono, título, id, línea)` en una plantilla y `SW.modalHead({icon, title, id, sub})` en JavaScript.
    - Lo suyo, dentro de su `form` o de `.sw-modal-body`, que ponen el margen y la separación.
    - El pie, `.sw-modal-actions`: a la derecha, *Cancelar* y la acción al final; si solo se mira, *Cerrar*, sin color. Lo que no es ni cerrar ni seguir (un tiempo, *Eliminar*, *Copiar como JSON*) va a la izquierda, con `.is-start`. Se queda a la vista aunque lo de en medio se desplace.
- **Una pregunta sin nada más** no lleva título: el icono, la frase y los botones.
- **La ✕** de arriba es solo para la ventana que no tiene pie: los enlaces de un archivo, el diagrama de dependencias y la ⓘ de un ajuste.
- **La anchura es una de estas cuatro**, nunca una propia en el CSS de la página:

| Clase | Ancho | Para qué |
|---|---|---|
| (ninguna) | 440 px | Una pregunta, o un solo dato |
| `is-wide` | 600 px | Un formulario o una ficha |
| `is-large` | 960 px | Cifras, gráficos, tablas o dos columnas |
| `is-full` | 1200 px | Un diagrama |

- Esc y `[data-close]` la cierran, y el foco vuelve a donde estaba. La raya y el icono llevan el color de su tono: azul, el de serie; `is-ok`, verde, cuando lo que enseña está bien; `is-warn` e `is-danger`, los de la tabla de abajo.
- **Preguntar antes**: `confirm=` y `tone=` en `post_button` o `form_button`; en un formulario a mano, `class="js-confirm"` con `data-confirm` y `data-confirm-tone`; desde JavaScript, `SW.confirm(texto, {warn: true})`.
- **Un botón con atajos**: `btn-split`, el botón y su flecha (`details.popover.btn-split-menu`); con `is-choices`, una lista de opciones y a la derecha lo que da cada una. Ejemplo: el reloj de cada token.
- **Pedir algo al confirmar** (un motivo): no es una pregunta sino una ficha, con `confirm_title=` (la acción), `confirm_about=` (qué y de quién), `confirm=` (qué pasará) y `confirm_note=` (el campo, con su contador). Ejemplo: `revoke_token`.
- La pregunta dice **qué se pierde y qué se queda**, y su botón repite el verbo («Eliminar»), nunca «Aceptar».

| Tono | Cuándo |
|---|---|
| `danger` | Destruye o corta. Es el predeterminado |
| `warn` | Se puede deshacer, pero conviene pensarlo: desactivar, vaciar un índice, rotar un token |
| `info` | Solo hay que confirmarlo: empezar una tarea larga, usar una credencial guardada |

## Avisos

| Dónde | Para qué | Pieza |
|---|---|---|
| Aviso emergente | El resultado de lo que se acaba de hacer | `flash(texto, tipo)` en Python, `SW.notify(texto, tipo)` en JavaScript |
| Franja de estado | Cómo está lo de esa página ahora | `status_band` |
| Junto al campo | Por qué no se guarda | `form_error`, `field_error` |
| Resumen y puntos del menú | Algo que alguien tiene que arreglar | `@alerts.source` (`core/alerts.py`) |
| Fuera de la web | Avisar a quien no está delante | `core/notifications/` |

El tipo de un aviso emergente es `ok` (hecho), `info` (no hay nada que hacer), `warn` (hecho, con algo que mirar) o `error` (no se ha hecho). Los dos últimos se quedan hasta que se cierran.

**El punto de un menú y el color de su página dicen lo mismo**: lo que pone una franja o una pestaña en rojo es un aviso `warn` o `bad`; en ámbar, uno `info` con `mark=True`.

## Estados de un control

| Estado | Cómo |
|---|---|
| Ratón encima | `--bg-hover` en botones y filas |
| Foco | El anillo de `:focus-visible`: 2 px de `--primary`. Una caja con el campo dentro lo enseña en la caja (la regla de `base.css`) |
| Elegido, encendido | `is-active`, `is-selected`, `is-on`, `is-current` |
| No se puede usar | `disabled`: el único caso en que se baja la opacidad. Con el porqué en su `title` o al lado |
| Fijado fuera de la web | Barra gris de puntos y candado (`origin_badge`, `lock`) |
| Trabajando | El botón se desactiva mientras dura (lo hace `data-quiet`); lo largo es un trabajo en segundo plano, con su ventana y su progreso (`js/jobs.js`) |
| Sin guardar | `is-dirty`, con la marca elegida en *Sistema → Apariencia* |

Los estados son siempre `is-<estado>`. Las animaciones respetan `prefers-reduced-motion`.

## Pantallas estrechas

Ninguna página se sale de la pantalla a 390 px ni a 768 px (`tests/browser/narrow-screens.test.mjs`). Una página nueva se añade a `PAGES`, en `tests/browser/common.mjs`.

- **Cortes**: `max-width` 640, 760, 1000, 1279 y 1500 px (`min-width`, uno más). 760 es un móvil y una tableta de pie; 1000, una tableta; 1279, por debajo de un portátil.
- **Un botón de fila** lleva su texto en `.btn-label`: en un móvil solo se ve el icono, y se sigue leyendo en voz alta.
- **Una barra de botones** lleva `flex-wrap: wrap`. En el menú, `SW.showCurrent(barra)` trae a la vista lo que está abierto.
- No des por hecho que hay ratón: nada sale solo al pasar por encima.

## Accesibilidad

`tests/browser/accessibility.test.mjs` abre las mismas páginas en los dos temas.

- **Contraste** de 4,5 en todo el texto: por eso el ámbar y el azul tienen dos variables.
- **Lo secundario** es `color: var(--muted)`, nunca `opacity`.
- **Todo tiene nombre**: un campo, su `<label>` (aunque sea `.sr-only`) o `aria-label`; un botón con solo un icono, `aria-label`; una ventana de `SW.dialog`, el `id` de su título en `label`.
- **Un `<main id="main-content">` con su `h1`**, y `.skip-link` lo primero.
- **Lo que se pulsa** mide al menos 24 × 24 px.
- **Todo se hace con el teclado**, también ordenar arrastrando (`SW.reorder`).

## Palabras

- **Una cosa, una palabra** en la interfaz, la documentación y los errores: `docs/desarrollo/TERMINOLOGY.md`, que vigila `tests/unit/test_words.py`.
- Se escribe en inglés y se traduce al español.
- Un botón es un verbo que dice qué hace («Revocar», «Probar la conexión»), igual en el botón, su pregunta, su resultado y la auditoría.
- Un código no se enseña a nadie: ni el de una acción de la auditoría, ni el de un estado, ni el nombre técnico de un ajuste.

Las que más se confunden:

| Se dice | No se dice | Cuándo |
|---|---|---|
| Eliminar | Borrar | En botones, preguntas y resultados |
| Revocar | Eliminar, quitar | Tokens y enlaces |
| Desactivado | Apagado | Cuentas, grupos, métodos de inicio de sesión y servidores de VS Code |
| Apagado | Desactivado | Funciones, ajustes, tareas y canales |
| Predeterminado | Por defecto | Un valor. «De serie» es lo que trae la aplicación |
| Recargar | Actualizar | Volver a pedir lo mismo. «Actualizar» es una versión nueva |
| Inicio de sesión | Entrada, acceso | Y uno que falla es un «intento fallido» |
| Trabajo, tarea | Proceso | Un trabajo es en segundo plano; una tarea, de mantenimiento |

## Variables y estilos compartidos

- Las hojas se cargan todas en `base.html`, en este orden: `base.css` (variables y controles), `layout.css` (el marco), `css/files/NN-tema.css` y `css/admin/NN-tema.css`. **El orden es parte del diseño**: a igual especificidad gana la última.
- **Una regla nueva va en la hoja de su tema**; un tema nuevo es una hoja numerada después de la última. Nunca una hoja para una sola página: la navegación sin recargar no la cargaría.
- **Una clase dice qué es la pieza**, no en qué página está: `record-*`, `chart-*`, `now-*`, `timeline-*`, `panel-*`. Lo que solo sirve en una página lleva su prefijo:

| Prefijo | Página | Prefijo | Página |
|---|---|---|---|
| `mt-` | Mantenimiento | `loc-` | Almacenamiento |
| `mon-` | Monitorización | `vsc-` | Extensión de VS Code |
| `blk-` | Bloqueos | `cred-` | Credenciales |
| `bk-` | Copias de seguridad | `adv-` | Vulnerabilidades |
| `ov-` | Resumen | `pv-` | Vista previa |
| `net-` | Red y HTTPS | `notify-` | Notificaciones |
| `integrity-` | Integridad | `act-` | *Mi actividad* |
| `sec-` | Estado de la seguridad | `dup-` | Duplicados |
| `gp-` | Los grupos y roles de un proveedor | `ex-` | *Explorar*, en una ubicación |

- Una clase sin regla, o una regla sin clase, sobra (`tests/unit/test_hooks.py`).
- Un cambio de CSS que no debería verse se comprueba comparando los estilos calculados, antes y después: `docs/desarrollo/extender.md`, *Estilos (CSS)*. En GitHub lo hace el flujo *Comparar estilos* (`.github/workflows/styles.yml`): solo, en cada pull request que toca el CSS, y a mano. Dice qué cambia, sin impedir nada.

| Mal | Bien |
|---|---|
| `loc-head` y `cred-head` con las mismas reglas | `record-head` |
| `active`, `selected`, `on` | `is-active`, `is-selected`, `is-on` |
| `jm-…` en la ventana de un trabajo | `job-…`, el nombre de la cosa |

## Lo que se comprueba solo

| Prueba | Falla cuando |
|---|---|
| `tests/unit/test_css.py` | Una hoja no se carga o está fuera de orden; una medida, un corte o un color no es de los de esta página; hay un `!important` |
| `tests/unit/test_action_buttons.py` | *Cancelar* lleva color o está en otro sitio, el rojo es para algo que se deshace, o un verbo lleva otro icono |
| `tests/unit/test_hooks.py` | Hay una clase sin regla o una regla sin clase |
| `tests/unit/test_code_rules.py` | Se usa una ventana del navegador, un `<dialog>` sin la clase común, sin su cabecera o sin su pie, una ventana tiene una anchura propia, o hay `style=` en una plantilla |
| `tests/unit/test_words.py`, `test_cited_pages.py` | Un texto usa una palabra descartada, o manda a una página que no se llama así |
| `tests/integration/admin/test_page_header.py` | Una página de la administración no lleva la cabecera común, con su icono y su Ayuda |
| `tests/integration/web/test_empty_charts.py` | Una gráfica sin datos se queda en blanco, o una página de ajustes con gráfica no está en su lista |
| `tests/browser/accessibility.test.mjs` | Falta un nombre, el foco no se ve o la letra no tiene contraste, en los dos temas |
| `tests/browser/narrow-screens.test.mjs` | Algo se sale de la pantalla a 390 o a 768 px |
| `tests/browser/live-pages.test.mjs` | Una página que se pone al día sola rehace más de lo que cambia |

Que se vea bien no lo comprueba ninguna: hay que abrir la página y mirarla.

## Antes de dar por buena una pantalla

- [ ] Usa las piezas de esta página, y no hay otra parecida al lado.
- [ ] Se ve bien en claro y en oscuro, a 390, 768 y 1366 px.
- [ ] Vacía, con mucho, con un error y sin permiso, dice algo útil.
- [ ] Se maneja con el teclado y nada recarga la página.
- [ ] Sus textos están traducidos y usan las palabras de siempre.
- [ ] Pasan `test_css`, `test_action_buttons`, `test_hooks`, `test_words` y los tests de navegador de su zona.
