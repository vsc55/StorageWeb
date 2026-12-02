# Desarrollo

## Entorno

=== "VS Code"

    1. **Tasks: Run Task → StorageWeb: crear entorno .venv**: crea `.venv` e instala las [dependencias fijadas](#dependencias-fijadas) y el paquete en modo editable.
    2. **StorageWeb: crear usuario de pruebas**: pregunta el nombre y el rol (por defecto `admin`).
    3. **Ctrl+Shift+B** → servidor de pruebas en http://127.0.0.1:5080, que se **reinicia solo** al cambiar `.py`, la configuración o las plantillas.
    4. **F5 → Depurar servidor**: con breakpoints, sin recarga automática.

=== "Terminal"

    ```bash
    python -m venv .venv && .venv/bin/python tools/deps.py sync     # en Windows: .venv\Scripts\python
    storageweb --config config/config.dev.json user-add admin --role admin
    storageweb --config config/config.dev.json serve --dev
    ```

`config/config.dev.json` guarda todo en `.dev/` (ignorado por git), funciona con HTTP y crea las carpetas compartidas. Usa el puerto 5080, no el 8080 de serie: en Windows, Hyper-V (WSL, Docker Desktop) reserva al arrancar rangos de puertos que a menudo incluyen el 8080, y entonces no se puede usar («Intento de acceso a un socket no permitido…»; `netsh interface ipv4 show excludedportrange protocol=tcp` los enseña).

Con `--dev`, cada página deja en la **consola del navegador** un grupo plegado «StorageWeb <versión> · <vista>»
(`static/js/debug.js`): la aplicación y su versión (también Python y Flask), la vista y la ruta, la persona con su rol y
sus permisos, el idioma, el tema y el perfil de ajustes, lo que tardó el servidor y los tiempos del navegador (primer
byte, DOM listo, carga completa) y una tabla con cada script y hoja de estilos (tiempo, tamaño, si vino de la caché).
Queda en `SW.debug` para mirarlo a mano (`SW.debug.help()`). La respuesta lleva además `Server-Timing` (en *Red →
Tiempos*). Sin `--dev` no se añade nada: la versión no se enseña.

La píldora **DEV** (abajo a la izquierda; se arrastra, Ctrl+Mayús+D) abre un panel con pestañas:

| Pestaña | Qué enseña |
|---|---|
| Página | La vista y las plantillas (con enlace para **abrirlas en VS Code**), la persona, el idioma; el tiempo del servidor **partido** (SQL, plantillas, la vista y lo demás), los avisos y los tiempos del navegador |
| SQL | Cada consulta con lo que tardó (hasta la primera fila) y sus parámetros y **de dónde sale** (el fichero y la línea de StorageWeb que la pidió, con enlace a VS Code); arriba, las **repetidas** (la misma consulta varias veces: ¿una por fila?); en ámbar, las de 20 ms o más |
| Servidor | Las últimas 60 peticiones al servidor, **también las de detrás** (las acciones que no recargan, las filas de una tabla, los envíos que redirigen): cada una con su estado, tiempo y consultas, y lo que dejó: los **eventos de auditoría**, las **notificaciones** puestas en cola, los mensajes del **log** y los textos sin traducir; «Copiar como curl» |
| Sesión | Lo que hay en la sesión de Flask, con los secretos tapados (tokens, códigos, el identificador de la sesión…) |
| Ajustes | En una página de ajustes, cada campo con su valor, su **origen** (de serie, web, config.json o entorno) y si está bloqueado |
| Peticiones · Navegación · Errores | Cada `fetch` (con «curl» para copiarla como orden, la cookie de la sesión en `$SESSION`), cada navegación sin recargar, los errores de JavaScript, promesas y CSP |
| Componentes | Los componentes registrados (`SW.component`) con cuántos elementos tienen y cuántos sin preparar; pasando el ratón, se señalan en la página |
| Elemento | «¿De qué plantilla sale esto?» y «¿de dónde sale este estilo?»: elige un elemento y salen las plantillas y bloques que lo pintan, de fuera a dentro (con enlace a VS Code; el servidor deja marcas `<!--sw-tpl nombre-->` en el HTML), y las reglas que le aplican, de qué fichero, con su especificidad y en el orden en que ganan; tachado, lo que pisa otra |
| Textos | Los textos que salen **sin traducir** en esta página (del servidor y de `SW.t`), señalados en la página |
| Accesibilidad | Lo básico: botones y enlaces sin nombre, imágenes sin `alt`, campos sin etiqueta, ids repetidos |
| Ver como | Otro tema (solo esta página), otro idioma (`?_lang=en`, se recuerda hasta «El de siempre»), otros anchos (en una ventana aparte) y **otra persona o un rol** (`?_as=user:<uid>` o `?_as=role:<clave>`, `?_as=off` para volver; solo si entraste como administrador, y lo que hagas lo haces como ella) |
| Correo de prueba | Las notificaciones **no se envían**: se guardan aquí (correo y Microsoft 365 con su HTML para verlo, Telegram, Teams, webhook). Se puede apagar para enviar de verdad |
| Simular | Las siguientes peticiones más lentas (+3 s) o con un error (500, 503, 404…), y **adelantar el reloj** de la aplicación (+1, +7, +30 días: caducidades, papelera, avisos; caducan también las sesiones) |
| Segundo plano | El programador (si está en marcha, la última vuelta, la siguiente), los trabajos y las tareas de mantenimiento, con «Ejecutar» |
| Cachés | Lo que guarda el proceso en memoria y «Vaciar todas» (las mismas que vacía una restauración, las traducciones y Telegram) |
| Datos · Almacenamiento · SW | Los bloques JSON de la página, lo que guarda en `localStorage` y las ayudas `SW` |

La píldora **avisa sin abrirla**: en rojo si hay errores; en ámbar si hay consultas repetidas, más de 40 o una respuesta de más de 500 ms, textos sin traducir o componentes sin preparar (el porqué, al pasar el ratón), y también mientras ves como otra persona, simulas algo o el reloj va adelantado. En la cabecera del panel, **Recargar CSS** (Ctrl+Mayús+S) vuelve a pedir las hojas de estilo sin recargar la página. Lo del servidor lo recoge `web/devtools.py`, que solo instala `serve --dev`; `/_dev/` (peticiones, correo de prueba, simular, reloj, segundo plano, cachés) solo contesta desde el propio equipo. Desde la consola, `SW.debug.help()`.

## Dependencias fijadas

`pyproject.toml` declara **rangos** (`Flask>=3.0,<4`…): es lo que necesita quien instala el paquete con pip, deb o rpm.
Lo que se instala aquí está **fijado** en `requirements/`, con la versión exacta de cada paquete, también los que
llegan como dependencia de otro, y el hash SHA-256 de cada archivo publicado de esa versión:

| Archivo | Qué lleva | Dónde se usa |
|---|---|---|
| `requirements/dev.txt` | Todo: la aplicación, sus extras, `dev`, `docs` y lo que construye el paquete | El `.venv` y el CI |
| `requirements/app.txt` | La aplicación y los extras de la imagen (S3, SMB, SFTP, Azure) | La imagen Docker |
| `requirements/build.txt` | Lo que construye el wheel (`setuptools`) | La imagen Docker y el build de las versiones |

Se instalan con `pip --require-hashes --only-binary=:all:`: ninguna instalación toma una versión distinta de la
probada ni un archivo distinto del que se fijó (una versión nueva maliciosa, un archivo cambiado o añadido después a
esa versión, un mirror manipulado), y nada se construye desde el código fuente con herramientas sin fijar. Valen en
Windows, Linux y macOS con Python 3.12, 3.13 y 3.14; lo que solo usa un sistema lleva su marcador
(`python-pam ; sys_platform != "win32"`).

Qué es cada una, para qué la usa StorageWeb y su versión fijada: [Dependencias](../referencia/dependencias.md) (generada).

**No se actualizan solas**: se revisan y se autorizan a mano, con las tareas de VS Code o con `tools/deps.py`:

| Tarea de VS Code | Orden | Qué hace |
|---|---|---|
| *StorageWeb: revisar y actualizar dependencias* | `python tools/deps.py review --min-days 7` | Busca todo lo que tiene versión nueva, **Python y las bibliotecas JavaScript** de `static/vendor/` (Mermaid, highlight.js, Scalar), en una lista numerada: la versión fijada, la nueva (la más nueva que se puede usar con lo demás) y los días que lleva publicada. Las de menos de esos días (7, 14 o 0; una versión maliciosa suele detectarse y retirarse en los primeros días) salen marcadas como **recientes**, pero se pueden elegir; una biblioteca con un aviso de seguridad en la versión fijada se marca también. Aparte, **sin número**, lo que tiene una versión aún más nueva que no se puede usar y por qué (`python-dateutil 4.0.0: botocore pide <3`, o el rango de `pyproject.toml`). **Pregunta cuáles actualizar** (`r` las recomendadas, `t` todas, `n` ninguna o números: `1,3,5-7`) y **las actualiza**: en Python, `requirements/*.txt` con sus hashes y el `.venv`; en JavaScript, descarga el paquete del registro de npm, comprueba su huella y reescribe la versión y las huellas en `tools/vendor.py`, `vendor.json` y, si es Scalar, `docs/referencia/explorador.html`. Lo no elegido no cambia. Si una necesita otra (el `boto3` nuevo pide su `botocore`), dice cuál y pregunta si se añade; si algo falla, no deja nada a medias. |
| *StorageWeb: sincronizar .venv con las dependencias fijadas* | `python tools/deps.py sync` | Deja el `.venv` exactamente como `requirements/dev.txt`: instala con hashes y quita lo que sobra. |

Tras actualizar: revisa el CHANGELOG de lo actualizado, pasa los tests y haz commit de `requirements/` (y de
`static/vendor/`, `tools/vendor.py` y `explorador.html` si cambió una biblioteca). Sin preguntar:
`python tools/deps.py outdated` solo lista lo de Python, `update` lo actualiza todo, y `python tools/vendor.py
--outdated` lista lo de JavaScript. Para **añadir** una dependencia,
ponla en `pyproject.toml` y ejecuta `python tools/deps.py lock`, que rehace los archivos sin cambiar lo que ya estaba
fijado. `python tools/deps.py check` (también en el CI y en `tests/unit/test_deps.py`, sin red) comprueba que los
archivos cubren `pyproject.toml` y que todo lleva hash.

## Estructura

```
src/storageweb/   settings · db · providers (local/ · pam/ · entra/) · core · web (views, api, templates, static) · cli/
tests/            unit/ (sin Flask) · integration/ (app completa) · helpers.py · sso_helpers.py
docs/             esta documentación (MkDocs)
tools/            gen_docs.py · i18n.py · deps.py (dependencias fijadas) · vendor.py · build_vsix.py ·
                  screenshots/ (demo.py · capture.mjs · compare_css.py: capturas de la documentación y comparar CSS)
requirements/     dev.txt · app.txt · build.txt (versiones y hashes fijos: tools/deps.py)
packaging/        install.sh · build.sh · nfpm · systemd · nginx · apache · docker · gentoo
```

Las capas y el porqué de esta organización están en [Arquitectura](../arquitectura/index.md).

## Convenciones

- **Capas:** `core`, `db`, `providers` y `settings` **no importan Flask**. Los repositorios reciben la conexión como primer argumento (`users.get_by_id(conn, uid)`). En las vistas, la conexión se obtiene con `web.context.get_db()` y la configuración con `web.context.settings()`.
- **Errores de negocio** como excepciones propias (`AccountError`, `UploadError`, `BackupError`, `ConfigError`), que la capa web traduce a HTTP.
- **Seguridad primero:**
  - toda ruta que venga del usuario pasa por `resolve_inside` o `resolve_entry`, y todo nombre por `safe_filename`;
  - cada acción comprueba permisos en el servidor;
  - las acciones relevantes se registran con `audit.log` y se documentan en la [referencia de auditoría](../referencia/auditoria.md); hay un test que lo exige.
- **Textos e idiomas:** todo texto visible pasa por `_()` y está escrito **en inglés** (es la clave del catálogo); la traducción al español va en `locale/es/LC_MESSAGES/messages.po`. Más detalle en [Textos y traducciones](extender.md#textos-y-traducciones). Los logs se escriben en inglés y no se traducen. La documentación está en español.
- **Compatibilidad:** Python 3.9+ (`from __future__ import annotations`) y Linux, Windows y macOS (`pathlib`, nada de rutas con `/` a mano).
- **Estilo:** líneas de hasta 100–110 caracteres, docstrings en los módulos y en las funciones no evidentes.
- **La web no se recarga:** el JavaScript de las páginas son componentes (`SW.component`), nunca escuchas puestas a mano al arrancar; ver [JavaScript de una página](extender.md#javascript-de-una-pagina-componentes). Ninguna acción recarga la página: los botones responden en su sitio (`data-quiet`).
- **CSS:** por temas en `static/css/admin/`, todos cargados y en su orden; un cambio que no debería verse se comprueba comparando los estilos calculados antes y después ([Estilos (CSS)](extender.md#estilos-css)).
- **JavaScript de terceros:** Mermaid (diagramas del visor), highlight.js (colores del código) y Scalar (el explorador de la API, `/api/v1/docs`), copiados en `src/storageweb/web/static/vendor/` con `python tools/vendor.py`. El script descarga una versión fija del registro de npm, comprueba su huella SHA-512 y extrae solo los ficheros que se usan, sin npm ni pnpm y sin ejecutar nada del paquete. Las huellas de los ficheros extraídos están en el script: `tools/vendor.py --check` (también lo hace un test) avisa si alguien los cambia a mano. Para actualizarlo, cambia la versión y la huella del paquete en el script y ejecútalo. **Avisos de versiones nuevas:** `python tools/vendor.py --outdated` consulta el registro de npm y dice si hay una versión estable más nueva con al menos dos semanas o avisos de seguridad que afecten a la fijada (con lo que hay que poner en el script para actualizar; sale con `3` si hay algo). Lo ejecuta cada lunes la CI (`.github/workflows/vendor.yml`), que abre un aviso en GitHub o comenta en el que ya esté abierto. El servidor nunca consulta nada fuera. La página del explorador en la web de la documentación (`docs/referencia/explorador.html`) carga Scalar de jsDelivr con la misma versión y su huella SRI: un test (`tests/integration/test_api_docs.py`) exige que coincidan con lo de `tools/vendor.py`.

## Tests

```bash
python -m pytest -q                # todos (~1000 tests, ~10 min)
python -m pytest -q tests/unit     # unitarios, ~3 s
python -m pytest -q -k uploads     # filtrar
```

- **`tests/unit/`:** lógica pura con SQLite directo (fixture `db_conn`): settings, migraciones, cuentas, OAuth2, subidas, copias, i18n, empaquetado y documentación.
- **`tests/integration/`:** la aplicación con el cliente de pruebas de Flask. Fixtures `make_app(overrides)`, `logged` (usuario `ana`) y `admin` (usuario `root`). Entra ID se simula sustituyendo `oauth2._http_post` (fixture `token_endpoint`).
- **`tests/browser/`:** tests en un **navegador de verdad** (Edge o Chrome sin ventana, `*.test.mjs` con `node --test`), lanzados por `tests/integration/test_browser.py` contra un servidor real con sus datos: explorador y selección, el modal propio, cargar más al bajar y el filtro del servidor, el diagrama Mermaid en su marco aislado, el editor con Ctrl+S, el buscador Ctrl+K y la barra de guardar de los ajustes. **Cualquier error de la consola** (JavaScript o una violación de la CSP) los hace fallar. Manejan el navegador con `tools/cdp.mjs` (el mismo que usan las capturas de la documentación; sin dependencias, sin npm). Necesitan Node 18+ y Edge o Chrome (`STORAGEWEB_BROWSER` para elegir otro); sin ellos se omiten, salvo con `STORAGEWEB_REQUIRE_BROWSER=1`, que lo exige (la CI en Linux).
- **CI:** los tests se ejecutan en Ubuntu, Windows y macOS con la última versión de Python (3.14). Las anteriores que admite el proyecto (desde 3.9) no se prueban en el CI: ojo con sintaxis o bibliotecas que no existan en ellas. Los tests con symlinks se omiten donde el sistema no permite crearlos.

Siguiente: [Extender StorageWeb](extender.md) · [Documentación](documentacion.md) · [Releases](releases.md).
