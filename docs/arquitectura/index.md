# Arquitectura

StorageWeb es una aplicación **WSGI monolítica**: Flask para la web, Waitress como servidor y SQLite para el estado (o [PostgreSQL, MySQL o MariaDB](decisiones/0026-otros-motores-de-base-de-datos.md)). Los archivos se guardan en el sistema de archivos, sin base de datos de contenidos. Se ejecuta en **un proceso** con varios hilos, o en [varios](flujos.md#varios-procesos) si se piden, bajo un usuario de sistema sin privilegios.

```mermaid
flowchart LR
    B[Navegador] -- HTTPS --> P[nginx / proxy]
    C[Programas<br/>VS Code · WebDAV · API] -- HTTPS --> P
    P -- HTTP 127.0.0.1:8080 --> W[Waitress<br/>storageweb serve]
    W --> A[Aplicación Flask]
    A --> DB[(SQLite, o un servidor<br/>usuarios · ajustes · auditoría · subidas)]
    A --> FS[/Sistema de archivos<br/>homes · carpetas compartidas/]
    A -. inicio de sesión .-> E[Proveedores<br/>Entra ID · OpenID Connect · SAML · LDAP]
    A -. inicio de sesión PAM .-> S[Sistema operativo]
    A -. ubicaciones .-> X[/Almacenamiento remoto<br/>S3 · Azure · SMB · SFTP · FTP · WebDAV/]
    A -. httpclient .-> F[Servicios de fuera<br/>OSV.dev · PyPI · npm · HIBP · Graph · Telegram · Teams · webhook]
    A -. SMTP .-> K[Servidor de correo]
    A -. syslog / JSON .-> SIEM[SIEM]
```

Todo lo que sale a internet por HTTP pasa por **un solo cliente** (`storageweb/httpclient.py`), y todo lo de cada servicio vive en su **proveedor** (`storageweb/providers/<servicio>/`). Los almacenamientos remotos y el SIEM hablan su propio protocolo y tienen su sitio ([ADR 0021](decisiones/0021-servicios-de-fuera-en-proveedores.md)). Qué se envía a cada uno, por qué puerto y cómo se apaga está en [Integraciones](integraciones.md).

## Capas

Las dependencias van **en un solo sentido**: una capa solo importa las que están por debajo.

```mermaid
flowchart TB
    web["web/ — Flask<br/>views (HTML) · api (JSON) · guards · context · nav · templating"]
    core["core/ — lógica de negocio<br/>accounts · groups · storage · permissions · files · uploads · trash · links · finder · backups…"]
    prov["providers/ — un servicio de fuera por carpeta<br/>inicio de sesión: local · pam · ldap · entraid · oidc · saml<br/>datos: osv · pypi · npm · hibp · wordlists<br/>canales: smtp · msteams · telegram · webhook · entraid/mail"]
    http["httpclient — el único cliente HTTP"]
    db["db/<br/>connection · migrations · repositories"]
    settings["settings/<br/>defaults · fields · layers · env · loader · runtime"]
    web --> core --> db --> settings
    core --> prov --> http
    web --> settings
```

| Paquete | Responsabilidad | Depende de Flask |
|---|---|---|
| `storageweb.settings` | Configuración por capas ([ADR 0013](decisiones/0013-capas-de-configuracion.md)): valores predeterminados, registro de campos (`fields`), combinación de capas (`layers`), variables de entorno (`env`), carga y validación de `config.json` (`loader`) y ajustes web con caché por revisión y bloqueos (`RuntimeSettings`) | No |
| `storageweb.db` | La conexión (SQLite, PostgreSQL, MySQL o MariaDB), migraciones versionadas, repositorios por entidad. **Todos reciben la conexión como argumento.** Los demás usan los nombres de `db/types.py` y no saben qué motor hay debajo | No |
| `storageweb.providers` | Los servicios de fuera, **una carpeta por servicio** ([ADR 0021](decisiones/0021-servicios-de-fuera-en-proveedores.md)). **Métodos de inicio de sesión**, que se descubren solos: `local/` (contraseñas), `pam/`, `ldap/`, `oidc/` (cualquier proveedor OpenID Connect), `saml/` y `entraid/` (SSO `oauth2` y `msal` con la interfaz `SSOProvider` de `base.py`, más la comprobación, el directorio de grupos, el registro de la aplicación en Microsoft Graph y el correo de Microsoft 365). **Fuentes de datos**, que nunca lanzan: `osv/`, `pypi/`, `npm/`, `hibp/`, `wordlists/`. **Canales de notificaciones**: `smtp/`, `msteams/`, `telegram/`, `webhook/` | No |
| `storageweb.httpclient` | **El único cliente HTTP**: sin redirecciones, con tiempo y tamaño máximos, el TLS común y el proxy del sistema. Las pruebas lo sustituyen en un solo punto (`transport`) | No |
| `storageweb.core` | Reglas de negocio: cuentas y roles, raíces de almacenamiento, permisos, subidas por partes, copias, saneado de rutas y nombres. Los **proveedores de almacenamiento** están en `core/backends/`, un archivo por tipo de ubicación con su protocolo ([ADR 0014](decisiones/0014-almacenamiento-externo.md)) | No |
| `storageweb.siem` | El **proveedor de destino** de la auditoría: syslog (UDP, TCP, TLS) o un archivo JSON por líneas, desde un hilo con su cola | No |
| `storageweb.web` | HTTP: vistas HTML, API JSON, CSRF, control de acceso y cabeceras. `web/context.py` es **el único punto** que une Flask (`g`, `current_app`) con el resto | Sí |
| `storageweb.i18n` | Idioma activo (`ContextVar`), traducción (`_`, `_l`, `ngettext`) y formatos de fecha y tamaño. Catálogos en `locale/`. Ver [ADR 0010](decisiones/0010-internacionalizacion.md) | No |
| `storageweb.cli` | Comando `storageweb` (servidor y administración), un módulo por grupo de comandos | Solo para `serve` |

Con esta separación, la lógica se prueba sin servidor (`tests/unit`) y la capa web queda delgada: traduce HTTP a llamadas de `core`. El razonamiento está en el [ADR 0002](decisiones/0002-paquete-y-capas.md).

## Una petición de principio a fin

1. Waitress recibe la petición. Si el cuerpo pasa de 1 MB, antes de recibirlo se comprueba con las cabeceras (abajo, *Lo que se sube se comprueba antes*). Si `behind_proxy` está activo **y quien conecta está en `network.trusted_proxies`**, `TrustedProxyFix` (`web/proxy.py`) toma la IP, el esquema y el host de `X-Forwarded-*`. De cualquier otro, esas cabeceras se ignoran.
2. `before_request`, en este orden (`web/__init__.py`):
   - `start_timer` apunta cuándo empezó, para las métricas;
   - `maintenance_gate` contesta 503 mientras se restaura una copia;
   - `apply_process_settings` aplica los ajustes que valen para todo el proceso;
   - `ip_gate` rechaza las direcciones bloqueadas y `service_gate`, los servicios cerrados: antes de mirar ninguna contraseña;
   - `load_current_user` carga a la persona por la sesión, por un token (`Authorization: Bearer`) o, en `/dav/`, por sus credenciales, y cierra la sesión si la cuenta está desactivada;
   - `select_locale` fija el idioma (usuario → sesión → navegador → `default_locale`);
   - `check_body` decide si se recibe un cuerpo grande que no es una subida de archivos;
   - `check_csrf` valida el token en los métodos que modifican datos. Va el último para que su error salga traducido.
3. La vista obtiene la configuración efectiva (`context.settings()`, cacheada por petición y por revisión de los ajustes web) y la conexión (`context.get_db()`, una por petición, que después se reutiliza: `db/pool.py`).
4. La vista llama a `core`, por ejemplo `storage.root_at` → `safe_paths.resolve_inside` → `permissions.permissions_for`, y escribe en la auditoría.
5. `after_request` añade las cabeceras de seguridad (CSP, `X-Frame-Options`…). `teardown` devuelve la conexión.

## Procesos y concurrencia

- **Un proceso, varios hilos** (`server.threads`), si no se piden más procesos. SQLite en modo WAL admite lecturas concurrentes y una escritura a la vez, más que suficiente para el uso previsto. Las escrituras son breves: auditoría, sesiones de subida y ajustes.
- **Una descarga no ocupa un hilo.** La aplicación comprueba el permiso y Waitress manda el archivo por su cuenta (`web/transfers.py`), así que muchas descargas lentas no dejan sin contestar a los demás. Sí ocupan uno mientras duran los ZIP y los archivos de una ubicación remota, y por eso van con un tope (`server.slow_threads`, la mitad de los hilos; `core/slots.py`): el resto queda siempre para la web. Sin sitio no se espera, que sería ocupar otro hilo: se contesta 503 con `Retry-After`. Lo mismo hacen las carpetas de más de 5.000 archivos por la unidad de red (`server.listing_threads`, uno de cada cuatro hilos): su respuesta se escribe por partes, sin tenerla entera en memoria, y se envía como una descarga (`web/multistatus.py`). El tope son 100 conexiones a la vez (`MAX_CONNECTIONS`, en `cli/server.py`).
- **Lo que se sube se comprueba antes.** Waitress recibe el cuerpo entero y después llama a la aplicación. Para no guardar gigas de quien no puede subirlos, con un cuerpo de más de 1 MB la conexión se para tras las cabeceras y un hilo pasa por la aplicación la misma petición sin el cuerpo (`web/body_check.py`, `web/receiving.py`). Corre por la misma vista, que se para justo antes de leer (`before_body`): si contesta que no (sin identificar, sin permiso, sin sitio), esa es la respuesta y no se recibe nada. Cuando llega el cuerpo se comprueba todo otra vez. Lo que se está recibiendo va a `<data_dir>/uploads`, con su sitio apartado en el disco. Usa clases internas de Waitress: si una versión nueva las cambia, StorageWeb lo avisa en el registro y sigue sin esta comprobación.
- **Hilos de fondo:** el programador de tareas y el que envía las notificaciones (`web/background.py`), el que reenvía la auditoría a un SIEM (`siem.py`), el que comprueba que las descargas en marcha pueden seguir (`web/transfers.py`) y uno por cada trabajo en segundo plano o búsqueda en marcha, cuatro de cada clase como mucho (`server.jobs_at_once`, `server.searches_at_once`; `core/workers.py`): los demás esperan su turno sin ocupar un hilo, y pasa antes el de quien menos tiene en marcha. Las cuotas se miden de una en una, en otro.
- **Parar espera.** Con la señal de parada (`SIGTERM`, Ctrl+C o la orden del servicio de Windows) se dejan de aceptar conexiones y de empezar tareas, se cancela lo que está en segundo plano y se espera a lo demás hasta `server.stop_seconds` (7 segundos). Lo que no acaba se corta; lo que se estaba moviendo o borrando se termina al volver. `workload.py` lleva la cuenta de lo que está en marcha, y restaurar una copia usa la misma: nadie escribe mientras cambia la base de datos.
- **Estado en memoria** (con varios procesos, en el archivo que comparten): los trabajos en marcha, las búsquedas a medias, el uso medido de las cuotas y lo que se está guardando en ellas, el contador de cambios de las páginas que se ponen al día solas, las métricas y la caché de ajustes, que se invalida por número de revisión guardado en la base de datos. Las sesiones, los intentos fallidos y lo que vale una sola vez (los códigos de `/connect`, los retos de las passkeys, los inicios de sesión a medias) están en la base de datos: reiniciar no los pierde.
- **Escribir en la base de datos va por turno.** SQLite deja a uno solo cada vez. Los hilos de un proceso esperan en orden y solo compite el primero, con pausas de un milisegundo como mucho (`db/connection.Writer`): con la espera de SQLite, que duerme cada vez más, a algunos no les llegaba en segundos. Si no llega en 10 segundos se contesta 503 con `Retry-After`. Lo que se apunta en la auditoría a la vez se confirma junto (`db/repositories/audit.py`): cada confirmación espera al disco.
- **Varios procesos, si se piden** (`server.processes`, [ADR 0030](decisiones/0030-varios-procesos.md)). `cli/supervisor.py` abre el puerto, los arranca, pone otro en el sitio del que muere y los para; no atiende peticiones. Lo que uno tiene que ver de los demás pasa por un archivo aparte (`core/processes.py`, `db/shared.py`).
- **En un servidor escriben varios a la vez.** Lo que en SQLite se hace con toda la base bloqueada (un contador, el último administrador, quién bloquea un archivo) pide allí un bloqueo con nombre, y solo espera quien pide el mismo (`write_lock`, en `db/connection.py`).
- **No está pensado para varias réplicas,** tampoco con la base de datos en un servidor. Lo que está en memoria y en los archivos que comparten los procesos no llegaría a los demás equipos. Para alta disponibilidad, usa una sola instancia con reinicio automático (systemd o Docker) y copias de seguridad.

Más detalle en [Flujos](flujos.md), [Datos](datos.md), [Integraciones](integraciones.md) y el [modelo de seguridad](seguridad.md).
