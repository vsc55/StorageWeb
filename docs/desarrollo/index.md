# Desarrollo

## Entorno

=== "VS Code"

    1. **Tasks: Run Task → StorageWeb: crear entorno .venv**: crea `.venv` e instala las [dependencias fijadas](#dependencias-fijadas) y el paquete en modo editable.
    2. **StorageWeb: crear usuario de pruebas**: pregunta el nombre y el rol (predeterminado: `admin`).
    3. **Ctrl+Shift+B** → servidor de pruebas en http://127.0.0.1:5080, que se **reinicia solo** al cambiar `.py`, la configuración o las plantillas.
    4. **F5 → Depurar servidor**: con breakpoints, sin recarga automática.

=== "Terminal"

    ```bash
    python -m venv .venv && .venv/bin/python tools/deps.py sync     # en Windows: .venv\Scripts\python
    storageweb --config config/config.dev.json user-create admin --role admin
    storageweb --config config/config.dev.json serve --dev
    ```

`config/config.dev.json` guarda todo en `.dev/` (ignorado por git), funciona con HTTP y crea las carpetas compartidas. Usa el puerto 5080, no el 8080 de forma predeterminada: en Windows, Hyper-V (WSL, Docker Desktop) reserva al arrancar rangos de puertos que a menudo incluyen el 8080, y entonces no se puede usar («Intento de acceso a un socket no permitido…»; `netsh interface ipv4 show excludedportrange protocol=tcp` los enseña).

Con `--dev`, cada página deja en la **consola del navegador** un grupo plegado «StorageWeb <versión> · <vista>»
(`static/js/debug.js` y sus piezas en `static/js/debug/`): la aplicación y su versión (también Python y Flask), la vista y la ruta, la persona con su rol y
sus permisos, el idioma, el tema y el perfil de ajustes, lo que tardó el servidor y los tiempos del navegador (primer
byte, DOM listo, carga completa) y una tabla con cada script y hoja de estilos (tiempo, tamaño, si vino de la caché).
Queda en `SW.debug` para mirarlo a mano (`SW.debug.help()`). La respuesta lleva además `Server-Timing` (en *Red →
Tiempos*). Sin `--dev` no se añade nada: la versión no se enseña.

La píldora **DEV** (abajo a la izquierda; se arrastra, Ctrl+Mayús+D) abre un panel. Arriba están el **Resumen** y cuatro grupos, cada uno con el número de sus avisos: **Esta página** (Página, Elemento, Componentes, Textos, Accesibilidad, Datos), **Servidor** (SQL, Consola SQL, Perfil, Servidor, Sesión, Ajustes, Segundo plano, Cachés), **Navegador** (Peticiones, Navegación, Errores, Al día, Estáticos, Almacenamiento, SW) y **Probar** (Ver como, Simular, Proxy inverso, Frenos, Correo de prueba). Debajo van las pestañas del grupo abierto, con sus números. Al volver a un grupo se abre la pestaña que dejaste, y el panel recuerda la última herramienta usada en la pestaña del navegador. El **buscador** «Ir a…» (Ctrl+Mayús+F) encuentra una herramienta por su nombre o por lo que hace: «correo», «reloj», «lento», «css»… Se mueve con las flechas y se abre con Enter.

| Pestaña | Qué enseña |
|---|---|
| Resumen | Una ficha por herramienta, por grupos, con su número y su estado, en ámbar o rojo las que avisan. Al pulsar una se abre esa herramienta |
| Página | La vista y las plantillas (con enlace para **abrirlas en VS Code**), la persona, el idioma; **cómo cambió respecto a la carga anterior** de la misma página (consultas y tiempo: una regresión se ve al momento, en ámbar si suben 5 consultas o 200 ms); el tiempo del servidor **partido** (SQL, plantillas, la vista y lo demás), los tiempos del navegador y **lo que recibe cada plantilla** (sus variables) |
| SQL | Cada consulta con lo que tardó (hasta la primera fila) y sus parámetros y **de dónde sale** (el archivo y la línea de StorageWeb que la pidió, con enlace a VS Code); arriba, las **repetidas** (la misma consulta varias veces: ¿una por fila?); en ámbar, las de 20 ms o más. **El plan** de cada una (`EXPLAIN QUERY PLAN`; «Comprobar el plan de todas»): «índice ✓» o «⚠ recorre la tabla», y el plan entero al pulsarlo |
| Consola SQL | Una consulta contra la base de datos de este servidor, **solo para leer** (`mode=ro`, sin `ATTACH`): las primeras 200 filas, 3 s como mucho; Ctrl+Enter, «Ver el plan» y las anteriores |
| Perfil | «Perfilar esta página» la carga otra vez con `?_profile=1` (el perfilador de Python): las funciones de StorageWeb por tiempo total, también las plantillas compiladas, y el resto por tiempo propio, con enlace a VS Code |
| Servidor | Las últimas 60 peticiones al servidor, **también las de detrás** (las acciones que no recargan, las filas de una tabla, los envíos que redirigen): cada una con su estado, tiempo y consultas, y lo que dejó: los **sucesos de auditoría**, las **notificaciones** puestas en cola, los mensajes del **log** y los textos sin traducir; «Copiar como curl» |
| Sesión | Lo que hay en la sesión de Flask, con su forma y los secretos tapados a cualquier nivel (tokens, códigos, el identificador de la sesión…) |
| Ajustes | En una página de ajustes, cada campo con su valor, su **origen** (de forma predeterminada, web, config.json o entorno) y si está bloqueado |
| Peticiones · Navegación · Errores | Cada `fetch` (con «curl» para copiarla como orden, la cookie de la sesión en `$SESSION`), cada navegación sin recargar, los errores de JavaScript, promesas y CSP y **los errores del servidor** (un 500, también de una petición de detrás) con su **traza**, cada línea con enlace a VS Code y marcada la última de StorageWeb |
| Al día | Las páginas que se ponen al día solas (`static/js/live.js`): qué vigila esta, su versión, cada cuánto pregunta y si mira el disco por fuera; cada pregunta con lo que contestó el servidor y lo que hizo la página (nada, se actualizó o avisó, y por qué estaba «a medias»); lo que sabe el contador del servidor de cada cosa vigilada. «Preguntar ya», «Simular un cambio aquí» y «Mirar el disco ya» para probarlo |
| Estáticos | Los archivos de JavaScript y CSS que cargó la página frente a los que hay ahora en el servidor: cuáles son antiguos y hay que recargar |
| Componentes | Los componentes registrados (`SW.component`) con cuántos elementos tienen y cuántos sin preparar; pasando el ratón, se señalan en la página |
| Elemento | «¿De qué plantilla sale esto?» y «¿de dónde sale este estilo?»: elige un elemento («⌖ Elegir elemento» en la cabecera) y salen las plantillas y bloques que lo pintan, de fuera a dentro (con enlace a VS Code; el servidor deja marcas `<!--sw-tpl nombre-->` en el HTML) y lo que recibe la plantilla; **sus medidas** (caja, margen, borde, relleno, la distancia al anterior, al siguiente y a los bordes de su padre), que se pueden ver sobre la página (naranja margen, verde relleno, azul contenido) con una **rejilla de 8 px**; y las reglas que le aplican, de qué archivo, con su especificidad y en el orden en que ganan; tachado, lo que pisa otra |
| Textos | Los textos que salen **sin traducir** en esta página (del servidor y de `SW.t`), señalados en la página |
| Accesibilidad | Lo básico: botones y enlaces sin nombre, imágenes sin `alt`, campos sin etiqueta, ids repetidos y el **contraste** de cada texto con su fondo (WCAG AA: 4.5:1, 3:1 en letra grande; con fondo de imagen o degradado no se mide); «Contraste en claro y en oscuro» lo mide en los dos temas |
| Ver como | Otro tema (solo esta página), otro idioma (`?_lang=en`, se recuerda hasta «El de siempre»), otros anchos (en una ventana aparte) y **otra persona o un rol** (`?_as=user:<uid>` o `?_as=role:<clave>`, `?_as=off` para volver; solo si entraste como administrador, y lo que hagas lo haces como ella). El **pseudo-idioma** (`?_lang=pseudo`): cada texto traducible sale cambiado y un tercio más largo, «[Ŝàvé ~~]»; lo que sale normal no pasa por `_()` o `SW.t`, y lo que se corta o se sale no cabrá en otro idioma |
| Correo de prueba | Las notificaciones **no se envían**: se guardan aquí (correo y Microsoft 365 con su HTML para verlo, Telegram, Teams, webhook). Se puede apagar para enviar de verdad. «Un aviso de ejemplo» escribe el de cualquier suceso por todos los canales, con datos de ejemplo, sin provocarlo |
| Simular | Las siguientes peticiones más lentas (+3 s) o con un error (500, 503, 404…), **adelantar el reloj** de la aplicación (+1, +7, +30 días: caducidades, papelera, avisos; caducan también las sesiones) y **vulnerabilidades (CVE) y versiones nuevas simuladas** en varias bibliotecas (una crítica, dos altas, una moderada, una baja, con su CVE; versiones nuevas en otras cuatro; en lo que pide StorageWeb, un extra, una dependencia de otra y una de JavaScript): en las comprobaciones siguientes o ya en el último resultado, y «Quitarlas» devuelve el real; y **PAM simulado** (`/_dev/pam`, `providers/pam.simulate`): PAM cuenta como disponible aunque el servidor sea Windows, con tres cuentas de ejemplo de contraseña `demo` (`juan`, `admin` —en `wheel` y `sudo`— e `invitado`), para ver su pestaña, usar *Probar una cuenta* y entrar con ellas; la página se recarga sola al encenderlo o apagarlo; sigue tras reiniciar el servidor (una marca en `data_dir`) y, al apagarlo, si PAM estaba encendido desde la web se apaga |
| Proxy inverso | Simula **uno o varios proxies inversos** delante: cada petición de tu navegador (no las del panel ni los archivos) llega como si pasara por ellos (quien conecta es el último; `X-Forwarded-For` lleva el usuario y los de antes; `X-Forwarded-Proto/Host`, uno por proxy). La IP del usuario, los proxies (añadir delante o detrás, reordenar, quitar), escenarios de un clic (nginx en este equipo, CDN + nginx, Docker + Traefik, balanceador + nginx, un proxy en otra red), una `X-Forwarded-For` falsa del navegador y que lleguen como HTTPS; la vista previa de las cabeceras. Si el servidor arrancó sin `server.behind_proxy`, «como si estuviera activado» (marcado de forma predeterminada) lo hace solo en ese proceso. Para probar *Red y HTTPS → Ahora*, la IP real y los bloqueos sin montar un nginx (`devtools._ProxySim`, `/_dev/proxy`) |
| Frenos | Las cuentas y direcciones frenadas o bloqueadas por intentos fallidos, para verlas y quitarlas (una o todas), y **simularlas**: frenar una dirección o una cuenta, o bloquear una cuenta |
| Segundo plano | El programador (si está en marcha, la última vuelta, la siguiente), los trabajos y las tareas de mantenimiento, con «Ejecutar» |
| Cachés | Lo que guarda el proceso en memoria y «Vaciar todas» (las mismas que vacía una restauración, las traducciones y Telegram) |
| Datos · Almacenamiento · SW | Los bloques JSON de la página, lo que guarda en `localStorage` y las ayudas `SW` |

Los valores con forma (Datos, Sesión, Almacenamiento y lo que recibe cada plantilla) se ven en **árbol**: una columna con el tipo (texto, número, sí/no, nulo, fecha —con «hace 20 min»—, objeto {n}, lista [n]), cada objeto o lista se abre en su sitio (los de una o dos claves, ya abiertos), una lista de objetos con las mismas claves se abre como tabla y «Abrir todo» / «Cerrar todo». Al pulsar una fila, su valor entero sale a la derecha con «Copiar JSON» (al pulsar su nombre se copia la ruta) y una lupa para buscar dentro.

**Ver lo tapado.** Lo secreto (tokens, códigos, contraseñas, el identificador de la sesión…) sale como `••••` en Sesión y Ajustes; un número, un sí/no o un nulo nunca se tapa. En SQL, los parámetros de las consultas a `sessions` (llevan el identificador de la sesión) salen tapados. Al pulsar un «•••• mostrar», el panel pide una vez el **«Debugger PIN»** que escribe Werkzeug en la terminal al arrancar `serve --dev` (el de su consola: quien lo tiene ya puede ejecutar código en el servidor, así que no da nada más; si está apagado con `WERKZEUG_DEBUG_PIN=off`, el panel escribe allí un código propio) y, durante 15 minutos, cada valor tapado se ve al pulsarlo («Bloquear ya» lo corta antes). El valor se pide al servidor en ese momento: no va en la página, ni en «Copiar todo». Cinco códigos mal seguidos obligan a esperar un minuto.

El panel tiene una **altura fija**, la misma en todas las pestañas: se cambia arrastrando su borde de arriba (se recuerda; doble clic, la predeterminada).

**Copiar** copia la pestaña como texto con tabuladores, con la página y la pestaña delante. **Copiar para IA** la copia en Markdown con lo que hace falta para encontrar el fallo en el código: la página, la vista con su archivo y línea, las plantillas, la persona, el idioma y el tema y, en cada fila, lo que la sitúa (de un aviso de accesibilidad, el selector del elemento, la plantilla que lo pinta, su HTML, los colores y la regla CSS que se los da; de una consulta, de dónde sale y su plan; de un error del servidor, su traza). Desde la consola, `SW.debug.ai()`.

La píldora **avisa sin abrirla** y dice qué es («⚠ 2 errores», «⚠ 1 aviso»): en rojo si hay errores; en ámbar si hay consultas repetidas, más de 40 o una respuesta de más de 500 ms, textos sin traducir o componentes sin preparar (el porqué, al pasar el ratón), y también mientras ves como otra persona, simulas algo o el reloj va adelantado. Al pulsarla con errores se abre Errores; con avisos, el Resumen. Los errores de las extensiones del navegador salen en gris y no cuentan. En la cabecera del panel, **Recargar CSS** (Ctrl+Mayús+S) vuelve a pedir las hojas de estilo sin recargar la página y, con **en vivo** marcado (predeterminado), lo hace solo cada vez que guardas un archivo de `static/css`. Lo del servidor lo recoge `web/devtools/`, que solo instala `serve --dev`; `/_dev/` (peticiones, correo de prueba, simular, proxy inverso, reloj, segundo plano, cachés) solo contesta desde el propio equipo. Desde la consola, `SW.debug.help()`.

## Dependencias fijadas

`pyproject.toml` declara **rangos** (`Flask>=3.0,<4`…): es lo que necesita quien instala el paquete con pip, deb o rpm.
Lo que se instala aquí está **fijado** en `requirements/`, con la versión exacta de cada paquete, también los que
llegan como dependencia de otro, y el hash SHA-256 de cada archivo publicado de esa versión:

| Archivo | Qué lleva | Dónde se usa |
|---|---|---|
| `requirements/dev.txt` | Todo: la aplicación, sus extras, `dev`, `docs` y lo que construye el paquete | El `.venv` y el CI |
| `requirements/app.txt` | La aplicación y los extras de la imagen (S3, SMB, SFTP, Azure, miniaturas, PDF, SAML, LDAP, MSAL, PostgreSQL y MySQL) | La imagen Docker |
| `requirements/build.txt` | Lo que construye el wheel (`setuptools`) | La imagen Docker y el build de las versiones |

Se instalan con `pip --require-hashes --only-binary=:all:`: ninguna instalación toma una versión distinta de la
probada ni un archivo distinto del que se fijó (una versión nueva maliciosa, un archivo cambiado o añadido después a
esa versión, un mirror manipulado), y nada se construye desde el código fuente con herramientas sin fijar. Valen en
Windows y Linux con Python 3.15; lo que solo usa un sistema lleva su marcador
(`python-pam ; sys_platform == "linux"`).

Qué es cada una, para qué la usa StorageWeb y su versión fijada: [Dependencias](../referencia/dependencias.md) (generada).

**No se actualizan solas**: se revisan y se autorizan a mano, con las tareas de VS Code o con `tools/deps.py`:

| Tarea de VS Code | Orden | Qué hace |
|---|---|---|
| *StorageWeb: revisar y actualizar dependencias* | `python tools/deps.py review --min-days 7` | Busca todo lo que tiene versión nueva, **Python y las bibliotecas JavaScript** de `static/vendor/` (Mermaid, highlight.js, Scalar), en una lista numerada: la versión fijada, la nueva (la más nueva que se puede usar con lo demás) y los días que lleva publicada. Las de menos de esos días (7, el mismo plazo que la página *Vulnerabilidades* y `tools/vendor.py`; 14 o 0; una versión maliciosa suele detectarse y retirarse en los primeros días) salen marcadas como **recientes**; si entre la fijada y esa hay otra que ya lleva esos días, se **recomienda** esa (la de hoy sale debajo, marcada) y es la que se fija al elegirla; `3+` elige la última aunque sea reciente. Una biblioteca con un aviso de seguridad en la versión fijada se marca también. Aparte, **sin número**, lo que tiene una versión aún más nueva que no se puede usar y por qué (`python-dateutil 4.0.0: botocore pide <3`, o el rango de `pyproject.toml`). **Pregunta cuáles actualizar** (`r` las recomendadas, `t` todas, `n` ninguna o números: `1,3+,5-7`) y **las actualiza**: en Python, `requirements/*.txt` con sus hashes y el `.venv`; en JavaScript, descarga el paquete del registro de npm, comprueba su huella y reescribe la versión y las huellas en `tools/vendor.py` y `vendor.json`. Lo no elegido no cambia. Si una necesita otra (el `boto3` nuevo pide su `botocore`), dice cuál y pregunta si se añade; si algo falla, no deja nada a medias. |
| *StorageWeb: sincronizar .venv con las dependencias fijadas* | `python tools/deps.py sync` | Deja el `.venv` exactamente como `requirements/dev.txt`: instala con hashes y quita lo que sobra. |

Tras actualizar: revisa el CHANGELOG de lo actualizado, pasa los tests y haz commit de `requirements/` (y de
`static/vendor/` y `tools/vendor.py` si cambió una biblioteca). Sin preguntar:
`python tools/deps.py outdated` solo lista lo de Python, `update` lo actualiza todo, y `python tools/vendor.py
--outdated` lista lo de JavaScript. Para **añadir** una dependencia,
ponla en `pyproject.toml` y ejecuta `python tools/deps.py lock`, que rehace los archivos sin cambiar lo que ya estaba
fijado. `python tools/deps.py check` (también en el CI y en `tests/unit/test_deps.py`, sin red) comprueba que los
archivos cubren `pyproject.toml` y que todo lleva hash.

## Estructura

```text
src/storageweb/   settings · db · providers (local/ · pam/ · ldap/ · entraid/ · oidc/ · saml/…) · core · web (views, api, templates, static) · cli/
tests/            unit/ (sin Flask) · integration/ (app completa) · helpers.py · sso_helpers.py
docs/             esta documentación (MkDocs)
tools/            gen_docs.py · i18n.py · deps.py (dependencias fijadas) · vendor.py · build_vsix.py ·
                  run_tests.py (pytest y su registro) · load.py (la prueba de carga) · release_notes.py · install_smoke.py (lo que prueba cada release) ·
                  common_passwords.py · nodejs.py y cdp.mjs (Node y el navegador de las pruebas) ·
                  docs_redirects.py (las direcciones antiguas de la documentación) · docs_vendor.py (sus bibliotecas de JavaScript) ·
                  screenshots/ (demo/ · capture.mjs · compare_css.py: capturas de la documentación y comparar CSS) ·
                  linux/ (prepare.sh · check.py: las pruebas en Linux)
requirements/     dev.txt · app.txt · build.txt (versiones y hashes fijos: tools/deps.py)
packaging/        install.sh · build.sh · nfpm · systemd · nginx · apache · caddy · docker · gentoo · scripts · bin
```

Las capas y el porqué de esta organización están en [Arquitectura](../arquitectura/index.md).

## Convenciones

Las normas son dos páginas, y valen igual para una persona que para un agente de IA:

- [Normas de código](CODING_STANDARDS.md): capas, nombres, base de datos, rutas, API, errores, seguridad y pruebas.
- [Sistema de diseño](DESIGN_SYSTEM.md): colores, medidas, piezas comunes, formularios, tablas, avisos y accesibilidad.

Las palabras de la interfaz están en [Las palabras de StorageWeb](TERMINOLOGY.md). Los agentes empiezan por `AGENTS.md`, en la raíz del repositorio; cómo está hecho cada módulo por dentro, en `agents/`.

- **JavaScript de terceros:** Mermaid (diagramas del visor), highlight.js (colores del código) y Scalar (el explorador de la API, `/api/v1/docs`), copiados en `src/storageweb/web/static/vendor/` con `python tools/vendor.py`. El script descarga una versión fija del registro de npm, comprueba su huella SHA-512 y extrae solo los archivos que se usan, sin npm ni pnpm y sin ejecutar nada del paquete. Las huellas de los archivos extraídos están en el script: `tools/vendor.py --check` (también lo hace un test) avisa si alguien los cambia a mano. Para actualizarlo, cambia la versión y la huella del paquete en el script y ejecútalo. **Avisos de versiones nuevas:** `python tools/vendor.py --outdated` consulta el registro de npm y dice si hay una versión estable más nueva que ya lleve al menos 7 días publicada (`--min-days`; si la última es más reciente, propone la anterior que ya los lleva y menciona la última) o avisos de seguridad que afecten a la fijada (con lo que hay que poner en el script para actualizar; sale con `3` si hay algo). Lo ejecuta cada lunes la CI (`.github/workflows/vendor.yml`), que abre un aviso en GitHub o comenta en el que ya esté abierto. El servidor nunca consulta nada fuera. La web de la documentación usa las mismas copias: `tools/docs_vendor.py` lleva al sitio Mermaid y Scalar, y no se piden a ningún otro servidor (lo comprueba `tests/integration/api/test_api_docs.py`).

## Tests

```bash
python -m pytest -q                # todos (más de 4200)
python -m pytest -q tests/unit     # los unitarios
python -m pytest -q -k uploads     # filtrar
python tools/run_tests.py -q       # como pytest, y la salida queda también en .dev/logs/pytest.log
python tools/run_tests.py --follow # seguir ese registro en vivo desde otra terminal (como tail -f)
```

Para una ejecución larga, `tools/run_tests.py` deja la salida en `.dev/logs/pytest.log` mientras la enseña; la tarea de VS Code «StorageWeb: seguir los tests (en vivo)» la sigue desde otra terminal, también si la lanzó otra persona o un agente. «StorageWeb: tests» ya la usa.

### Con otro motor de base de datos

De serie, las pruebas usan SQLite. Las mismas se pueden pasar con [PostgreSQL, MySQL o MariaDB](../instalacion/base-de-datos.md), con la dirección de un servidor de pruebas en `STORAGEWEB_TEST_DATABASE`:

```bash
STORAGEWEB_TEST_DATABASE=postgresql://postgres:clave@127.0.0.1/pruebas python -m pytest -q
STORAGEWEB_TEST_DATABASE=mysql://root:clave@127.0.0.1/pruebas python -m pytest -q
```

- **En PostgreSQL,** cada aplicación estrena un esquema en esa base, y se borra al acabar. La cuenta tiene que poder crearlos.
- **En MySQL y MariaDB,** crear las tablas tarda segundos. Por eso las pruebas se reparten unas pocas bases de datos, `test_…`, que se vacían antes de cada uso y se quedan en el servidor para la próxima vez. La cuenta tiene que poder crearlas.

Las pruebas propias de un archivo de SQLite se saltan. `tests/unit/test_schema.py`, que compara las tablas de cada motor con las de SQLite, tiene sus propias variables: `STORAGEWEB_TEST_POSTGRESQL`, `STORAGEWEB_TEST_MYSQL` y `STORAGEWEB_TEST_MARIADB`, cada una con una base vacía.

### Cuánto aguanta

Para saber cuánto aguanta, `tools/load.py` mide las páginas, la API y la unidad de red con muchos clientes a la vez. Arranca su propio servidor en una carpeta temporal y la borra al acabar:

```bash
python tools/load.py                                              # todo, con 10 y 50 clientes
python tools/load.py --scenarios put,get --clients 10,100 --json antes.json
python tools/load.py --scenarios folder --entries 50000 --clients 1,8
python tools/load.py --scenarios office --clients 50 --seconds 3600 --processes 4   # un día de trabajo, una hora
```

Compara siempre en el mismo equipo y sin nada más en marcha. Con `--url` y `--user` mide un StorageWeb ya instalado, con su proxy y su HTTPS: el token va en `LOAD_TOKEN` (y la contraseña, si quieres medir también las páginas, en `STORAGEWEB_LOAD_PASSWORD`), y trabaja en una carpeta `load-test` que crea y borra. **No lo uses contra un servidor en el que esté trabajando alguien.**

### Qué hay en cada carpeta

Lo que necesita Linux y programas de verdad (litmus, nginx, Caddy, un S3, discos de red) está en [Pruebas en Linux](pruebas-en-linux.md).

- **`tests/unit/`:** lógica pura con la base de datos directa (fixture `db_conn`): settings, migraciones, cuentas, OAuth2, subidas, copias, i18n, empaquetado y documentación.
- **`tests/integration/`:** la aplicación con el cliente de pruebas de Flask. Fixtures `make_app(overrides)`, `logged` (usuario `ana`) y `admin` (usuario `root`). Entra ID se simula sustituyendo `oauth2._http_post` (fixture `token_endpoint`).
- **`tests/browser/`:** tests en un **navegador de verdad** (Edge o Chrome sin ventana, `*.test.mjs` con `node --test`), lanzados por `tests/integration/web/test_browser.py` contra un servidor real con sus datos: explorador y selección, el modal propio, cargar más al bajar y el filtro del servidor, el diagrama Mermaid en su marco aislado, el editor con Ctrl+S, el buscador Ctrl+K, la barra de guardar de los ajustes y que ninguna página se salga en un móvil o una tableta. **Cualquier error de la consola** (JavaScript o una violación de la CSP) los hace fallar. Manejan el navegador con `tools/cdp.mjs` (el mismo que usan las capturas de la documentación; sin dependencias, sin npm). Necesitan Node 18+ y Edge o Chrome (`STORAGEWEB_BROWSER` para elegir otro); sin ellos se omiten, salvo con `STORAGEWEB_REQUIRE_BROWSER=1`, que lo exige (la CI en Linux).
- **Las normas se vigilan solas:** qué prueba comprueba cada una, en [Normas de código](CODING_STANDARDS.md#pruebas). Lo que falta por renombrar está en `names_pending.txt` y `hooks_pending.txt`, que **solo encogen**: al arreglar algo, `python -m tests.unit.test_names` (o `test_hooks`) quita sus líneas.
- **CI:** los tests se ejecutan en Ubuntu y Windows con Python 3.15. En Ubuntu se repiten enteros con PostgreSQL 16, MySQL 8.4 y MariaDB 10.11, lo más antiguo que se admite, y con PostgreSQL 18, MySQL 9 y MariaDB 12 se pasan los que hablan con el servidor. Los de la extensión de VS Code van también en macOS. No se admiten versiones anteriores. El flujo *Comparar estilos*, que salta en los pull requests que tocan el CSS (informa, no impide nada) y también se lanza a mano en GitHub, hace las capturas de la demostración con el código de antes y con el de ahora y dice qué páginas y qué elementos cambian (`tools/screenshots/compare_css.py`): para un cambio de CSS que no debería notarse. Los tests con symlinks se omiten donde el sistema no permite crearlos.

Siguiente: [Normas de código](CODING_STANDARDS.md) · [Añadir una función](funcion-nueva.md) · [Extender StorageWeb](extender.md) · [Pruebas en Linux](pruebas-en-linux.md) · [Documentación](documentacion.md) · [Releases](releases.md).
