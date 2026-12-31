# Primera configuración

## Capas de configuración

```mermaid
flowchart LR
    D[Valores<br/>predeterminados] --> W[Ajustes web<br/>base de datos] --> F[config.json] --> V[Variables de<br/>entorno] --> E((Configuración<br/>efectiva))
```

Cada valor sale de la capa con más prioridad que lo fije, **campo a campo**:

| Capa | Dónde | Qué | En la web |
|---|---|---|---|
| **Predeterminado** | El propio StorageWeb | Todo | Sin etiqueta |
| **Ajustes web** | Páginas de la administración, guardados en la base de datos | `app_name`, `default_locale`, `timezone`, `branding`, `network`, `storage`, `quotas`, `uploads`, `finder`, `permissions`, `auth`, `security`, `maintenance`… | Una **raya de color** a la izquierda y **↺**, que vuelve al predeterminado (no en los campos cuyo predeterminado es vacío: se vacían en el propio campo; un secreto guardado tiene una papelera) |
| **`config.json`** | `/etc/storageweb/config.json` (paquetes), `/data/config.json` (Docker) | Todo | El campo queda **bloqueado** (🔒 config.json) |
| **Variable de entorno** | `STORAGEWEB_<RUTA>`, con `__` entre niveles: `STORAGEWEB_AUTH__PAM__SERVICE` | Todo | El campo queda **bloqueado** (🔒 entorno, con el nombre de la variable) |

- **Arranque:** `server`, `data_dir`, `database`, `database_password`, `durability`, `secret_key`, `session` y `settings_profile` solo se configuran en `config.json` o con variables, y requieren reiniciar el servicio: hacen falta antes de abrir la base de datos.
- **Bloqueados:** lo que fijan `config.json` o una variable se ve en la web pero no se puede cambiar ni restablecer. Para editarlo desde la web, quítalo del archivo (o quita la variable) y reinicia. El Resumen avisa de cuántos ajustes están bloqueados.
- **Valores no predeterminados:** el submenú de cada zona cuenta, por página, los ajustes cambiados desde la web. No cuenta los bloqueados (los dice el candado) ni los que de forma predeterminada están vacíos, y si la página tiene un punto de aviso sale el punto en vez del número. *Sistema → Información* los lista todos con su valor y su origen.
- **Vuelta atrás completa:** *Sistema → Información → Restablecer todos los ajustes web* o `storageweb-admin settings-reset` descartan los ajustes web; lo que fijan `config.json` y el entorno no cambia.
- **Secretos:** el `client_secret` de un proveedor nunca se muestra. Si dejas el campo vacío, se conserva el actual.

*Sistema → Información* empieza por lo que se pregunta primero cuando algo falla. Cada pestaña dice cómo está (un punto verde, naranja o rojo) y lo resume en una línea, para ver qué mirar sin abrirlas; cada tarjeta empieza con lo principal en grande:

- **Esta instalación:** la versión, el **identificador del servidor** ([`server.id`](../referencia/configuracion.md); si no se pone, uno al azar guardado en la base de datos) con de dónde sale y un botón para copiarlo, cómo se ejecuta (servicio de Windows, contenedor Docker o Podman, servicio de systemd, servidor de desarrollo o un proceso a mano), cuándo arrancó, el PID y los hilos de Waitress, y el Python que la ejecuta.
- **Servidor:** nombre, sistema operativo y arquitectura, procesadores (y la carga en Linux), memoria y la **hora del servidor** con su zona: los códigos de la aplicación de autenticación dependen de ella.
- **Base de datos:** SQLite o [el servidor](base-de-datos.md) en uso y su versión, modo del diario, tamaño (y lo que hay en el WAL), la versión del esquema frente a la que espera esta versión de StorageWeb y si está en un [disco de red](../referencia/rutas.md#la-base-de-datos-en-un-disco-del-servidor), donde se puede estropear.
- **Carpetas** donde escribe: datos, carpetas personales, copias, subidas a medias y registros, cada una con si existe, si se puede escribir y el espacio libre (una vez por disco). Las que se crean al hacer falta no salen como un fallo.
- **Cómo ha llegado esta página:** la dirección, la tuya y si *Red y HTTPS* ve algún problema.
- **Componentes:** las bibliotecas que pide StorageWeb con la versión instalada (las que faltan, primero) y las opcionales de cada tipo de ubicación (S3, SMB, SFTP, Azure), y las de JavaScript que viajan con StorageWeb (Mermaid y highlight.js) con su versión y si algún archivo se ha cambiado a mano. Si los datos del paquete instalado son de otra versión que el código, lo avisa (se arregla volviendo a instalarlo).

**Descargar el informe** da todo eso en texto o JSON, sin secretos, para adjuntarlo a una incidencia (`system_report_downloaded` en la auditoría).

![Sistema → Información, pestaña Instalación: la versión, el identificador y cómo se ejecuta; en las demás, el servidor y de dónde sale cada valor](../img/admin/sistema.webp)

!!! note "¿Cuál uso?"
    - **Desde el navegador:** deja en `config.json` solo lo de arranque (es lo que traen los paquetes y la imagen Docker) y configura lo demás en la web.
    - **Ansible, Puppet, Kubernetes…:** pon en `config.json` o en variables lo que deba ser fijo. La web lo muestra bloqueado y nadie lo cambia por error.

### Variables de entorno

El nombre es `STORAGEWEB_` más la ruta del campo en mayúsculas, con `__` entre niveles. La [referencia de configuración](../referencia/configuracion.md) da el nombre de cada una.

```bash
STORAGEWEB_APP_NAME="Archivos Empresa"
STORAGEWEB_AUTH__PAM__ALLOWED_GROUPS=storageweb-users,contabilidad
STORAGEWEB_AUTH__OIDC__PROVIDERS__3F6A1C2E_8B4D_4E7A_9C1F_5D2B8E6A0C41__CLIENT_SECRET=el-secreto
STORAGEWEB_STORAGE__SHARES='[{"uid": "4e8a1c2f-6b3d-4f90-a7e5-2c9d1b8f3a64", "address": "comun", "path": "/srv/comun", "users": ["*"]}]'
```

- **Booleanos:** `true`/`false` (también `1`/`0`, `yes`/`no`, `on`/`off`).
- **Listas y objetos:** JSON. Las listas de texto también se pueden separar por comas.
- **Nombres cortos:** se mantienen `STORAGEWEB_PUBLIC_URL`, `STORAGEWEB_PORT`, `STORAGEWEB_BEHIND_PROXY`, `STORAGEWEB_PROXY_HOPS`, `STORAGEWEB_MAX_REQUEST_MB` y `STORAGEWEB_COOKIE_SECURE`.
- Un valor no válido impide arrancar, con un error que nombra la variable.

### Proveedores de inicio de sesión (OIDC, Entra ID, SAML)

Los proveedores de [OAuth2 / OpenID Connect](../administracion/personas/oidc.md) (también los de Entra ID), de
[SAML 2.0](../administracion/personas/saml.md) y los directorios [LDAP](../administracion/personas/ldap.md) son listas
(`auth.oidc.providers`, `auth.saml.providers`, `auth.ldap.providers`), pero no se
fijan enteras: **cada campo de cada proveedor, por su `uid`**. El `uid` es un UUID que lo identifica para siempre (la
web le da uno al azar al añadirlo; en `config.json` o el entorno lo escribes tú, uno cualquiera con forma de UUID): su
clave es `oidc-<uid>`, `saml-<uid>` o `ldap-<uid>`, la de su dirección de vuelta y el origen de sus cuentas. Qué es (Entra ID,
Google, Keycloak, AD FS, uno genérico…) lo dice su plantilla, `preset`; el nombre que se ve, `label`.

En una variable, la ruta lleva el `uid` del proveedor (con sus guiones escritos `_`, porque las variables no los
admiten) y el campo. La ⓘ de cada campo de su pestaña da el nombre exacto, ya con su `uid`:

```bash
STORAGEWEB_AUTH__OIDC__PROVIDERS__3F6A1C2E_8B4D_4E7A_9C1F_5D2B8E6A0C41__TENANT_ID=00000000-0000-0000-0000-000000000000
STORAGEWEB_AUTH__OIDC__PROVIDERS__3F6A1C2E_8B4D_4E7A_9C1F_5D2B8E6A0C41__CLIENT_SECRET=el-secreto
STORAGEWEB_AUTH__SAML__PROVIDERS__5A3C7E1B_9D2F_4B6A_8C4E_2F7A1D9B3E56__METADATA_URL=https://adfs.contoso.com/FederationMetadata/2007-06/FederationMetadata.xml
STORAGEWEB_AUTH__LDAP__PROVIDERS__6E4E836F_340E_4C66_B29F_C55F007BCC41__BIND_PASSWORD=el-de-la-cuenta-de-servicio
```

y en `config.json`, lo mismo: un proveedor con su `uid` y solo los campos que se fijan.

```json
{"auth": {"oidc": {"providers": [{"uid": "3f6a1c2e-8b4d-4e7a-9c1f-5d2b8e6a0c41", "client_secret": "enc:v1:…"}]}}}
```

- Se combinan **campo a campo** (web < `config.json` < entorno): lo que no se fija sigue saliendo de la web, donde se
  edita como siempre; los demás proveedores, también.
- Lo fijado sale **bloqueado** en su pestaña, con el nombre de su variable, y no se guarda desde la web: el secreto del
  entorno nunca acaba en la base de datos.
- Un proveedor con algún campo fijado no se puede **quitar** desde la web.
- Uno que no existe en la web **se crea** con lo que digan: al menos su plantilla (`…__PRESET=entraid`, `keycloak`,
  `generic`…) y lo que esa plantilla necesite; el nombre, si no se da, es su `uid`. Para crear uno así, genera su UUID
  (`python -c "import uuid; print(uuid.uuid4())"`, `uuidgen`, `[guid]::NewGuid()` en PowerShell).
- Uno **sin su plantilla** (solo su secreto, por ejemplo) se completa con lo de la web: al arrancar, y en la línea de
  órdenes, que no leen la web, se deja aparte con un aviso en el registro en vez de impedir arrancar.
- Un `uid` que no es un UUID, o el mismo en dos proveedores de una lista, impide arrancar.
- También se puede dar la lista entera en JSON (`STORAGEWEB_AUTH__OIDC__PROVIDERS='[{"uid": "3f6a1c2e-…", …}]'`):
  cuenta igual, proveedor a proveedor.

### Varias configuraciones en una base de datos

`settings_profile` (o `STORAGEWEB_SETTINGS_PROFILE`) elige el **perfil** de ajustes web que usa la instancia. De forma predeterminada es `default`. Varias instancias, en el mismo equipo, pueden compartir base de datos con ajustes distintos, igual que si cada una tuviera su `config.json`: por ejemplo, una de pruebas y otra de producción. Lo demás de la base de datos (usuarios, grupos, sesiones, auditoría) es común. `settings-reset` solo descarta el perfil de la instancia. *Sistema → Información* muestra el perfil activo, los demás perfiles de la base de datos y quién y cuándo cambió cada ajuste. Si las instancias comparten base de datos, que compartan también la [clave de cifrado](../administracion/seguridad/secretos.md) (`STORAGEWEB_ENCRYPTION_KEY` o el mismo `encryption.key`): al restaurar una copia se vuelven a cifrar los secretos de todos los perfiles con la clave de quien restaura.

## Varios procesos

De serie, StorageWeb atiende todas las peticiones en un proceso, que aprovecha poco más de un procesador. Si la usa mucha gente a la vez y el servidor tiene procesadores libres, pon más:

```json
{"server": {"processes": 4}}
```

o `STORAGEWEB_SERVER__PROCESSES=4`, y reinicia StorageWeb. Vale igual en Linux, en Docker y en el servicio de Windows.

- **Cuántos:** como mucho, tantos como procesadores. Empieza por la mitad.
- **Memoria:** unos 120 MB por cada uno.
- **Qué mejora:** abrir carpetas, la unidad de red, la API y la extensión de VS Code con muchas personas a la vez. Con cuatro, en lo medido, el triple por segundo. Lo que depende del disco o de la red mejora menos, sobre todo si el disco es lento, y una persona sola no lo nota.
- **`server.threads` y las 100 conexiones** son de cada proceso. Los demás límites (trabajos, búsquedas, intentos de inicio de sesión, lo que se le pide a cada ubicación, las cuotas) son de todos juntos.
- **Si uno se cae**, los demás siguen y se arranca otro en su sitio. Lo que estaba atendiendo se corta: una subida o una descarga se reanuda, y un trabajo hay que pedirlo otra vez.
- **Hace falta un disco del servidor** para la carpeta de datos, también con la base de datos en [un servidor](base-de-datos.md): [por qué](../referencia/rutas.md#la-base-de-datos-en-un-disco-del-servidor).
- **Una sola instalación con varios procesos por base de datos.** Si dos servicios la comparten (con [perfiles](#varias-configuraciones-en-una-base-de-datos) distintos), pon más de uno en uno solo de ellos.

*Sistema → Información* dice cuántos hay, y las [métricas](../administracion/sistema/monitorizacion.md), lo que gasta cada uno.

## Dónde se busca `config.json`

Por este orden:

1. `--config RUTA`;
2. la variable `STORAGEWEB_CONFIG`;
3. `/etc/storageweb/config.json`, si existe (Linux);
4. `./config/config.json` en el directorio actual.

Las **rutas relativas** del archivo se resuelven respecto a la carpeta donde está el propio `config.json`.

## Validar

```bash
sudo storageweb-admin config-check
```

El comando mira `config.json` y el entorno, no lo que se guardó desde la web (eso se ve en *Sistema → Información*). Muestra:

- las rutas efectivas;
- los métodos de inicio de sesión que activan;
- si existe cada carpeta compartida que definen;
- un aviso si no hay ningún administrador;
- un aviso por cada ajuste de `config.json` o variable `STORAGEWEB_…` que no existe, con el que más se le parece. No hace nada: se usa el valor que tendría sin él. El mismo aviso sale en el registro al arrancar.

## Ejemplos

### Idioma

```json
"default_locale": "es"
```

La interfaz y la CLI están en español (`es`, de forma predeterminada) e inglés (`en`). El idioma de cada petición se elige por este orden:

1. la preferencia del usuario, guardada al pulsar ES/EN (o con `storageweb-admin user-update <usuario> --locale en`);
2. el idioma elegido en la sesión;
3. el `Accept-Language` del navegador;
4. `default_locale`.

La CLI usa `STORAGEWEB_LANG`, o `LC_ALL`/`LANG` (por ejemplo `STORAGEWEB_LANG=en storageweb-admin config-check`). Los logs siempre están en inglés.

### Carpetas compartidas

```json
"storage": {
  "home_template": "/srv/storageweb/homes/{username}",
  "shares": [
    {"uid": "4e8a1c2f-6b3d-4f90-a7e5-2c9d1b8f3a64", "address": "comun", "label": "Común",
     "path": "/srv/storageweb/shared", "users": ["*"]},
    {"uid": "b2d7f915-0c4e-4a83-9f6b-1e5a7c3d8b20", "address": "rrhh", "label": "RR. HH.", "path": "/srv/rrhh",
     "groups": ["3f2c9a8e-5b1d-4e7a-9c0f-2a6b8d4e1c37"]},
    {"uid": "7a3e5d0b-9f12-4c6e-b8a4-6d2f0e9c1a57", "address": "manuales", "label": "Manuales",
     "path": "/srv/manuales", "read_only": true, "users": ["*"]}
  ]
}
```

Cada carpeta es su **`uid`** (un UUID que escribes tú; la web pone uno al crearla): no cambia nunca, y es lo que guardan los favoritos, los enlaces, la papelera y lo demás. Su **`address`** es su dirección (`/f/comun/`, la unidad de red, la API, la carpeta remota de VS Code): obligatoria en config.json, única, con letras, números, `_` y `-`, nunca `home`. Se puede cambiar sin perder nada de lo guardado; solo dejan de funcionar las direcciones que alguien tuviera apuntadas (marcadores, unidades de red, proyectos de VS Code). Desde la web no hace falta escribirla: sale del nombre visible (`label`) al crearla. Por qué es así: [ADR 0024](../arquitectura/decisiones/0024-carpetas-compartidas-por-uid.md).

El acceso se concede si el usuario aparece en `users` (`*` = todos) **o** pertenece a uno de los `groups`. Una persona se escribe por su **uid** (el de la cabecera de su ficha en *Personas → Usuarios*), nunca por su nombre de cuenta, que puede cambiar. Un grupo, también por su uid (el de la cabecera de su ficha en *Personas → Grupos*; el de *Administradores* es siempre `00000000-0000-5000-8000-000000000001`), o por el identificador externo de uno que llega de un proveedor (Object ID o App Role de Entra ID, grupo del sistema con PAM) aunque no esté dado de alta. Cada vía puede ser de solo lectura: `read_only_users` (personas de `users`, o `*`) y `read_only_groups` (grupos de `groups`). Se puede escribir si **alguna** de las vías por las que entra el usuario lo permite; `read_only: true` deja la carpeta en solo lectura para todos.

```json
{"uid": "c5f0a2e8-3d71-4b9c-8e26-0f4a9d7b3c11", "address": "software", "path": "/srv/software",
 "users": ["*", "2b6e9d41-7c0a-4f35-9a18-5e3c7b0d2f86"], "read_only_users": ["*"],
 "groups": ["8d0e6b72-1f4a-4c39-a5d8-73e2b9c01f46"]}
```

Aquí todos leen, y esa persona (Ana, por ejemplo) y ese grupo (*Sistemas*) además escriben. Las rutas deben existir y ser accesibles para el usuario del servicio, salvo que actives `create_shares`.

!!! warning "Carpetas fuera de `/srv/storageweb` con systemd"
    La unidad `storageweb.service` solo deja **escribir** en `/var/lib/storageweb` y `/srv/storageweb`. En otra ruta, como `/srv/rrhh`, los archivos se ven pero no se puede subir ni borrar nada, aunque los permisos del disco estén bien. Añádela con `sudo systemctl edit storageweb` y reinicia el servicio:

    ```ini
    [Service]
    ReadWritePaths=/srv/rrhh /srv/software
    ```

    La carpeta tiene que existir: si no, el servicio no arranca. Las de solo lectura no lo necesitan. Las que cuelgan de `/home` no se ven hasta poner además `ProtectHome=false`.

### Permisos del rol `user`

```json
"permissions": {"user": {"upload": true, "download": true, "mkdir": true, "rename": true, "delete": false,
                         "edit": false, "share_links": false}}
```

### Límites

```json
"server":  {"max_request_mb": 2048},
"uploads": {"max_file_size_mb": 10240},
"security": {"ip_max_failures": 5, "account_max_failures": 20, "block_minutes": 15}
```

`server.max_request_mb` limita cada **petición** (y requiere reinicio). `uploads.max_file_size_mb` limita cada **archivo**.

La lista completa de opciones está en la [referencia de configuración](../referencia/configuracion.md).
