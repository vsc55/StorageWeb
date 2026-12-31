# Programas y scripts (API)

Con la API REST de StorageWeb (`/api/v1`), un script o un programa hace con tus archivos lo mismo que tú en la web:
**consultar, descargar, subir, escribir, crear carpetas, renombrar, mover, copiar, eliminar, descargar en ZIP y
buscar**, también archivos enormes en trozos que se pueden reanudar. Entra con un **token de API** tuyo y puede lo
mismo que tú, nunca más: tus carpetas y tus permisos.

Esta página cuenta cómo empezar, con ejemplos en `curl` (Linux, macOS, Windows), PowerShell y Python. Cada
operación, con todos sus parámetros y respuestas, está en la [referencia de la API](../referencia/api.md).

!!! tip "¿Seguro que necesitas la API?"
    Para ver tus carpetas en el Explorador de Windows, el Finder o Linux, o copiar carpetas enteras con `rclone`, es
    más fácil la [unidad de red (WebDAV)](unidad-de-red.md). Para trabajar desde Visual Studio Code o sincronizar una
    carpeta del equipo, la [extensión de VS Code](vscode.md). La API es para automatizar: copias, informes,
    integraciones, un proceso que deja archivos cada noche…

También lleva lo tuyo: tu **papelera**, tus **enlaces para compartir** y tus **tareas en segundo plano**. Y, para
los administradores, la **[administración](#administracion)** entera (personas, grupos, roles, carpetas compartidas,
sesiones, bloqueos de IP, auditoría, mantenimiento, copias y ajustes), con un token especial. Lo que la API **no**
hace: tu perfil (contraseña, verificación en dos pasos, tus tokens), restaurar o descargar copias de seguridad y las
ubicaciones con sus credenciales. Eso, en la web.

## Antes de empezar: un token

1. En *Mi perfil → Tokens de API*, escribe un nombre que diga para qué es («Copia nocturna», «Informe de ventas»).
2. Elige el **alcance**: *Solo lectura* (consultar, descargar, buscar) o *Lectura y escritura* (también subir,
   renombrar, mover y eliminar). Si el script solo lee, dale solo lectura.
3. Elige **cuándo caduca** (el administrador puede poner un máximo).
4. Copia el token (`sw_…`): **se enseña una sola vez**.

Trátalo como una contraseña. Guárdalo en una variable de entorno o en el gestor de secretos de tu sistema, nunca en el
código, y úsalo **solo por HTTPS**. Si alguien lo ha podido ver, en *Mi perfil → Tokens de API* pulsa **Rotar** (otro
secreto, el mismo nombre y alcance; el viejo deja de valer) o **Revocar**. Ver [Entrar y tu cuenta](cuenta.md).

En los ejemplos, el token está en la variable `SW_TOKEN` y la dirección de la API en `API`:

=== "Linux / macOS"

    ```bash
    export API=https://files.midominio.com/api/v1
    export SW_TOKEN=sw_…
    ```

=== "PowerShell"

    ```powershell
    $API = "https://files.midominio.com/api/v1"
    $env:SW_TOKEN = "sw_…"
    $H = @{ Authorization = "Bearer $env:SW_TOKEN" }
    ```

=== "Python"

    ```python
    import os
    import requests          # pip install requests

    API = "https://files.midominio.com/api/v1"
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + os.environ["SW_TOKEN"]
    ```

## Explorar y probar la API

Cada servidor trae su **explorador de la API** en **`/api/v1/docs`** (también desde *Mi perfil → Tokens de API →
Explorar y probar la API*): todas las operaciones con sus parámetros y respuestas, ejemplos listos para copiar en `curl`,
Python, JavaScript, PHP, Ruby… y un botón para **probar** cada una contra ese servidor. Prueba con tu propia sesión,
sin token, o con el token que escribas en *Authentication*; en los dos casos, con tus permisos: lo que no puedes hacer
en la web tampoco lo puedes probar aquí (y lo que pruebes se hace de verdad: crear, mover o eliminar, también).

Sin un servidor a mano, el mismo explorador para leer y copiar ejemplos está en la documentación:
[Explorador de la API](../referencia/explorador.html). Lo pone o lo quita el administrador
(`security.api_explorer_enabled`, encendido de forma predeterminada).

## La primera llamada

`GET /roots` dice qué carpetas de StorageWeb tienes y qué puedes hacer en cada una. Es la forma de comprobar que el
token funciona:

=== "curl"

    ```bash
    curl -H "Authorization: Bearer $SW_TOKEN" "$API/roots"
    ```

=== "PowerShell"

    ```powershell
    Invoke-RestMethod "$API/roots" -Headers $H
    ```

=== "Python"

    ```python
    print(s.get(f"{API}/roots").json())
    ```

```json
{"roots": [
  {"address": "home", "key": "home", "label": "Mi carpeta", "read_only": false,
   "permissions": ["delete", "download", "mkdir", "rename", "upload"]},
  {"address": "contabilidad", "key": "3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19", "label": "Contabilidad",
   "read_only": true, "permissions": ["download"]}
]}
```

## Cómo son las URL

```text
https://files.midominio.com/api/v1/files/contabilidad/2026/Facturas%20de%20enero.pdf
                           └──┬──┘└─┬─┘ └─ address ─┘└──────────── path ────────────┘
                           versión recurso
```

- **Recurso:** `files` es el elemento (sus datos, el contenido de una carpeta; crearlo, renombrarlo, moverlo,
  eliminarlo) y `content` son los bytes de un archivo (descargarlo, escribirlo). Además, `roots`, `search`, `zip`,
  `transfers` y `uploads`.
- **`address`** es el `address` de `GET /roots`: `home` es tu carpeta personal; las compartidas, por su dirección.
- **`path`** puede tener barras; `/files/home/` es la raíz. **Codifica cada trozo** en la URL: un espacio es `%20`,
  una `ñ` es `%C3%B1`. En Python, `urllib.parse.quote(path)`; en PowerShell, `[uri]::EscapeDataString()` en cada
  trozo; con `curl`, escríbelo ya codificado.
- **El método dice qué se hace:**

    | Método | En `files/{address}/{path}` | En `content/{address}/{path}` |
    |---|---|---|
    | `GET` | Sus datos; si es una carpeta, también lo que tiene dentro | Descargar el archivo |
    | `POST` | En una carpeta: crear una subcarpeta o subir archivos | |
    | `PUT` | | Escribir el archivo en esa ruta (crearlo o sustituirlo) |
    | `PATCH` | Renombrar o mover | |
    | `DELETE` | Eliminar (a la papelera) | |

- **Los cuerpos son JSON** (`Content-Type: application/json`), salvo subir archivos (`multipart/form-data`) y
  escribir un archivo o una parte (los bytes tal cual).
- **Versiones:** lo que cambie de forma incompatible irá a `/api/v2`, y `/api/v1` seguirá funcionando. Lo nuevo (un
  campo, un parámetro opcional) llega a `/api/v1` sin romper nada: ignora los campos que no conozcas.
- Nunca se sale de la carpeta: una ruta con `..`, absoluta o con caracteres que no valen da 404.

## Respuestas y errores

Las respuestas son **JSON**, salvo las descargas. Un archivo o una carpeta siempre se describe igual:

```json
{"name": "Plan.md", "type": "file", "size": 4821, "modified_at": "2026-11-30T08:40:00+00:00",
 "address": "home", "path": "Proyectos/Plan.md", "etag": "1796028000000-4821"}
```

`etag` es la versión del archivo: cambia cada vez que el archivo cambia (solo en archivos). Si algo va mal, el código
HTTP lo dice y el cuerpo trae el motivo:

```json
{"error": "Esta carpeta es de solo lectura."}
```

| Código | Qué pasa | Qué hacer |
|---|---|---|
| `200`, `201` | Hecho (`201`: se ha creado algo; la cabecera `Location` dice dónde) | |
| `206`, `304` | El trozo pedido con `Range`; no ha cambiado desde ese `etag` | |
| `400` | Algo de la petición no vale (el cuerpo, un nombre, un parámetro) | Corregirla: `error` dice qué |
| `401` | Sin token, o ya no vale (revocado, caducado, cuenta desactivada) | Ver `X-StorageWeb-Reason`; otro token |
| `403` | No tienes permiso (rol, carpeta de solo lectura, token de solo lectura) | Ver `X-StorageWeb-Reason` |
| `404` | No existe, o no es tuya (no se dice cuál de las dos) | |
| `409` | Ya hay algo con ese nombre, falta la carpeta donde iría, o (subida por partes) el `offset` no cuadra | Otro nombre; crear la carpeta; seguir desde `received` |
| `412` | El archivo cambió desde tu `If-Match`, o ya existe con `If-None-Match: *` | Volver a leerlo |
| `413` | Demasiado grande (por petición o por archivo) | Subir por partes |
| `423` | *Integridad* lo tiene bloqueado: cambió fuera de StorageWeb | Avisar a un administrador |
| `429` | Demasiadas subidas a medias | Terminar o cancelar alguna |
| `502` | El almacenamiento (disco, S3, SMB…) falló | Reintentar más tarde |
| `503` | En mantenimiento: se está restaurando una copia, un administrador cerró la API, la ubicación de esa carpeta está parada o hay demasiado en marcha a la vez | Reintentar tras `Retry-After` |
| `507` | No cabe en la cuota o en el disco | Liberar espacio |

En los `401` y `403` (y algunos más), la cabecera **`X-StorageWeb-Reason`** lleva un código fijo (`token_expired`,
`read_only`, `token_read_only`…) para que tu programa sepa qué ha pasado sin leer el texto: la lista, en
[Códigos de error](../referencia/codigos-de-error.md).

!!! warning "No reintentes a lo loco con un token malo"
    Cada token que no existe cuenta como intento fallido de tu IP: con muchos seguidos, la IP queda **bloqueada** un
    rato para todo StorageWeb. Si recibes `401` con `token_invalid`, para y revisa el token. Un token caducado
    (`token_expired`), en pausa (`token_disabled`) o de una cuenta desactivada (`account_disabled`) no cuenta, pero tampoco va a funcionar.

## Recetas

### Ver una carpeta

`GET /files/{address}/{path}` (la raíz: `/files/home/`). Da los datos de la carpeta y lo que tiene dentro, las carpetas
primero. Con `?sort=size` o `?sort=modified_at` y `&order=desc` cambia el orden; para carpetas enormes, por trozos con
`?limit=500&offset=0` (`total` dice cuántos hay). Con la ruta de un archivo, da sus datos.

=== "curl"

    ```bash
    curl -H "Authorization: Bearer $SW_TOKEN" "$API/files/home/Proyectos"
    ```

=== "PowerShell"

    ```powershell
    (Invoke-RestMethod "$API/files/home/Proyectos" -Headers $H).entries | Format-Table name, type, size, modified_at
    ```

=== "Python"

    ```python
    folder = s.get(f"{API}/files/home/Proyectos").json()
    for e in folder["entries"]:
        print(e["type"], e["size"], e["path"])
    ```

```json
{"name": "Proyectos", "type": "dir", "size": 0, "modified_at": "2026-11-30T08:40:00+00:00", "address": "home",
 "path": "Proyectos", "permissions": ["delete", "download", "mkdir", "rename", "upload"],
 "space": {"total": 2000000000000, "free": 1200000000000},
 "quota": {"used": 52428800, "limit": 5368709120, "size_complete": true},
 "total": 2, "offset": 0,
 "entries": [
   {"name": "2026", "type": "dir", "size": 0, "modified_at": "2026-11-28T09:12:03+00:00", "address": "home", "path": "Proyectos/2026"},
   {"name": "Plan.md", "type": "file", "size": 4821, "modified_at": "2026-11-30T08:40:00+00:00", "address": "home",
    "path": "Proyectos/Plan.md", "etag": "1796028000000-4821"}
 ]}
```

Para recorrer un árbol entero, pide cada carpeta (`type: dir`) por su `path`.

### Descargar (y reanudar)

`GET /content/{address}/{path}`. Si se corta, pide el resto con `Range`: la descarga sigue donde se quedó.

=== "curl"

    ```bash
    curl -H "Authorization: Bearer $SW_TOKEN" -o informe.pdf "$API/content/home/Proyectos/informe.pdf"
    # Si se cortó: -C - sigue desde lo que ya tienes en informe.pdf
    curl -H "Authorization: Bearer $SW_TOKEN" -C - -o informe.pdf "$API/content/home/Proyectos/informe.pdf"
    ```

=== "PowerShell"

    ```powershell
    Invoke-WebRequest "$API/content/home/Proyectos/informe.pdf" -Headers $H -OutFile informe.pdf
    ```

=== "Python"

    ```python
    import os
    url, dest = f"{API}/content/home/Proyectos/informe.pdf", "informe.pdf"
    have = os.path.getsize(dest) if os.path.exists(dest) else 0
    with s.get(url, headers={"Range": f"bytes={have}-"} if have else {}, stream=True) as r:
        if r.status_code == 416:          # ya estaba entero
            raise SystemExit
        r.raise_for_status()
        with open(dest, "ab" if r.status_code == 206 else "wb") as f:
            for chunk in r.iter_content(1024 * 1024):
                f.write(chunk)
    ```

**Solo si ha cambiado:** guarda el `etag` y mándalo en `If-None-Match`; si el archivo no ha cambiado, la respuesta es
`304` sin cuerpo y no se descarga otra vez.

### Subir archivos a una carpeta

`POST /files/{address}/{path}` con `multipart/form-data`, uno o varios archivos en campos `files`. **Nunca
sobrescribe**: si ya hay uno con ese nombre, el nuevo se guarda como `nombre (1).ext` (la respuesta dice dónde
acabó cada uno).

=== "curl"

    ```bash
    curl -H "Authorization: Bearer $SW_TOKEN" -F "files=@informe.pdf" -F "files=@datos.csv" \
         "$API/files/home/Proyectos"
    ```

=== "PowerShell"

    ```powershell
    # PowerShell 7 o posterior
    Invoke-RestMethod "$API/files/home/Proyectos" -Headers $H -Method Post -Form @{ files = Get-Item informe.pdf }
    ```

=== "Python"

    ```python
    with open("informe.pdf", "rb") as f:
        r = s.post(f"{API}/files/home/Proyectos", files=[("files", ("informe.pdf", f))])
    print(r.status_code, r.json())     # 201 {"saved": [{… "path": "Proyectos/informe.pdf" …}], "errors": []}
    ```

Si alguno no se puede (nombre, tamaño, cuota), va en `errors` (`{"name", "error"}`) y los demás se suben: la
respuesta es `201` si subió alguno y `400` si ninguno.

### Escribir un archivo en una ruta (y no pisar cambios)

`PUT /content/{address}/{path}` con los bytes del archivo como cuerpo: lo **crea** (`201`) o lo **sustituye** si ya
existe (`200`; sustituir pide además el permiso de eliminar). La carpeta tiene que existir. Es lo que necesita un
programa que guarda siempre en el mismo sitio (un informe diario, un archivo de configuración…).

```bash
curl -H "Authorization: Bearer $SW_TOKEN" -T ventas.csv "$API/content/home/Informes/ventas.csv"
```

Para **no pisar el cambio de otro**, manda la versión que conoces: si alguien lo ha cambiado desde entonces, la
respuesta es `412` y no se toca nada.

```python
info = s.get(f"{API}/files/home/Informes/ventas.csv").json()        # leerlo y quedarse con su versión
data = s.get(f"{API}/content/home/Informes/ventas.csv").content
nuevo = data + b"2026-12-01,1500\n"
r = s.put(f"{API}/content/home/Informes/ventas.csv", data=nuevo, headers={"If-Match": f'"{info["etag"]}"'})
if r.status_code == 412:
    print("Alguien lo cambió mientras tanto: vuelve a leerlo")
```

Y `If-None-Match: *` escribe **solo si no existe todavía** (`412` si ya está).

### Subir un archivo grande, por partes

Para archivos de varios GB, o si la conexión no es buena: se declara el archivo, se manda en trozos y se termina.
Si algo se corta, se pregunta cuánto llegó y se sigue desde ahí, sin empezar de nuevo.

```mermaid
sequenceDiagram
    participant S as Script
    participant W as StorageWeb
    S->>W: POST /api/v1/uploads {address, path, name, size}
    W-->>S: 201 {upload_id, chunk_size, received: 0}
    loop Cada trozo de chunk_size bytes
        S->>W: PUT /api/v1/uploads/{upload_id}?offset=N (el trozo)
        W-->>S: 200 {received}
    end
    Note over S,W: Si se corta: GET /api/v1/uploads/{upload_id}<br/>→ received, y seguir desde ahí
    S->>W: POST /api/v1/uploads/{upload_id}/complete
    W-->>S: 200 {name, size}
```

Un script completo en Python que reanuda solo (guarda el `upload_id` junto al archivo):

```python
import json, os, sys
import requests

API = "https://files.midominio.com/api/v1"
s = requests.Session()
s.headers["Authorization"] = "Bearer " + os.environ["SW_TOKEN"]

def upload(local, address="home", folder=""):
    size, state = os.path.getsize(local), local + ".sw-upload.json"
    if os.path.exists(state):                                   # una subida anterior a medias
        up = json.load(open(state))
        r = s.get(f"{API}/uploads/{up['upload_id']}")
        up = r.json() if r.ok else None
    else:
        up = None
    if up is None:                                              # empezar (o la anterior ya no existe)
        r = s.post(f"{API}/uploads", json={"address": address, "path": folder,
                                           "name": os.path.basename(local), "size": size})
        r.raise_for_status()
        up = r.json()
        json.dump({"upload_id": up["upload_id"]}, open(state, "w"))
    done = up["received"]
    with open(local, "rb") as f:
        while done < size:
            f.seek(done)
            r = s.put(f"{API}/uploads/{up['upload_id']}", params={"offset": done}, data=f.read(up["chunk_size"]),
                      headers={"Content-Type": "application/octet-stream"})
            if r.status_code == 409:                            # el servidor tiene otra cosa: seguir desde ahí
                done = r.json()["received"]
                continue
            r.raise_for_status()
            done = r.json()["received"]
            print(f"\r{done * 100 // size} %", end="", file=sys.stderr)
    r = s.post(f"{API}/uploads/{up['upload_id']}/complete")
    r.raise_for_status()
    os.remove(state)
    return r.json()                                             # {"name": "…", "size": …}

print(upload(sys.argv[1], folder="Copias"))
```

- `chunk_size` lo decide el servidor (como mucho 32 MB): usa ese.
- Al empezar se comprueban el permiso, el nombre, el tamaño máximo, la **cuota** (contando lo que ya tienes a medias
  en esa carpeta) y el espacio libre; al terminar, la cuota otra vez. Puedes tener como mucho **20 subidas a medias**
  (`429` si no); las que llevan un día sin moverse se borran solas. `DELETE /uploads/{upload_id}` cancela una.

### Crear una carpeta

`POST /files/{address}/{path}` con `{"folder": "nombre"}`: crea una subcarpeta dentro de `{path}`. Responde `201` con
sus datos (y `Location`); `409` si ya existe.

=== "curl"

    ```bash
    curl -H "Authorization: Bearer $SW_TOKEN" -H "Content-Type: application/json" \
         -d '{"folder": "Informes 2026"}' "$API/files/home/Proyectos"
    ```

=== "PowerShell"

    ```powershell
    Invoke-RestMethod "$API/files/home/Proyectos" -Headers $H -Method Post -ContentType "application/json" `
        -Body (@{ folder = "Informes 2026" } | ConvertTo-Json)
    ```

=== "Python"

    ```python
    r = s.post(f"{API}/files/home/Proyectos", json={"folder": "Informes 2026"})
    print(r.status_code, r.json()["path"])     # 201 Proyectos/Informes 2026
    ```

### Renombrar o mover

`PATCH /files/{address}/{path}` con **`{"name": "nuevo"}`** para renombrar (en la misma carpeta) o con
**`{"destination": {"address": …, "path": …}}`** para moverlo a otra carpeta (también de otra carpeta de StorageWeb).
Responde con sus datos en el sitio nuevo; `409` si ya hay algo con ese nombre.

```bash
curl -H "Authorization: Bearer $SW_TOKEN" -H "Content-Type: application/json" -X PATCH \
     -d '{"name": "informe-final.pdf"}' "$API/files/home/Proyectos/informe.pdf"

curl -H "Authorization: Bearer $SW_TOKEN" -H "Content-Type: application/json" -X PATCH \
     -d '{"destination": {"address": "contabilidad", "path": "2026"}}' "$API/files/home/Proyectos/informe-final.pdf"
```

### Mover o copiar varios

`POST /transfers` con `action` (`move` o `copy`), la lista de `items` (cada uno con su `address` y su `path`, de una o
varias carpetas de StorageWeb) y el `destination`. **Nunca sobrescribe**: lo que ya existe en el destino se queda
como está y va en `errors`; lo demás se hace.

=== "curl"

    ```bash
    curl -H "Authorization: Bearer $SW_TOKEN" -H "Content-Type: application/json" -d '{
      "action": "copy",
      "items": [{"address": "home", "path": "Proyectos/informe.pdf"}, {"address": "home", "path": "Proyectos/datos.csv"}],
      "destination": {"address": "contabilidad", "path": "2026"}
    }' "$API/transfers"
    ```

=== "Python"

    ```python
    r = s.post(f"{API}/transfers", json={"action": "move", "items": [{"address": "home", "path": "Borradores/a.txt"}],
                                         "destination": {"address": "home", "path": "Archivo"}})
    body = r.json()
    print([d["path"] for d in body["transferred"]], body["errors"])
    ```

### Eliminar

`DELETE /files/{address}/{path}`. Va a la **papelera** de su carpeta (`"trashed": true`) y se puede restaurar desde la
web o con `POST /trash/{uid}/restore`; si la carpeta no tiene papelera, se elimina para siempre (`"trashed": false`). Con `?forever=true`, para siempre
aunque haya papelera, solo si puedes ver la papelera de esa carpeta.

```bash
curl -H "Authorization: Bearer $SW_TOKEN" -X DELETE "$API/files/home/Proyectos/viejo.pdf"
# {"address": "home", "path": "Proyectos/viejo.pdf", "trashed": true}
```

### Descargar en ZIP

`GET /zip/{address}/{path}` comprime la carpeta con todo lo de dentro mientras se descarga (sin límite de tamaño). Para
varios elementos sueltos, también de carpetas de StorageWeb distintas, `POST /zip` con su lista.

```bash
curl -H "Authorization: Bearer $SW_TOKEN" -o proyectos.zip "$API/zip/home/Proyectos"
curl -H "Authorization: Bearer $SW_TOKEN" -H "Content-Type: application/json" -o seleccion.zip \
     -d '{"items": [{"address": "home", "path": "Plan.md"}, {"address": "contabilidad", "path": "2026"}]}' "$API/zip"
```

### Buscar

`GET /search?q=…` busca en todas tus carpetas con la misma consulta que la página [Buscar](buscar.md): palabras del
nombre (sin distinguir mayúsculas ni tildes) y filtros como `ext:pdf`, `tamaño:>10MB`, `modificado:<7d` o
`contenido:"una frase"`; `match=any` (basta con un filtro) e `search_content=1` (las palabras, también dentro). Con `address`
(y `path`), solo ahí; nunca en la papelera. Si `truncated` es `true`, se paró antes de mirarlo todo (límite de
resultados o de tiempo): afina la búsqueda.

=== "curl"

    ```bash
    curl -G -H "Authorization: Bearer $SW_TOKEN" --data-urlencode "q=presupuesto ext:pdf" "$API/search"
    ```

=== "Python"

    ```python
    found = s.get(f"{API}/search", params={"q": "presupuesto", "address": "home"}).json()
    for item in found["items"]:
        print(item["address"], item["path"])
    ```

### La papelera

`GET /trash` lista lo que has borrado (lo de tu carpeta personal y lo que borraste en las compartidas; necesitas el
permiso *Ver la papelera*). Cada elemento tiene un `uid`: con él se mira por dentro (`GET /trash/{uid}`, una carpeta
con `entries`), se descarga sin restaurarlo (`GET /trash/{uid}/content`, una carpeta en ZIP), se restaura o se
elimina para siempre (`DELETE /trash/{uid}`).

```bash
curl -G -H "Authorization: Bearer $SW_TOKEN" --data-urlencode "q=informe" "$API/trash"
# {"folders": [{"root_key": "home:1", "label": "…", "count": 3, ...}], "has_more": false,
#  "items": [{"uid": "6f1c…", "name": "informe.pdf", "path": "Proyectos/informe.pdf", "deleted_at": "…", ...}]}

curl -H "Authorization: Bearer $SW_TOKEN" -H "Content-Type: application/json" -d '{}' "$API/trash/6f1c…/restore"
# {"address": "home", "path": "Proyectos/informe.pdf", "name": "informe.pdf"}
```

Si ya hay algo con ese nombre donde estaba, `409` con `name`: repite con `{"on_conflict": "keep"}` (se restaura como
«informe (restaurado).pdf») o `{"on_conflict": "replace"}` (lo que hay ahora va a la papelera; si esa carpeta ya no la tiene, se elimina para siempre). Con
`{"destination": {"address": "home", "path": "Recuperado"}}` va a otra carpeta. Vaciarla entera (`POST /trash/empty`)
puede tardar: es un [trabajo en segundo plano](#trabajos-en-segundo-plano).

### Enlaces para compartir

`POST /links` crea un enlace a un archivo o una carpeta para quien no tiene cuenta (necesitas el permiso
*Compartir*); la dirección viene en `url`. `mode: "upload"` en una carpeta es un **buzón**: otros suben sin ver lo que
hay. Los límites (días, contraseña obligatoria) son los que haya puesto el administrador.

=== "curl"

    ```bash
    curl -H "Authorization: Bearer $SW_TOKEN" -H "Content-Type: application/json" \
         -d '{"address": "home", "path": "Proyectos/informe.pdf", "days": 7, "password": "otoño-2026"}' "$API/links"
    # {"uid": "b3e0…", "state": "ok", "expires_at": "…", "has_password": true, "url": "https://…/s/…", ...}
    ```

=== "Python"

    ```python
    link = s.post(f"{API}/links", json={"address": "home", "path": "Entregas", "mode": "upload", "days": 30}).json()
    print(link["url"])
    ```

`GET /links` lista los tuyos (con `state`: `ok`, `expired`, `used_up`, `revoked`), `GET /links/{uid}/activity` dice
quién lo abrió, descargó o subió algo (IP y navegador) y `DELETE /links/{uid}` deja de compartir al momento. Ahí solo
están los tuyos; los de todos, un administrador en `/admin/links`.

### Trabajos en segundo plano

Lo que puede tardar (vaciar la papelera, las tareas de mantenimiento de la administración) no hace esperar a la
petición: responde `202` con el trabajo, y su `id` se sigue en `GET /jobs/{id}` hasta que `state` deje de ser
`running` (`done`, `cancelled`, `failed`). Con `waiting`, aún espera su turno: el servidor hace unos cuantos a la vez y,
si ya esperan demasiados, contesta `503`. `POST /jobs/{id}/cancel` lo para antes del siguiente elemento.

```python
import time
job = s.post(f"{API}/trash/empty", json={}).json()
while job["state"] == "running":
    time.sleep(2)
    job = s.get(f"{API}/jobs/{job['id']}").json()
print(job["state"], job["done"], "eliminados", job["failed"], "fallidos")
```

Los trabajos viven en la memoria del servidor: si se reinicia, desaparecen (lo hecho, hecho está).

## Administración

La API de administración, en **`/api/v1/admin`**, hace lo mismo que las páginas de la administración: crear y
cambiar cuentas, grupos y sus miembros, roles, carpetas compartidas y quién entra, ver y revocar los enlaces
para compartir de cualquiera, cerrar sesiones, dar tokens, ponerlos en pausa, cambiar su caducidad y revocarlos, bloquear cuentas e IP,
cerrar un servicio (WebDAV, la API o los enlaces), leer y exportar la auditoría, lanzar tareas de mantenimiento, hacer copias de seguridad y cambiar
ajustes. Cada operación hace las mismas comprobaciones que su página (nadie se quita a sí mismo la administración,
siempre queda un administrador, lo fijado en config.json no se toca…) y queda en la auditoría con el nombre del token.

!!! warning "Un token de administración lo puede todo"
    Con él, quien lo tenga administra StorageWeb entero: crea administradores, abre carpetas, cambia la seguridad.
    Por eso están **apagados de forma predeterminada**, y con estas protecciones:

    - Solo los activa un administrador, en *Seguridad → API y WebDAV → API de administración*
      (`security.admin_tokens_enabled`); al apagarlo, los que existan dejan de valer para la administración al momento.
    - Solo los crea un administrador, en *Mi perfil → Tokens de API* con el alcance **Administración**, y si tiene
      verificación en dos pasos, la confirma (un código de su aplicación) al crearlo o rotarlo.
    - Duran **como mucho 30 días**.
    - Se pueden limitar a unas redes (`security.admin_token_allowed_networks`, p. ej. el servidor que automatiza): desde otra
      dirección, `403` `network_not_allowed` (también usado como contraseña de la unidad de red).
    - El *Resumen* de la administración avisa mientras haya alguno que valga.
    - Un token de lectura o de escritura **nunca** entra aquí, aunque sea de un administrador
      (`403` `admin_token_required`); y si su dueño deja de ser administrador, el suyo tampoco (`no_permission`).
      Tampoco da poderes de administrador en el resto de la API: con él, un administrador solo ve y toca lo suyo,
      como cualquiera (en la papelera, solo lo que borró él).
    - Un token de administración no cambia los ajustes que lo limitan a él ni la verificación en dos pasos
      (`security.admin_tokens_enabled`, `security.admin_token_allowed_networks`, `security.mfa_required`: `403` `session_required`);
      esos, desde la web con la sesión.

    Guárdalo en el gestor de secretos del sistema que automatiza, revócalo al acabar y no lo uses para lo que basta
    un token de archivos.

En los ejemplos, el token de administración está en `SW_ADMIN`:

=== "curl"

    ```bash
    # Las cuentas desactivadas
    curl -H "Authorization: Bearer $SW_ADMIN" "$API/admin/users?enabled=0"

    # Una cuenta nueva, en un grupo
    curl -H "Authorization: Bearer $SW_ADMIN" -H "Content-Type: application/json" \
         -d '{"username": "beto", "password": "Una-clave-larga-9", "email": "beto@example.com", "groups": ["obra"]}' \
         "$API/admin/users"

    # El grupo «obra» lee la carpeta compartida «contabilidad» (cada carpeta, por su uid: GET /admin/shares)
    curl -X PUT -H "Authorization: Bearer $SW_ADMIN" -H "Content-Type: application/json" \
         -d '{"shares": {"<uid de la carpeta>": "read"}}' "$API/admin/groups/<uid del grupo>/access"
    ```

=== "Python"

    ```python
    admin = requests.Session()
    admin.headers["Authorization"] = f"Bearer {os.environ['SW_ADMIN']}"
    A = f"{API}/admin"

    # Dejar el grupo «obra» exactamente con estas personas
    obra = next(g for g in admin.get(f"{A}/groups", params={"q": "obra"}).json()["groups"] if g["label"] == "obra")
    print(admin.put(f"{A}/groups/{obra['uid']}/members", json={"users": ["ana", "beto"]}).json())
    # {"added": ["beto"], "removed": ["carla"], "errors": []}

    # Los inicios de sesión fallidos, en CSV
    with open("fallidos.csv", "wb") as out:
        out.write(admin.get(f"{A}/audit/export", params={"action": "login_failed"}).content)

    # Una copia de seguridad ahora
    print(admin.post(f"{A}/backups").json())
    ```

Los **ajustes** se leen con `GET /admin/settings` (los secretos tapados con `********`; `locked`, los fijados en
config.json o en el entorno) y se cambian con `PATCH /admin/settings` mandando solo lo que cambia, con la misma forma:
`{"security": {"ip_max_failures": 10}}`. Un valor que no vale o un ajuste fijado responde `400` con el ajuste en
`field`; un secreto con `********` se queda como estaba. Las carpetas compartidas van por `/admin/shares`, cada una por su `uid` (su `address` es su
dirección en `/files`, y se puede cambiar).

Todo lo que hay, con sus parámetros, en la referencia: [Personas](../referencia/api.md#personas),
[Acceso](../referencia/api.md#acceso), [Seguridad](../referencia/api.md#seguridad) y
[Sistema](../referencia/api.md#sistema). La administración también se usa con la sesión de la web (cabecera
`X-CSRF-Token`), sin token.

## Límites

| Qué | Cuánto | Ajuste (lo pone el administrador) |
|---|---|---|
| Tamaño de cada petición (subir, escribir, cada parte) | 2 GB de forma predeterminada | `server.max_request_mb` |
| Tamaño de cada archivo | Sin límite predeterminado | `uploads.max_file_size_mb` |
| Lo que se recibe a la vez en el servidor | El sitio libre de su disco (`503` con `Retry-After` si lo ocupan otros, `507` si no cabe) | |
| Descargas a la vez en ZIP o de una ubicación remota | Las que admita el servidor; una persona no las ocupa todas (`503` con `Retry-After`) | `server.slow_threads` |
| Lo que cabe en cada carpeta | Su cuota (`507` si no cabe) | [Cuotas](../administracion/acceso/cuotas.md) |
| Elementos por petición al ver una carpeta | 10000 (`limit` y `offset` para más) | |
| Subidas por partes a medias | 20 por persona | |
| Resultados de una búsqueda | 200, 8 segundos | `finder.max_results`, `finder.max_seconds` |
| Duración de un token | La que elijas (con un máximo si lo hay) | `security.api_token_max_days` |
| Duración de un token de administración | 30 días como mucho | |
| Trabajos en segundo plano a la vez | 3 por persona; entre todas, 4 de forma predeterminada y los demás esperan su turno | `server.jobs_at_once` |
| Tokens malos desde una IP | Bloqueo de la IP tras varios | [Intentos fallidos y bloqueo de IPs](../administracion/seguridad/intentos.md) |

Cada acción queda en la **auditoría** con el nombre del token (`… token=Copia nocturna`), así que el administrador
sabe qué hizo cada programa. Si tu cuenta se desactiva o pierdes el acceso a una carpeta, tus tokens dejan de
funcionar al momento, también una descarga larga que esté en marcha.

La extensión de VS Code lee además `GET /clients/vscode/settings`: los ajustes que el servidor le propone o le obliga, ya
resueltos para tu cuenta ([VS Code](../administracion/seguridad/vscode.md)).

!!! note "Las direcciones de la web"
    Las direcciones de la web (`/f/…`, `/download/…`, `/upload/…`, `/api/uploads`) también aceptan un token y responden
    JSON, pero son de sus páginas y pueden cambiar sin aviso. Un programa debe usar siempre `/api/v1`; para subir por
    partes, `/api/v1/uploads`.
