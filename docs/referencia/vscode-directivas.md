<!-- Generado por clients/vscode/tools/policy-templates.js: no editar a mano -->

# Directivas de la extensión de VS Code

Lo que una organización fija en la extensión de Visual Studio Code de cada equipo (desde la versión 0.8.0). Cómo se reparten y cómo se comportan, en la [guía de la extensión](../uso/vscode.md#directivas-de-la-organizacion).

## Dónde se leen

| Sistema | Dónde |
|---|---|
| Windows | `HKEY_LOCAL_MACHINE\Software\Policies\StorageWeb\VSCode` (el equipo: manda) y `HKEY_CURRENT_USER\Software\Policies\StorageWeb\VSCode` (la persona). Plantillas: `clients/vscode/policies/` |
| macOS | `/Library/Application Support/StorageWeb/vscode-policy.json`: un objeto JSON con los nombres de abajo |
| Linux | `/etc/storageweb/vscode-policy.json`: un objeto JSON con los nombres de abajo |

Las plantillas de Windows y un ejemplo del archivo de macOS y Linux se descargan juntos desde *Seguridad → Extensión de VS Code → Conexión* (*Descargar las plantillas*). El ejemplo solo lleva `Servers` y `AllowedServers`: cada nombre que se ponga es una directiva que manda, así que se añaden solo los que se quieran fijar.

```json
{
  "Servers": [
    "https://archivos.empresa.es Archivos de la empresa"
  ],
  "AllowedServers": [
    "*.empresa.es"
  ]
}
```

## Directivas

Los nombres no distinguen mayúsculas. Un valor que no vale se ignora (y la extensión lo apunta en su registro).

| Directiva | Tema | En el registro | En el JSON | Ajuste | Qué hace |
|---|---|---|---|---|---|
| `Servers` | Servidores e inicio de sesión | `REG_MULTI_SZ`, una entrada por línea (o una lista JSON en `REG_SZ`) | una lista de textos | — | **Servidores.** Servidores que aparecen en el panel Servidores de cada persona, listos para iniciar sesión sin escribir la dirección. Uno por línea: la dirección y, si se quiere, tras un espacio, el nombre que se muestra. Por ejemplo: https://archivos.empresa.es Archivos de la empresa |
| `AllowedServers` | Servidores e inicio de sesión | `REG_MULTI_SZ`, una entrada por línea (o una lista JSON en `REG_SZ`) | una lista de textos | — | **Servidores permitidos.** Solo se pueden añadir y sincronizar estos servidores: los demás aparecen bloqueados y sus carpetas no se sincronizan. Uno por línea: una dirección (https://archivos.empresa.es, y lo que cuelga de ella) o un nombre de equipo (archivos.empresa.es, archivos.empresa.es:8443, o *.empresa.es para cualquier subdominio). Los servidores de «Servidores» siempre se permiten. Sin configurar: cualquier servidor. |
| `AllowInsecureServers` | Servidores e inicio de sesión | `REG_DWORD`: `1` sí, `0` no | `true` o `false` | — | **Permitir servidores sin HTTPS.** Deshabilitada: no se pueden usar servidores sin HTTPS (este equipo, localhost, sí). Habilitada o sin configurar: se pueden usar tras un aviso, porque el token viajaría sin cifrar. |
| `SignInWindows` | Servidores e inicio de sesión | `REG_DWORD`: `1` sí, `0` no | `true` o `false` | — | **Iniciar sesión con la cuenta de Windows.** Deshabilitada: no se ofrece iniciar sesión con la cuenta de Windows (Microsoft Entra ID). Habilitada o sin configurar: se ofrece cuando el servidor lo admite. Si las tres formas de iniciar sesión están deshabilitadas, no se aplica ninguna de las tres directivas. |
| `SignInBrowser` | Servidores e inicio de sesión | `REG_DWORD`: `1` sí, `0` no | `true` o `false` | — | **Iniciar sesión con el navegador.** Deshabilitada: no se ofrece iniciar sesión con el navegador. Habilitada o sin configurar: se ofrece. Si las tres formas de iniciar sesión están deshabilitadas, no se aplica ninguna de las tres directivas. |
| `SignInToken` | Servidores e inicio de sesión | `REG_DWORD`: `1` sí, `0` no | `true` o `false` | — | **Iniciar sesión con usuario y token de API.** Deshabilitada: no se ofrece pegar un usuario y un token de API. Habilitada o sin configurar: se ofrece. Si las tres formas de iniciar sesión están deshabilitadas, no se aplica ninguna de las tres directivas. |
| `AutoSync` | Sincronizar | `REG_DWORD`: `1` sí, `0` no | `true` o `false` | `storageweb.autoSync` | **Sincronizar con cada cambio.** Subir los cambios al guardar, crear, renombrar o borrar archivos. Desactivado: solo las sincronizaciones periódicas y manuales. |
| `PollSeconds` | Sincronizar | `REG_DWORD` (mínimo 15) | un número | `storageweb.pollSeconds` | **Segundos entre sincronizaciones completas.** Segundos entre sincronizaciones completas (para traer lo que cambió en el servidor). |
| `Exclude` | Lo que no se sincroniza | `REG_MULTI_SZ`, una entrada por línea (o una lista JSON en `REG_SZ`) | una lista de textos | `storageweb.exclude` (se suma) | **Lo que no se sincroniza.** Más patrones que no se sincronizan (además de `.git`, `node_modules`, `.venv`, `__pycache__` y los temporales), solo en este equipo. Por ejemplo `dist/**` o `**/*.log`. Para compartirlos con los demás equipos, usa el fichero `.storagewebignore` de la carpeta. |
| `UseGitignore` | Lo que no se sincroniza | `REG_DWORD`: `1` sí, `0` no | `true` o `false` | `storageweb.useGitignore` | **Usar el archivo .gitignore.** No sincronizar lo que ignora el `.gitignore` de la raíz de la carpeta (las líneas con `!` no se admiten). |
| `ConflictWinner` | Conflictos | `REG_SZ`: `newest`, `local`, `server` | un texto: `newest`, `local`, `server` | `storageweb.conflictWinner` | **Qué versión se queda el nombre en un conflicto.** En un conflicto (un archivo cambió aquí y en el servidor), qué versión se queda el nombre. La otra se guarda siempre como copia de conflicto: nunca se pierde nada. |
| `ConfirmConflictsOver` | Conflictos | `REG_DWORD` (mínimo 0) | un número | `storageweb.confirmConflictsOver` | **Preguntar si hay más conflictos que.** Preguntar qué versión manda cuando una sincronización fuera a crear más conflictos que estos (lo típico de una primera sincronización o de un estado perdido). |
| `UploadConflictCopies` | Conflictos | `REG_DWORD`: `1` sí, `0` no | `true` o `false` | `storageweb.uploadConflictCopies` | **Subir las copias de conflicto.** Subir al servidor las copias de conflicto. Desactivado: se quedan solo en este equipo (ni se suben ni se borran en el servidor). |
| `ConfirmDeletesOver` | Preguntar antes | `REG_DWORD` (mínimo 0) | un número | `storageweb.confirmDeletesOver` | **Preguntar antes de borrar más de estos archivos.** Preguntar antes de borrar más de estos archivos en una sincronización (por si se vació una carpeta por error). |
| `PreviewOnResume` | Preguntar antes | `REG_SZ`: `risky`, `always`, `never` | un texto: `risky`, `always`, `never` | `storageweb.previewOnResume` | **Vista previa al reanudar una carpeta en pausa.** Al reanudar una carpeta en pausa, decir antes lo que va a hacer la sincronización (y cuánto tiempo llevaba en pausa). |
| `RefreshSeconds` | Archivos del servidor | `REG_DWORD` (mínimo 0) | un número | `storageweb.refreshSeconds` | **Segundos entre comprobaciones de los archivos del servidor abiertos.** Segundos entre comprobaciones de los archivos del servidor abiertos en el editor o mostrados en el Explorador (`storageweb://`): si alguien los cambió en el servidor, el editor los recarga (si no tienen cambios sin guardar). `0` = nunca; como poco, 5. Solo con la ventana activa. |
| `LogLevel` | Registro | `REG_SZ`: `error`, `warn`, `info`, `debug`, `trace` | un texto: `error`, `warn`, `info`, `debug`, `trace` | `storageweb.logLevel` | **Nivel del registro.** Cuánto apunta el registro **StorageWeb** (panel Salida, *Ver el registro*). Cambiarlo se aplica al momento. |
| `LogFile` | Registro | `REG_SZ` o `REG_EXPAND_SZ` (admite `%VARIABLE%`) | un texto | `storageweb.logFile` | **Archivo de registro.** Opcional: escribir el registro también en este archivo (las mismas líneas y el mismo nivel que el panel Salida, con la fecha entera). Vacío: solo el panel. `~` es tu carpeta personal. Al pasar de 10 MB pasa a `<nombre>.1` y se empieza otro. |
