# Integraciones

Todo lo de fuera con lo que habla StorageWeb: para qué, adónde se conecta, qué le envía, cómo se apaga y qué pasa si no contesta. Sirve para abrir el cortafuegos, para saber qué datos salen del servidor y para revisar un cambio que añada un servicio.

**Recién instalado, lo único que sale es la comprobación de vulnerabilidades**, una vez al día. Lo demás está apagado hasta que alguien lo configura.

## De un vistazo

| Integración | Adónde se conecta el servidor | Predeterminado | Se enciende y se apaga en |
|---|---|---|---|
| OSV.dev | `api.osv.dev` (HTTPS) | Cada día | *Sistema → Mantenimiento → Programación*, tarea *Vulnerabilidades* |
| PyPI | `pypi.org` (HTTPS) | Cada día | La misma tarea |
| npm | `registry.npmjs.org` (HTTPS) | Cada día | La misma tarea |
| Have I Been Pwned | `api.pwnedpasswords.com` (HTTPS) | Apagado | `security.password_reject_breached`, en *Seguridad → Contraseñas* |
| Listas de contraseñas comunes | `raw.githubusercontent.com`, o las direcciones de `security.password_common_urls` (HTTPS) | Solo al pedirlo | *Seguridad → Contraseñas*, *Descargar ahora*, y su tarea de mantenimiento, que viene en *Nunca* |
| Microsoft Entra ID | `login.microsoftonline.com` y `graph.microsoft.com` (HTTPS) | Apagado | *Seguridad → Inicio de sesión* |
| OpenID Connect | El emisor de cada proveedor y las direcciones que publica; en GitHub, `github.com` y `api.github.com` (HTTPS) | Apagado | *Seguridad → Inicio de sesión* |
| SAML | La dirección de metadatos del proveedor (HTTPS), solo al leerlos | Apagado | *Seguridad → Inicio de sesión* |
| LDAP y Active Directory | El servidor del directorio: puerto 636 (LDAPS) o 389 (StartTLS o sin cifrar) | Apagado | *Seguridad → Inicio de sesión* |
| Correo por SMTP | El servidor de correo: puerto 587 (STARTTLS), 465 (TLS) o 25 (sin cifrar) | Apagado | *Sistema → Notificaciones* |
| Correo por Microsoft 365 | `login.microsoftonline.com` y `graph.microsoft.com` (HTTPS) | Apagado | *Sistema → Notificaciones* |
| Microsoft Teams | La dirección del flujo de *Workflows* (HTTPS) | Apagado | *Sistema → Notificaciones* |
| Telegram | `api.telegram.org` (HTTPS) | Apagado | *Sistema → Notificaciones* |
| Webhook | La dirección que se escriba (HTTPS, o HTTP dentro de la red) | Apagado | *Sistema → Notificaciones* |
| Ubicación S3 | Amazon S3 o el servidor de `endpoint_url` (HTTPS) | Ninguna | *Sistema → Almacenamiento* |
| Ubicación Azure Blob Storage | `<cuenta>.blob.core.windows.net` o el servidor de `endpoint_url` (HTTPS) | Ninguna | *Sistema → Almacenamiento* |
| Ubicación SMB | El servidor de archivos: puerto 445 | Ninguna | *Sistema → Almacenamiento* |
| Ubicación SFTP | El servidor SSH: puerto 22 | Ninguna | *Sistema → Almacenamiento* |
| Ubicación FTP / FTPS | El servidor FTP: puerto 21 y los del modo pasivo | Ninguna | *Sistema → Almacenamiento* |
| Ubicación WebDAV | La dirección del servidor (HTTPS o HTTP) | Ninguna | *Sistema → Almacenamiento* |
| SIEM | El colector syslog: puerto 514 (UDP o TCP) o 6514 (TLS) | Apagado | *Seguridad → Auditoría → SIEM* |
| Base de datos en un servidor | PostgreSQL: puerto 5432; MySQL y MariaDB: 3306 (TLS, si es otro equipo) | Apagado: un archivo de SQLite | [`database`](../instalacion/base-de-datos.md), en `config.json` |

Los puertos son los predeterminados: todos se pueden cambiar en su ajuste. PAM y las cuentas locales no salen del servidor.

## Lo común a todas

Las peticiones HTTP a un servicio pasan por **un solo cliente**, `storageweb/httpclient.py` ([ADR 0021](decisiones/0021-servicios-de-fuera-en-proveedores.md)):

- **No sigue redirecciones.** Un secreto o un cuerpo nunca acaban en otra dirección.
- **Comprueba el certificado**, con las autoridades del sistema. Solo el webhook deja apagarlo, para un servidor interno.
- **Tiene tiempo y tamaño máximos:** 15 segundos y 16 MB, salvo que el servicio pida otra cosa.
- **Respeta el proxy de salida** (`HTTPS_PROXY`, `HTTP_PROXY` y `NO_PROXY`, en las [variables de entorno](../referencia/rutas.md#del-servidor)).
- **Se identifica** como `StorageWeb/<versión>`, sin ningún identificador de la instalación.

Cuatro cosas usan su propio cliente porque hablan otro protocolo: las ubicaciones de almacenamiento, el SIEM, la base de datos en un servidor y, de los proveedores, SMTP y LDAP (y MSAL, si se elige esa biblioteca para Entra ID). **SMTP, LDAP, SMB, SFTP, FTP, syslog y la base de datos no pasan por el proxy de salida**: necesitan llegar directamente.

Una ubicación WebDAV tampoco sigue redirecciones: si el servidor redirige a otra dirección, da un error que lo dice, y el usuario y la contraseña no salen hacia allí. Escribe en `url` la definitiva, con `https://`.

Las contraseñas, claves y tokens de todas ellas se guardan [cifrados](../administracion/seguridad/secretos.md). Los errores que se enseñan y van al log llevan el nombre del servidor, no la dirección entera, que puede contener un token.

## Comprobaciones de seguridad

| | Vulnerabilidades (OSV.dev, PyPI, npm) | Have I Been Pwned | Listas de contraseñas comunes |
|---|---|---|---|
| **Para qué** | Saber si una biblioteca instalada tiene vulnerabilidades o una versión nueva | Rechazar una contraseña que ya se ha filtrado | Tener una lista más reciente que la que viene con StorageWeb |
| **Qué se envía** | El nombre y la versión de cada biblioteca. A PyPI y npm, solo el nombre | Los 5 primeros caracteres del SHA-1 de la contraseña. Ni ella ni su hash completo | Nada: solo se descarga |
| **Cuándo** | Cada día y con *Comprobar ahora* | Al guardar una contraseña nueva y al pulsar *Probar* | Al pulsar *Descargar ahora*, con `storageweb-admin common-passwords` o con su tarea |
| **Si no contesta** | La página y la ejecución de la tarea lo dicen. Las vulnerabilidades que se conocían siguen saliendo, con la fecha de cuando se preguntó, si la biblioteca está en la misma versión | Se acepta la contraseña, y queda en el log. Las demás reglas se aplican igual | Se queda la lista que hubiera |

Más detalle, en [Vulnerabilidades](../administracion/seguridad/vulnerabilidades.md) y [Contraseñas](../administracion/seguridad/contrasenas.md#filtraciones-conocidas).

## Inicio de sesión

El navegador de la persona va al proveedor por su cuenta. Esta tabla es lo que hace **el servidor**:

| Método | Qué envía | Qué recibe | Permisos que necesita |
|---|---|---|---|
| Entra ID | ID de cliente, secreto y el código de un solo uso de cada inicio de sesión. Para la revisión de cuentas y los nombres de los grupos, el identificador de cada persona y grupo | Nombre, correo, grupos y si la cuenta sigue activa | Los delegados de inicio de sesión. Para leer el directorio, `Group.Read.All` y `User.Read.All` de aplicación. Para saber si la aplicación exige asignación, `Application.Read.All` |
| OpenID Connect | ID de cliente, secreto y el código. Si faltan datos en el id_token, el token de acceso a *userinfo* | Lo que el proveedor diga de la persona | Los permisos `openid profile email` y los que se añadan |
| SAML | Nada: la respuesta firmada la trae el navegador. El servidor solo descarga los metadatos cuando se pide | Los atributos de la respuesta | Ninguno |
| LDAP | La contraseña de la cuenta de servicio y **la de la persona**, para comprobarla | Nombre, correo y grupos | Una cuenta de solo lectura |

- **Registrar o reparar la aplicación de Entra ID** desde StorageWeb necesita que un administrador de Microsoft inicie sesión en ese momento. Los permisos que se usan son `Application.ReadWrite.All`, `DelegatedPermissionGrant.ReadWrite.All` y `AppRoleAssignment.ReadWrite.All`, con la cuenta de esa persona y no con la de la aplicación.
- **La revisión de cuentas** (tarea *Revisar las cuentas*, cada hora) solo existe en Entra ID y en LDAP. Desactiva a quien ya no está en el directorio. Con OpenID Connect y SAML no la hay: una persona de baja no puede volver a iniciar sesión, pero su sesión abierta y sus tokens siguen hasta que caduquen o se cierren.
- **Si el proveedor no contesta**, nadie entra por él. Las sesiones abiertas siguen, y la revisión no toca ninguna cuenta. Ten siempre un administrador local para poder entrar.
- **LDAP sin cifrar** deja las contraseñas a la vista en la red. [Usa LDAPS o StartTLS](../administracion/personas/ldap.md#el-cifrado).

Cómo se configura cada uno, en [Entra ID](../administracion/personas/entra-id.md), [OpenID Connect](../administracion/personas/oidc.md), [SAML](../administracion/personas/saml.md) y [LDAP](../administracion/personas/ldap.md).

## Notificaciones

Todos los canales reciben lo mismo: qué ha pasado, cuándo, quién (su nombre de usuario), desde qué dirección IP y un enlace a la página. **Son datos personales que salen del servidor**: tenlo en cuenta al elegir el canal y [qué se notifica](../administracion/sistema/notificaciones.md#que-se-avisa).

| Canal | Con qué se identifica | Qué más hay que saber |
|---|---|---|
| SMTP | Usuario y contraseña (opcional) | A varios destinatarios, en copia oculta |
| Microsoft 365 | Una aplicación con `Mail.Send`, o la cuenta que inició sesión en la página | Con `Mail.Send` de aplicación se puede enviar como cualquier buzón: [limítalo a uno](../administracion/sistema/notificaciones.md#microsoft-365) |
| Microsoft Teams | La propia dirección del flujo | Quien tenga la dirección puede publicar en el canal: se guarda como un secreto |
| Telegram | El token del bot | El servidor lee también los últimos mensajes que recibió el bot, para ofrecer los chats y vincular el de cada persona |
| Webhook | Firma HMAC-SHA256, si hay secreto | El JSON lleva el suceso entero. [Su formato](../administracion/sistema/notificaciones.md#webhook) |

**Si un canal falla**, se reintenta al minuto, a los 5, a los 15, a la hora y a las 3 horas. Después queda como fallida en el historial. El *Resumen* avisa mientras el último envío de un canal no haya llegado, y los demás canales siguen.

## Almacenamiento

Una ubicación recibe **los archivos enteros y sus nombres**. StorageWeb no los cifra antes de enviarlos: si el almacenamiento es de otra empresa, usa su cifrado en reposo.

| Tipo | Va cifrado | Con qué se identifica |
|---|---|---|
| S3 | Con HTTPS, salvo que `endpoint_url` sea `http://` | Clave de acceso y clave secreta. Sin ellas, las del entorno: variables de Amazon o el rol de la máquina |
| Azure Blob Storage | Igual que S3 | Clave de la cuenta o token SAS |
| SMB | Con el cifrado de SMB 3 (`encrypt`), encendido de forma predeterminada | Usuario y contraseña |
| SFTP | Siempre (SSH). Sin `host_key` **se acepta cualquier servidor** | Contraseña o clave privada |
| FTP / FTPS | Con `tls`, encendido de forma predeterminada. Sin él, nada va cifrado | Usuario y contraseña |
| WebDAV | Con una `url` de `https://` | Usuario y contraseña |

- **La copia de seguridad fuera del servidor** usa una de estas ubicaciones. Cada copia lleva la clave de cifrado y los hashes de las contraseñas: esa ubicación tiene que estar tan protegida como el servidor.
- **Si no contesta**, solo falla lo que está en ella. La carpeta sale con su error y el *Resumen* avisa.
- **S3, Azure, SMB y SFTP necesitan una biblioteca** que no se instala sola: son los [extras opcionales](../instalacion/index.md#extras-opcionales).

Los campos de cada tipo están en [Almacenamiento](../administracion/sistema/ubicaciones.md#ubicaciones-remotas).

## SIEM

Envía cada suceso de la auditoría según se escribe: fecha, acción, usuario, dirección IP, sobre qué y el detalle. **Solo TLS va cifrado**: con UDP o TCP, los nombres y las direcciones viajan a la vista.

Va por una cola aparte de 10 000 sucesos. Un colector caído no frena el servicio; si la cola se llena, lo que no cabe se pierde solo para el SIEM. Lo que haya en la cola al parar el servicio tampoco se envía. En la base de datos está siempre todo. Más en [Auditoría y SIEM](../administracion/seguridad/auditoria.md#siem).

## Lo que se conecta a StorageWeb

| Quién | Por dónde | Con qué se identifica | Se apaga con |
|---|---|---|---|
| Programas y scripts | `/api/v1` | Token de API | `security.api_tokens_enabled` |
| Administración por programa | `/api/v1/admin` | Token de alcance `admin` | `security.admin_tokens_enabled` (apagado de forma predeterminada) |
| Unidad de red y clientes WebDAV | `/dav/` | Usuario y token de API | `security.webdav_enabled` |
| Extensión de VS Code | `/dav/`, `/api/v1` y `/connect/…` | Token de API, que consigue al [conectarse](flujos.md#conectar-una-aplicacion) | `security.api_tokens_enabled` y `security.webdav_enabled`; conectarse desde el navegador, con `security.app_connect_enabled` |
| Prometheus | `/metrics` | Token propio, o la red desde la que pregunta | `metrics.enabled` (apagado de forma predeterminada) |
| Vigilancia y Docker | `/healthz` | Nada. Contesta solo si funciona, sin la versión | No se apaga |
| Quien recibe un enlace | `/s/…` | La dirección del enlace y su contraseña, si tiene | `links.enabled` |
| El proveedor de inicio de sesión | `/auth/<método>/…`, a través del navegador | La respuesta del proveedor, comprobada | Apagar el método |

La extensión de VS Code habla solo con el servidor de StorageWeb y, si se usa la cuenta de Windows, con Microsoft a través del propio VS Code.

**El navegador no pide nada a terceros** al abrir una página: los tipos de letra, los iconos y las bibliotecas de JavaScript los sirve StorageWeb, y su política de contenido (CSP) no deja cargar otra cosa. Sí hay enlaces que se abren al pulsarlos: `osv.dev`, `www.cve.org`, `pypi.org` y `www.npmjs.com` en *Vulnerabilidades*, `entra.microsoft.com` y `microsoft.com/devicelogin` en Entra ID, y `t.me` para vincular Telegram.

## Un servidor sin salida a internet

StorageWeb funciona entero sin internet. Conviene:

1. Poner la tarea *Vulnerabilidades* en *Nunca*, para que no falle cada día. Las bibliotecas se revisan entonces desde otra instalación con la misma versión.
2. Dejar apagado *Have I Been Pwned*. La lista de contraseñas comunes que viene con StorageWeb no necesita conexión, y se puede subir otra a mano.
3. Usar cuentas locales, PAM, LDAP o un proveedor de la propia red.
4. Instalar los extras opcionales con sus archivos descargados en otro equipo.

## Al añadir un servicio

Los pasos están en [Extender](../desarrollo/extender.md#anadir-una-fuente-de-datos-externa-un-proveedor). Una prueba (`tests/unit/test_docs.py`) falla si hay un proveedor, un tipo de ubicación o un servidor de destino que no sale en esta página.
