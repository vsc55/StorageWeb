# 0021. Los servicios de fuera, en proveedores, y un solo cliente HTTP

- **Estado:** Aceptada
- **Fecha:** 2026-12-03

## Contexto

StorageWeb habla con bastantes servicios de fuera: OSV.dev, PyPI y npm (*Vulnerabilidades*), Have I Been Pwned y las listas de palabras (*Contraseñas*), Microsoft Entra ID y Microsoft Graph (inicio de sesión, directorio, correo de Microsoft 365), Telegram, Microsoft Teams, un webhook y un servidor SMTP (*Notificaciones*). Además guarda archivos en almacenamientos externos (S3, Azure, SMB, SFTP, FTP, WebDAV) y reenvía la auditoría a un SIEM.

Con el tiempo, cada uno había crecido donde se usaba. Había varias formas de hacer una petición HTTP, unas siguiendo redirecciones y otras no, con tiempos máximos distintos. Las direcciones y los enlaces a las páginas de cada servicio estaban repartidos entre `core/` y `web/`, y las pruebas sustituían la red en sitios distintos. Si un servicio cambiaba una dirección o un formato, había que buscar el cambio por todo el código, y una prueba podía salir a internet sin que nadie lo notara.

## Decisión

**Todo lo de hablar con un servicio vive en su carpeta de `src/storageweb/providers/`**: sus direcciones, su formato, sus errores y los enlaces a sus páginas. Quien lo usa (`core/advisories`, `core/passwords`, `core/notifications`…) solo llama a sus funciones. Hay tres clases de proveedor:

| Clase | Carpetas | Cómo contestan |
|---|---|---|
| Métodos de inicio de sesión ([ADR 0015](0015-extensiones-que-se-descubren.md)) | `local/`, `pam/`, `ldap/`, `entraid/`, `oidc/`, `saml/` | Una subclase de `AuthMethod` que se descubre sola; declara sus orígenes (`origins`) para la CSP |
| Fuentes de datos | `osv/`, `pypi/`, `npm/`, `hibp/`, `wordlists/` | Nunca lanzan: `{"ok": True, …}` o `{"ok": False, "error": …}`, y quien pregunta decide qué decir |
| Canales de notificaciones | `smtp/`, `msteams/`, `telegram/`, `webhook/`, `entraid/mail.py` | Lanzan su propio error con el motivo; `core/notifications/channels.py` lo convierte en el que se enseña en el historial |

**Solo `storageweb/httpclient.py` hace peticiones HTTP.** Ofrece `fetch` (la respuesta tal cual), `request` (un error HTTP es una excepción) y `fetch_json` (para las fuentes de datos, nunca lanza). Nunca sigue redirecciones, tiene tiempo y tamaño máximos y usa el TLS de `tls.py` y el proxy del sistema. Su único punto de sustitución es `httpclient.transport`: las pruebas lo cambian con `tests/helpers.fake_http`, y `tests/conftest.no_internet` contesta «inalcanzable» a todo lo que no sea el propio equipo.

**Lo que habla un protocolo propio** se queda donde está, y está permitido expresamente:

- **Los almacenamientos externos** (`core/backends/`, [ADR 0014](0014-almacenamiento-externo.md)) son los *proveedores de almacenamiento*. Ya cumplen la idea: un archivo por tipo con todo lo de su servicio, que se descubre solo y declara su esquema. Usan la biblioteca de cada protocolo (`boto3`, `azure-storage-blob`, `smbprotocol`, `paramiko`, `ftplib`) o, en WebDAV, `urllib` con sus métodos propios (`PROPFIND`, `MOVE`, `COPY`), con cuerpos de cualquier tamaño en streaming y rangos. Ninguna de esas cosas encaja en un cliente pensado para respuestas cortas. Se quedan en `core/` porque son la forma de guardar los archivos, no un servicio al que se pregunta.
- **El SIEM** (`storageweb/siem.py`) es un *proveedor de destino*: solo envía (syslog por UDP, TCP o TLS, o un archivo JSON por líneas), desde un hilo con su cola, y no es HTTP.
- **El correo SMTP** (`providers/smtp/`) usa `smtplib`, con el TLS común.
- **Los directorios LDAP** (`providers/ldap/client.py`) usan `ldap3`.
- **MSAL** (`providers/entraid/msal.py`) es la biblioteca opcional de Microsoft, que hace sus propias peticiones.

`tests/unit/test_network_boundary.py` lo vigila: falla si un módulo fuera de esos sitios importa una biblioteca de red. Lo que estuviera a medio pasar iría en su lista `PENDING` y la prueba obliga a quitarlo de ahí al terminar (hoy está vacía).

## Alternativas consideradas

- **Dejar cada servicio donde se usa:** es lo que había, y era donde estaba el problema.
- **Una biblioteca HTTP de fuera (`requests`, `httpx`):** un cliente propio de cien líneas sobre `urllib` hace lo que hace falta sin otra dependencia que fijar y vigilar (ver las dependencias fijadas en `requirements/`).
- **Pasar también los almacenamientos y el SIEM por `httpclient`:** no tiene sentido para protocolos que no son HTTP. En WebDAV obligaría a dar al cliente común streaming, rangos y métodos propios que solo usa ese tipo.
- **Mover los almacenamientos a `providers/`:** su registro, su esquema y su lugar en las capas ya están resueltos en `core/backends/`; moverlos no cambia nada para quien los usa.

## Consecuencias

- Si un servicio cambia una dirección, un formato o un error, se arregla en su carpeta y en ningún sitio más.
- Todas las peticiones se comportan igual: sin redirecciones (un enlace que redirige se avisa, no se sigue), con tiempo y tamaño máximos, con el proxy del sistema.
- Las pruebas cortan la red en un solo punto y no pueden salir a internet sin querer.
- Los orígenes de la CSP los declara cada método de inicio de sesión: la web no escribe ninguna dirección de Microsoft.
- Las herramientas de desarrollo `tools/deps.py` y `tools/vendor.py` conservan su propia petición: se ejecutan antes de que el paquete esté instalado.
- Un servicio nuevo es una carpeta nueva ([Extender → Añadir una fuente de datos externa](../../desarrollo/extender.md#anadir-una-fuente-de-datos-externa-un-proveedor)). Si usa un protocolo que no es HTTP, se añade a la lista de permitidos de la prueba con su motivo.
