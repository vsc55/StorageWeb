# 0020. Una API REST versionada (`/api/v1`) para los programas, aparte de las rutas de la web

- **Estado:** Aceptada
- **Fecha:** 2026-11-30

## Contexto

Los programas y los scripts usaban, con un token de API, las mismas direcciones que la web (`/f/…`, `/download/…`,
`/mkdir/…`): lo que cambiaba la respuesta (una página o JSON) era quién preguntaba. Funcionaba, pero:

- **No había versión.** Cualquier cambio en una ruta o una respuesta de la web podía romper un script sin aviso, y no
  había forma de tener a la vez la respuesta vieja y la nueva.
- **No era REST:** todo lo que cambiaba algo era `POST` a un verbo (`/mkdir`, `/rename`, `/delete`), con formularios.
- **Las rutas de la web se diseñan para la web** (formularios, redirecciones, avisos de una sola vez). Varias
  respondían a un script con una redirección al listado: no se sabía si había funcionado (se corrigió antes de esta
  decisión).

## Decisión

Los programas tienen su propia API, **REST y versionada en `/api/v1`** (el paquete `web/api/v1/`), documentada en
`src/storageweb/web/api/openapi.yaml` (de la que se generan la referencia y su copia en la documentación, y que sirve el explorador) y en la guía *Programas y scripts*:

- **Recursos:** `files/{address}/{path}` (el elemento: `GET` sus datos o el contenido de una carpeta, `POST` crear una
  subcarpeta o subir, `PATCH` renombrar o mover, `DELETE` eliminar), `content/{address}/{path}` (los bytes: `GET`
  descargar, `PUT` escribir en esa ruta, con `If-Match`/`If-None-Match` para no pisar cambios), `transfers`, `zip`,
  `search`, `roots` y `uploads` (subidas por partes).
- **Siempre JSON** (salvo las descargas), también los errores (`{"error"}` y `X-StorageWeb-Reason`). Cuerpos en JSON,
  salvo subir archivos (`multipart`) y escribir bytes.
- **Compatibilidad:** dentro de `/api/v1` solo se añade (campos, parámetros opcionales, recursos); lo incompatible irá
  a `/api/v2`, y `/api/v1` seguirá un tiempo. Los clientes ignoran los campos que no conocen.
- **La lógica no se duplica:** la API usa los mismos pasos del núcleo que la web y la unidad de red (`files.receive`,
  `files.transfer_item`, `trash.discard`, `files.search`…); escribir el cuerpo de la petición en una ruta exacta
  (`PUT`) es `web/writing.py`, compartido con el `PUT` de WebDAV. Las subidas por partes son las mismas vistas que
  `/api/uploads` (el navegador), con otra dirección.
- Las rutas de la web siguen como están (las usa la propia web y también responden JSON a un token), pero **no son
  la API**: pueden cambiar sin aviso.
- **Lo de cada persona** también está, un módulo por tema: su papelera (`v1/trash.py`), sus enlaces para compartir
  (`v1/links.py`) y sus trabajos en segundo plano (`v1/jobs.py`, que es donde se sigue lo que responde `202`: vaciar la papelera, el
  mantenimiento).

### El explorador

La especificación es la fuente de la referencia generada y, además, de un **explorador** (Scalar, MIT): en cada
servidor, `/api/v1/docs` (vista `web/views/api_docs.py`, solo con sesión, ajuste `security.api_explorer_enabled`), con un botón
para probar cada operación contra ese servidor con la sesión o un token; y en la web de la documentación,
`referencia/explorador.html`, solo para leer y copiar ejemplos (desde ahí no se puede llamar a un servidor ajeno). Por
eso la especificación vive en el paquete (`web/api/openapi.yaml`) y `gen_docs` la copia a la documentación. Scalar se
copia con `tools/vendor.py` (versión fija y huella, sin npm); su página tiene una CSP propia que permite sus estilos en
línea pero solo scripts y conexiones del propio servidor, y su telemetría, sus fuentes, su asistente y su cliente de
scalar.com se apagan en la configuración. Se eligió frente a Swagger UI (más antiguo de aspecto y sin ejemplos en
varios lenguajes) y Redoc (sin «probar»).

### La administración: un tercer alcance de token

La administración también tiene API, **`/api/v1/admin`** (el paquete `v1/admin/`, con su propio blueprint y un módulo
por zona): personas, grupos y sus miembros, roles, carpetas compartidas y quién entra, los enlaces para compartir de
todos, sesiones, tokens, bloqueos de IP, auditoría, mantenimiento, copias
y ajustes. Cada operación llama a las mismas funciones del núcleo que su página (con sus reglas: el último
administrador, no quitarse a uno mismo la administración, lo fijado en config.json) y deja la misma auditoría.

Se entra con la sesión de la web o con un token de un **alcance nuevo, `admin`**, porque con él se administra todo:

- **Apagado de serie** (`security.admin_tokens_enabled`); apagarlo deja sin valor los que haya para la administración.
- Solo lo crea un **administrador**, y si tiene verificación en dos pasos **la confirma** al crearlo o rotarlo: una
  sesión abierta y olvidada no basta para sacar un token así.
- Dura **como mucho 30 días** (`tokens.MAX_ADMIN_DAYS`), aunque la política general sea más larga, también los de
  antes del límite (se cuenta desde su creación).
- Puede limitarse a unas **redes** (`security.admin_token_allowed_networks`).
- El **Resumen** avisa mientras haya alguno que valga.
- **Los alcances no se mezclan hacia arriba:** uno de lectura o escritura nunca entra en `/api/v1/admin`
  (`admin_token_required`), aunque su dueño sea administrador; y el de administración solo vale mientras su dueño lo
  sea. Hacia abajo sí: un token de administración también trabaja con los archivos, como uno de escritura.
- Conectar una aplicación desde el navegador (`/connect`, la extensión de VS Code) nunca da este alcance.

**Fuera de la API, a propósito:** restaurar y descargar copias de seguridad (llevan la clave de cifrado y
sustituyen la base de datos entera: se hacen mirando, en la web), las ubicaciones (sus credenciales; las carpetas
compartidas sí, por `/admin/shares`) y el perfil propio (contraseña, verificación en dos pasos, tokens).

## Alternativas consideradas

- **Seguir con las rutas de la web y documentarlas:** sin versión, cada cambio de la web es un riesgo para los
  scripts, y la web no puede evolucionar sin pensar en ellos.
- **Una versión en una cabecera** (`Accept: application/vnd.storageweb.v1+json`): más difícil de usar desde `curl`, un
  navegador o una herramienta cualquiera; la versión en la ruta se ve y se entiende.
- **GraphQL:** no compensa para operaciones con archivos (descargas, subidas, `Range`), que son lo principal.
- **Administrar con un token de escritura de un administrador:** cualquier token olvidado en un script de copias
  bastaría para crear administradores. Un alcance aparte, apagado de serie y corto, hace explícito ese poder.
- **Claves de API sin una cuenta detrás** (las cuentas de servicio, posteriores, sí son cuentas: cada token sigue teniendo la suya): no habría a quién atribuir cada acción en la auditoría ni qué
  revisar al dar de baja a alguien; el token pertenece a un administrador y deja de valer si deja de serlo.
- **Sustituir la web por la API** (que la web use `/api/v1`): sería lo más limpio a largo plazo, pero es un cambio
  grande en el JavaScript de la web sin beneficio inmediato para nadie; se puede hacer poco a poco.

## Consecuencias

- Los scripts tienen un contrato estable, con la especificación OpenAPI para generar clientes.
- Hay dos formas de llegar a lo mismo (la web y la API). Se mantienen porque las dos usan los mismos pasos del núcleo,
  y dos tests lo vigilan: `tests/unit/test_docs.py` exige que `openapi.yaml` describa exactamente las rutas de
  `/api/v1` (y `/api/v1/admin`), y `tests/integration/api/test_api_v1.py` las usa como lo haría un script.
- Una ruta nueva para programas va en `/api/v1` (y en `openapi.yaml`), no en las de la web; una página nueva de la
  administración, con su operación en `/api/v1/admin` si tiene sentido automatizarla.
- `tests/integration/api/test_api_v1_admin.py` prueba las reglas del alcance de administración (apagado, quién lo crea,
  la verificación, los 30 días, las redes, el aviso) y cada recurso.
