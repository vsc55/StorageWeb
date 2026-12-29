# Documentación

La documentación se trata como código: vive en el repositorio (`docs/`), se revisa en los pull requests, se comprueba en el CI y se publica con cada release.

## Organización

Dos ejes: **para quién** es cada página y **para qué** la abre (el modelo [Diátaxis](https://diataxis.fr/): aprender, hacer algo concreto, consultar un dato, entender por qué).

| Sección | Para qué | Para quién |
|---|---|---|
| Empezar | Aprender: qué es, los conceptos y un arranque rápido | Quien llega nuevo |
| Guía de uso | Hacer algo con los archivos, por tareas | Quien usa StorageWeb |
| Instalación | Instalar, poner HTTPS, la primera configuración, actualizar | Quien lo instala |
| Administración | Cómo se configura y se controla cada cosa | Quien lo administra |
| Operación | Ponerlo en producción y resolver problemas | Quien responde del servidor |
| Referencia | Consultar un dato exacto (casi todo generado del código) | Todos |
| Arquitectura | Entender el porqué (ADR) | Desarrolladores, revisores |
| Desarrollo | Contribuir | Desarrolladores |

### Reglas

- **La administración es un espejo de la aplicación:** las mismas zonas (Personas, Acceso, Seguridad, Sistema) y páginas, en el mismo orden. Cada página de la administración tiene su página de ayuda en `HELP` (`web/nav.py`), que sale como el enlace **Ayuda** de esa pantalla; un test exige que todas la tengan y que exista. Una página nueva en la administración necesita su página aquí (o un apartado de otra, con su anclaje).
- **Un tema, una página, un sitio.** Lo demás enlaza, no copia. La guía de uso cuenta *cómo se usa*; la administración, *cómo se configura, se controla y por qué es seguro*; la referencia, *el dato exacto*. Si algo se explica en dos sitios, acabará diciendo dos cosas distintas.
- **Una página de la administración** sigue, cuando le toca, este orden: para qué sirve → cómo se usa en la pantalla → sus ajustes → qué deja en la auditoría → problemas frecuentes.
- **Los ajustes y sus valores predeterminados** están en la [referencia generada](../referencia/configuracion.md): las páginas los explican y enlazan, no copian tablas que luego se quedan viejas.
- **Términos:** los de [Conceptos](../empezar/conceptos.md). Si hace falta uno nuevo, se define allí. Qué palabra se usa para cada cosa, en los dos idiomas, está en [Las palabras de StorageWeb](TERMINOLOGY.md).
- **Mover una página** deja su dirección vieja en `redirect_maps` (`mkdocs.yml`; las páginas que llevan a la nueva las escribe `tools/docs_redirects.py`): la documentación es pública y hay enlaces a ella por ahí.
- **Enlaces:** siempre relativos entre páginas (`../acceso/cuotas.md#como-se-mide-el-uso`). `mkdocs build --strict` falla con un enlace roto **y con un anclaje que no existe** (`validation.links.anchors`).

## Referencia generada

Estas páginas **no se editan a mano**. Se generan desde el código con `tools/gen_docs.py`:

| Página | Fuente |
|---|---|
| `referencia/configuracion.md` | `DEFAULTS` de `settings/defaults.py`, `FIELDS` de `settings/fields/` y las variables de `settings/env.py` |
| `referencia/cli.md` | `build_parser()` de `cli/__init__.py` |
| `referencia/api.md` y `referencia/openapi.yaml` | `src/storageweb/web/api/openapi.yaml` |
| `referencia/base-de-datos.md` | Las migraciones (`src/storageweb/db/migrations/`) y las explicaciones de `db/dictionary.py` |
| `referencia/dependencias.md` | `pyproject.toml` y las versiones fijadas en `requirements/` |

```bash
python tools/gen_docs.py           # regenerar
python tools/gen_docs.py --check   # lo que ejecuta el CI: falla si algo está desactualizado
```

`referencia/vscode-directivas.md` la genera, con las plantillas de directivas de Windows de la extensión, `node clients/vscode/tools/policy-templates.js` desde su `package.json` (cada ajuste) y `src/policy.js` (las directivas que no son un ajuste); `clients/vscode/test/policy.test.js` falla si está desactualizada.

Además, `tests/unit/test_docs.py` comprueba lo siguiente:

- que todas las opciones de configuración tienen descripción;
- que las rutas de `openapi.yaml` coinciden con las de la aplicación, que todo lo que describe tiene su explicación y que cada ejemplo cumple su esquema;
- que todas las acciones de auditoría del código están en `referencia/auditoria.md`, y los avisos del Resumen, en `referencia/avisos.md`, con su tono;
- que la tabla de permisos de `referencia/permisos.md` y las de notificaciones dicen lo mismo que el código;
- que cada proveedor, tipo de ubicación y servidor de fuera sale en `arquitectura/integraciones.md`, y que los valores predeterminados de `arquitectura/seguridad.md` son los de verdad;
- que todas las páginas están en la navegación.

Y `tests/unit/test_cited_names.py`, que lo que una página escribe como código existe:

- cada orden de consola, con sus opciones; cada ajuste, ruta de la API, variable de entorno y métrica;
- cada archivo del repositorio que se cita, y los enlaces del README, las normas y las guías de `agents/`, que MkDocs no mira;
- que cada captura la hace la demo, sale en una página y dice qué enseña;
- que cada tarea está en [Mantenimiento](../administracion/sistema/mantenimiento.md) con el nombre que se ve;
- que cada bloque de código dice su lenguaje (`text` si es una salida o un árbol de carpetas).

`tests/browser/diagrams.test.mjs` dibuja todos los diagramas en un navegador y falla si alguno está mal escrito. Lo que ninguna prueba mira es si un botón citado en cursiva se llama así: compruébalo en la pantalla.

## Ver y construir

```bash
python tools/deps.py sync    # si aún no tienes el entorno (trae también lo de la documentación)
mkdocs serve                 # http://127.0.0.1:8000, con recarga automática
mkdocs build --strict        # falla con enlaces rotos (lo ejecuta el CI)
```

También están las tareas de VS Code **StorageWeb: documentación (servir)** y **StorageWeb: regenerar referencia**.

## Capturas de pantalla

Las capturas de `docs/img/` (`uso/` y `admin/`) salen de una **instalación de demostración con datos inventados** y se regeneran con un comando cuando cambia la interfaz:

```bash
python tools/screenshots/demo                # todas, a docs/img/
python tools/screenshots/demo --only admin/copias,uso/  # solo las que empiezan por alguno de esos
python tools/screenshots/demo --serve        # solo la demo en marcha, para mirarla (ana.garcia / demo-1234)
```

- `tools/screenshots/demo` crea la demo en una carpeta temporal (una carpeta: `__main__.py` es la línea de comandos; lo que contiene la demo, en `data.py`; cómo se monta, en `seed.py`): once personas y una cuenta de servicio, cuatro grupos (dos de Entra ID), cuatro carpetas compartidas con archivos, un NAS, sesiones, tokens, enlaces, papelera, reglas de IP, un mes de auditoría y cinco copias de seguridad. Todo es inventado, también las direcciones (rangos de documentación `192.0.2.0/24`, `198.51.100.0/24` y `203.0.113.0/24`) y el tenant de Entra ID. No toca la instalación de desarrollo.
- La demo **no sale del equipo**: cualquier conexión que no sea local falla al momento, así que nunca habla con Microsoft. Lo que contestarían los servicios de fuera (Microsoft, Teams, Telegram, las fuentes de vulnerabilidades, el NAS) está inventado en las funciones `_fake_*`: una captura que necesite otro añade ahí su respuesta. Funciona como detrás de un proxy HTTPS en `https://archivos.ejemplo.com`, las carpetas se ven bajo `/srv/storageweb` y el disco es de 2 TB, aunque todo esté en la carpeta temporal de tu equipo; ninguna ruta tuya aparece en las capturas.
- `tools/screenshots/capture.mjs` maneja **Edge o Chrome sin ventana** por su protocolo de depuración, con Node 18 o posterior y sin dependencias: inicia sesión, abre cada página, hace lo que pida la captura (seleccionar archivos, abrir el buscador…) y la guarda en WebP. El navegador se busca en las rutas habituales o en `STORAGEWEB_BROWSER`, y Node en `STORAGEWEB_NODE`.
- Qué se captura está en la lista `plan()` de `tools/screenshots/demo/plan.py`. Una captura nueva es una línea más (`file`, `path`, el usuario con el que entra, la pestaña que abre —`tab`, por su nombre— y, si hace falta, el JavaScript que prepara la pantalla), y luego se enlaza desde la página con `![texto](../img/…)`. Si una pestaña ya no se llama así o falta un botón, la tanda falla y dice en qué captura. Después de regenerarlas, míralas: nada comprueba que enseñen lo que dice su texto.
- `--out <carpeta> --format png --styles` saca las capturas a otra carpeta, sin pérdida y con el estilo calculado de cada elemento: sirve para comprobar con `tools/screenshots/compare_css.py` que un cambio de CSS no cambia nada (ver [Estilos (CSS)](extender.md#estilos-css)).

## Publicación

El workflow de release publica el sitio en **GitHub Pages**. Requiere activar *Settings → Pages → Source: GitHub Actions* en el repositorio.

## Idioma

La documentación está **solo en español**; la interfaz y la CLI están en español e inglés ([ADR 0010](../arquitectura/decisiones/0010-internacionalizacion.md)). Si en el futuro se traduce, el plan es usar `mkdocs-static-i18n`, con archivos `pagina.en.md` junto a cada página, sin cambiar la estructura.

## Estilo

- Español, en segunda persona («instala», «comprueba»). Frases cortas y comandos copiables.
- Cada guía empieza por el objetivo y termina con cómo comprobar que funcionó.
- Avisos `!!! warning` solo para riesgos reales: pérdida de datos o seguridad.
- Los diagramas van en Mermaid, dentro del Markdown, para que se versionen con el texto. Una prueba comprueba que se dibujan; si se entienden, se ve en `mkdocs serve`. Los dibuja el Mermaid de `static/vendor/`, el mismo del visor (`tools/docs_vendor.py`), con los colores del tema (`docs/css/mermaid.css`): al actualizarlo, míralos en claro y en oscuro.
- La documentación no pide letras ni programas a servidores de otros: el [explorador de la API](../referencia/explorador.html) carga también el Scalar de `static/vendor/`.
- Las pantallas, con capturas reales (ver *Capturas de pantalla*), nunca dibujadas con texto.
- Las decisiones nuevas se registran como [ADR](../arquitectura/decisiones/index.md).
