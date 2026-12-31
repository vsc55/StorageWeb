# HTTPS con nginx, Apache o Caddy

StorageWeb escucha en HTTP en `127.0.0.1:8080` y espera un **proxy inverso con HTTPS** delante. HTTPS es imprescindible por tres motivos:

- la cookie de sesión solo se envía por HTTPS (`session.cookie_secure = true`);
- Microsoft Entra ID solo acepta URLs de vuelta HTTPS (salvo `localhost`);
- las contraseñas y los archivos viajan cifrados.

Hay plantillas listas para **nginx**, **Apache** y **Caddy** (abajo); sirve cualquier otro proxy que envíe las cabeceras `X-Forwarded-*` y permita cuerpos grandes (ver *Otros proxies*). En **Windows**, usa Caddy: [guía de Windows](windows.md).

```mermaid
flowchart TD
    B[Navegador] -- HTTPS --> P["nginx, Apache o Caddy<br/>(certificado)"]
    P -- "HTTP local + X-Forwarded-For,<br/>-Proto, -Host, -Prefix" --> W["Waitress<br/>127.0.0.1:8080"]
    W -- "con server.behind_proxy<br/>deja pasar las cabeceras" --> F["ProxyFix<br/>(network.proxy_hops)"]
    F --> A["StorageWeb ve HTTPS,<br/>la dirección pública y la IP real"]
```

## nginx

Los paquetes instalan la plantilla en `/usr/share/storageweb/nginx-storageweb.conf`. En el repositorio está en `packaging/nginx/storageweb.conf`. El instalador la copia con `install.sh --nginx`.

```bash
sudo cp /usr/share/storageweb/nginx-storageweb.conf /etc/nginx/sites-available/storageweb
sudo nano /etc/nginx/sites-available/storageweb          # server_name y certificados
sudo ln -s /etc/nginx/sites-available/storageweb /etc/nginx/sites-enabled/
sudo certbot --nginx -d files.midominio.com
sudo nginx -t && sudo systemctl reload nginx
```

### Directivas importantes

| Directiva | Valor | Por qué |
|---|---|---|
| `client_max_body_size` | ≥ `server.max_request_mb` | Tamaño máximo de petición. Las subidas desde el navegador van en partes de hasta 32 MB, pero la subida sin JavaScript y la [unidad de red](../uso/unidad-de-red.md) (WebDAV) usan una sola petición por archivo. |
| `proxy_request_buffering off` | | Las subidas pasan directas a la aplicación, sin copia temporal en nginx. |
| `proxy_buffering off` y `proxy_max_temp_file_size 0` | | Descargas en streaming sin límite (de forma predeterminada nginx guarda hasta 1 GB en temporal). |
| `proxy_read_timeout`, `proxy_send_timeout` | `300s` | Son tiempos de inactividad, no de duración total. |
| `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Forwarded-Host` | | La aplicación los usa con `server.behind_proxy = true` para conocer la IP real (auditoría y bloqueo de intentos) y generar URLs HTTPS. |
| `proxy_set_header X-Forwarded-Prefix ""` | | La subruta solo la dice el proxy: vacía, nginx no la envía y se pierde la que pudiera mandar el cliente (que la aplicación usaría en sus enlaces). Bajo una subruta, pon la tuya. |
| `ssl_protocols TLSv1.2 TLSv1.3` | | Solo versiones seguras de TLS (es lo que hace nginx de forma predeterminada desde la 1.23.4; la línea cubre versiones anteriores). |
| `server_tokens off` | | No anuncia la versión de nginx en las páginas de error ni en la cabecera `Server`. |
| `access_log`, `error_log` | `/var/log/nginx/storageweb.*` | Logs propios del sitio, sin mezclarlos con los de otros. |

## Apache

Apache 2.4 con `mod_proxy`. Los paquetes instalan la plantilla en `/usr/share/storageweb/apache-storageweb.conf` (en el repositorio, `packaging/apache/storageweb.conf`), y el instalador la copia y activa los módulos con `install.sh --apache`.

Debian / Ubuntu:

```bash
sudo cp /usr/share/storageweb/apache-storageweb.conf /etc/apache2/sites-available/storageweb.conf
sudo nano /etc/apache2/sites-available/storageweb.conf        # ServerName y certificados
sudo a2enmod proxy proxy_http ssl headers http2 reqtimeout rewrite
sudo a2ensite storageweb
sudo certbot --apache -d files.midominio.com
sudo apachectl configtest && sudo systemctl reload apache2
```

RHEL / Fedora / Rocky: copia la plantilla a `/etc/httpd/conf.d/storageweb.conf` (paquetes `httpd` y `mod_ssl`; los módulos ya vienen cargados), cambia las rutas de los logs a `/var/log/httpd/`, `sudo certbot --apache -d files.midominio.com` y `sudo systemctl reload httpd`. Con SELinux, Apache necesita permiso para conectar con la aplicación: `sudo setsebool -P httpd_can_network_connect 1`.

### Directivas importantes

| Directiva | Valor | Por qué |
|---|---|---|
| `LimitRequestBody` | ≥ `server.max_request_mb` (en bytes) | Tamaño máximo de petición, como `client_max_body_size` en nginx. **Desde Apache 2.4.54 el límite predeterminado es 1 GB**: sin esta línea, la subida sin JavaScript y la unidad de red (WebDAV) fallan con 413 en archivos grandes. Como mucho 2147483647; `0` = sin límite. |
| `RequestReadTimeout … body=300,MinRate=1` | | `mod_reqtimeout` corta de forma predeterminada a los 20 s una petición cuyo cuerpo llega despacio: una subida lenta fallaría. |
| `Timeout`, `ProxyTimeout` | `300` | Tiempos de inactividad con el cliente y con la aplicación. |
| `ProxyPass … nocanon` y `AllowEncodedSlashes NoDecode` | | La ruta llega tal cual a la aplicación, que la valida. Sin ellas, Apache rechaza o cambia nombres con `%`, `#`, `?` o barras codificadas. |
| `ProxyPreserveHost On` | | La aplicación ve la dirección pública; WebDAV lo necesita para `COPY` y `MOVE` (comprueba que el destino es el mismo servidor). |
| `RequestHeader set X-Forwarded-Proto "https"` | | `X-Forwarded-For` y `X-Forwarded-Host` los añade `mod_proxy`; el esquema hay que ponerlo. Sin él, las URLs para Entra ID saldrían con `http://`. |
| `RequestHeader unset X-Forwarded-Prefix` | | La subruta solo la dice el proxy: se quita la que pudiera mandar el cliente (`mod_proxy` la dejaría pasar y la aplicación la usaría en sus enlaces). Bajo una subruta, `RequestHeader set X-Forwarded-Prefix "/archivos"`. |
| `SSLProtocol -all +TLSv1.2 +TLSv1.3`, `SSLHonorCipherOrder off` | | Solo versiones seguras de TLS. Con `certbot --apache` puedes cambiarlas por `Include /etc/letsencrypt/options-ssl-apache.conf`, que certbot mantiene al día. |
| `ServerSignature Off` (y `ServerTokens Prod` en la configuración global) | | No anunciar la versión de Apache ni del sistema. `ServerTokens` no vale dentro de un `VirtualHost`: en Debian va en `/etc/apache2/conf-available/security.conf`. |
| `ErrorLog`, `CustomLog` | `/var/log/apache2/storageweb-*.log` | Logs propios del sitio. En RHEL la carpeta es `/var/log/httpd/`: cámbiala o Apache no arrancará. |
| `Protocols h2 http/1.1` | | HTTP/2. Con `mpm_prefork` (habitual si está instalado `mod_php`) no tiene efecto y Apache no avisa: compruébalo con `apachectl -V \| grep MPM`; para usar `mpm_event` en Debian, `a2dismod mpm_prefork && a2enmod mpm_event`. |
| `RewriteRule ^ https://%{SERVER_NAME}%{REQUEST_URI} [R=301,L]` (puerto 80) | | Redirige todo HTTP a HTTPS con el mismo nombre por el que entró el usuario (`ServerName` o cualquier `ServerAlias`, sin repetir el FQDN), la misma ruta y la misma consulta. `%{SERVER_NAME}` y no `%{HTTP_HOST}`, que arrastraría el puerto si el cliente lo envía. |

Antes de usarla en producción: `apachectl configtest`, sube un archivo grande y prueba la [unidad de red](../uso/unidad-de-red.md).

Subidas y descargas van en streaming sin configurar nada (Apache no guarda las descargas en disco, a diferencia de nginx). No actives `proxy-sendchunked`: la aplicación necesita el tamaño de la subida para rechazar de entrada un archivo demasiado grande o sin espacio. Los métodos de WebDAV (`PROPFIND`, `MOVE`, `LOCK`…) pasan por el proxy sin más; no actives `mod_dav` para esa ruta.

## Caddy

Caddy pide y renueva el certificado él solo, redirige HTTP a HTTPS, usa solo TLS 1.2 y 1.3, no guarda en disco las subidas ni las descargas y envía `X-Forwarded-For`, `X-Forwarded-Proto` y `X-Forwarded-Host` (sustituyendo los que mande el cliente). Por eso su plantilla es corta. Los paquetes la instalan en `/usr/share/storageweb/Caddyfile` (en el repositorio, `packaging/caddy/Caddyfile`). Es también la forma recomendada de tener HTTPS en [Windows](windows.md). Con Docker, `packaging/docker/compose.caddy.yaml` lo trae todo: ver [Docker con Caddy](docker.md#con-caddy-https).

```bash
sudo apt install caddy                                      # Debian 13 / Ubuntu 24.04 o posteriores
sudo cp /usr/share/storageweb/Caddyfile /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile                              # el nombre y, si hace falta, el certificado
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

### Directivas importantes

| Directiva | Por qué |
|---|---|
| `request_body { max_size … }` | Tamaño máximo de petición (≥ `server.max_request_mb`), como `client_max_body_size` en nginx. Sin él, Caddy no pone límite y lo pone la aplicación. |
| `header_up -X-Forwarded-Prefix` | La subruta solo la dice el proxy: se quita la que pudiera mandar el cliente (Caddy la dejaría pasar). Bajo una subruta, el ejemplo de *Red y HTTPS* usa `handle_path` y la pone. |
| `flush_interval -1` | Las descargas y los ZIP salen al momento, sin esperar a llenar un búfer. |
| `tls …` | Solo si el equipo no es accesible desde internet: tu certificado (`tls cert.pem key.pem`), la CA propia de Caddy (`tls internal`), la autoridad de tu empresa si tiene ACME, o Let's Encrypt validando por DNS. Ver [el certificado en una red interna](windows.md#el-certificado). |

Los métodos de WebDAV (`PROPFIND`, `MOVE`, `LOCK`…) y los nombres con caracteres codificados pasan tal cual, sin configurar nada.

!!! danger "behind_proxy"
    Activa `server.behind_proxy` **solo** si la aplicación es accesible únicamente a través del proxy (`server.host = 127.0.0.1`). Además, las cabeceras `X-Forwarded-*` solo se aceptan de **`network.trusted_proxies`** (de forma predeterminada, el propio equipo y las redes privadas): a quien conecte directamente desde otra dirección se le quitan, así que no puede hacerse pasar por otra IP (ni por el propio servidor, que abre `/metrics` y nunca se bloquea). Si el proxy está en otra red, añádela; si sabes su dirección exacta, pon solo esa: dentro de una red privada, cualquiera de ella que llegue directo podría falsear su IP.

## Dirección pública (FQDN)

Detrás de un proxy, la aplicación no sabe por sí sola con qué nombre entran los usuarios. Indica el **FQDN** en `network.public_url` (en `config.json` o en *Sistema → Red y HTTPS*). Basta con el nombre; se asume HTTPS:

```json
"network": { "public_url": "files.midominio.com" }
```

Si hace falta, con puerto o subruta: `files.midominio.com:8443` o `www.midominio.com/archivos`. Escribe `http://` delante solo para pruebas en local (`http://localhost:8080`).

Se usa para las URLs que salen hacia fuera: la dirección de vuelta de Entra ID (que siempre se calcula de aquí) y la de salida de Microsoft. Si está vacía, se usa el host de cada petición, que vale cuando solo se entra por un nombre y el proxy envía `X-Forwarded-Host` y `X-Forwarded-Proto`.

## Varios proxies y subrutas

- **Proxies encadenados** (una CDN o un balanceador delante de nginx o Apache): pon el número de proxies en *Sistema → Red y HTTPS → Proxy y HTTPS* (`network.proxy_hops`; vale sin reiniciar). Y el proxy más cercano a StorageWeb tiene que **añadir** su dirección a la cabecera que le llega, no sustituirla: la plantilla de nginx del paquete la sustituye (`$remote_addr`, lo correcto con un solo proxy), así que cambia esa línea por `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`. El número vale para todas las cabeceras `X-Forwarded-*`, y la que trae menos valores no se tiene en cuenta: cambia también la del esquema por `proxy_set_header X-Forwarded-Proto "$http_x_forwarded_proto, $scheme";`, o StorageWeb creerá que llegan por HTTP. Caddy también la sustituye si no se le dice en qué proxies confiar (`trusted_proxies`). La aplicación toma la IP real y el esquema de la posición correcta de `X-Forwarded-*`, y no confía en valores añadidos por el cliente. Si el número no cuadra, la IP «del usuario» es la de un proxy (y los bloqueos por intentos fallidos y la auditoría verían esa): *Ahora* dibuja la cadena de `X-Forwarded-For`, marca cuál se toma y propone el número (ver abajo).
- **Servir bajo una subruta** (`https://www.midominio.com/archivos/`): el proxy debe enviar `X-Forwarded-Prefix: /archivos` y quitar ese prefijo al reenviar. Pon la ruta también en `network.public_url` (`www.midominio.com/archivos`). La página *Red y HTTPS* genera la configuración de nginx, Apache y Caddy para la subruta.

## Comprobar la configuración

En *Sistema → Red y HTTPS*, una **banda** arriba dice cómo está todo en una línea: la dirección pública y si llega por un proxy con HTTPS y bien (verde), cuántas cosas hay que revisar y la primera (naranja), o que llegan directos, sin HTTPS (gris, con *Configurar el proxy*). Cada pestaña dice además cómo está con un punto y una línea.

**Ahora** dibuja **cómo llega esta petición**: tú, cada proxy (el que conecta, marcado) y StorageWeb con lo que ve (el esquema, el nombre y la dirección del usuario), con el protocolo entre cada dos. Debajo, primero **lo que hay que revisar**, de lo más a lo menos importante, cada cosa con su arreglo (un botón cuando se puede: *Contar N proxies*, *Usar <nombre>* para la dirección pública; si lo fija `config.json`, el trozo para copiar), y luego **lo que se comprueba** por temas (la dirección, HTTPS, el proxy, la sesión y el inicio de sesión), plegado si hay algo que revisar. A la derecha, **lo que ve StorageWeb**: las cabeceras de esta petición tal como llegan. *Comprobar otra vez* lo renueva sin recargar.

**Dirección pública** tiene el campo (con `https://` delante: basta el nombre), la dirección resultante, el esquema y si esta petición llega por él, y **dónde se usa**, con su icono: los enlaces para compartir, los avisos, la extensión de VS Code, la dirección de vuelta de cada inicio de sesión por redirección, las métricas para Prometheus y el dominio de las passkeys.

**La dirección del usuario.** `X-Forwarded-For` va de izquierda a derecha: el usuario y luego cada proxy añade a quien le habló; quien conecta es el último proxy. StorageWeb se fía de los últimos `network.proxy_hops` valores y toma el anterior a ellos. La comprobación lo dibuja (cada salto, cuál se toma ahora y cuál parece el real: el primero que no es de `network.trusted_proxies` empezando por la derecha) y, si no cuadra, propone el número con un botón **Contar N proxies** que lo deja puesto en *Proxy y HTTPS* (falta guardar; si lo fija `config.json`, el trozo para copiar). Una persona de la red local que entra por el proxy no cuenta como proxy.

Los avisos típicos:

| Aviso | Causa habitual |
|---|---|
| Cabeceras `X-Forwarded-*` con `behind_proxy` apagado | Falta `server.behind_proxy: true`: la IP y el esquema son los del proxy. |
| `behind_proxy` activo sin `X-Forwarded-For` | Estás entrando sin pasar por el proxy. Si además escucha en `0.0.0.0`, cualquiera puede falsear su IP. |
| Con `proxy_hops` = N se toma una dirección que parece un proxy | Hay más (o menos) proxies de los que dice `network.proxy_hops`: pon el número que propone. |
| La petición viene de una dirección que no está en `network.trusted_proxies` | Se le quitan las cabeceras `X-Forwarded-*`. Si es tu proxy, añádela. |
| La dirección pública es HTTPS pero la petición llega como HTTP | El proxy no envía `X-Forwarded-Proto`. Las URLs para Entra ID saldrían con `http://`. |
| La dirección pública no es HTTPS | Entra ID solo acepta direcciones de vuelta HTTPS (salvo `localhost`). |
| `session.cookie_secure` apagado con HTTPS | Enciéndelo en producción. |
| La dirección de vuelta de Entra ID no usa la dirección pública | Cambia una de las dos para que coincidan. |

*Proxy y HTTPS* depende de si StorageWeb está detrás de un proxy (`server.behind_proxy`):

- **Con proxy**, dos tarjetas, cada ajuste con su valor, **dónde se cambia** y **cuándo se aplica**. **Lo que se cambia aquí**, que vale **sin reiniciar**: **proxies encadenados** (`network.proxy_hops`, con el camino de esta petición dibujado en pequeño) y **proxies de confianza** (`network.trusted_proxies`; si el proxy por el que llega esta petición no está, *Añadir* lo pone en la lista); para que solo quien administra el servidor pueda cambiarlos, ponlos en `config.json` o en el entorno y la página los muestra bloqueados. **Lo que se fija al arrancar** (detrás de un proxy, dónde escucha —con una nota si escucha en todas las direcciones—, la cookie segura, el máximo por petición) va en `config.json` y requiere reiniciar.
- **Sin proxy**, qué pasa hoy, dibujado (llegan directos, sin cifrar), qué significa (no hay HTTPS: las contraseñas viajan sin cifrar, la cookie no puede ser segura y las passkeys y el inicio de sesión con Microsoft necesitan HTTPS), *Configurar el proxy, paso a paso* y lo que saldrá aquí al ponerlo; los ajustes del proxy no salen (no se usan) y se conservan para cuando lo actives.

La pestaña **Configurar el proxy** (desde *Proxy y HTTPS*, la tarjeta del final lleva a ella) tiene la **receta** para ponerlo detrás de un proxy, rellenada con tus valores (nombre, puerto, subruta y tamaño máximo): eliges **cómo lo ejecutas** (instalado en el equipo, que se configura con `config.json`, o con Docker, con `compose.yaml`) y **qué proxy** (nginx, Apache o Caddy; con Docker, Traefik, Caddy o un nginx del equipo), y salen los pasos con cada archivo, dónde va, *Copiar* y el comando que hay que ejecutar: **1. Configura el proxy**; sin proxy, además **2. Actívalo en StorageWeb** (el trozo de tu `config.json`, con su ruta, o las variables del `compose.yaml`) y **3. Compruébalo** (entra por la dirección pública y mira *Ahora*). Con el proxy ya activo, solo el archivo del proxy y, al final, si esta petición encaja, con un enlace a *Ahora*.

!!! note "¿Y HTTPS sin proxy?"
    StorageWeb usa Waitress, que no cifra. Delega HTTPS en un proxy: nginx o Apache con certbot, o Caddy, que obtiene y renueva el certificado solo (también en Windows, donde IIS no sirve: ver la [guía de Windows](windows.md)). La cabecera HSTS se envía automáticamente cuando la petición llega por HTTPS.

## Otros proxies

Sirve cualquier proxy que envíe las cabeceras `X-Forwarded-*`, quite la `X-Forwarded-Prefix` que mande el cliente y permita cuerpos grandes. Para **Traefik** con Docker hay un `packaging/docker/compose.traefik.yaml` listo: ver [Docker con Traefik](docker.md#con-traefik-https). Con HAProxy u otros, las tablas de *Directivas importantes* de arriba dicen qué hace falta y por qué.

![Sistema → Red y HTTPS: la banda y sus pestañas (Ahora, Dirección pública, Proxy y HTTPS, Configurar el proxy)](../img/admin/red.webp)
