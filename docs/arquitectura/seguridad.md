# Modelo de seguridad

Qué protege StorageWeb, de quién y cómo. Va en tres partes: [lo que hace siempre](#amenazas-y-controles), [lo que depende de cómo se configure](#lo-que-depende-de-la-configuracion) y [lo que no hace](#limitaciones-conocidas). La lista para poner un servidor en marcha es [otra página](../operacion/produccion.md).

## Activos

| Activo | Dónde |
|---|---|
| Archivos de los usuarios | Sistema de archivos (homes y carpetas compartidas) |
| Credenciales | Hashes scrypt (`users.password_hash`); hashes SHA-256 de los tokens de API (`api_tokens`); los secretos que hay que poder usar, cifrados con AES-256-GCM (ver [Secretos guardados](../administracion/seguridad/secretos.md)); la clave que los cifra (`encryption.key` o el entorno) y `secret_key` |
| Sesiones | Una fila de la tabla `sessions` por sesión; la cookie, firmada, solo dice cuál es, así que se puede cerrar desde el servidor |
| Registro de auditoría | `audit_log` |

## Actores y fronteras de confianza

```mermaid
flowchart LR
    subgraph Internet
        A[Usuario anónimo]
        U[Usuario autenticado]
        M[Administrador]
    end
    subgraph Servidor
        P[Proxy HTTPS] --> S[StorageWeb<br/>usuario storageweb]
        S --> F[(Archivos y<br/>base de datos)]
    end
    E[Proveedores de inicio de sesión]
    X[Ubicaciones, notificaciones y SIEM]
    A & U & M --> P
    S <--> E
    S --> X
```

- **Lo que se considera hostil:** todo lo que llega del navegador (rutas, nombres de archivo, cabeceras, cuerpos) y las cabeceras `X-Forwarded-*` si no hay un proxy de confianza.
- **Lo que se considera de confianza:**
  - el sistema operativo y quien tiene acceso de root;
  - el proxy inverso, si `behind_proxy` está activo;
  - los proveedores de inicio de sesión que da de alta un administrador, a los que se llega por TLS.

Qué se envía a cada servicio de fuera está en [Integraciones](integraciones.md).

## Amenazas y controles

| Amenaza | Control | Dónde |
|---|---|---|
| Acceder a archivos de otro usuario o del sistema (path traversal, symlinks) | `resolve_inside` resuelve la ruta real y exige que quede dentro de la raíz. Rechaza `..`, y una ruta absoluta cuenta desde esa raíz. Borrar y renombrar no siguen el symlink final (`resolve_entry`) | `core/safe_paths.py` |
| Salir de la raíz en almacenamiento remoto (S3, SMB, SFTP, FTP, WebDAV, Azure) | Toda ruta pasa por `clean_rel`: rechaza `..`, unidades (`C:`) y caracteres de control (NUL, CR, LF: comandos FTP o cabeceras HTTP inyectadas), convierte `\` en `/` y quita las barras iniciales; la ruta siempre se une a la raíz de la carpeta | `core/backends/base.py` |
| Nombres especiales de Windows: saltarse los «ocultos para todos» o colgar una petición sin salir de la carpeta | En el disco de un servidor Windows, siempre en SMB, y en SFTP, FTP o WebDAV con la opción *El servidor es Windows* (`windows_server`), se rechaza cualquier trozo de la ruta que Windows no trate tal cual: acabado en punto o espacio (`secreto.md.` abriría `secreto.md`), con `:` (flujos de NTFS: `secreto.md::$DATA`), comodines o un dispositivo (`CON`, `NUL`, `COM1`… también con extensión; `CON` dejaba la petición colgada). Un nombre corto de 8.3 (`SECRET~1.MD`) solo vale en el disco local y si es el nombre de verdad: en SMB y con `windows_server` se rechaza siempre. Los tests de ataques los prueban en el visor, la descarga, el editor y el explorador | `core/safe_paths.py` (`windows_reserved`, `resolve_inside`), `core/backends/smb.py` |
| Servidor remoto malicioso o comprometido | Los nombres que devuelve un listado se filtran (`is_safe_name`: ni `..`, ni `a/b`, ni caracteres de control); WebDAV rechaza XML con `DOCTYPE` o entidades; el certificado TLS de FTPS y WebDAV se comprueba, salvo que el admin lo desactive; la clave del servidor SFTP, **solo si se rellena `host_key`** | `core/storage/listing.py`, `core/backends/` |
| Nombres de archivo maliciosos | `safe_filename`: solo el último componente, sin caracteres de control ni reservados, NFC, ≤ 255 bytes, sin nombres reservados de Windows. Renombrar en disco lo vuelve a comprobar en el backend | `core/safe_paths.py`, `core/backends/local.py` |
| CSRF | Token aleatorio por sesión, comparado en tiempo constante, en POST/PUT/DELETE (formularios y `X-CSRF-Token`) | `web/guards/` |
| Conectar aplicaciones desde el navegador (`/connect`) | OAuth con PKCE: el código de vuelta es de un solo uso, caduca a los 5 minutos y solo se canjea con el *verifier* que nunca sale del equipo (otro programa que capture la vuelta no puede usarlo); un canje fallido gasta el código y cuenta como infracción; la dirección de vuelta está fijada por aplicación (`vscode://storageweb.storageweb-sync/auth`), nunca una web cualquiera; la página exige sesión y CSRF y pregunta antes; el token se crea al canjear y se ve y revoca en *Mi perfil* | `core/connect.py`, `web/views/connect.py`, [ADR 0016](decisiones/0016-conectar-aplicaciones-con-el-navegador.md) |
| Ocultos para todos (`storage.hidden_patterns`) | Se comprueba en cada acceso (rutas de la web, subidas por partes, WebDAV y destino de `COPY`/`MOVE`): como si no existieran y sin poder crearlos. No es un control de acceso; la lista de patrones no se envía a los clientes, solo una marca en la ruta concreta pedida | `patterns.py`, `core/storage.is_hidden` |
| Unidad de red (WebDAV) | Solo credenciales en la cabecera (`Basic usuario:token`, o la contraseña si el admin lo permite; `Bearer`): la cookie del navegador no vale en `/dav/`, así que no hay CSRF posible. Mismos permisos que la web en cada petición, más el de borrar para sobrescribir; `Destination` de `COPY`/`MOVE` solo dentro de `/dav/` del mismo servidor; los fallos cuentan para los bloqueos | `web/views/dav.py`, `guards._load_dav_user` |
| Archivos subidos que se ejecutan en el navegador (HTML, SVG) | Las descargas (web y WebDAV) van como adjunto y con `Content-Security-Policy: sandbox` | `web/downloads.py` |
| Documentos que se ven en el navegador (visor) | El Markdown se convierte en el servidor sin dependencias y con todo el texto escapado: solo salen las etiquetas que genera el conversor; los enlaces solo a `http(s)`, `mailto` o rutas de la misma carpeta raíz (ni `javascript:` ni `data:`); las imágenes, solo de la misma raíz (una externa diría a un tercero quién lee el documento). El HTML y el SVG se ven como código. Los diagramas `mermaid` los dibuja Mermaid en un marco aislado por documento (`sandbox allow-scripts` en el `iframe` y en su CSP: origen opaco, sin cookies ni acceso a la página; el código entra por `postMessage` y solo sale la altura). Mermaid se copia con `tools/vendor.py`, que comprueba su huella. Las imágenes, los PDF, el vídeo y el audio los sirve `files.inline` **en línea pero con el tipo de `core/preview/media_types.json`** (nunca el del archivo ni el del sistema), con `nosniff`, aislados (`Content-Security-Policy: sandbox`) y `Cross-Origin-Resource-Policy: same-origin`; el PDF, además, solo enmarcable desde StorageWeb (`frame-ancestors 'self'`, `X-Frame-Options: SAMEORIGIN`) y abierto por el visor de PDF del navegador. El SVG nunca entra en esa lista (es un documento con scripts), y el JSON se valida al arrancar: un tipo que no sea imagen, vídeo, audio o `application/…`, o `svg`/`html`, para el arranque | `core/preview/markdown.py`, `core/preview/`, `core/preview/media_types.json`, `web/views/files.py` (`view`, `inline`, `diagram_frame`) |
| Interceptar el tráfico | HTTPS en el proxy, cookie `Secure` y, en las respuestas por HTTPS, `Strict-Transport-Security` de un año | `web/guards/headers.py`; [HTTPS](../instalacion/https.md) |
| Fingir otra dirección IP con `X-Forwarded-*` (para esquivar un bloqueo o abrir `/metrics`) | Esas cabeceras solo se aceptan de `network.trusted_proxies`: de forma predeterminada, el propio equipo y las redes privadas. A los demás se les quitan | `web/proxy.py` |
| Robo o fijación de sesión | Cookie `HttpOnly`, `Secure` y `SameSite=Lax`; la sesión se limpia al iniciar y al cerrar sesión; caducidad | `app.py`, `guards.start_session` |
| Fuerza bruta y enumeración de usuarios | Espera creciente y bloqueo por cuenta, bloqueo por IP, bloqueo automático de las direcciones que reinciden, prueban nombres que no existen o caen en un nombre trampa; hash ficticio para igualar tiempos. Los fallos están en la base de datos: reiniciar no los olvida | `core/throttle.py`, `core/blocking/`, `providers/local/`; [Bloqueos](../administracion/seguridad/intentos.md) |
| Repetir algo que vale una sola vez (el código de `/connect`, el reto de una passkey, la respuesta de un proveedor SAML) | Se gasta en la base de datos en un solo paso, así que de dos a la vez solo entra uno. Lo que solo se compara se guarda como hash, y lo que hay que recuperar, cifrado con la clave de los ajustes. Caduca aunque la limpieza no se haga, no va en las copias de seguridad y, al restaurar una, nada de lo anterior vuelve a valer | `core/one_time.py` |
| Contraseña robada | Verificación en dos pasos (aplicación de códigos, passkeys y códigos de recuperación), que se puede exigir; reglas y lista de contraseñas comunes; las sesiones y los tokens se ven y se cortan | `core/mfa/`, `core/passwords.py`; [Verificación en dos pasos](../administracion/seguridad/verificacion.md) |
| Token de API robado | Solo se guarda su hash; alcance (`read`, `write`, `admin`), caducidad y límites; el de administración, además, desde unas redes; se desactiva o se revoca al momento | `core/tokens.py`; [API y WebDAV](../administracion/seguridad/aplicaciones.md) |
| Enlace para compartir que se difunde | Dirección con 192 bits al azar, de la que se busca el hash; caducidad, contraseña y límite de descargas; en cada uso se vuelven a mirar los permisos de quien lo creó | `core/links/`; [Enlaces para compartir](../administracion/acceso/enlaces.md) |
| Leer por la búsqueda lo que no se puede descargar | Buscar dentro de los archivos (y enseñar el trozo encontrado) pide el permiso de descargar en esa carpeta | `core/finder/engine.py` |
| Un archivo preparado para agotar el servidor al abrirlo (una «bomba» ZIP, una imagen enorme) | Al buscar dentro de un documento se descomprimen como mucho 64 MB por parte, y de un PDF se leen 500 páginas; no se hacen miniaturas de más de 80 megapíxeles | `core/finder/content.py`, `core/preview/thumbnails.py` |
| XML preparado (entidades externas, «billion laughs») | Se rechaza cualquier `DOCTYPE` o entidad, en WebDAV y en SAML | `xmlsafe.py` |
| Una biblioteca con vulnerabilidades | Comprobación diaria contra OSV.dev, con aviso; las versiones de la imagen Docker van fijadas con su huella | `core/advisories/`; [Vulnerabilidades](../administracion/seguridad/vulnerabilidades.md) |
| Archivos cambiados por fuera (ransomware, corrupción) | *Integridad*: huellas, aviso de cambios masivos y cuarentena. Necesita el [índice de búsqueda](../administracion/sistema/buscador.md), que viene apagado | `core/integrity.py`; [Integridad](../administracion/seguridad/integridad.md) |
| Open redirect tras el login | `safe_next` solo admite rutas relativas del propio sitio | `web/guards/` |
| XSS | Escape automático de Jinja; CSP `default-src 'self'` sin scripts en línea y con un solo estilo en línea, permitido por su huella SHA-256 | `templates/`, `web/guards/headers.py` |
| Clickjacking | `X-Frame-Options: DENY` y `frame-ancestors 'none'` | ídem |
| Escalada de privilegios en la app | Permisos comprobados en el servidor en cada acción (también en cada parte de una subida); desde la administración nadie se quita su propio rol, y ni ella ni el rol que da un proveedor dejan el servidor sin administradores ([con dos excepciones](../administracion/personas/roles.md)) | `core/permissions.py`, `core/accounts/` |
| Suplantación con SSO | `state`, `nonce`, PKCE; validación de `iss`, `aud`, `azp`, `exp`, `nbf` y `tid`; firma del id_token en OpenID Connect y de la respuesta en SAML; nunca se vincula a una cuenta local o PAM del mismo nombre | `providers/entraid/`, `providers/oidc/`, `providers/saml/`, `core/accounts/` |
| Agotar disco o memoria | Límite por petición y por archivo; lo que pasa de 1 MB se comprueba antes de recibirlo, con su sitio apartado en el disco; streaming en subidas y descargas; limpieza de subidas abandonadas | `core/uploads.py`, `web/receiving.py` |
| Ocupar el servidor con muchas operaciones lentas | Las descargas del disco no ocupan un hilo; los ZIP, las ubicaciones remotas y las carpetas enormes tienen un tope, y los trabajos y las búsquedas esperan su turno. Sin sitio, 503 | `web/transfers.py`, `core/slots.py`, `core/workers.py`, `core/backends/gate.py` |
| Leer o cambiar lo que va y viene de la base de datos, si está en otro equipo | TLS obligatorio y certificado comprobado con su nombre, salvo que se cambie en la dirección; la contraseña va aparte y puede ir cifrada | `databases.py`; [Base de datos en un servidor](../instalacion/base-de-datos.md#la-conexion-cifrada) |
| Fuga de secretos | `client_secret` y los secretos de las ubicaciones (claves, contraseñas, claves privadas, tokens SAS) nunca se muestran en la web ni en `config-check`; las listas de objetos se muestran por su nombre; `config.json` en `0640`; copias en `0600` | `settings/`, `core/backups/archive.py` |
| Compromiso del proceso | Usuario sin privilegios; systemd con `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`, `PrivateTmp`, `RestrictAddressFamilies` | `packaging/systemd/` |

## Lo que depende de la configuración

Estos controles existen, pero que protejan o no depende de un ajuste. El valor es el de una instalación nueva.

| Control | Ajuste | Predeterminado | Qué conviene |
|---|---|---|---|
| Permisos de las cuentas nuevas | `permissions.default_role` | `none` | Dejarlo: nadie descarga ni cambia nada hasta que se le da un rol |
| Exigir la verificación en dos pasos | `security.mfa_required` | `off` | `admins` como mínimo |
| Rechazar las contraseñas comunes | `security.password_reject_common` | `true` | Dejarlo |
| Rechazar las contraseñas filtradas | `security.password_reject_breached` | `false` | Encenderlo si el servidor sale a internet |
| Bloqueo automático de direcciones | `security.ip_ban_enabled` | `true` | Dejarlo |
| Cookie de sesión solo por HTTPS | `session.cookie_secure` | `true` | Dejarlo. `false` es para probar en `http://localhost` |
| Contraseña de la cuenta en la unidad de red | `security.webdav_passwords_enabled` | `false` | Dejarlo: solo tokens |
| Redes desde las que se usa la unidad de red | `security.webdav_allowed_networks` | vacío (todas) | Las de la oficina y la VPN, si se puede |
| Tokens de administración | `security.admin_tokens_enabled` | `false` | Si se encienden, con sus redes en `security.admin_token_allowed_networks` |
| Caducidad máxima de los tokens | `security.api_token_max_days` | `0` (sin máximo) | Ponerla |
| Caducidad máxima de los enlaces para compartir | `links.max_days` | `30` | Dejarla o acortarla |
| Contraseña en todos los enlaces | `links.require_password` | `false` | Encenderlo si lo que se comparte es delicado |
| Carpetas del servidor que se pueden publicar | `storage.allowed_folders` | vacío (todas) | Las de datos, fijadas en `config.json` |
| Tamaño máximo de un archivo | `uploads.max_file_size_mb` | `0` (sin límite) | Según el disco |
| Índice de búsqueda, que necesita *Integridad* | `finder.engine` | `live` (sin índice) | `index` para vigilar los archivos |
| Auditoría fuera del servidor | `audit.syslog` | vacío (no se envía) | Un SIEM: así no la puede borrar quien entre en el servidor |
| Métricas | `metrics.enabled` | `false` | Si se encienden, con token |

Las **copias de seguridad automáticas** tampoco vienen programadas: se encienden en [*Sistema → Copias de seguridad*](../administracion/sistema/copias.md#automaticas). *Seguridad → [Estado de la seguridad](../administracion/seguridad/estado.md)* revisa buena parte de esto en tu servidor.

## Decisiones con impacto en la seguridad

- **En Entra ID, con la implementación de serie (`oauth2`), no se verifica la firma del id_token:** se obtiene directamente del endpoint de token por TLS y con autenticación del cliente ([ADR 0004](decisiones/0004-firma-id-token.md)). Con `msal` tampoco; lo demás del token (`aud`, `azp`, `iss`, `exp`, `nbf`) lo comprueba StorageWeb con las dos.
- **Un único usuario de servicio** escribe todos los archivos. El aislamiento entre usuarios lo garantiza la aplicación, no el sistema operativo ([ADR 0009](decisiones/0009-usuario-de-servicio.md)).
- **Las ubicaciones de almacenamiento las configura un admin:** su dirección (endpoint S3, URL WebDAV, servidor SFTP/FTP/SMB) puede apuntar a cualquier equipo de la red. Un admin ya tiene control total de la instalación, así que no se limita; quien tenga el rol admin debe ser de confianza.
- **`tests/integration/files/test_path_security.py`** ataca todas las operaciones (navegar, descargar, subir, subir por partes, crear carpeta, renombrar, borrar) en disco y en cada tipo remoto con rutas y nombres maliciosos, y comprueba que nada fuera de la raíz se lee ni cambia.

## Limitaciones conocidas

- **Sin antivirus:** los archivos subidos no se analizan.
- **Sin cifrado en reposo propio:** los archivos se guardan tal cual; cifra el disco o la ubicación. Solo van cifrados los secretos.
- **La auditoría vive en el servidor:** quien tenga la base de datos puede cambiarla, y un administrador puede acortar cuánto se conserva. Para que no dependa de él, envíala a un SIEM.
- **La baja de una persona tarda en llegar:** con Entra ID y LDAP, hasta la siguiente revisión de cuentas (cada hora). Con OpenID Connect, SAML y PAM no hay revisión: hay que desactivar su cuenta en StorageWeb para cortar su sesión y sus tokens.
- **Un solo equipo:** puede servir con [varios procesos](../instalacion/configuracion.md#varios-procesos), que comparten sesiones, intentos fallidos y límites. Repartido entre varios equipos no: los límites de cada uno irían por su cuenta.

Ver la [lista de producción](../operacion/produccion.md).
