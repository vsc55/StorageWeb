# Extensión de Visual Studio Code

La extensión **StorageWeb** añade a VS Code un panel propio en la barra lateral (como *Extensiones* o *Ejecutar y depurar*) desde el que:

- **Navegas por tus servidores** de StorageWeb (los que quieras, cada uno con su usuario): tu carpeta personal y las compartidas.
- **Abres y guardas archivos directamente en el servidor**, sin copiarlos a tu equipo, y subes, bajas, renombras o borras.
- **Sincronizas** una carpeta de tu equipo con una del servidor, en los dos sentidos: lo que guardas se sube al momento y lo que cambia en el servidor (otra persona, otro equipo, la web) te llega solo.

## Instalarla

Necesita VS Code 1.85 o posterior y que StorageWeb tenga encendida la [unidad de red (WebDAV)](unidad-de-red.md), que viene así de forma predeterminada. No hay que compilar nada: la extensión, en `clients/vscode/` del repositorio, está en JavaScript y no tiene dependencias.

### 1. Conseguir el archivo `.vsix`

- **Desde tu Inicio:** la pieza *Para desarrolladores* del [Inicio](inicio.md#vs-code-y-tus-scripts-desde-el-inicio) lo descarga del propio servidor (viene con StorageWeb), con la orden para instalarlo lista para copiar.
- **De una versión publicada:** en la *release* de GitHub, el archivo `storageweb-sync-<versión>.vsix` (la extensión tiene su propia versión, distinta de la de StorageWeb).
- **De la última versión en desarrollo:** en GitHub, *Actions → CI →* la última ejecución de la rama principal → artefacto **storageweb-vscode** (es un `.zip` con el `.vsix` dentro).
- **Generarlo** desde el repositorio:
  ```bash
  python tools/build_vsix.py
  ```
  Crea `clients/vscode/dist/storageweb-sync-<versión>.vsix`; con `--install` lo instala además en VS Code (con la orden `code`). También está la tarea de VS Code *StorageWeb: empaquetar la extensión de VS Code* (*Terminal → Ejecutar tarea…*), que pregunta si instalarla al terminar.

### 2. Instalarlo en VS Code

- **Desde VS Code:** *Extensiones* (`Ctrl+Shift+X`) → `⋯` (arriba a la derecha) → **Instalar desde VSIX…** → elige el archivo.
- **Desde la consola:**
  ```bash
  code --install-extension storageweb-sync-<versión>.vsix
  ```

Si VS Code ya estaba abierto al instalar desde la consola, **recarga la ventana** para que la cargue: `Ctrl+Shift+P` → *Developer: Reload Window* (*Desarrollador: Recargar ventana*), o el botón *Recargar* que aparece junto a la extensión. No hace falta cerrar VS Code. Al instalar desde la interfaz suele activarse sola; si no ves el icono de StorageWeb (una nube con una flecha) en la barra de actividad de la izquierda, recarga igual.

!!! warning "No hagas doble clic en el `.vsix`"
    En Windows, si tienes Visual Studio (el IDE, no VS Code) instalado, el doble clic abre el *Instalador de VSIX* de Visual Studio, que responde «Una o varias extensiones son para Visual Studio Code. Intente instalarlas en Visual Studio Code». El archivo está bien: instálalo con uno de los dos métodos de arriba.

Para **actualizarla**, instala el `.vsix` nuevo de la misma forma y recarga la ventana: sustituye al anterior y conserva la vinculación y el token. Para **quitarla**: *Extensiones* → StorageWeb → *Desinstalar* (no borra nada ni aquí ni en el servidor).

## El panel de StorageWeb

Pulsa el icono de StorageWeb en la barra de actividad (a la izquierda). Tiene dos secciones:

- **Servidores**: los servidores que has añadido y, dentro de cada uno, tu carpeta personal (`home`) y las compartidas a las que tienes acceso, para ir abriendo carpetas.
- **Sincronización**: las carpetas de esta ventana que se sincronizan, con su estado (sincronizado, sincronizando, error o sin token). Con clic derecho: *Sincronizar ahora*, *Abrir en el navegador*, *Ver el registro* y *Desvincular*.

Para saber **qué versión tienes**: *Acerca de StorageWeb…*, con clic derecho en un servidor o en una carpeta, en el menú `⋯` de cada sección o en el de la barra de estado. Dice también la de VS Code y el sistema, y **Copiar** las deja en el portapapeles.

### Añadir un servidor

En el panel, sección *Servidores*, botón **+** (*Añadir servidor…*). Escribe la dirección de StorageWeb (`https://archivos.empresa.es`) y elige cómo entrar:

- **Entrar con tu cuenta de Windows (Microsoft Entra ID)**, la primera opción si tu StorageWeb lo tiene encendido: sin navegador y sin escribir nada (ver [Entrar con la cuenta de Windows](#entrar-con-la-cuenta-de-windows)).
- **Iniciar sesión en el navegador** (recomendado si no tienes la anterior). Se abre StorageWeb en tu navegador; entras como siempre (con Microsoft si tu StorageWeb usa Entra ID: en un equipo unido a Entra ID y con *Entrar directamente con Microsoft*, sin escribir nada) y la página pregunta si permites conectar *Visual Studio Code* desde ese equipo, con qué alcance y hasta cuándo. Al pulsar **Permitir**, el navegador vuelve a VS Code (puede preguntar si abrir Visual Studio Code: acepta) y ya está: no hay que copiar nada. Si pulsas **Cancelar**, el navegador no intenta abrir VS Code: cierra la pestaña y cancela en VS Code la notificación que espera (o usa el botón de la página para avisarle). Se crea un token llamado «Visual Studio Code (*nombre del equipo*)», que ves y puedes revocar en *Mi perfil → Tokens de API*. Si ya tienes tokens, puedes elegir **Reutilizar uno de mis tokens** en vez de uno nuevo: se queda su nombre, su alcance y su historial y recibe otro valor (se *rota*), así que donde se usaba antes deja de valer. El servidor solo guarda la huella de cada token, nunca el token, por eso no puede darte el mismo valor.
- **Usuario y token de API**, como antes: crea el token en StorageWeb, *Mi perfil → Tokens de API*, con alcance **lectura y escritura** (o **solo lectura** si solo vas a mirar y descargar), y escribe tu usuario y el token.

Desde el navegador también se puede empezar al revés: el botón **Abrir en VS Code** del [Inicio](inicio.md#vs-code-y-tus-scripts-desde-el-inicio) abre VS Code con la dirección de este servidor ya puesta (`vscode://storageweb.storageweb-sync/connect?server_url=…`, desde la extensión 0.7.3) y sigue como *Iniciar sesión en el navegador*; si ese servidor ya está añadido, solo lo dice.

En todos los casos la extensión comprueba que funcionan antes de guardarlo. *Cambiar el token…* pregunta lo mismo; con la cuenta de Windows o el navegador tienes que entrar con el mismo usuario del servidor (otra cuenta es otro servidor).

Al iniciar sesión en el navegador, VS Code y StorageWeb se pasan el token así (OAuth con PKCE):

```mermaid
sequenceDiagram
    participant V as VS Code
    participant N as Navegador
    participant S as StorageWeb
    V->>V: Inventa un secreto y calcula su huella
    V->>N: Abre /connect/vscode con la huella
    N->>S: Inicias sesión (contraseña o Microsoft)
    S-->>N: ¿Permitir conectar Visual Studio Code?
    N->>S: Permitir
    S-->>N: Vuelve a vscode:// con un código (un solo uso, 5 minutos)
    N->>V: Abre VS Code con el código
    V->>S: Código + secreto
    S->>S: ¿El secreto corresponde a la huella?
    S-->>V: Token de API «Visual Studio Code (equipo)»
```

!!! note "Iniciar sesión en el navegador"
    Necesita que StorageWeb tenga los tokens de API encendidos (*Seguridad → API y WebDAV*, vienen así) y un servidor con esta versión o posterior; si no, la extensión lo dice y puedes usar usuario y token. No funciona en VS Code en el navegador (vscode.dev) ni en conexiones remotas. El intercambio es seguro aunque otro programa vea la vuelta a VS Code: el código solo vale una vez, durante 5 minutos, y solo con un secreto que la extensión nunca envía al navegador (PKCE).

### Entrar con la cuenta de Windows

En un equipo **unido a Microsoft Entra ID** (el de la empresa, con la sesión de Windows de tu cuenta del trabajo) y con un StorageWeb que usa Entra ID, la extensión puede entrar **con la cuenta con la que iniciaste sesión en Windows**, sin abrir el navegador:

1. Al añadir el servidor (o en *Cambiar el token…*), elige **Entrar con tu cuenta de Windows (Microsoft Entra ID)**.
2. VS Code pide a Windows (su agente de cuentas, el mismo que usan Office o Teams) un token de Microsoft para StorageWeb. **La primera vez Windows enseña su selector de cuenta**: elige tu cuenta del trabajo. Después ya no pregunta.
3. StorageWeb comprueba ese token y que tu cuenta puede entrar (las mismas reglas que en la web: grupos permitidos, alta automática, cuenta activa) y lo cambia por un token de API para este equipo, «Visual Studio Code (*nombre del equipo*)», que dura 90 días: se ve y se revoca en *Mi perfil → Tokens de API*. Si el mismo token de Microsoft se canjea otra vez (por ejemplo, *Iniciar sesión otra vez* antes de que caduque), el token de API nuevo sustituye al anterior: nunca quedan dos vivos por uno de Microsoft.

Solo se ofrece con servidores `https://` (o el propio equipo), y la extensión solo pide a Windows el permiso de entrar en StorageWeb, nunca otro. Recuerda qué aplicación de Microsoft pidió cada servidor la primera vez: si luego pide otra, pregunta antes de usar tu cuenta (acéptalo solo si el administrador cambió la aplicación). Añade solo servidores de confianza: uno falso podría, la primera vez, pedir el token de otro StorageWeb.

Cuando el token caduca o se revoca, **Iniciar sesión otra vez** usa directamente la cuenta de Windows: normalmente basta con pulsar el botón.

Si no sale, la extensión dice por qué y ofrece los otros métodos de inicio de sesión:

- Si cierras el selector de cuenta de Windows (o Windows no puede dar el token), lo avisa y pregunta otra vez sin esta opción.
- Si StorageWeb no deja entrar a esa cuenta, enseña el motivo que da el servidor (por ejemplo, que no está en los grupos permitidos) y ofrece **Entrar con otra cuenta de Windows**, que vuelve a enseñar el selector.

!!! note "Lo tiene que activar el administrador"
    La opción solo aparece si el administrador la ha encendido en StorageWeb (*Entrar desde VS Code con la cuenta de Windows*, en la tarjeta de Entra ID: ver [Entra ID](../administracion/personas/entra-id.md#entrar-desde-vs-code-con-la-cuenta-de-windows)) y con un servidor que lo admite; si no, la extensión solo ofrece el navegador y el token. Solo va en VS Code de escritorio, no en VS Code en el navegador (vscode.dev); sin el agente de cuentas de Windows (versiones antiguas de VS Code, otro sistema), VS Code abre el inicio de sesión de Microsoft en el navegador. VS Code usa su propia aplicación de Microsoft, que StorageWeb tiene autorizada: no hay que consentir nada.

Puedes añadir varios: servidores distintos, o el mismo con otra cuenta. Con clic derecho sobre un servidor: *Editar servidor…* (el nombre que se ve o la dirección), *Cambiar el token…*, *Abrir en el navegador* y *Quitar servidor* (borra su token de este equipo; en el servidor no se borra nada). Si el servidor rechaza el token (lo revocaste o caducó), el panel lo dice y ofrece ponerlo otra vez.

### Trabajar con los archivos del servidor

- **Abrir:** clic en un archivo. Se abre en VS Code directamente desde el servidor y, al guardar (`Ctrl+S`), se guarda en el servidor.
- **Clic derecho sobre una carpeta:** *Nueva carpeta…*, *Subir archivos…*, *Subir carpeta…*, *Descargar…* (la carpeta entera), *Renombrar…*, *Eliminar*, *Abrir en el navegador*, *Sincronizar con una carpeta local…* y *Añadir al espacio de trabajo*. Subir y crear carpetas también están como botones al pasar el ratón.
- **Clic derecho sobre un archivo:** *Abrir*, *Descargar…*, *Renombrar…*, *Eliminar* y *Abrir en el navegador*.
- **Añadir al espacio de trabajo:** la carpeta del servidor aparece en el *Explorador* de VS Code junto a las tuyas, con lo habitual: abrir, guardar, crear, renombrar, arrastrar para copiar… Los archivos no se copian a tu equipo: cada operación va al servidor.

Al guardar **no se pisan cambios ajenos**: si el archivo cambió en el servidor desde que lo abriste, VS Code avisa y te deja comparar o sobrescribir; y si cambia justo mientras se guarda, el servidor rechaza la escritura (`If-Match`) y te pide que lo vuelvas a abrir. Borrar en el servidor manda lo borrado a la **papelera** de esa carpeta (si la tiene; si no, se elimina para siempre): la extensión pregunta antes. **Ojo con *Reemplazar*:** pegar o mover una carpeta encima de otra con el mismo nombre **sustituye la carpeta entera** (lo que solo estaba en la de destino se va con ella, a la papelera de forma predeterminada); ver [la unidad de red](unidad-de-red.md#que-se-puede-hacer).

**Lo que cambien otros en el servidor llega solo** a lo que tienes abierto: cada 30 segundos (`storageweb.refreshSeconds`, solo con la ventana de VS Code activa y enseguida al volver a ella) la extensión comprueba los archivos abiertos y las carpetas desplegadas en el *Explorador* (una consulta por cada uno). Si un archivo abierto cambió y no tienes cambios sin guardar, el editor lo recarga; si los tienes, VS Code te avisa al guardar. Las carpetas del *Explorador* muestran lo que se haya creado o borrado. En el panel *Servidores*, pulsa *Recargar* (el botón de la sección o el de cada carpeta).

## Sincronizar una carpeta

Hay tres formas:

- **Desde la web:** en el explorador, el botón `<>` de la barra (*Sincronizar esta carpeta con VS Code*) abre VS Code con esa carpeta del servidor: si el servidor aún no está añadido, lo añade (y pide entrar), y luego eliges la carpeta de tu equipo, como en la siguiente. Hace falta la extensión 0.8.17 o posterior.
- **Desde el panel:** clic derecho sobre una carpeta del servidor → **Sincronizar con una carpeta local…** y elige la carpeta de tu equipo. Si no está abierta en VS Code, la extensión ofrece abrirla (aquí, en otra ventana o añadiéndola al espacio de trabajo) y la vincula al abrirse.
- **Con la carpeta ya abierta:** en la sección *Sincronización*, el botón de enlace, o `Ctrl+Shift+P` → **StorageWeb: Sincronizar una carpeta de esta ventana…**. Eliges el servidor (o añades uno; si no tiene token en este equipo, pregunta cómo entrar) y navegas hasta la carpeta del servidor (o creas una con *Nueva carpeta aquí…*).

La primera sincronización junta las dos carpetas: sube lo que solo está en tu equipo, descarga lo que solo está en el servidor y, si un archivo está en los dos, compara el contenido. Si es igual, no hace nada; si no, guarda las dos versiones (ver *Conflictos*). Si van a salir más de `storageweb.confirmConflictsOver` (3) conflictos, pregunta antes qué versión manda. No borra nada.

El icono de la nube de la barra de estado resume el estado de todas (sincronizado, sincronizando o error). Al pulsarlo aparecen *Sincronizar ahora*, *Abrir en el navegador*, *Ver el registro* y *Desvincular*.

### Cambiar con qué sincroniza

Clic derecho en la carpeta, en la sección *Sincronización*, o desde `Ctrl+Shift+P`:

| Qué quieres cambiar | Orden |
|---|---|
| **La carpeta**, en el mismo servidor: otra compartida u otra subcarpeta | **Cambiar la carpeta del servidor…** |
| **El servidor** | **Cambiar la conexión de una carpeta…**: después eliges su carpeta allí |
| **La cuenta**, en el mismo servidor | **Cambiar la conexión de una carpeta…**: la carpeta sigue siendo la misma si esa cuenta tiene acceso; si no, o si es la carpeta personal, eliges otra |

Antes de cambiar te enseña la carpeta de ahora y la nueva. Si cancelas en cualquier paso, todo queda como estaba. Al cambiar, se olvida lo que se recordaba de la carpeta anterior y la siguiente es una primera sincronización: **no borra nada**.

## Cómo sincroniza

```mermaid
flowchart TD
    A["Cada archivo: tu equipo y el servidor,<br/>comparados con la última sincronización"] --> B{"¿Qué ha cambiado?"}
    B -- Nada --> N[No hace nada]
    B -- "Solo en tu equipo" --> S["Lo sube, diciendo qué versión conocía<br/>(If-Match)"]
    B -- "Solo en el servidor" --> D[Lo descarga]
    B -- "Borrado en un lado" --> X["Lo borra en el otro<br/>(en tu equipo, a la papelera)"]
    B -- "En los dos" --> C["Conflicto: uno se queda el nombre (el más reciente, de forma predeterminada)<br/>y el otro pasa a «nombre (conflicto …)»"]
    S --> R{"¿Lo cambió alguien<br/>entre medias?"}
    R -- No --> OK[Subido]
    R -- "Sí: el servidor la rechaza" --> C
```

- **Al guardar**, crear, renombrar o borrar un archivo, sube o borra solo ese archivo (a los 1,5 s, juntando los cambios seguidos).
- **Cada minuto** (`storageweb.pollSeconds`), una sincronización completa trae lo que cambió en el servidor.
- **Nunca pisa cambios ajenos.** Cada subida dice qué versión del archivo conocía (`If-Match`): si alguien lo cambió en el servidor entre medias, StorageWeb la rechaza y la extensión lo trata como conflicto.
- **Conflictos:** si un archivo cambió aquí y en el servidor, una versión se queda con el nombre original y la otra pasa a `nombre (conflicto AAAA-MM-DD HHMM).ext`. Cuál se queda el nombre lo dice `storageweb.conflictWinner`: **la más reciente** por fecha (predeterminada; a igualdad, la del servidor), **la de este equipo** o **la del servidor**; se puede poner distinto en cada carpeta (ajustes de la carpeta). La copia también se sube, salvo con `storageweb.uploadConflictCopies` apagado: entonces se queda solo en tu equipo (ni se sube ni se borra en el servidor). Un aviso ofrece **Comparar** las dos con la vista de diferencias de VS Code. Nunca se pierde nada. Ver [Conflictos](#conflictos).
- **Borrados:** lo que se borra en tu equipo porque se borró en el servidor va a la **papelera**. Si una sincronización fuera a borrar más de `storageweb.confirmDeletesOver` archivos de golpe (por ejemplo, porque se vació una carpeta por error), pregunta antes, diciendo cuántos se borraron en este equipo y cuántos en el servidor, con algunos nombres. **Eliminarlos** los quita también en el otro sitio; **No eliminar** los recupera (vuelve a descargar los borrados en tu equipo y a subir los borrados en el servidor); **Cancelar** no hace nada: quedan en espera y las sincronizaciones automáticas no vuelven a preguntar por ellos hasta que pulses *Sincronizar ahora*.
- **Sin cuota:** si el servidor rechaza una subida porque no cabe en la cuota de la carpeta, la extensión para (el resto fallaría igual) y lo avisa con el motivo. Libera espacio o pide más cuota y sincroniza de nuevo.
- **Sin acumular:** si una sincronización completa tarda mucho (la primera de una carpeta grande), la siguiente espera al menos el triple de lo que tardó, y nunca se ponen varias en cola. Una pasada larga guarda lo hecho por el camino: si se corta, la siguiente sigue donde iba.
- **Protección contra bucles:** antes de la primera sincronización, la extensión deja un archivo de prueba en la carpeta del servidor y mira si aparece en tu carpeta. Si aparece, tu carpeta contiene el sitio donde el servidor guarda esos archivos (por ejemplo, un StorageWeb de pruebas que guarda sus datos dentro del proyecto que sincronizas): cada subida volvería a aparecer dentro, sin fin. No sincroniza nada y ofrece **excluir esa carpeta** o desvincular.

## Conflictos

- **Muchos de golpe:** si una sincronización fuera a crear más de `storageweb.confirmConflictsOver` (3) conflictos —lo típico de una primera sincronización o de un estado perdido—, pregunta antes, con algunos nombres, qué versión se queda el nombre en todos: **las de este equipo**, **las del servidor** o **la más reciente de cada uno**. **Cancelar** no toca ninguno: quedan en espera y las sincronizaciones automáticas no vuelven a preguntar hasta que pulses *Sincronizar ahora*. Lo que está en los dos sitios se compara antes de preguntar (solo lee): lo que es igual no cuenta.
- **Resolverlos:** en el panel *Sincronización*, clic derecho sobre la carpeta → **Resolver conflictos…** (o `Ctrl+Shift+P` → *StorageWeb: Resolver conflictos…*) lista las copias de conflicto de la carpeta. De cada una: **Comparar** con el archivo actual, **quedarte con la copia** (sustituye al actual), **quedarte con el actual** (borra la copia, a la papelera) o **quedarte con las dos**. Lo que cambies así se sincroniza como cualquier otro cambio.
- **Antes de hacer nada:** clic derecho sobre la carpeta → **¿Qué haría ahora? (vista previa)** dice lo que haría una sincronización completa en este momento (qué subiría, bajaría, borraría aquí o en el servidor, y qué está en los dos sitios y habría que comparar), sin tocar nada.

### El mismo servidor en otra dirección

La extensión recuerda, por carpeta, cómo estaba cada archivo en la última sincronización: así sabe qué cambió en cada lado. Lo recuerda junto con el **identificador del servidor** (cada StorageWeb tiene uno, ajuste [`server.id`](../referencia/configuracion.md); va en cada respuesta de la unidad de red, cabecera `X-StorageWeb-Server`), no con su dirección: si cambias la dirección o el puerto del servidor (*Editar servidor*), sigue donde lo dejó.

- **Mismo identificador:** sigue donde lo dejó y lo apunta en el registro.
- **Otro identificador** (es otro servidor, o se reinstaló sin conservar la base de datos) o un servidor antiguo que no lo dice y la dirección cambió: pregunta antes de tocar nada. **Sí, el mismo servidor** sigue donde lo dejó; **Empezar de cero** compara todo otra vez (lo igual se deja, y si varios archivos son distintos pregunta qué versión manda; no borra nada); **Cancelar** deja la carpeta en pausa.

### Empezar de cero

Clic derecho sobre la carpeta → **Empezar de cero la sincronización** olvida lo que se recordaba de la última sincronización y vuelve a comparar todo, como la primera vez: lo que es igual se deja como está y, si varios archivos son distintos, pregunta qué versión manda. No borra nada. Sirve si sospechas que lo recordado no cuadra con la realidad.

## Qué no se sincroniza

- **Siempre:** `.git`, `.svn`, `.hg`, `node_modules`, `.venv`, `venv`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.tox`, `*.pyc`, los temporales de Office y del sistema, y `.vscode/settings.json` (donde está la vinculación).
- **Lo que ignora el `.gitignore`** de la raíz de la carpeta (ajuste `storageweb.useGitignore`, encendido de forma predeterminada).
- **Lo que pongas en `.storagewebignore`**, en la raíz de la carpeta, con el formato de `.gitignore`:
  ```gitignore
  # Comentario
  /.dev/          # esa carpeta, solo en la raíz
  dist/           # cualquier carpeta «dist»
  *.log           # por extensión, en cualquier sitio
  docs/borradores/*.bak
  ```
  Este archivo **también se sincroniza**, así que vale para todos los equipos que usen la carpeta. Las líneas con `!` (excepciones) no se admiten: se ignoran y se avisa en el registro.
- **Lo que pongas en `storageweb.exclude`** (ajustes de VS Code), solo en este equipo: por ejemplo `["dist/**", "**/*.log"]`.
- **Lo que el administrador oculta en el servidor** (`storage.hidden_patterns`, ver [Ocultos para todos](../administracion/sistema/archivos.md#ocultos)): si tienes un archivo así en tu carpeta, el servidor no lo acepta. La extensión lo apunta, **no lo sube ni lo borra de tu equipo**, y lo vuelve a probar una vez al día (por si deja de estar oculto). El registro dice cuántos hay.

Lo más rápido: en el *Explorador*, clic derecho sobre un archivo o carpeta → **No sincronizar**. Lo añade al `.storagewebignore` (creándolo si no existe). En el panel *Sincronización*, clic derecho → **Editar exclusiones (.storagewebignore)** lo abre. Al guardarlo, la sincronización vuelve a empezar con las exclusiones nuevas. Lo que ya estaba en el servidor **se queda allí**: excluir no borra nada, ni aquí ni allí.

## Pausar

En el panel *Sincronización*, el botón de pausa de cada carpeta (o el de arriba, para todas), o el icono de la barra de estado → **Pausar la sincronización**. Para en el acto la pasada que esté en marcha, deja de vigilar tus cambios y de consultar el servidor. La pausa se mantiene aunque cierres o recargues VS Code, hasta que pulses **Reanudar** (o *Sincronizar ahora* sobre esa carpeta). Al reanudar se hace una sincronización completa con lo que haya cambiado en los dos lados mientras tanto.

Antes de esa sincronización, si va a borrar archivos, crear conflictos o hacer muchos cambios, dice lo que va a hacer y cuánto tiempo llevaba en pausa (ajuste `storageweb.previewOnResume`: solo en esos casos, siempre o nunca). Los archivos que están en los dos sitios sin registro de la última sincronización (la primera vez, o tras una versión nueva que no lee el de antes) no son conflictos: lo dice aparte, y primero se comparan. **Reanudar** sigue; **Ver la lista** enseña los archivos de cada tipo; **Cancelar** la deja en pausa.

## Cuando el servidor no deja hacer algo

StorageWeb dice a la extensión por qué deniega algo (cabecera `X-StorageWeb-Reason`), y la extensión lo explica en vez de dar un error genérico. Cada aviso sale **una vez**, no en cada vuelta: se repite solo si cambia, al reanudar o al pulsar *Sincronizar ahora*. El estado de la carpeta (panel *Sincronización* y barra de estado) lo sigue diciendo mientras dure.

| Qué pasa | Qué hace la extensión |
|---|---|
| Tu cuenta está **desactivada** | Para la sincronización y avisa: «Tu cuenta de StorageWeb está desactivada: pregunta a un administrador». |
| El **token ha caducado** o se revocó | Para y ofrece **Iniciar sesión otra vez** (con la cuenta de Windows si el servidor lo admite; si no, en el navegador) o **Cambiar el token…**. |
| El servidor ya no admite tokens, o la cuenta tiene verificación en dos pasos y se usó la contraseña | Para y lo explica. |
| **Demasiados intentos fallidos** | Espera 5 minutos y lo vuelve a intentar sola. |
| La **IP de tu equipo está bloqueada** | Para y avisa: lo tiene que desbloquear un administrador. |
| El servidor está **en mantenimiento** (restaurando una copia) | Sin avisos: el estado lo dice y lo vuelve a intentar en la siguiente vuelta. |
| La **carpeta del servidor ya no existe o ya no tienes acceso** | La sincronización de esa carpeta queda **en pausa** y **no se borra nada** en tu equipo. El aviso ofrece *Sincronizar ahora* (cuando vuelvas a tener acceso), *Elegir otra carpeta…* y *Desvincular*. El servidor no distingue los dos casos a propósito. |
| La carpeta es **de solo lectura** para ti, el **token es de solo lectura** o tu **rol no deja subir** | Avisa de que los cambios no se pueden subir y por qué. No intenta el resto de subidas de esa vuelta, pero lo que cambie en el servidor sigue llegando. Lo que modificaste y no se pudo subir **se queda en tu equipo** (en un conflicto, tu versión queda como copia solo aquí). Lo que **borraste** en tu equipo **se vuelve a descargar** del servidor (el aviso lo dice): no queda como borrado pendiente que se haría solo si más adelante te dieran permiso. |
| Un archivo **supera el tamaño máximo** del servidor | Avisa con los nombres, sube lo demás y no lo vuelve a intentar hasta que el archivo cambie. |
| Una **descarga se corta a medias** (p. ej. al desactivar la cuenta o quitar el acceso mientras tanto) | Se trata como un fallo de red: nunca se guarda un archivo incompleto. |

Con los archivos del servidor abiertos directamente (`storageweb://`), al abrir o guardar sale el mismo motivo («No permitido: la carpeta es de solo lectura para ti», «El token de API ha caducado…»). Si el servidor rechaza las credenciales, la cuenta o la IP, la extensión deja de comprobar si esos archivos cambian (seguir preguntando solo sumaría intentos fallidos) y lo avisa una vez; vuelve a comprobarlos al cambiar el token o en cuanto algo funciona otra vez.

## El registro: buscar un problema

La extensión apunta lo que hace en el registro **StorageWeb** del panel *Salida* (*Ver el registro*: en el panel *Sincronización*, con clic derecho sobre una carpeta o en el menú de la barra de estado). Cuánto apunta lo dice el ajuste `storageweb.logLevel`; cambiarlo se aplica al momento, sin recargar. Cada línea lleva la hora y su nivel (`[12:03:41] [debug] …`).

| Nivel | Qué apunta |
|---|---|
| `error` | Lo que falló, con el código HTTP y el motivo del servidor (`[HTTP 403 read_only home/proyecto/a.txt]`) |
| `warn` | También lo que no se pudo hacer: sin permiso, demasiado grande, oculto en el servidor… |
| `info` (predeterminado) | También cada archivo subido (`↑`), descargado (`↓`) o borrado (`✕`), cada conflicto (`⚠`) y cuánto tardó cada pasada de más de 10 s |
| `debug` | También cómo va cada pasada: las versiones (extensión, VS Code, sistema), con qué se vincula cada carpeta y sus ajustes, por qué empieza cada pasada (al arrancar, la vuelta periódica, a mano), lo que tardó leer esta carpeta y el servidor y con cuántos archivos, el plan (cuántas subidas, descargas, borrados, conflictos), el resumen al acabar, cada cambio que ve en la carpeta y, en un error, dónde saltó |
| `trace` | También cada petición al servidor: método, dirección, respuesta, lo que tardó, lo enviado y recibido, sus condiciones (`If-Match`…), el `ETag` y el motivo de un rechazo |

**En un archivo** (opcional): con `storageweb.logFile` (p. ej. `~/storageweb.log`), las mismas líneas y el mismo nivel se escriben también en ese archivo, con la fecha entera, para seguirlo fuera de VS Code o adjuntarlo. Se escribe por tandas (no frena la sincronización ni con `trace`) y, al pasar de 10 MB, pasa a `<nombre>.1` (sustituye al anterior) y se empieza otro: nunca ocupa más de unos 20 MB. Si no se puede escribir, el registro lo dice una vez.

**Cuando algo falla**, pon `storageweb.logLevel` en `trace`, repite lo que fallaba (*Sincronizar ahora*) y copia el registro (o el archivo). **El token nunca aparece**: ni en la traza de las peticiones ni en los ajustes que se apuntan. Después, vuelve a `info`: `trace` escribe una línea por cada petición.

## Ajustes

| Ajuste | Predeterminado | |
|---|---|---|
| `storageweb.connectionId`, `storageweb.serverId`, `storageweb.rootKey`, `storageweb.remotePath` | | El vínculo de la carpeta: su conexión, el identificador de su servidor, el de la carpeta del servidor y la ruta de dentro. Los pone *Sincronizar*, en los ajustes de la carpeta (`.vscode/settings.json`); más abajo, cómo funcionan |
| `storageweb.autoSync` | `true` | Subir al guardar, crear, renombrar o borrar |
| `storageweb.pollSeconds` | `60` | Segundos entre sincronizaciones completas (mínimo 15) |
| `storageweb.refreshSeconds` | `30` | Segundos entre comprobaciones de los archivos del servidor abiertos (`storageweb://`); `0` = nunca, mínimo 5 |
| `storageweb.exclude` | `[]` | Más patrones que no se sincronizan, solo en este equipo |
| `storageweb.useGitignore` | `true` | No sincronizar lo que ignora el `.gitignore` de la raíz de la carpeta |
| `storageweb.confirmDeletesOver` | `10` | Preguntar antes de borrar más de estos archivos de una vez |
| `storageweb.conflictWinner` | `newest` | En un conflicto, qué versión se queda el nombre: `newest` (la más reciente), `local` (la de este equipo) o `server` (la del servidor) |
| `storageweb.confirmConflictsOver` | `3` | Preguntar qué versión manda cuando una sincronización fuera a crear más conflictos que estos |
| `storageweb.uploadConflictCopies` | `true` | Subir las copias de conflicto; apagado, se quedan solo en este equipo |
| `storageweb.previewOnResume` | `risky` | Al reanudar, decir antes lo que va a hacer: `risky` (si borra, crea conflictos o hace muchos cambios), `always` o `never` |
| `storageweb.logLevel` | `info` | Cuánto apunta el registro: `error`, `warn`, `info`, `debug` o `trace` (ver [El registro](#el-registro-buscar-un-problema)) |
| `storageweb.logFile` | *(vacío)* | Opcional: escribir el registro también en este archivo (`~` = tu carpeta personal); vacío, solo el panel *Salida* |

La **lista de servidores** (cada una, una **conexión**: dirección, usuario y, en cuanto el servidor contesta, su identificador y el de tu cuenta) se guarda en tu perfil de VS Code de este equipo (en los datos de la extensión, no en los ajustes), y vale para todas las carpetas. El **token** de cada conexión va en el almacén de secretos de VS Code (el del sistema operativo), nunca en los ajustes ni en el proyecto. *Quitar servidor* o *StorageWeb: Olvidar el token* lo quitan de este equipo; para anularlo del todo, revócalo en *Mi perfil*.

Cada carpeta sincronizada guarda en su `.vscode/settings.json` solo su **vínculo**, sin dirección, usuario ni token:

```json
"storageweb.connectionId": "3f2a9c41b7d0",
"storageweb.serverId": "7c539533706085b38b88183962a03606",
"storageweb.rootKey": "3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19",
"storageweb.remotePath": "Codigo"
```

- `connectionId` es el identificador de la conexión en **este** equipo: con varias cuentas del mismo servidor, dice cuál. Si cambias la dirección de la conexión (*Cambiar la dirección*), sus carpetas siguen igual.
- `serverId` es el identificador del servidor de StorageWeb (el mismo aunque cambie su dirección). Si la conexión no está (la carpeta viene de otro equipo, o la quitaste y la volviste a añadir), se usa la de ese servidor; si hay varias, te pregunta cuál y lo guarda. Si su conexión lleva ahora a otro servidor, o tu usuario es ahora otra cuenta, no sincroniza y lo dice.
- `rootKey` es la carpeta del servidor: `home` (tu carpeta personal) o el identificador (`uid`) de una compartida, que **no cambia aunque el administrador le cambie el nombre o la dirección**: sigue sincronizando sin preguntarte nada. El panel y los avisos enseñan siempre su dirección de ahora.
- `remotePath` es la ruta de dentro; si no está, se sincroniza la carpeta entera. Las subcarpetas no tienen identificador: si alguien renombra o mueve `Codigo` en el servidor, la sincronización queda en pausa y eliges la nueva.
- Si falta el servidor, o no tienes ninguna conexión suya, la carpeta aparece **sin conexión** en *Sincronización*: al pulsarla (o con *StorageWeb: Cambiar la conexión de una carpeta…*) eliges una de tus conexiones o añades el servidor.
- Si le falta la carpeta del servidor, aparece **sin carpeta elegida**: al pulsarla, la eliges.
- **Información de la conexión** (clic derecho en un servidor de *Servidores*) enseña todo eso de una conexión: sus identificadores, si hay token en el equipo (nunca su valor), si entra con la cuenta de Windows, qué carpetas de la ventana la usan y lo que fija el servidor. Al elegir una línea se copia su valor.

## Directivas de la organización

Un administrador puede fijar la extensión en todos los equipos de la organización: qué servidores aparecen ya puestos, cuáles se permiten, cómo se entra y cualquiera de los ajustes de arriba (salvo la vinculación de cada carpeta). Lo que fija una directiva **manda sobre el ajuste de la persona**, que no puede cambiarlo desde VS Code (si lo intenta, la extensión le dice que no se usa); las listas, como las exclusiones, **se suman**: primero las de la organización y luego las suyas. La lista completa, con qué se escribe en cada una, está en la [referencia de directivas](../referencia/vscode-directivas.md).

**Windows (directiva de grupo o Intune):**

1. Copia `clients/vscode/policies/storageweb.admx` a `C:\Windows\PolicyDefinitions` (o al almacén central del dominio, `\\<dominio>\SYSVOL\<dominio>\Policies\PolicyDefinitions`) y cada `storageweb.adml` a la carpeta de su idioma (`es-ES`, `en-US`). En Intune: *Dispositivos → Configuración → Importar ADMX* (antes, `storageweb.admx` con su `.adml`).
2. En el editor de directivas aparecen en *Plantillas administrativas → StorageWeb → Extensión de Visual Studio Code*, tanto en *Configuración del equipo* como en *Configuración de usuario*; si una está en las dos, manda la del equipo.
3. La extensión las lee del registro (`HKLM` y `HKCU\Software\Policies\StorageWeb\VSCode`) al arrancar, al volver a la ventana (como mucho una vez por minuto) y cada 10 minutos, y aplica lo que cambie sin reiniciar VS Code.

**macOS y Linux:** un archivo JSON con los mismos nombres, por ejemplo en `/etc/storageweb/vscode-policy.json`:

```json
{
  "Servers": ["https://archivos.empresa.es  Archivos de la empresa"],
  "AllowedServers": ["*.empresa.es"],
  "AllowInsecureServers": false,
  "SignInToken": false,
  "LogLevel": "debug"
}
```

**Cómo se nota en VS Code:**

- Los servidores de `Servers` que la persona aún no tiene se añaden **solos** si puede entrar con su cuenta de Windows sin que se le pregunte nada (el servidor lo admite y VS Code ya tiene la sesión de Microsoft); si no, aparecen en el panel *Servidores* con *iniciar sesión*: un clic y entra, sin escribir la dirección.
- Con `Servers` o `AllowedServers`, lo que un servidor pida sobre otros servidores (*solo este servidor*) no cuenta: manda la directiva.
- Con `AllowedServers`, *Añadir servidor* no acepta otros (lo dice mientras se escribe), los que ya tenía aparecen **bloqueados** y las carpetas vinculadas a ellos no se sincronizan (en el panel *Sincronización*, «tu organización no permite este servidor»). Así unos ajustes que lleguen con un proyecto (`.vscode/settings.json`) no pueden mandar los archivos a otro servidor.
- `SignInWindows`, `SignInBrowser` y `SignInToken` deshabilitadas quitan esa forma de entrar de las que se ofrecen.
- *StorageWeb: Ver las directivas de la organización* (también en el menú `…` del panel *Servidores*) las vuelve a leer y enseña cuáles se aplican, de dónde vienen y las que se ignoraron por no valer; el registro lo apunta igual.

**Lo que propone y obliga el servidor:** el administrador de StorageWeb también puede, en [*Seguridad → VS Code*](../administracion/seguridad/vscode.md), **proponer** los ajustes de cada carpeta (cada cuánto, qué no se sincroniza, los conflictos…) —son tus valores predeterminados: si pones el tuyo, vale el tuyo— u **obligarlos** —vale el suyo, pongas lo que pongas—, para las carpetas que sincronizan con su servidor, a todo el mundo o por grupos. De más a menos manda la directiva de la organización, lo que obliga el servidor, lo que pones tú, lo que propone el servidor y lo predeterminado; las exclusiones obligadas se suman a las tuyas. La extensión los pide al arrancar cada carpeta y cada 10 minutos (sin red, valen los de la última vez) y *Ver las directivas de la organización* también los enseña. Un servidor nunca fija lo que es de todo VS Code (el registro). Lo único que puede decir sobre otros servidores es que se le use **solo** (o solo con los que permite, por su identificador), si la organización no dice qué servidores se usan: entonces no se deja añadir junto a otros y, si llega junto a ellos de otra forma, queda desactivado hasta que se quede solo; si dos lo piden, los dos.

Las plantillas y la [referencia](../referencia/vscode-directivas.md) se generan del `package.json` de la extensión (`node clients/vscode/tools/policy-templates.js`): un ajuste nuevo es una directiva nueva, sin tocarlas a mano.

## Seguridad

- Usa la unidad de red de StorageWeb (`/dav/`) con los mismos permisos que la web. Con un token de solo lectura, los cambios no se suben.
- Solo funciona en espacios de trabajo de confianza (VS Code pregunta al abrir una carpeta desconocida).
- Lo que se sube y se descarga queda en la [auditoría](../referencia/auditoria.md) con `via=vscode` en el detalle.

## Limitaciones

- Las carpetas vacías no se sincronizan, solo los archivos.
- Abrir archivos del servidor sin sincronizar necesita conexión: sin red no se abren ni se guardan. La búsqueda de VS Code (`Ctrl+Shift+F`) no busca dentro de las carpetas del servidor añadidas al espacio de trabajo.
- El panel no se entera solo de los cambios que hacen otros: *Recargar*.
- Cada archivo, como mucho `server.max_request_mb` del servidor.
- La sincronización completa mira toda la carpeta, en una sola consulta al servidor. Si está en una ubicación remota (SFTP, S3…) o tiene más de 50.000 archivos y carpetas, hace una por cada subcarpeta y tarda más. Con muchos miles de archivos, excluye lo que no haga falta o sube `storageweb.pollSeconds`. No sincronices carpetas enteras de dependencias o compilados.
- Entrar con la cuenta de Windows necesita un equipo unido a Entra ID, VS Code de escritorio y que el administrador lo active; si no, *Iniciar sesión en el navegador* también usa el inicio de sesión de Microsoft.

## Para desarrolladores

```bash
node --test clients/vscode/test/*.test.js      # tests de la extensión (Node 18 o posterior)
python tools/build_vsix.py --install # empaqueta e instala en este VS Code (luego, recargar la ventana)
```

La lógica está en módulos sin VS Code que se prueban con Node:

| Módulo | |
|---|---|
| `src/sync.js` | Motor de sincronización: tres vías, conflictos, comprobación de bucle, cancelar, rutas ocultas en el servidor |
| `src/dav.js` | Cliente WebDAV (el motivo de `X-StorageWeb-Reason` en `DavError.code`; descargas cortadas = error de red) |
| `src/messages.js` | Qué decir según el motivo que da el servidor (lo usan los avisos, los paneles y `storageweb://`) |
| `src/remote-fs.js` | Los archivos de un servidor como sistema de archivos |
| `src/connections.js` | Las conexiones (servidor, usuario, sus identificadores; tokens en el almacén de secretos) |
| `src/connect.js` | Iniciar sesión en el navegador (PKCE, [ADR 0016](../arquitectura/decisiones/0016-conectar-aplicaciones-con-el-navegador.md)) y canjear el token de Microsoft de la cuenta de Windows (`/connect/desktop`) |
| `src/glob.js`, `src/local-fs.js` | Exclusiones (`.storagewebignore`, `.gitignore`) y disco local |

`src/provider.js` y `src/views.js` los adaptan a la API de VS Code (`storageweb://` y los paneles) y `src/extension.js` añade comandos, avisos, pausa y la vigilancia de cambios.

Pruebas:
- `test/extension.test.js` carga la extensión con un `vscode` simulado (`test/vscode-mock.js`) y comprueba que cada comando del `package.json` existe.
- `test/robust.test.js` cubre los casos que salieron usándola: archivos que el servidor no lista, bucles, cancelar, exclusiones y archivos ocultos.
- `tests/integration/api/test_vscode_extension.py` arranca un StorageWeb de verdad (con `storage.hidden_patterns`) y ejecuta todo contra él, sin omitir nada:
  - **dos equipos** sincronizando la misma carpeta;
  - los paneles y `storageweb://`;
  - el bucle;
  - iniciar sesión en el navegador, con un «navegador» de prueba (`test/browser.js`).
- Se omite si no hay Node.

Cada cambio que quieras instalar necesita **subir la versión** en `package.json`: VS Code no recarga un `.vsix` reinstalado con la misma versión. No se usa npm: si alguna vez hiciera falta una dependencia, con pnpm.
