# Cambios

## 0.8.20

- **La sincronización completa tarda mucho menos:** pide la carpeta del servidor entera de una vez, en vez de una consulta por cada subcarpeta, y si nada ha cambiado el servidor solo contesta eso. Lo que guardas mientras dura, que espera a que acabe, sube antes. Con una carpeta en una ubicación remota (SFTP, S3…) o con más de 50.000 archivos y carpetas, sigue yendo carpeta a carpeta. Necesita un servidor igual de reciente.

## 0.8.19

- Si un administrador deja en pausa el token de este equipo, la extensión lo dice y para la sincronización, en vez de pedir otro token. Cuando lo active, vuelve a funcionar con el mismo.

## 0.8.18

- **La extensión tiene su logo** en la lista de extensiones de VS Code: el mismo de la web.
- **Orden nueva: *Acerca de StorageWeb…*.** Dice la versión de la extensión, la de VS Code y el sistema, y las copia. Está al hacer clic derecho en un servidor o en una carpeta, en el menú `⋯` de cada sección del panel y en el de la barra de estado.
- Al reanudar una carpeta y en la vista previa, los archivos que están en los dos sitios sin registro de la última sincronización ya no se cuentan como cambiados en los dos: se dice aparte que primero se comparan y que los iguales se quedan como están.

## 0.8.17

- **Cada carpeta se vincula por el identificador de la carpeta del servidor, no por su dirección:** si un administrador cambia el nombre o la dirección de una carpeta compartida, la sincronización sigue sin preguntar nada. Antes se paraba y, si otra carpeta tomaba la dirección de antes, se sincronizaba con ella. El `.vscode/settings.json` guarda `storageweb.rootKey` (`home` o el `uid` de la carpeta) y `storageweb.remotePath` (la ruta de dentro) en vez de `storageweb.remoteFolder`.
- **Orden nueva: *Cambiar la carpeta del servidor…*.** Sincroniza la carpeta con otra compartida o con otra subcarpeta del mismo servidor. Está en el menú de cada carpeta y en el aviso de que la del servidor ya no existe o no tienes acceso.
- *Cambiar la conexión de una carpeta…* a otro servidor pide también su carpeta allí; antes se quedaba con el nombre de la anterior. Con otra cuenta del mismo servidor, la conserva si tiene acceso.
- Al cambiar de carpeta se olvida lo que se recordaba de la anterior: volver a una de antes ya no puede borrar archivos.
- **Hay que elegir otra vez la carpeta del servidor de las que ya estaban vinculadas:** aparecen como *sin carpeta elegida* y al pulsarlas se elige. No se borra nada; la primera sincronización compara todos los archivos. Necesita un servidor igual de reciente.

## 0.8.16

- Al entrar con la cuenta de Windows, el servidor dice de qué tenant es como `tenant_id` (antes `tenant`): esta versión necesita un servidor igual de reciente, y un servidor así, esta versión.

## 0.8.15

- Los textos dicen lo mismo que la web: una función está **encendida o apagada**, y volver a pedir los archivos de un servidor es **Recargar** (antes, «Actualizar»).

## 0.8.14

- **Cada cosa se llama por lo que es.** Necesita un servidor igual de reciente, y un servidor así, esta versión. Lo que ya estaba guardado no se lee: hay que **añadir otra vez los servidores y vincular las carpetas** (no se borra ningún archivo: la primera sincronización lo compara todo).
  - El vínculo de una carpeta (`.vscode/settings.json`) es `storageweb.connectionId`, `storageweb.serverId` y `storageweb.remoteFolder` (antes `storageweb.connection` y `storageweb.server`).
  - La orden *Olvidar el token* es `storageweb.forgetToken` (antes `storageweb.signOut`): solo importa si le pusiste un atajo de teclado.
  - Lo que manda el servidor llega como `proposed` y `required`, y los servidores con que deja usarse, como `allowed_ids`.
  - Los enlaces de la web llevan `server_url` y `remote_folder` (antes `server` y `folder`).
- `storageweb.remoteFolder` explica que lleva la **dirección** de una carpeta compartida, no su nombre.

## 0.8.13

- El aviso de lo que oculta el servidor nombra el ajuste como se llama ahora, `storage.hidden_patterns` (antes `storage.hidden`).

## 0.8.12

- Los botones, las preguntas y los resultados dicen siempre **Eliminar**, como en la web (antes, «Borrar»).

## 0.8.11

- Los ajustes que obliga el servidor llegan como `required` (antes `locked`): esta versión necesita un servidor igual de reciente, y un servidor así, esta versión.

## 0.8.10

- Al entrar con el navegador o con la cuenta de Windows, el nombre del token llega del servidor como `label`: esta versión necesita un servidor igual de reciente.
- Por dentro, el código del motivo de un error del servidor (`X-StorageWeb-Reason`) se llama `reason` en todas partes, como en el servidor.

## 0.8.9

- El estado guardado de cada carpeta (`sync-*.json`, versión 3) llama `hiddenAt` a cuándo dijo el servidor que un archivo está oculto. Uno de antes no se lee: la primera sincronización lo compara todo otra vez (lo que es igual no se toca; no se borra nada).

## 0.8.8

- Si el servidor no da el token al entrar con el navegador, se dice **por qué** (por ejemplo, que la cuenta ya tiene todos los tokens que puede); antes solo salía «HTTP 409».
- Los textos que mandaban ejecutar «StorageWeb: Vincular carpeta» citan la orden por su nombre: *StorageWeb: Sincronizar una carpeta de esta ventana…*.

## 0.8.7

- Fuera lo que solo servía para pasar a la forma nueva lo de versiones anteriores: el vínculo de carpeta con la dirección en `storageweb.server` y el usuario en `storageweb.username` (el ajuste ya no existe), el token guardado con la clave «dirección|usuario» y los estados `state-*.json` (por dirección). Solo valen el vínculo con `storageweb.connection` + identificador del servidor, el token de cada conexión y el estado `sync-*.json`.

## 0.8.6

- Si un administrador cierra la unidad de red o la API un tiempo (*Seguridad → Bloqueos*, código `service_closed`), la carpeta lo dice y vuelve a intentarlo más tarde, sin avisos, como con el mantenimiento.

## 0.8.5

- **Unas credenciales que el servidor rechazó (token revocado o caducado, cuenta desactivada) no se vuelven a enviar** hasta que cambien (iniciar sesión otra vez): el panel, los archivos abiertos y las consultas periódicas seguían probándolas, y cada intento cuenta en el servidor como un fallo de la dirección de este equipo, así que acababa frenando también las conexiones que sí valen («Demasiados intentos fallidos»).

## 0.8.4

- Si no se puede reescribir el vínculo de una carpeta en sus ajustes (VS Code lo rechaza), la carpeta sigue sincronizando con el que tenía y el motivo completo queda en el panel *Salida*; antes se quedaba sin sincronizar.

## 0.8.3

- **El vínculo de cada carpeta nombra su conexión y su servidor, no la dirección:** el `.vscode/settings.json` guarda `storageweb.connection` (la conexión de este equipo: con varias cuentas del mismo servidor, cuál), `storageweb.server` (el identificador del servidor, el mismo aunque cambie su dirección) y `storageweb.remoteFolder`; la dirección, el usuario y el token son de la conexión, que vale para todas las carpetas. Cambiar la dirección de una conexión ya no toca las carpetas. Si la conexión no está en el equipo, se usa la de ese servidor (si hay varias, se pregunta); si lleva a otro servidor o su usuario es otra cuenta, no sincroniza. Una carpeta sin conexión se repara eligiendo una (*StorageWeb: Cambiar la conexión de una carpeta…*, o al pulsarla en *Sincronización*). Las carpetas vinculadas antes pasan solas a la forma nueva, y el token, a la clave de su conexión.
- **Información de la conexión** (menú de cada servidor en *Servidores*): su dirección y usuario, sus identificadores (de la conexión, del servidor y de tu cuenta), si hay token en el equipo (nunca su valor), si entra con la cuenta de Windows, las carpetas de la ventana que la usan y lo que fija el servidor; al elegir una línea se copia su valor.

## 0.8.2

- **Se presenta también en una cabecera suya** (`X-StorageWeb-Agent`), además del `User-Agent`: otras extensiones del mismo VS Code (como AI Toolkit) cambian el `User-Agent` de todo lo que se pide, y el servidor no reconocía el equipo. Con ella, el servidor marca en su auditoría lo que hace la extensión, y su historia sigue en *Seguridad → VS Code → Ahora* aunque se revoque el token.

## 0.8.1

- **Se presenta al servidor:** cada petición lleva `User-Agent: StorageWeb-Sync/<versión> (<editor> <versión>; <equipo>)`. Así el servidor reconoce los equipos con la extensión aunque se conecten con un token hecho a mano (*Equipos conectados* de *Seguridad → VS Code*).

## 0.8.0

- **Directivas de la organización:** un administrador fija la extensión en todos los equipos, en Windows con la directiva de grupo o Intune (plantillas `policies/storageweb.admx` y sus `.adml` en español e inglés; se leen de `HKLM`/`HKCU\Software\Policies\StorageWeb\VSCode`, manda la del equipo) y en macOS y Linux con un archivo JSON. Cada ajuste de la extensión (salvo la vinculación de cada carpeta) es una directiva que manda sobre el de la persona (las exclusiones se suman), más **servidores ya puestos** (aparecen en *Servidores* para iniciar sesión sin escribir la dirección), **servidores permitidos** (los demás, bloqueados: ni se añaden ni se sincronizan sus carpetas), **solo HTTPS** y **qué formas de entrar** se ofrecen. Se vuelven a leer al volver a la ventana y cada 10 minutos, y lo que cambia se aplica sin reiniciar. Comando nuevo *StorageWeb: Ver las directivas de la organización*. **Lo que propone y obliga el servidor:** cada servidor puede proponer (el valor de serie: si la persona pone el suyo, vale el suyo) u obligar los ajustes de cada carpeta (ámbito `resource`) a las carpetas que sincronizan con él (*Seguridad → VS Code* de StorageWeb, `GET /api/v1/clients/vscode/settings`, ya resuelto según los grupos de cada persona); de más a menos: la directiva, lo obligado, lo de la persona (lo que tiene puesto: `inspect()`), lo propuesto y lo de serie. Se piden al arrancar cada carpeta y cada 10 minutos y, sin red, valen los últimos recibidos. Un servidor nunca fija el registro ni decide sobre otros servidores. Los ajustes, agrupados por temas en los Ajustes de VS Code (sus categorías), y las opciones con textos cortos. **Solo este servidor:** un servidor puede pedir que se le use solo (o solo con otros, por su identificador): no se deja añadir junto a otros y, si llega de otra forma, queda desactivado hasta que se quede solo; si dos lo piden, los dos (`src/exclusive.js`); una directiva con `Servers` o `AllowedServers` manda. **Alta automática:** los servidores de `Servers` se añaden solos si se puede entrar con la cuenta de Windows sin preguntar nada. Las plantillas y su referencia se generan del `package.json` (`tools/policy-templates.js`).

## 0.7.11

- **El registro, por niveles** (ajuste `storageweb.logLevel`: `error`, `warn`, `info` —de serie—, `debug` o `trace`; se aplica al momento): cada línea con su hora y su nivel. En `debug`, para buscar un problema, las versiones, con qué se vincula cada carpeta y sus ajustes, por qué empieza cada pasada, lo que tardó cada fase y con cuántos archivos, el plan, el resumen, los cambios vistos y, en un error, dónde saltó; en `trace`, cada petición al servidor con su respuesta, lo que tardó, sus condiciones, el ETag y el motivo de un rechazo. Nunca el token. Los errores llevan el código HTTP y el motivo del servidor. Cambiar el nivel no reinicia la sincronización. Opcional, **también en un archivo** (ajuste `storageweb.logFile`): las mismas líneas con la fecha entera, escritas por tandas y que pasan a `<nombre>.1` al llegar a 10 MB.

## 0.7.10

- **Cómo va la sincronización:** en el panel *Sincronización* y en la barra de estado, en vez de «sincronizando…», lo que está haciendo (leyendo esta carpeta o el servidor, con cuántos elementos lleva; comparando, subiendo, bajando o borrando N de M), el archivo de ahora, desde hace cuánto y, en cuanto hay ritmo para calcularlo, cuánto le queda. En la barra, cuántos lleva de cuántos (120/2.000). Al acabar una pasada de más de 10 s, cuánto tardó (en la salida «StorageWeb»).

## 0.7.9

- Por dentro: el código de la extensión, repartido en un archivo por tema (entrar, el panel de servidores, una carpeta sincronizada, vincular, su estado guardado…). Nada cambia para quien la usa.

## 0.7.8

- **Archivos bloqueados por Integridad:** si un archivo cambió fuera de StorageWeb o ya no coincide con su huella, el servidor lo bloquea (423 `integrity_blocked`) hasta que un administrador lo revise; la extensión lo dice así en lugar de un error genérico.

## 0.7.6

- **Almacenamiento en mantenimiento:** si el administrador pone en mantenimiento la ubicación donde está una carpeta, el servidor contesta 503 `location_maintenance`; la sincronización lo toma por pasajero (no borra ni sube nada) y lo dice en el estado: «el almacenamiento de esta carpeta está en mantenimiento: se volverá a intentar más tarde».

## 0.7.3

- **«Abrir en VS Code» desde el Inicio de StorageWeb:** el enlace `vscode://storageweb.storageweb-sync/connect?server=<dirección>` abre el alta de servidor con la dirección ya puesta (para confirmarla: nunca se añade sola) y sigue como siempre, con el inicio de sesión en el navegador. Si el servidor ya estaba añadido, lo dice.

## 0.7.2

- **Servidores por http:** al añadir uno (o cambiar su dirección) que no sea este equipo, avisa de que el token viajaría sin cifrar y cualquiera en la red podría leerlo; solo se usa si se acepta. Mejor siempre `https://`.
- **Un servidor que devuelve rutas raras** (de otra carpeta, con `..`) ya no las mete en la carpeta local con otro nombre: se ignoran. Nunca se pudo escribir fuera de la carpeta local (lo impedía ya la comprobación de cada ruta), y una prueba con un servidor malicioso lo confirma.

## 0.7.1

- **Mover o copiar sobre sí mismo** (en el servidor `caso.txt` y `CASO.txt` son el mismo archivo si está en Windows, macOS o SMB), dentro de sí mismo o encima de la carpeta que lo contiene: el servidor lo rechaza sin tocar nada (antes, aceptando sobrescribir, se perdía el archivo o la carpeta) y la extensión dice por qué (código `same_path`). **Ojo:** *Reemplazar* una carpeta al pegar o mover la sustituye entera (no mezcla); de serie, la que había va a la papelera del servidor.

## 0.7.0

- **Entrar con la cuenta de Windows** (equipos unidos a Microsoft Entra ID), sin navegador: si el servidor lo anuncia (`GET /connect/desktop`), al añadir un servidor, en *Cambiar el token…* y en *Iniciar sesión otra vez* la primera opción es *Entrar con tu cuenta de Windows (Microsoft Entra ID)*. VS Code pide a Windows un token de Microsoft para StorageWeb (la primera vez Windows enseña su selector de cuenta; después, nada) y StorageWeb lo canjea por un token de API para el equipo. Si no sale, se dice por qué (lo que explica el servidor) y se ofrecen las otras formas, también *Entrar con otra cuenta de Windows* si la usada no vale. Solo con servidores `https://` (o el propio equipo); lo que se pide a Microsoft es siempre y solo `api://<id>/access_as_user` (un servidor no puede pedir otro permiso ni otra aplicación de VS Code) y se recuerda por servidor: si cambia, se pregunta antes.

## 0.6.0

- **Avisos claros cuando el servidor deniega algo**, con el motivo que da StorageWeb (cabecera `X-StorageWeb-Reason`): cuenta desactivada, token caducado o revocado (con *Iniciar sesión otra vez* y *Cambiar el token…*), tokens desactivados en el servidor, verificación en dos pasos, demasiados intentos fallidos (espera 5 minutos y lo vuelve a intentar sola), IP bloqueada, servidor en mantenimiento (sin aviso: lo vuelve a intentar en la próxima vuelta) y archivos demasiado grandes. Cada aviso sale una vez, no en cada vuelta. Los mismos textos en el panel *Servidores* y al abrir o guardar archivos `storageweb://`.
- **Carpeta del servidor que ya no está o a la que ya no hay acceso:** la sincronización queda en pausa sin borrar nada en el equipo, con *Sincronizar ahora* y *Desvincular*. Al subir, ya no se vuelve a crear la carpeta vinculada si ha desaparecido.
- **Carpeta o token de solo lectura, o rol sin permiso para subir:** avisa una vez de que los cambios no se pueden subir, no intenta el resto de subidas de la pasada y sigue bajando lo que cambie en el servidor. Lo modificado que no se pudo subir se queda en el equipo; lo borrado en el equipo se vuelve a bajar (y el aviso lo dice), para que no quede un borrado pendiente que se haría solo si más adelante dan permiso.
- **Archivos más grandes de lo que admite el servidor:** avisa con los nombres y no los vuelve a subir hasta que cambien.
- **Descargas cortadas a medias** (el servidor cierra la conexión, p. ej. al desactivar la cuenta): se tratan como un error de red y nunca se guarda un archivo incompleto.
- Los archivos `storageweb://` abiertos dejan de comprobarse si el servidor rechaza las credenciales o la IP (seguir preguntando solo sumaría intentos fallidos) y se avisa una vez. Subir varios archivos se para en el primer error que afectaría a todos (sin red, sin permiso…), con un solo aviso.

## 0.4.0

- **Pausar y reanudar** la sincronización de cada carpeta o de todas (panel *Sincronización* y barra de estado). Para la pasada en curso y se mantiene al recargar VS Code.
- **Exclusiones:** fichero `.storagewebignore` en la carpeta (formato de `.gitignore`, se sincroniza), se respeta el `.gitignore` (`storageweb.useGitignore`), *No sincronizar* en el menú del Explorador, y `.venv`, `venv`, `__pycache__`, `*.pyc` y las cachés de Python excluidos siempre.
- **Protección contra bucles:** si la carpeta local contiene donde el servidor guarda la carpeta remota (un StorageWeb de pruebas dentro del proyecto), no sincroniza y ofrece excluirla. Antes, cada subida aparecía otra vez dentro de la carpeta, sin fin.
- Lo que el servidor oculta para todos (`storage.hidden`) se queda solo en el equipo: ni se sube ni se borra, y se vuelve a probar una vez al día.
- Lo que el servidor tiene pero no listaba (archivos que empiezan por punto) ya no se da por borrado: se compara en vez de pedir borrarlo y fallar con 412.
- Las sincronizaciones completas ya no se acumulan (la siguiente espera el triple de lo que tardó la anterior), se guardan por el camino y se paran de verdad al desvincular o pausar.

## 0.3.0

- **Iniciar sesión en el navegador** al añadir un servidor o cambiar el token (también con Microsoft / Entra ID): la extensión recibe un token para el equipo sin copiar nada (OAuth con PKCE). Usuario y token a mano sigue disponible: la extensión pregunta cuál usar.

## 0.2.0

- **Panel propio en la barra lateral** con dos secciones: *Servidores* (varios, cada uno con su usuario y su token en el almacén de secretos) y *Sincronización* (las carpetas sincronizadas y su estado).
- Navegar por las carpetas del servidor y **abrir y guardar archivos directamente en él** (`storageweb://`, con `If-Match` al guardar); nueva carpeta, subir archivos o carpetas, descargar, renombrar, borrar y abrir en el navegador.
- **Añadir una carpeta del servidor al espacio de trabajo** (aparece en el Explorador) y **sincronizar una carpeta del servidor con una local** desde el menú contextual.
- *Vincular carpeta* pasa a *Sincronizar una carpeta de esta ventana…* y elige entre los servidores añadidos. Las carpetas vinculadas con la 0.1 aparecen solas en *Servidores*.

## 0.1.0

- Primera versión: vincular una carpeta, sincronización en los dos sentidos (al guardar y periódica), conflictos con las dos versiones, borrados a la papelera con confirmación de borrados masivos, abrir en el navegador. Inglés y español.
