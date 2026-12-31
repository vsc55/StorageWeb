# Docker

Cada release publica la imagen `ghcr.io/vsc55/storageweb` para **amd64** y **arm64**, con las etiquetas:

- `X.Y.Z` y `X.Y`;
- `latest`, que solo se mueve con versiones estables, no con *pre-releases*.

## Arranque

```bash
docker run -d --name storageweb --restart unless-stopped \
  -p 8080:8080 -v storageweb-data:/data \
  -e STORAGEWEB_ADMIN_USER=admin -e STORAGEWEB_ADMIN_PASSWORD='una-clave-larga' \
  ghcr.io/vsc55/storageweb:latest
```

Con Compose, desde una copia del repositorio: el `compose.yaml` de la raíz compila la imagen con el código y sirve solo HTTP, para desarrollo y pruebas. Para un servidor, ver [Caddy o Traefik](#https-caddy-o-traefik).

```bash
printf 'una-clave-larga' > admin_password.txt      # se pasa al contenedor como secret
docker compose up -d
```

## HTTPS: Caddy o Traefik

En producción hace falta HTTPS delante: Entra ID lo exige y la cookie de sesión solo viaja cifrada. Hay dos archivos de Compose completos en `packaging/docker/`. Los dos piden el certificado a Let's Encrypt, lo renuevan solos y dejan StorageWeb sin puerto publicado.

No hace falta el código: cada archivo usa la imagen publicada y se descarga solo, en una carpeta vacía del servidor (por ejemplo, `/opt/storageweb`). Junto a él van el `.env` con tu nombre y la contraseña del primer administrador.

| | `compose.caddy.yaml` | `compose.traefik.yaml` |
|---|---|---|
| Configuración | Un `Caddyfile` corto, dentro del propio archivo | Opciones de Traefik y etiquetas en el contenedor |
| Socket de Docker | No lo necesita | Lo lee para saber qué publicar (ver el aviso abajo) |
| Cuándo | **Solo StorageWeb en el equipo**: lo más sencillo | Ya usas Traefik, o publicas varios servicios con etiquetas |

## Con Caddy (HTTPS)

```bash
mkdir -p /opt/storageweb && cd /opt/storageweb
curl -fLO https://raw.githubusercontent.com/vsc55/StorageWeb/master/packaging/docker/compose.caddy.yaml
echo 'STORAGEWEB_DOMAIN=files.midominio.com' > .env
printf 'una-clave-larga' > admin_password.txt
docker compose -f compose.caddy.yaml up -d
```

Necesita Docker Compose 2.23.1 o posterior: el `Caddyfile` va dentro del archivo, en `configs: … content:`. Caddy ya hace solo lo que en nginx hay que escribir:

- redirigir HTTP a HTTPS;
- usar solo TLS 1.2 y 1.3;
- no guardar en disco las subidas ni las descargas;
- sustituir `X-Forwarded-For`, `-Proto` y `-Host` por los suyos.

El `Caddyfile` añade lo propio de StorageWeb:

| Directiva | Por qué |
|---|---|
| `request_body { max_size … }` | Tamaño máximo de petición, ≥ `STORAGEWEB_MAX_REQUEST_MB`. La [unidad de red](../uso/unidad-de-red.md) sube cada archivo en una sola petición. |
| `reverse_proxy storageweb:8080` | El contenedor de StorageWeb, por su nombre en la red de Compose. |
| `header_up -X-Forwarded-Prefix` | La subruta solo la dice el proxy: se quita la que mande el cliente. |
| `flush_interval -1` | Descargas y ZIP al momento, sin esperar a llenar un búfer. |

Los certificados se guardan en el volumen `caddy-data`; no lo borres, porque Let's Encrypt limita cuántos se pueden pedir por semana.

### En una red interna

Si al servidor no se llega desde internet, Let's Encrypt no puede comprobar el nombre. Elige otra forma de tener el certificado y ponla en el `Caddyfile` de `compose.caddy.yaml`, dentro del bloque `${STORAGEWEB_DOMAIN} { … }`:

| Qué tienes | Qué añadir | En qué equipos confían |
|---|---|---|
| Nada | `tls internal`: Caddy crea su propia autoridad | Donde instales su certificado raíz (abajo, cómo sacarlo) |
| Una autoridad en la empresa con **ACME** (`step-ca`, LabCA…) | El bloque `tls` de abajo: Caddy le pide el certificado y lo renueva solo | Donde ya confíen en la autoridad de la empresa |
| Un certificado en archivos | `tls /etc/caddy/cert.pem /etc/caddy/key.pem`, con los dos archivos montados en el contenedor de Caddy | Donde confíen en quien lo firmó |

Para sacar el certificado raíz de `tls internal`:

```bash
docker compose -f compose.caddy.yaml cp caddy:/data/caddy/pki/authorities/local/root.crt .
```

Con una autoridad que tenga ACME, pon su dirección y su certificado raíz, que Caddy necesita para fiarse de ella:

```text
tls {
    issuer acme {
        dir https://ca.empresa.lan/directory
        trusted_roots /etc/caddy/ca-empresa.pem
    }
}
```

Y monta ese certificado raíz en el servicio `caddy`:

```yaml
    volumes:
      - ./ca-empresa.pem:/etc/caddy/ca-empresa.pem:ro
```

La autoridad comprueba el nombre conectando con este equipo por el puerto 80 o el 443: el nombre tiene que apuntar aquí **también en el DNS que usa ella**.

**Entrar por la IP, sin nombre.** Pon la IP en `STORAGEWEB_DOMAIN` y añade esto al principio del `Caddyfile`, antes del bloque del nombre. Al entrar por una IP, el navegador no dice a qué sitio va, y sin esta línea la conexión falla con un error de TLS:

```text
{
    default_sni ${STORAGEWEB_DOMAIN}
}
```

El certificado tiene que ser para esa IP. `tls internal` y `step-ca` los firman; LabCA y Let's Encrypt **rechazan las IP privadas**, así que con ellos hace falta un nombre. Con una IP tampoco funcionan las passkeys.

!!! note "Si cambias el `Caddyfile` después"
    Compose puede no darse cuenta de que ha cambiado (pasa con la 2.26) y dejar Caddy con el anterior. Recrea su contenedor: `docker compose -f compose.caddy.yaml up -d --force-recreate --no-deps caddy`.

## Con Traefik (HTTPS)

Traefik lee de Docker qué contenedores publicar. `packaging/docker/compose.traefik.yaml` trae Traefik y StorageWeb:

```bash
mkdir -p /opt/storageweb && cd /opt/storageweb
curl -fLO https://raw.githubusercontent.com/vsc55/StorageWeb/master/packaging/docker/compose.traefik.yaml
cat > .env <<'FIN'
STORAGEWEB_DOMAIN=files.midominio.com
ACME_EMAIL=admin@midominio.com
FIN
printf 'una-clave-larga' > admin_password.txt
docker compose -f compose.traefik.yaml up -d
```

El nombre tiene que apuntar al equipo, y los puertos 80 y 443 tienen que llegar desde internet: Let's Encrypt lo comprueba conectando al 443. Si el servidor solo está en una red interna, cambia `tlsChallenge` por la validación por DNS de tu proveedor (`--certificatesResolvers.le.acme.dnsChallenge.provider=…` con sus credenciales en variables de entorno; ver la documentación de Traefik).

```mermaid
flowchart LR
    B[Navegador] -- "HTTPS (443)" --> T["Traefik<br/>certificado de Let's Encrypt"]
    T -- "HTTP en la red de Compose<br/>+ X-Forwarded-*" --> S["StorageWeb<br/>sin puerto publicado"]
    D[("docker.sock<br/>solo lectura")] -. "qué contenedores publicar" .-> T
```

### Qué hay en el archivo y por qué

| Dónde | Qué | Por qué |
|---|---|---|
| Traefik | `entryPoints.web` redirige a `websecure` | Todo HTTP pasa a HTTPS. |
| Traefik | `respondingTimeouts.readTimeout=0` | **Traefik 3 corta a los 60 s la lectura de una petición entera.** Las subidas desde el navegador van en partes de hasta 32 MB y no lo notan, pero la [unidad de red](../uso/unidad-de-red.md) sube cada archivo en una sola petición. Sin límite, o un valor grande (`2h`), si prefieres acotarlo. |
| Traefik | `encodedCharacters.allowEncodedPercent`, `…QuestionMark`, `…Hash`, `…Semicolon` | Los nombres de archivo con `%`, `?`, `#` o `;` llegan codificados (`%25`, `%3F`, `%23`, `%3B`). Desde Traefik 3.6.4, según la versión, se rechazan de forma predeterminada con un 400. StorageWeb valida cada ruta por su cuenta. |
| Traefik | `certificatesResolvers.le` | El certificado de Let's Encrypt, guardado en el volumen `traefik-certs`. |
| Traefik | `providers.docker.exposedByDefault=false` | Solo se publica lo que tiene `traefik.enable=true`. |
| StorageWeb | sin `ports:` | Solo se llega a través de Traefik. Con `behind_proxy`, las cabeceras `X-Forwarded-*` solo se aceptan de `network.trusted_proxies` (de forma predeterminada, redes privadas: las de Docker lo son), pero publicar el puerto en la red de la oficina dejaría a cualquiera de ella falsear su IP. |
| StorageWeb | `STORAGEWEB_PUBLIC_URL` | La dirección pública, para las direcciones que salen hacia fuera (Entra ID). |
| Etiqueta | `headers.customrequestheaders.X-Forwarded-Prefix=` | La subruta solo la dice el proxy: vacía, se quita la que mande el cliente. `X-Forwarded-For`, `-Proto` y `-Host` ya los sustituye Traefik, que de forma predeterminada no se fía de los del cliente. |
| Etiqueta | `loadbalancer.server.port=8080` | El puerto del contenedor. |

No hace falta nada para el tamaño de las peticiones ni para las descargas: Traefik no pone límite y no guarda en disco ni las subidas ni las descargas. TLS 1.2 como mínimo es lo que hace de forma predeterminada.

*Sistema → Red y HTTPS* genera las etiquetas con tu nombre y tu subruta. Bajo una subruta (`www.midominio.com/archivos`), añade `PathPrefix` a la regla y el middleware `stripprefix`, que además envía la `X-Forwarded-Prefix` correcta.

!!! warning "El socket de Docker"
    Traefik necesita leer `/var/run/docker.sock`. Aun montado en solo lectura, quien controle el contenedor de Traefik puede controlar Docker y, con él, el equipo. Para reducirlo, pon delante un proxy del socket que solo permita leer contenedores (por ejemplo, `tecnativa/docker-socket-proxy` con `CONTAINERS=1`) y apunta Traefik a él con `--providers.docker.endpoint=tcp://…:2375`.

Traefik solo envía tráfico a un contenedor cuando su *healthcheck* dice que está sano. Durante los primeros segundos tras arrancar, StorageWeb responde 404.

## Qué hace el contenedor

1. En el primer arranque genera `/data/config.json` solo con lo propio del contenedor:
   - escucha en `0.0.0.0`;
   - datos en `/data/db`;
   - carpetas personales en `/data/files/homes`.

   Lo demás se configura desde la web o con variables de entorno. Lo que pongas en el archivo queda bloqueado en la web (ver [capas de configuración](configuracion.md#capas-de-configuracion)).
2. Si defines `STORAGEWEB_ADMIN_USER` y ese usuario no existe, lo crea con rol `admin`. La contraseña se pasa por stdin, nunca como argumento visible.
3. Ejecuta `storageweb serve` como el usuario sin privilegios `storageweb` (uid/gid **10001**).

## Volumen `/data`

```text
/data/
  config.json          configuración (editable)
  db/                  storageweb.db, storageweb-finder.db, secret_key, encryption.key, backups/
  files/homes/<usuario>
  files/shared/        solo si creas carpetas compartidas ahí
```

La base de datos puede ir en otro contenedor o en un servidor que ya tengas: [Con Docker Compose](base-de-datos.md#con-docker-compose) trae el ejemplo. El volumen `/data` hace falta igual.

Para guardar los archivos en una carpeta del host:

```bash
sudo chown -R 10001:10001 /srv/archivos
docker run ... -v storageweb-data:/data -v /srv/archivos:/data/files ...
```

## Variables de entorno

Las propias de la imagen:

| Variable | Uso |
|---|---|
| `STORAGEWEB_ADMIN_USER` | Usuario admin que se crea si no existe |
| `STORAGEWEB_ADMIN_PASSWORD` / `STORAGEWEB_ADMIN_PASSWORD_FILE` | Su contraseña (mínimo 10 caracteres). Preferible `_FILE` con un *secret* |
| `STORAGEWEB_CONFIG` | Ruta del config; en la imagen, `/data/config.json` |

Las que más se usan en un contenedor son `STORAGEWEB_PUBLIC_URL`, `STORAGEWEB_BEHIND_PROXY`, `STORAGEWEB_COOKIE_SECURE`, `STORAGEWEB_PORT` y `STORAGEWEB_ENCRYPTION_KEY`. Valen las mismas que en cualquier otra instalación, y cualquier ajuste tiene la suya: la lista está en [Rutas y variables de entorno](../referencia/rutas.md#variables-de-entorno).

Las variables se leen **en cada arranque** y ganan sobre `config.json` y sobre la web. El ajuste que fijan queda bloqueado en la web, que muestra qué variable lo fija. Para poder cambiarlo desde la web, quita la variable y vuelve a crear el contenedor.

!!! tip "Probar sin HTTPS"
    `-e STORAGEWEB_COOKIE_SECURE=false -e STORAGEWEB_BEHIND_PROXY=false`; vale también con un volumen que ya tenga datos. Si no, el login vuelve a la página de inicio, porque el navegador no envía la cookie segura por HTTP.

## Operación

```bash
docker exec -it storageweb storageweb user-list
docker exec -it storageweb storageweb backup-create                # copia en /data/db/backups
docker logs -f storageweb
docker inspect -f '{{.State.Health.Status}}' storageweb     # healthcheck contra /healthz
```

Al parar o recrear el contenedor, StorageWeb deja de aceptar conexiones y espera hasta 7 segundos a que acabe lo que está en marcha ([`server.stop_seconds`](../referencia/configuracion.md)). Docker lo corta a los 10. Para esperar más, sube los dos: el ajuste y el `stop_grace_period` del servicio en el archivo de Compose (`docker stop -t` sin Compose).

Lo demás, en su página: [actualizar y volver atrás](actualizacion.md), [restaurar una copia](../administracion/sistema/copias.md#restaurar-desde-la-linea-de-comandos), [recuperar el servidor](../operacion/recuperacion.md), [limitar el registro](../operacion/registros.md#docker-ponerle-un-limite) y [desinstalar](desinstalar.md).

## Compilar la imagen

```bash
docker build --build-arg VERSION=1.2.0 -t storageweb:1.2.0 .
```
