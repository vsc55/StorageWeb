# Instrucciones para agentes

Este archivo es para cualquier agente de IA que trabaje en StorageWeb. Es obligatorio y se cumple sin haber visto ninguna conversación anterior.

**Responde siempre en castellano**: respuestas, resúmenes, avisos entre herramientas, preguntas y la frase que presenta un código o un commit. Aunque sea una línea.

StorageWeb es un servidor de archivos por web (Flask y Waitress, con SQLite o con la base de datos en PostgreSQL, MySQL o MariaDB): subir, descargar y compartir, con usuarios locales, PAM, LDAP, OpenID Connect, Microsoft Entra ID y SAML, unidad de red WebDAV, API, una extensión de VS Code y una administración web. El código se nombra en inglés (archivos, funciones, variables, pruebas…), con los comentarios y la documentación en español; los textos de la interfaz se escriben en inglés y se traducen.

## Dónde está cada cosa

| Archivo | Qué dice |
|---|---|
| `CODING_STANDARDS.md` | Las normas del código: capas, nombres, base de datos, rutas, API, errores, seguridad y pruebas |
| `DESIGN_SYSTEM.md` | Las normas de lo que se ve: colores, medidas, piezas, formularios, tablas y avisos |
| `docs/desarrollo/TERMINOLOGY.md` | Qué palabra se usa para cada cosa, en los dos idiomas |
| `docs/desarrollo/extender.md` | Recetas: añadir un ajuste, una migración, un aviso, una tarea… |
| `docs/arquitectura/decisiones/` | Por qué es así (ADR) |
| `agents/` | Cómo está hecho cada módulo por dentro |
| `docs/proyecto/hoja-de-ruta.md` | Lo que falta por hacer |

Antes de tocar un módulo, lee el suyo en `agents/`:

| Vas a tocar | Lee |
|---|---|
| Ajustes, credenciales, cifrado, migraciones, repositorios | `agents/ajustes-y-datos.md` |
| Inicio de sesión, grupos, roles, sesiones, tokens, bloqueos, dos pasos | `agents/cuentas-y-acceso.md` |
| Explorador, carpetas, ubicaciones, cuotas, WebDAV, visor, editor, trabajos | `agents/archivos.md` |
| Enlaces para compartir, papelera | `agents/enlaces-y-papelera.md` |
| Búsqueda, duplicados, integridad | `agents/buscador-e-integridad.md` |
| Vistas, API, JavaScript, CSS, navegación, páginas de error | `agents/web.md` |
| Páginas de ajustes, menú, avisos, mantenimiento, Resumen, Inicio | `agents/administracion.md` |
| Notificaciones, auditoría | `agents/notificaciones-y-auditoria.md` |
| Métricas, copias, servicio de Windows, proxies | `agents/operacion.md` |
| Un servicio de fuera | `agents/servicios-externos.md` |
| La extensión de VS Code | `agents/vscode.md` |
| El panel DEV | `agents/panel-dev.md` |
| Una función o una pieza nueva | `agents/piezas-comunes.md` |
| Los tests | `agents/pruebas.md` |

## Antes de empezar

1. Lee `CODING_STANDARDS.md` y, si se ve algo en pantalla, `DESIGN_SYSTEM.md`.
2. Busca cómo se ha hecho ya algo parecido y léelo.
3. Mira qué funciones, macros, componentes y estilos se pueden reutilizar.
4. Comprueba que lo que te piden no existe ya con otro nombre.
5. Mira cómo se llama esa cosa en el proyecto antes de ponerle un nombre.

## Mientras trabajas

- Respeta las capas y los patrones que hay. **Mismo significado, mismo nombre, misma pieza y mismo comportamiento.**
- Reutiliza. Si algo se queda corto, amplíalo; no hagas otro al lado.
- No traigas una convención nueva si ya hay una, ni estilos de una sola página si los hay comunes.
- No añadas un patrón, un framework ni una dependencia sin una razón técnica y sin que lo aprueben.
- El código viejo que tocas sigue las mismas normas que el nuevo.
- Un cambio llega a todo lo que toca: tabla, código, URL, formulario, JSON, JavaScript, textos, pruebas y documentación. Nada a medias.
- No cambies cosas que no te han pedido. Si ves un fallo de paso, dilo.

## Antes de dar algo por terminado

Repasa el cambio entero y corrige lo que no cumpla:

- [ ] Cumple `CODING_STANDARDS.md` y, si se ve, `DESIGN_SYSTEM.md`.
- [ ] Encaja con las demás partes de la aplicación que hacen lo mismo.
- [ ] No repite nada que ya existía, y no deja restos de lo anterior.
- [ ] Los nombres y las palabras son los del proyecto.
- [ ] Funciona de verdad: lo has probado, no solo leído.
- [ ] No rompe lo que ya iba.
- [ ] Han pasado las pruebas que le tocan (abajo).
- [ ] La documentación, las traducciones y `CHANGELOG.md` están al día.

**No digas que has comprobado algo si no lo has ejecutado.** Si una prueba falla o te has saltado un paso, dilo, con el resultado.

## Si hace falta cambiar una norma

1. Comprueba que ninguna de las que hay lo resuelve.
2. Propón la nueva y explica por qué, con lo que mejora y lo que obliga a cambiar.
3. **Espera a que la aprueben.** Los criterios comunes no se cambian por tu cuenta.
4. Aprobada, actualiza la norma, lo que ya existía y la prueba que la vigila, en el mismo cambio.

Qué prueba vigila cada norma está en `CODING_STANDARDS.md` (*Pruebas*) y en `DESIGN_SYSTEM.md` (*Lo que se comprueba solo*). Una norma no se cambia para dar por bueno algo que la incumple. Si el código y una norma se contradicen, avisa y pregunta cuál vale.

## Lo que no se hace sin permiso

- **Ni commit ni push** sin una autorización expresa para ese cambio. Una anterior no sirve.
- **No toques el índice de git** (`git add`, `reset`, `mv`, `rm --cached`): el usuario prepara lo que entra. Si falta o sobra algo, avisa antes del commit.
- No borres archivos ni datos que no hayas creado sin mirar qué llevan y preguntar.
- No pares el servidor de desarrollo del usuario (puerto 5080) ni otros programas que no hayas arrancado.
- No envíes a servicios de fuera datos del usuario ni del proyecto.

## Este equipo y este proyecto

- **No hay ninguna instalación en producción**: no escribas código de compatibilidad ni avisos sobre nombres antiguos. Se cambia y ya está.
- **Python 3.15**: la única versión probada y la mínima (`requires-python`, en `pyproject.toml`). Las anteriores no se admiten ni se prueban.
- Es Windows. Se usa el intérprete del entorno: `.venv/Scripts/python` (en Linux, `.venv/bin/python`).
- **Ni npm ni Docker aquí**, y nunca se registra el servicio de Windows. `Dockerfile` y `compose.yaml` solo se prueban en el CI.
- Nunca `pip install` suelto en el entorno: `tools/deps.py`.
- Los archivos temporales, en tu carpeta de trabajo temporal, y se borran al acabar.
- El servidor de desarrollo aplica al momento las migraciones nuevas: una migración que ya ha corrido no se edita.

## Órdenes

```bash
python tools/deps.py sync                       # preparar el entorno con las dependencias fijadas
python tools/deps.py review | outdated | lock | check
python -m storageweb --config config/config.dev.json serve --dev     # http://127.0.0.1:5080
python -m storageweb --config config/config.dev.json user-create ana --role admin

ruff check                                      # errores y normas (no da formato)
python -m pytest -q tests/unit                  # lo rápido
python -m pytest -q tests/integration/admin/test_groups.py -k matrix
python tools/run_tests.py -q                    # todo, con la salida también en .dev/logs/pytest.log
python tools/run_tests.py --follow              # verlo en vivo

python tools/i18n.py update                     # textos nuevos al catálogo; después, traducirlos
python tools/i18n.py check
python tools/gen_docs.py                        # rehacer docs/referencia/{configuracion,cli,api}.md
python tools/gen_docs.py --check
mkdocs build --strict
node --test clients/vscode/test/*.test.js       # si tocas la extensión (Node 18 o más)
```

Las mismas órdenes son tareas de VS Code (`.vscode/tasks.json`). Una tanda larga de pruebas se lanza siempre con `tools/run_tests.py`, para que el usuario pueda seguirla. Antes de un pull request: `ruff check`, `pytest`, `gen_docs.py --check`, `i18n.py check`, `mkdocs build --strict` y la entrada en `CHANGELOG.md`, en *Sin publicar*.
