# Extender StorageWeb

Recetas para los cambios más habituales. Cada una indica también qué documentación y qué tests hay que tocar.

## Textos y traducciones

Todo texto que vea el usuario (plantillas, mensajes `flash`, errores de `core`, errores de la API, la CLI y el JavaScript) se escribe **en inglés** y pasa por la función de traducción:

=== "Python"

    ```python
    from ..i18n import _, _l, ngettext

    raise AccountError(_("A user with that name already exists."))
    flash(_("Folder «%(name)s» created.", name=name))           # parámetros con nombre, nunca f-strings
    flash(ngettext("%(num)d file uploaded.", "%(num)d files uploaded.", count))
    LABELS = {"admin": _l("Administrator")}                     # constantes de módulo: traducción diferida
    ```

=== "Plantillas Jinja"

    ```jinja
    {{ _("Upload files") }}
    {{ _("Delete «%(name)s»?", name=e.name) }}                    {# los parámetros se escapan #}
    ```

=== "JavaScript"

    Declara el texto en `web/js_messages.py` (`N_("Network error.")`) y úsalo con `t("Network error.")` o `t("HTTP error %(status)s.", {status: 500})`.

Después:

```bash
python tools/i18n.py update     # añade los textos nuevos a messages.pot y a es.po
# traduce las entradas vacías de src/storageweb/locale/es/LC_MESSAGES/messages.po
python tools/i18n.py check      # lo que ejecuta el CI
```

Reglas:

- **No** construyas frases concatenando trozos traducidos: el orden de las palabras cambia entre idiomas. Usa un único texto con parámetros.
- Los parámetros van como `%(nombre)s` y deben coincidir entre el original y la traducción (`check` lo comprueba).
- Para dar contexto al traductor, pon un comentario `# TRANSLATORS: …` en la línea anterior.
- No traduzcas los logs ni los identificadores técnicos (acciones de auditoría, nombres de opciones, rutas).

## JavaScript de una página: componentes

La web no se recarga: se navega cambiando solo el contenido, las tablas cambian solo sus filas y las acciones renuevan solo la parte que cambia. Así que lo que un script engancha a la página tiene que valer también para lo que llega después. Por eso el JavaScript de las páginas son **componentes** (`SW.component`, en `static/js/common.js`), nunca un `querySelectorAll(...).forEach(addEventListener)` al arrancar, que deja sin preparar lo que llegue luego.

```js
// static/js/admin/mi-pagina.js (en el bloque page_scripts de su plantilla)
(function () {
  "use strict";
  window.SW.component("#mi-tarjeta", function (card, scope) {
    // Escuchas en el propio elemento, delegadas en lo de dentro: valen para las filas que lleguen después
    card.addEventListener("click", function (e) {
      var row = e.target.closest("tr[data-uid]");
      if (row) abrir(row);
    });
    // En document o window, con scope.on: se quitan solas cuando la tarjeta se va
    scope.on(document, "keydown", function (e) { /* … */ });
    var timer = setInterval(refrescar, 5000);
    scope.later(function () { clearInterval(timer); });      // más limpieza, cuando se vaya
  });
})();
```

- `init(el, scope)` se ejecuta **una vez por elemento**: para los que ya están y para los que lleguen después por cualquier vía (navegar sin recargar, recargar o paginar una tabla, los paneles, `data-quiet-swap`, lo que inserte otro script). Lo ve un `MutationObserver`, y `SW.wire(raíz)` los prepara al momento.
- Los componentes de un script de página se dan de baja al salir de ella, con su limpieza; los de los scripts de la base (`common.js`, `tables.js`…, que no se vuelven a ejecutar) llevan `{ global: true }`.
- **Uno por raíz** cuando la pieza es única en su página (`#editor-form`, `#home`, `#file-table`); **uno por elemento** cuando aparece en cualquier sitio (`input[data-suggest]`, `[data-list]`, `.password-meter`). Un temporizador que va con un aviso (una comprobación que se repite sola) es un componente de ese aviso: se va con él.
- Cambiar una parte de la página por otra traída del servidor siempre con `SW.swap(viejo, nuevo)`: la prepara y la anuncia (`sw:content`).
- Un `SW.guardUnload` (avisar antes de irse con cambios) comprueba que su formulario sigue en la página (`form.isConnected`).
- **Comprobación:** `SW.component.pending()` lista lo que coincide con un componente y no está preparado (tiene que salir vacío) y `SW.component.list()`, los registrados. El test de navegador «componentes» (`tests/browser/admin-navegacion.test.mjs`) recorre páginas, cambia contenido sin recargar y lo comprueba, y también que al ir y volver no se acumulan.

## Estilos (CSS)

Las hojas se cargan todas en `templates/base.html` y **en este orden**: `base.css` → `layout.css` → `css/files/NN-tema.css` → `css/admin/NN-tema.css` (tablas, formularios, pestañas, ajustes, personas, grupos, Entra ID, Resumen, mantenimiento, contraseñas, notificaciones…). No hay hojas por página: la navegación sin recargar no cambia el `<head>`, así que una hoja que solo cargara una página faltaría al llegar a ella sin recargar.

- Una regla nueva va **en el archivo de su tema**; un tema nuevo es un archivo numerado después del último, enlazado en `base.html`. `tests/unit/test_css.py` comprueba que cada hoja está enlazada, en orden y sin huecos.
- **El orden importa:** a igual especificidad gana la regla de después. Por eso, mover reglas de un archivo a otro puede cambiar algo sin que nada falle: un margen que pisa a otro, un color que deja de aplicarse.

**Comprobar que un cambio de CSS no cambia nada** (mover o reordenar reglas, partir un archivo): saca dos tandas de las capturas de la demo, antes y después, con el estilo calculado de cada elemento, y compáralas.

```bash
python tools/screenshots/demo --out antes --format png --styles      # antes del cambio
python tools/screenshots/demo --out despues --format png --styles    # después
python tools/screenshots/compare_css.py antes despues
```

`--styles` guarda junto a cada captura (`<captura>.styles.json`) todas las propiedades calculadas de cada elemento y de sus `::before`/`::after`; `compare_css.py` dice, página a página, qué elementos cambian y qué propiedades, y sale con `0` si todo es igual. Las capturas en sí no sirven para comparar píxel a píxel (de una tanda a otra cambian las horas relativas, los datos de la demo y el QR de la verificación en dos pasos); los estilos calculados sí, salvo lo que depende de la hora: las marcas de la línea de Mantenimiento, los anchos de columna de Recientes y del historial y el propio QR. Cualquier otra diferencia es real: busca qué regla gana ahora y deja juntas, en su orden, las que se pisan.

### Medidas, colores y piezas comunes

Los valores salen de una lista corta; `tests/unit/test_css.py` falla con cualquier otro.

- **Letra**: 11, 12, 13, 14, 15, 16, 18, 20, 22 y 26 px. **Radio**: 4, 6, 8, 10 y 12 px, 999 px lo que es una pastilla (2 y 3, solo una barra fina). **Hueco** (`gap`): 1, 2, 4, 6, 8, 10, 12, 14, 16, 20 y 24 px.
- **Colores**: siempre una variable de `base.css` (`--primary`, `--ok-fg`, `--warn-bg`, `--review`…), que ya tiene su valor en los dos temas. A mano solo lo que no cambia con el tema: la página pública de un enlace, la foto de la entrada, las miniaturas de los temas, las muestras de color y el fondo de un QR.
- **Cortes de pantalla**: `max-width` 640, 760, 1000, 1279 y 1500 px (`min-width`: uno más). 760 es un móvil y una tableta de pie; 1000, una tableta; 1279, por debajo de un portátil.
- **`!important`** no se usa (solo `[hidden]`): sube la especificidad del selector.
- **Una barra de cuánto** es `<span class="meter"><span data-percent="…"></span></span>`, con `is-thick`, `is-warn` e `is-bad`. **Un icono en su cuadro** es `<span class="icon-box">`, con `is-small`, `is-big`, `is-round` y su tono (`is-ok`, `is-warn`, `is-bad`, `is-off`). **Elegir o soltar un archivo** es `label.drop-zone.is-strip` con `data-dropzone`, nunca el campo del navegador a la vista.
- **Un campo de una línea** no pasa de 800 px: en una pantalla ancha, de lado a lado cuesta leerlo.
- **No hay nada**: una tabla o una lista entera enseñan `empty_state(…, compact=True)` (en una tabla, en su `tr.row-empty`); un dato dentro de una tarjeta, una línea `p.muted.small`.
- **Un icono por verbo**: probar `check-circle`, añadir y crear `plus`, eliminar `delete`, copiar `copy`, guardar `save`, aplicar `check`, ejecutar `sync`, restaurar `restore`, descargar `download`. Lo comprueba `tests/unit/test_action_buttons.py`.

### La cabecera de una página

Toda página de la administración empieza con `page_header(title, text, back=, marks=, icon=)` de `admin/_page.html`: el icono de la página (`nav.PAGE_ICONS`), su título, qué hace y, a la derecha, sus botones (lo de dentro de `{% call %}`) y **Ayuda**, que sale sola con su entrada en `nav.HELP`. Las páginas de ajustes ya la traen de su plantilla.

- **Volver** (`back=(dirección, a dónde)`) es siempre la flecha a la izquierda del título, y solo en las páginas que cuelgan de otra (dar de alta, clonar, importar). Fuera de la administración, la misma flecha: `back_button` de `_ui.html`.
- **Importar** de uno o de varios directorios: `import_menu(options)` de `admin/_panels.html`.
- **La franja de estado** (`status_band`) va debajo, solo si la página tiene un estado que contar.
- **La pestaña que cuenta cómo va todo** se llama *Ahora* y es la primera; si lo habitual es abrir otra (el registro de la auditoría, las bibliotecas), esa lleva `data-tab-default`.

### Pestañas y fichas

Hay dos dibujos de pestañas, y cada uno dice qué se está mirando:

- **En columna, a la izquierda**: las partes de una página (`.js-tabs` de un formulario de ajustes) o la lista de cosas de
  la página (`.side-tabs`).
- **En fila, subrayadas** (`.record-tabs`): las partes de **una** cosa: un usuario, un grupo, un rol, una carpeta, una
  ubicación, una credencial, un proveedor de inicio de sesión.

El segmento (`.segmented`) solo cambia la **vista** de lo mismo (*Lista · Paneles*); no es una pestaña.

La **ficha** de una cosa tiene siempre las mismas piezas: a la izquierda la lista de todas (`record_list` y `record_item`
de `admin/_panels.html`, con su filtro `[data-record-filter]`, `admin/forms/record-list.js`), la cabecera
`.record-head` (quién es y sus botones, sin *Eliminar*), las pestañas en fila con `data-tab-param="tab"` (F5 y los
enlaces abren la misma) y la barra de guardar (`record_save_bar`). Si la misma ficha sale en dos sitios (su página y
*Paneles*), es **una sola plantilla** incluida en los dos (`admin/users/_record.html`, `admin/groups/_record.html`):
mismas pestañas, mismos nombres, mismo orden. Las pestañas se llaman con una o dos palabras: tienen que caber en una fila.

Una lista que puede ser larga no se pinta entera al lado: `forms.around(filas, abierta)` da las 100 que rodean a la
abierta, y su buscador, con Intro, busca entre todas.

### Buscar, filtrar y elegir un periodo

- **Una lista se busca al escribir**: el campo es `<input type="search" name="q" … data-autosubmit="typing">` de un formulario
  GET, y `common.js` lo envía al dejar de escribir (o con Intro), sin perder el foco ni lo que se siga escribiendo y sin
  llenar el historial del navegador. Sus desplegables y sus fechas llevan `data-autosubmit`. El botón *Buscar* o *Aplicar*
  solo sale sin JavaScript, dentro de `<noscript>`. Si la lista entera ya está en la página, se filtra allí mismo
  (`[data-record-filter]`, el explorador).
- **Con botón (o Intro) queda solo lo que hace algo más que filtrar**: *Buscar* en todas las carpetas, el buscador de la
  administración, probar con una persona o traer a alguien de un directorio.
- **Los periodos salen de `core/periods.py`** y se pintan con `period_segments` de `admin/settings/_macros.html` (una pestaña
  *Ahora*, con `period_head`): `PERIODS` (24 horas, 7 días, 30 días, todo) o, para lo que se mira a meses vista,
  `LONG_PERIODS` (30 días, 6 meses, 1 año, todo). Una página puede ofrecer menos si sus datos no dan para más, nunca otros
  distintos. El elegido se recuerda con `forms.remembered`.
- **Las listas de cada persona van por fechas**, no por periodos: `date_filter` de `_date_filter.html` (hoy, los últimos 7 o
  30 días o entre dos fechas).

### Pantallas estrechas

Ninguna página se sale de la pantalla a 390 px (móvil) ni a 768 px (tableta): lo comprueba `tests/browser/pantallas-estrechas.test.mjs`, que abre cada pestaña y, si algo se sale, dice qué elemento es. Una página nueva se añade a la lista `PAGES` de `tests/browser/common.mjs`, que comparten los tests que miran toda la web.

- **Una tabla** va dentro de `.table-scroll` (se desplaza por dentro) o, si es una lista con acciones, en `.table-fit` con `data-resize`: `th[data-fill][data-fill-min]` es la columna del nombre, que conserva un ancho legible; `th[data-keep-width]`, las que no se encogen (estado, fecha); las acciones quedan pegadas a la derecha.
- **Un botón de fila con icono y texto** lleva el texto en `.btn-label`: en un móvil solo se ve el icono, y se sigue leyendo en voz alta.
- **Una barra de botones** (`display: flex`) lleva siempre `flex-wrap: wrap`.

### Accesibilidad

`tests/browser/accesibilidad.test.mjs` abre las mismas páginas en los dos temas y falla si un texto no contrasta lo bastante con su fondo, si un campo o un botón no tiene nombre o si la página no tiene su título (`h1`). Para no tropezar con él:

- **El ámbar tiene dos colores**: `--warn-fg` para la letra y `--warn-bar` para lo que no es letra (barras, puntos, bordes, iconos).
- **El azul, también**: `--primary` para enlaces y texto, `--primary-solid` para un fondo con letra blanca encima.
- **Lo apagado o secundario** se escribe con `color: var(--muted)`, nunca con `opacity`: baja el contraste de todo lo que lleva dentro. La opacidad queda para lo que no se puede usar (`disabled`).
- **Lo que se pulsa** mide al menos 24 × 24 px, aunque se vea más pequeño.
- **Toda ventana tiene nombre**: las de `SW.confirm`, `SW.prompt`, `SW.alert` y `SW.show` lo toman de su título; a `SW.dialog` se le dice en `label` el `id` del suyo.
- **Todo campo tiene nombre**: un `<label>`, aunque sea con `.sr-only`, o `aria-label` si no hay sitio para él.
- **Una caja con el campo dentro** (un buscador con su icono) enseña el foco en la caja: se añade a la regla del anillo de `base.css`.

### Preguntas, avisos y errores

El color dice qué clase de cosa es, y siempre va con su icono y su texto.

| Tono | Pregunta (`tone=` / `data-confirm-tone`) | Aviso (`flash(texto, tipo)`, `SW.notify`) |
|---|---|---|
| `danger` | Destruye o corta algo: eliminar, revocar, cerrar sesiones. Es el de serie | — (un aviso de error es `error`) |
| `warn` | Se puede deshacer, pero conviene pensarlo: desactivar, vaciar un índice, rotar un token | Se ha hecho, con algo que mirar. Se queda hasta que se cierra |
| `info` | Solo hay que confirmarlo: empezar una tarea larga, usar una credencial guardada | No hay nada que hacer («ya estaba así») |
| `ok` | — | Hecho |

- **Preguntar antes**: `post_button(…, confirm=…, tone='warn')` o `form_button`, de `_forms.html`; en un formulario escrito a mano, `class="js-confirm"` con `data-confirm` y `data-confirm-tone`. Desde JavaScript, `SW.confirm(texto, {danger|warn|info: true})`.
- **Un formulario que no se guarda** no usa `flash`: la vista responde 400 con la misma página, lo escrito en sus campos y `error=exc`, y la plantilla pone `{{ form_error(error) }}` (de `_ui.html`) encima del formulario. Si el error lleva `form_field` (el `name` del campo), sale además junto a él, con su pestaña abierta, hasta que se cambia.
- **Los errores de `core`** heredan de `UserError(mensaje, form_field=…)`. Los de ajustes, `ConfigError`, tienen dos textos: `str(exc)`, con el nombre técnico, para `config.json` y la API, y `exc.message`, con el nombre visible del campo, para la web. En una vista se usa siempre `exc.message`.
- **Una página de ajustes con un error** enseña lo escrito solo en los campos; su banda de estado y su pestaña *Ahora* siguen diciendo lo que hay guardado.

### Guardar, cancelar y eliminar

- **Guardar**: en una página de ajustes y en una ficha con pestañas, la barra que sale al cambiar algo (`save_bar`, `record_save_bar`). En cualquier otro formulario de una página, `form_actions(texto, icon=…, cancel=dirección)` de `_forms.html`: la acción y, después, *Cancelar*, a la izquierda. En una ventana es al revés: *Cancelar* antes y todo a la derecha (`.sw-modal-actions`).
- ***Cancelar*** es siempre un botón normal (`btn`), sin color ni icono. Solo va en rojo si corta algo en marcha, como una subida.
- ***Eliminar*** lo que se está viendo va al final de la pestaña donde se configura, en su zona (`danger_zone` y `danger_row` de `admin/_page.html`), que dice qué se pierde y qué se queda o por qué no se puede. Nunca en la cabecera, junto a lo de cada día.
- **El color del botón es el de su pregunta**: `btn-danger` si destruye o corta algo y `btn-warn` si se puede deshacer (desactivar, vaciar un índice).
- **Cerrar una sesión y revocar un token** se dibujan con `close_session` y `revoke_token` de `_forms.html`, iguales en la administración y en el perfil.
- **Lo que se enciende y se apaga es un interruptor**: `<label class="check">` con `data-field` (un ajuste) o `data-switch` (lo demás), o `<label class="switch">` en la cabecera de una tarjeta. Las casillas quedan para elegir filas de una lista, casillas de una tabla o detalles de una acción que se hace una vez.

## Añadir un idioma

1. Añade el código a `LOCALES` y su nombre a `LOCALE_NAMES` en `src/storageweb/i18n.py`, por ejemplo `"pt": "Português"`.
2. `python tools/i18n.py update` crea `locale/pt/LC_MESSAGES/messages.po` con todos los textos vacíos.
3. Tradúcelos, a mano, con Poedit o con Weblate.
4. `python tools/i18n.py check` y los tests: `test_templates_have_no_hardcoded_spanish` y los de páginas en inglés sirven de modelo para el idioma nuevo.
5. Actualiza el [ADR 0010](../arquitectura/decisiones/0010-internacionalizacion.md) si cambia la política.

## Añadir una opción de configuración

1. Añade la clave con su valor predeterminado en `settings/defaults.py` (`DEFAULTS`).
2. Regístrala en `settings/fields/` (`FIELDS`): su documentación (`doc`, para la referencia) y, si se edita en la web, su etiqueta (`label`, el mismo texto que el formulario), su página (`page`, una clave de `web/nav.py`) y los sinónimos del buscador (`words`). Un test falla si falta.
3. Si necesita validación o conversión, hazla en `settings/loader/` (`normalize`) y lanza `ConfigError` con un mensaje claro y la ruta del campo.
4. Si debe poder editarse desde la web, debe estar en una de las `RUNTIME_SECTIONS`. Añade el campo a la plantilla de su página (`web/templates/admin/settings/<sección>.html`) con `{{ origin('ruta') }}` en la etiqueta y `{{ lock('ruta') }}` en el control, y léelo en el parser de la sección (`web/views/settings/forms.py`).
5. Úsala con `settings()["seccion"]["clave"]` en la web, o recibiéndola como argumento en `core`. Su variable de entorno sale sola (`STORAGEWEB_<SECCIÓN>__<CLAVE>`).
6. Regenera la referencia: `python tools/gen_docs.py`.

## Añadir una migración de base de datos

1. Crea `src/storageweb/db/migrations/002_descripcion.sql` con el siguiente número. **Nunca** modifiques una migración ya publicada.
2. SQL válido para SQLite, sin `BEGIN`/`COMMIT` (se añaden solos). SQLite tiene un `ALTER TABLE` limitado; para cambios complejos, crea una tabla nueva, copia los datos y renómbrala. En ese caso empieza el archivo con la línea `-- foreign_keys: off`: si no, borrar la tabla vieja borraría en cascada sus filas relacionadas (sesiones, pertenencias…). El migrador comprueba las claves ajenas antes de confirmar (ejemplo: `007_open_sources.sql`).
3. Añade o actualiza las funciones del repositorio en `db/repositories/`.
4. Los tests de `tests/unit/test_migrations.py` comprueban la numeración y la idempotencia. Añade uno con datos si la migración los transforma.
5. Actualiza [Datos](../arquitectura/datos.md) y añade una nota en el `CHANGELOG.md`.

## Añadir un método de inicio de sesión

Los métodos (local, PAM, Entra ID…) se descubren solos: **una carpeta nueva** en `src/storageweb/providers/`, sin tocar las cuentas, los grupos, el login, el Resumen, la CLI ni los ajustes.

1. Crea `providers/mi_metodo/` con un módulo (por ejemplo `method.py`) que defina una subclase de `AuthMethod` (`providers/base.py`) con su `key`, su `label` y su configuración:

    ```python
    from ...i18n import _l
    from ...settings import checks
    from ...settings.auth_methods import AuthConfig
    from ...settings.fields import Field
    from ..base import AuthMethod, Identity


    def _validate(section, cfg):                      # normaliza en el sitio o lanza ConfigError
        section["groups"] = checks.str_list(section["groups"], "auth.ldap.groups", lower=True)


    class LdapMethod(AuthMethod):
        key = "ldap"                                  # auth.ldap y users.source = "ldap"
        label = "LDAP"
        description = _l("Directory accounts (LDAP)")
        password = True                               # entra con el formulario de usuario y contraseña
        provisions = True                             # crea la cuenta en el primer inicio de sesión
        external_groups = True                        # trae grupos (pertenencias sincronizadas)
        config = AuthConfig(
            key="ldap",
            defaults={"enabled": False, "url": "", "bind_password": "", "groups": []},
            fields={"enabled": Field(doc="Activar LDAP.", label="LDAP", page="auth"),
                    "url": Field(doc="`ldaps://servidor`.", label=_l("Server"), page="auth"),
                    "bind_password": Field(doc="Contraseña de la cuenta de servicio.", label=_l("Password"),
                                           page="auth"),
                    "groups": Field(doc="Grupos permitidos.", label=_l("Allowed groups"), page="auth")},
            validate=_validate, secrets=("bind_password",))

        def verify(self, section, user, username, password):
            ...                                       # Identity(username, groups=[…], role=None) o None
    ```

2. **Qué sabe hacer** (atributos de `AuthMethod`): `password` (con `verify`) o `sso` (con `login_button`, `begin`, `complete` y, si cierra sesión en el proveedor, `logout_url`); `stores_password`, `provisions`, `external_groups`, `lowercase_usernames` y `origins` (los orígenes de fuera a los que lleva su inicio de sesión, por ejemplo `("https://login.microsoftonline.com",)`: la CSP de la web los permite, y solo esos). Para *Seguridad → Inicio de sesión → Métodos de inicio de sesión* (una fila por método, sin plantilla que tocar): `description` (una línea), `icon` (un id de `_icons.html`), `order` (su sitio predeterminado en su grupo; el administrador lo cambia arrastrando, `security.login_order`, y `providers.in_order` lo aplica) y, opcional, `status(section)` → `(tono, texto)` cuando tiene algo que decir (Entra ID: el secreto a punto de caducar). *Probar una cuenta* ofrece los que publican `can_test()` (de forma predeterminada, los de contraseña que funcionan aquí) y les pide `check_password(section, user, username, password)` → `PasswordCheck` (`ok`, `reason`, `identity`, `groups`), **sin efectos**; de forma predeterminada sale de `verify`, y un método que sabe más (PAM: no existe, fuera de los grupos) lo cambia. `accounts.test_password` recorre con él el mismo camino que la entrada. Un método con grupos que declare `role_mappings` (más `default_role` y `sync_role_on_login`, como Entra ID o PAM) recibe el rol por sus grupos al entrar con contraseña (`accounts.password_role`, sobre `resolve_role`); si además publica su directorio (`directory()` con `search`), *Seguridad → Inicio de sesión* le da la tabla común de grupos y roles (`admin/group-picker.js` en modo `plain`, `signin.group_roles`) y el lector genérico del formulario guarda sus filas (`<método>_mapping_group`/`_role`). Opcional: `notices` (avisos del Resumen), `network_notes` (diagnóstico de red), `directory` (nombres y búsqueda de grupos). Mientras un método no existe puede anunciarse en `providers.UPCOMING` (`Upcoming`: clave, nombre, descripción, icono, `sso`): sale como *Próximamente* y deja de salir solo cuando se registra uno con su clave. `complete` lanza `AuthDenied` si la persona no puede entrar.

    Una **familia** de métodos (como OAuth2 / OpenID Connect, `providers/oidc/`) no es un método sino una lista de ellos
    que se dan de alta desde la web: una subclase de `AuthMethod` **sin `key`** cuya `AuthConfig` tiene `items` (el
    nombre de la lista: `auth.oidc.providers`) e `item_secrets` (los secretos de cada elemento, que `secretbox` cifra y
    `mask_secrets` tapa), con `family` (la clave de su configuración), `template` (su pestaña,
    `admin/settings/auth/<template>.html`) y un `from_item(elemento)` que devuelve el método con su clave propia
    (`oidc-<uid>`). `providers.sync(cfg)` los crea desde los ajustes efectivos (la web antes de cada petición, en
    `background.apply_process_settings`; la CLI en `cli/common.effective`) y desde entonces son métodos como los demás
    (`providers.methods()`, `providers.get`); su `section(cfg)` es su elemento de la lista, así que el código general
    lee siempre los ajustes de un método con `m.section(cfg)`, nunca con `cfg["auth"][m.key]`. Su formulario lo lee
    un `auth_forms.family_parser(<clave>)` (la lista entera), y su pestaña de dar de alta es
    `admin/settings/auth/<clave>_add.html` (con `add_label` y `add_hint`).
3. **Configuración**: sus valores predeterminados, la descripción de cada campo (`doc`, para la referencia; `label`, `page="auth"` y `words` para la web y el buscador), los secretos y su validación van en su `AuthConfig`. Se incorporan solos a `DEFAULTS["auth"]`, a la referencia generada y a las variables de entorno (`STORAGEWEB_AUTH__PAM__SERVICE`). Los métodos SSO usan además las opciones comunes `auto_provision`, `default_role`, `role_mappings` y `sync_role_on_login`.
4. **Ajustes**: sin hacer nada, su tarjeta en *Seguridad → Inicio de sesión* sale de `admin/settings/auth/_generic.html` (interruptor y campos de primer nivel) y el formulario se lee solo. Para una tarjeta propia, crea `admin/settings/auth/<método>.html` (y, si necesita formularios aparte, `<método>_forms.html`); para un formulario propio, registra un lector con `@auth_forms.form_parser("<método>")` en un módulo de `web/views/settings/` (como `entraid.py`).
5. **SSO**: las rutas `/auth/<método>/login` y `/auth/<método>/callback` ya existen. El botón del login sale de `login_button` (texto, clase CSS e icono del sprite).
6. **Dependencias**: impórtalas dentro de las funciones (como `providers/entraid/msal.py`) y declara un extra opcional en `pyproject.toml`.
7. **Tests**: `tests/unit/test_auth_methods.py` define dos métodos completos en el propio test (uno de contraseña y uno SSO) y comprueba la configuración, el login, el SSO, los grupos, el Resumen y la página de ajustes.

## Añadir una fuente de datos externa (un proveedor)

Todo lo de hablar con un servicio de fuera (OSV.dev, PyPI, npm, Telegram…) vive en **su carpeta** de `src/storageweb/providers/`: sus direcciones, su formato, sus errores y los enlaces a sus páginas. Si el servicio cambia, se arregla ahí y en ningún sitio más; quien lo usa (`core/advisories`, las notificaciones…) solo llama a sus funciones. El porqué, y qué se queda fuera (los almacenamientos y el SIEM), en el [ADR 0021](../arquitectura/decisiones/0021-servicios-de-fuera-en-proveedores.md).

1. Crea `providers/mi_fuente/__init__.py` con lo que se puede preguntar, en funciones que **nunca lanzan**: devuelven `{"ok": True, …}` o `{"ok": False, "error": …}`, y quien pregunta decide qué decir de cada error.
2. **Habla con internet solo por `storageweb.httpclient`**: `fetch_json(url, json=…)` para una fuente de datos (nunca lanza; `not_found`, `http`, `unreachable`, `too_large`, `not_json`), `fetch` si necesitas el código o las cabeceras, `request` si un error HTTP debe ser una excepción. No sigue redirecciones, tiene tiempo máximo y tamaño máximo, usa el TLS de `tls.py` y el proxy del sistema.
3. **Los enlaces se componen en el proveedor**, con identificadores que se validan (nunca un enlace que venga en la respuesta): `osv.advisory_url`, `osv.cve_url`, `pypi.project_page`.
4. **Tests**: `tests/helpers.fake_http(monkeypatch, answer)` sustituye el único punto por el que sale todo (`httpclient.transport`); `answer(method, url, body)` devuelve `(código, datos)` o una `HTTPFailure`. Sin él, `tests/conftest.no_internet` contesta «inalcanzable» a todo lo que no sea el propio equipo.
5. `tests/unit/test_network_boundary.py` falla si un módulo fuera de `httpclient`, `tls`, `siem`, `core/backends/` y los dos proveedores que hablan un protocolo propio (`providers/smtp`, el correo; `providers/entraid/msal.py`, la biblioteca de Microsoft) importa una biblioteca de red (`urllib.request`, `smtplib`, `socket`, `msal`…). Lo que aún no se haya pasado a un proveedor iría en su lista `PENDING`: al pasarlo, se quita de ahí.

Un **canal de notificaciones** es un proveedor igual (`smtp`, `msteams`, `telegram`, `webhook`), salvo que su función de enviar lanza su propio error con el motivo; `core/notifications/channels.py` lee los ajustes, lo llama y convierte ese error en el que se enseña en el historial.

## Añadir un tipo de almacenamiento remoto

Los tipos de ubicación (S3, SMB…) se descubren solos: basta con **un archivo nuevo** en `src/storageweb/core/backends/`, sin tocar el cargador de ajustes, las plantillas ni la documentación generada ([ADR 0014](../arquitectura/decisiones/0014-almacenamiento-externo.md)).

```python
# core/backends/webdav.py
from ...i18n import _l
from ...settings.location_types import LocationSchema, Option
from .base import RemoteBackend


class WebDAVBackend(RemoteBackend):
    schema = LocationSchema(
        type="webdav",                       # valor de storage.locations[].type
        label=_l("WebDAV (Nextcloud, ownCloud…)"), short_label="WebDAV",
        doc="Servidor WebDAV.",              # referencia generada (en español)
        place_title=_l("Server"), extra="webdav",
        options=(
            Option("url", _l("Address"), "URL del servidor.", kind="url", required=True),
            Option("username", _l("User"), "Usuario.", section="credentials"),
            Option("password", _l("Password"), "Contraseña.", kind="secret", section="credentials"),
        ),
    )

    @classmethod
    def connect(cls, location):              # una vez por proceso y ubicación
        try:
            import webdav3.client
        except ImportError as exc:
            raise cls.missing_library("webdavclient3") from exc
        ...

    @classmethod
    def create(cls, client, location, base, staging):
        return cls(client, base, staging)    # base = ruta de la carpeta dentro de la ubicación

    @classmethod
    def address(cls, location, path=""):
        return f"{location['url'].rstrip('/')}/{path}".rstrip("/")

    # + las operaciones de Backend: stat, listdir, open (con seek), mkdir, rename, delete, store,
    #   root_exists, ensure_root (ver core/backends/base.py y s3.py como ejemplo)
```

- **Opciones** (`Option.kind`): `text`, `path` (ruta relativa, sin `..`), `url`, `secret` (nunca se muestra; vacío al editar = se conserva), `bool` y `port`. Con ellas el cargador valida, la web pinta el formulario (`section`: `place` o `credentials`) y `tools/gen_docs.py` escribe la tabla del tipo.
- **Errores:** traduce los de la biblioteca a `BackendError` con un mensaje para el usuario; `FileNotFoundError` y `FileExistsError` se dejan pasar.
- **Dependencia:** impórtala dentro de `connect` y declárala como extra en `pyproject.toml` (y en `DOCKER_EXTRAS` de `tools/deps.py` si va en la imagen) y fíjala con `python tools/deps.py lock` ([dependencias fijadas](index.md#dependencias-fijadas)).
- **Tests:** un cliente falso en `tests/fakes.py` y el tipo en la batería común de `tests/unit/test_backends.py` (fixture `backend`). `tests/unit/test_location_types.py` muestra un tipo completo definido en el propio test.
- Después: `tools/i18n.py update` (y traducir) y `tools/gen_docs.py`.

## Añadir un endpoint de la API

1. Añade la ruta en `web/api/` (o un blueprint nuevo registrado en `web/__init__.py` con `json_api(bp)`, para que los errores salgan en JSON).
2. Descríbelo en `src/storageweb/web/api/openapi.yaml`. Un test compara las rutas de la aplicación con las de la especificación.
3. Ejecuta `python tools/gen_docs.py`.

## Añadir una acción auditada

Llama a `audit.log(conn, "mi_accion", objetivo, username=…, ip=…, detail=…)` añade la fila en `docs/referencia/auditoria.md` y escribe su frase en `SENTENCES` (`core/audit/sentences.py`): lo que se lee detrás del nombre de quien lo hizo («subió %(target)s»), en pasado, en el Resumen, la auditoría, *Bloqueos*, *Estado de la seguridad* y las fichas. Con dos frases, la segunda es para cuando no hay sobre qué. Un test busca todas las acciones del código y exige que estén documentadas, y otro, que cada una documentada tenga su frase: un código no se enseña a nadie.

## Añadir un comando a la CLI

1. Función `cmd_<nombre>(cfg, conn, args)` en el módulo de su grupo en `cli/` (`users.py`, `config.py`, `security.py`, `backup.py` o uno nuevo) con el decorador `@command("nombre", _l("Ayuda"), argumentos, order=…)` de `cli/common.py`. `argumentos(parser)` añade sus opciones; con `needs_db=False` la función recibe solo `args` y devuelve el código de salida. `cli/__init__.py` descubre los comandos solo.
2. Todos los textos con `_("…")` (también la ayuda de cada argumento), porque de ahí sale la [referencia](../referencia/cli.md). Después ejecuta `python tools/i18n.py update` y traduce.
3. Test en `tests/integration/system/test_cli.py` y `python tools/gen_docs.py`.

## Añadir un aviso al Resumen

En el módulo de `core` que sabe del asunto, registra una función con `@alerts.source("nombre", order=…)` (`core/alerts.py`). Recibe un `Context` (`cfg`, `boot`, `maint_state`, `locked`, `network`) y devuelve una lista de `alerts.alert(level, key, título, detalle, página, acción, ancla)`; `page` es una clave de `web/nav.py`. `collect` importa todo `core` antes de recorrer el registro. Ejemplos: `_missing_folders` en `core/shares.py`, `_stale_backups` en `core/maintenance.py`. Los métodos de inicio de sesión aportan los suyos con `AuthMethod.notices`.

## Añadir una tarea de mantenimiento

Con `@maintenance.task("nombre", every=lambda cfg: horas, order=…)` sobre una función `(conn, cfg)` en su módulo de `core` (ejemplo: `cleanup` en `core/blocking/`). `every` devuelve cada cuántas horas toca según los ajustes (`0` = apagada). `run_due` las ejecuta en el hilo de mantenimiento, apunta cuándo se hizo cada una en `state:maintenance` y, si una falla, la registra y sigue con las demás.

## Añadir algo al buscador (Ctrl+K)

En el módulo web de la página: `search.action(icono, _l("Título"), endpoint, args, ancla, sinónimos, order=…)` para una acción frecuente, y `@search.provider("tipo", _l("Grupo"), order=…)` sobre `fn(terms, conn, cfg)` que devuelve `search.item(...)` para buscar entidades (usa `search.matches`, que no distingue tildes). Ejemplos: usuarios en `web/views/admin/users.py`, ubicaciones en `web/views/locations.py`.
