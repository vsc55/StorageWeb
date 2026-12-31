"""Los campos de la zona *Seguridad* de la administración (inicio de sesión, contraseñas, bloqueos, unidad de red y
API, auditoría, integridad, vulnerabilidades…).
"""
from __future__ import annotations

from ...i18n import _l
from .model import Field


FIELDS: dict[str, Field] = {
    "security.credentials": Field(
        doc=("Las credenciales guardadas: usuarios, contraseñas, claves y secretos con los que StorageWeb entra en "
             "otros sistemas, escritos una vez y usados en varios sitios (una ubicación remota la elige por su "
             "`uid`: `storage.locations[].credential`). Cada una es un objeto con su `uid`, `label`, `kind` y los "
             "campos de su tipo; se combinan credencial a credencial por su `uid` y campo a campo (web < config.json "
             "< entorno), así que su secreto puede venir solo de una variable de entorno: "
             "`STORAGEWEB_SECURITY__CREDENTIALS__<UID>__PASSWORD` (los guiones del uid, como `_`)."),
        label=_l("Credentials"), page="credentials",
        words="credencial credenciales contraseña clave secreto almacén vault password key secret"),
    "vscode.proposed": Field(
        doc=("Lo que el servidor **propone** a la extensión de Visual Studio Code de quien sincroniza con él, para esas "
             "carpetas: un objeto *ajuste → valor* (`pollSeconds`, `exclude`, `conflictWinner`…, los de cada carpeta de "
             "la extensión; la lista, con su forma, en la página). Es su valor predeterminado: quien lo cambie en su VS Code "
             "usa el suyo. Vacío: el predeterminado de la extensión."),
        label=_l("Proposed to the VS Code extension"),
        page="vscode",
        words="vscode visual studio code extensión proponer valores predeterminados sincronizar ajustes"),
    "vscode.required": Field(
        doc=("Lo que el servidor **obliga** a la extensión de Visual Studio Code de quien sincroniza con él, para esas "
             "carpetas: un objeto *ajuste → valor*, como `vscode.proposed`, pero el de cada persona no se usa (una "
             "directiva de su organización manda sobre él; las listas, como `exclude`, se suman). Un ajuste no puede "
             "estar en los dos."),
        label=_l("Required in the VS Code extension"),
        page="vscode",
        words="vscode visual studio code extensión obligar bloquear fijar sincronizar ajustes"),
    "vscode.exclusive": Field(
        doc=("**Solo este servidor**: la extensión de VS Code no deja usarlo junto a otros servidores, salvo los de "
             "`vscode.allowed_server_ids`. No deja añadirlo si ya hay otros, ni añadir otros después; si llegan de otra forma "
             "(los ajustes de un proyecto), este servidor queda desactivado en esa extensión hasta que se quede solo o "
             "solo con los permitidos. Si dos lo piden, los dos quedan desactivados hasta que quede uno. Una directiva "
             "de la organización que diga qué servidores se usan (`Servers`, `AllowedServers`) manda sobre esto."),
        label=_l("Only this server in VS Code"),
        page="vscode",
        words="vscode exclusivo solo este servidor otros servidores bloquear"),
    "vscode.allowed_server_ids": Field(
        doc=("Con `vscode.exclusive`, los servidores que sí se pueden usar junto a este, por su **identificador** "
             "(`X-StorageWeb-Server`, el `server.id` de cada uno: el de este sale en la página), nunca por su "
             "dirección o su IP."),
        label=_l("Servers allowed together with this one"),
        page="vscode",
        words="vscode servidores permitidos identificador id instancia"),
    "vscode.groups": Field(
        doc=("Lo que se propone u obliga a **algunos grupos**, por encima de lo de todo el mundo: una lista por "
             "prioridad (si alguien está en varios, manda el de más arriba que diga algo de ese ajuste), cada uno "
             "`{\"group_uid\": \"<uid del grupo>\", \"proposed\": {…}, \"required\": {…}, \"free\": [\"<ajuste>\"…]}` "
             "(`free`: lo deja a cada persona aunque a todo el mundo se le proponga u obligue). Lo que un grupo no "
             "dice, como para todo el mundo; con `\"inherit\": false`, lo decide cada persona (y, por prioridad, ese "
             "grupo gana en todo a los de debajo)."),
        label=_l("VS Code extension by group"),
        page="vscode",
        words="vscode visual studio code extensión grupos perfiles prioridad"),
    "trash.keep_replaced_folders": Field(
        doc=("Una **carpeta sustituida** al mover o copiar encima de ella por la unidad de red o VS Code (*Reemplazar*, "
             "`Overwrite: T`) va a la papelera, con todo lo que tenía dentro. Apagado, se elimina para siempre. Los "
             "archivos que se sobrescriben (subir o guardar encima, mover o copiar un archivo encima de otro) no van "
             "nunca. Encendido de forma predeterminada."),
        label=_l("Replaced folders go to the trash"),
        page="apps",
        words="papelera sustituir reemplazar sobrescribir carpeta mover copiar webdav overwrite"),
    "integrity.watch_outside_enabled": Field(
        doc=("Avisar de lo que cambia **fuera de StorageWeb**: un archivo que el índice de búsqueda ve cambiado (otro "
             "tamaño, fecha o marca) sin que pasara por la web, la unidad de red, la API o la sincronización. Sale en "
             "*Seguridad → Integridad* para revisarlo, en la auditoría (`integrity_changed`) y en las notificaciones. "
             "Necesita el índice (`finder.engine = index`)."),
        label=_l("Warn about what changes outside StorageWeb"),
        page="integrity",
        words="integridad cambiado fuera modificado sin autorización segundo plano integrity outside tamper"),
    "integrity.verify_enabled": Field(
        doc=("Verificar la integridad: la tarea *Verificar la integridad* vuelve a leer cada archivo y lo compara con su "
             "huella guardada. Si el contenido cambió pero el tamaño y la fecha no, es corrupción del disco o una "
             "manipulación que ocultó la fecha (`integrity_mismatch`). En el disco del servidor y en las ubicaciones "
             "con *Dentro y huella*."),
        label=_l("Verify integrity"),
        page="integrity",
        words="integridad verificar comprobar huella corrupción disco bitrot verify checksum"),
    "integrity.block_enabled": Field(
        doc=("Poner en cuarentena lo cambiado o aparecido fuera de StorageWeb, o con la integridad dañada, hasta que un "
             "administrador lo libere (*Es correcto*): nadie, tampoco un administrador, lo puede abrir, descargar, "
             "editar, mover, copiar, renombrar ni borrar, ni por la web, ni por la unidad de red, la API, VS Code o un "
             "enlace para compartir."),
        label=_l("Block it until an administrator releases it"),
        page="integrity",
        words="integridad bloquear cuarentena liberar descargar block quarantine release"),
    "integrity.mass_alert_enabled": Field(
        doc=("Avisar de un **cambio masivo**: muchos archivos de una carpeta cambiados, creados o borrados fuera de "
             "StorageWeb en poco tiempo (`integrity.mass_files` en `integrity.mass_minutes`), como hace un ransomware al "
             "cifrar. Aviso crítico en el Resumen y en *Integridad* (`integrity_mass_changed`)."),
        label=_l("Warn about a mass change"),
        page="integrity",
        words="integridad masivo ransomware cifrado aviso crítico mass change encrypt"),
    "integrity.mass_files": Field(
        doc="Cambio masivo: cuántos archivos cambiados fuera de StorageWeb (de 10 a 1 000 000)…",
        label=_l("Mass change: files"),
        page="integrity",
        words="integridad masivo umbral archivos mass threshold files"),
    "integrity.mass_minutes": Field(
        doc="… en cuántos minutos (de 10 a 1440; se cuenta por trozos de 10 minutos).",
        label=_l("Mass change: in minutes"),
        page="integrity",
        words="integridad masivo umbral minutos mass threshold minutes"),
    "vulnerabilities.min_days": Field(
        doc=("Cuántos días (de 0 a 365) tiene que llevar publicada una versión para recomendarla. En "
             "*Vulnerabilidades*, una versión nueva más reciente va a *Esperando*, con su barra de madurez y el día en "
             "que estará lista; si entre la instalada y ella hay otra que ya los cumple, va a *Listas para "
             "actualizar* con esa. Una versión maliciosa suele detectarse y retirarse en los primeros días. 0 = "
             "cualquiera. Se aplica desde la siguiente comprobación. Es el mismo plazo que usan `tools/deps.py` y "
             "`tools/vendor.py` (`--min-days`)."),
        label=_l("Recommend versions published at least (days)"),
        page="vulnerabilities",
        words="vulnerabilidades versión nueva reciente días publicada madura recomendada min days"),
    "vulnerabilities.history_keep_days": Field(
        doc=("Cuántos días (de 0 a 3650) se guarda el historial de las comprobaciones de vulnerabilidades: lo que "
             "dibuja la pestaña *Ahora* (las cifras, los gráficos y lo que ha pasado). Por cada comprobación, sus "
             "cifras y qué bibliotecas estaban instaladas en qué versión, listas, esperando o con vulnerabilidades "
             "(unos pocos KB). 0 = siempre."),
        label=_l("Keep the history of checks (days)"),
        page="maintenance",
        words="vulnerabilidades historial evolución estado comprobaciones conservar días"),
    "integrity.cycle_days": Field(
        doc=("Cada cuántos días (de 1 a 3650) se vuelve a comprobar cada archivo: la tarea comprueba en cada ejecución "
             "los que hace más que no se comprueban, hasta dar la vuelta completa en este tiempo."),
        label=_l("Full round in (days)"),
        page="integrity",
        words="integridad vuelta completa días ciclo verify cycle days"),
    "integrity.activity_keep_days": Field(
        doc=("Cuántos días se guarda lo **contado** por intervalos de diez minutos (lo cambiado, creado, borrado y "
             "verificado: la pestaña *Ahora*); predeterminado: `90`, `0` = siempre."),
        label=_l("Counted activity (days)"),
        page="maintenance",
        words="integridad actividad evolución contado guardar días"),
    "integrity.closed_keep_days": Field(
        doc=("Cuántos días se guardan los **casos ya aceptados** («Es correcto»); los abiertos no se borran nunca; "
             "predeterminado: `365`, `0` = siempre."),
        label=_l("Accepted cases (days)"),
        page="maintenance",
        words="integridad casos aceptados cerrados guardar días"),
    "integrity.run_minutes": Field(
        doc="Lo que dura como mucho cada ejecución de *Verificar la integridad* (de 1 a 600 minutos); sigue en la siguiente.",
        label=_l("Each run, at most (minutes)"),
        page="integrity",
        words="integridad tiempo ejecución minutos verify budget"),
    "integrity.exclude": Field(
        doc=("Lo que no se vigila: rutas o patrones que cambian otros programas a propósito (una sincronización, un "
             "cálculo que deja sus resultados en una carpeta, una copia que se restaura cada noche), con la sintaxis de "
             "`.gitignore` como *Ocultos para todos*. Valen dentro de cada carpeta (`*.tmp`, `build/`) o con la "
             "carpeta de StorageWeb delante, por su nombre o su nombre visible (`Proyectos/resultados/`)."),
        label=_l("Do not watch"),
        page="integrity",
        words="integridad excluir no vigilar rutas patrones programa externo exclude ignore"),
    "security.ip_max_failures": Field(
        doc=("Intentos fallidos desde una misma **IP** (contraseñas, códigos de la verificación en dos pasos, "
             "contraseñas de enlaces) antes de bloquearla `security.block_minutes`."),
        label=_l("Failed attempts from one address before blocking it"),
        page="blocking",
        words="intentos fallidos contraseña bloqueo ip"),
    "security.account_max_failures": Field(
        doc=("Intentos fallidos contra una misma **cuenta** (desde cualquier IP) antes de bloquearla "
             "`security.block_minutes`. Antes de llegar, los dos primeros no cuentan y desde el tercero cada uno "
             "obliga a esperar el doble que el anterior (1 s, 2 s, 4 s… hasta 1 minuto) antes de poder intentarlo "
             "otra vez: quien prueba contraseñas desde muchas IPs va a un intento por minuto, y nadie deja fuera a "
             "una persona con unas pocas contraseñas malas."),
        label=_l("Failed attempts on one account before blocking it"),
        page="blocking",
        words="intentos fallidos cuenta bloqueo esperar retraso fuerza bruta block"),
    "security.account_free_failures": Field(
        doc=("Fallos contra una cuenta que **no hacen esperar** (de 0 a 100): desde el siguiente, cada uno obliga a "
             "esperar el doble que el anterior antes de otro intento, empezando por 1 segundo. `0` = desde el "
             "primero. 2 de forma predeterminada: equivocarse un par de veces escribiendo no hace esperar a nadie."),
        label=_l("Failed attempts on one account without waiting"),
        page="blocking",
        words="intentos fallidos cuenta libres esperar retraso"),
    "security.account_max_wait_seconds": Field(
        doc=("La **espera más larga** entre intentos contra una cuenta, en segundos (de 1 a 3600): las esperas se "
             "doblan (1 s, 2 s, 4 s…) hasta llegar a ella y siguen así hasta el bloqueo "
             "(`security.account_max_failures`). Es el ritmo máximo de quien prueba contraseñas de una cuenta "
             "desde muchas IPs: con 60 (predeterminado), un intento por minuto."),
        label=_l("Longest wait between attempts on one account (seconds)"),
        page="blocking",
        words="intentos fallidos cuenta espera máxima segundos retraso"),
    "security.block_minutes": Field(
        doc="Duración del bloqueo tras demasiados intentos fallidos, en minutos.",
        label=_l("Block minutes"),
        page="blocking",
        words="bloqueo minutos block"),
    "security.ip_ban_enabled": Field(
        doc=("Bloquear automáticamente las IPs con muchas infracciones (contraseñas erróneas, CSRF no válido, tokens"
         " de API no válidos). Las direcciones de loopback y las de la lista de permitidas nunca se bloquean."),
        label=_l("Block addresses with many offenses"),
        page="blocking",
        words="ip bloqueo automático ban infracciones"),
    "security.ip_ban_threshold": Field(
        doc="Infracciones que bloquean una IP.",
        label=_l("Offenses"),
        page="blocking",
        words="ip bloqueo infracciones umbral"),
    "security.ip_ban_window_minutes": Field(
        doc="Ventana en la que se cuentan las infracciones, en minutos.",
        label=_l("In (minutes)"),
        page="blocking"),
    "security.ip_ban_minutes": Field(
        doc="Duración del bloqueo automático, en minutos; `0` = hasta que un admin lo quite.",
        label=_l("Block for (minutes)"),
        page="blocking",
        words="ip bloqueo duración"),
    "security.ip_ban_escalate": Field(
        doc=("Reincidentes: cada bloqueo automático de la misma dirección en 30 días dura más que el anterior: la "
             "duración predeterminada, luego 1 día, 1 semana y para siempre. Nunca con una dirección compartida "
             "(`security.ip_ban_shared_accounts`): una oficina detrás de una sola dirección no acaba bloqueada para "
             "siempre por los despistes de unos pocos."),
        label=_l("Longer blocks for repeat offenders"),
        page="blocking",
        words="reincidentes repetidores escalado bloqueo más largo"),
    "security.ip_ban_names_threshold": Field(
        doc=("Probar muchos nombres: con tantos nombres **que no existen** desde una misma dirección en "
             "`security.ip_ban_names_window_minutes`, se bloquea (adivinar cuentas, o probar una contraseña en "
             "muchas). Solo cuentan los que no existen, y nunca con una dirección compartida. `0` = no."),
        label=_l("Different names that do not exist"),
        page="blocking",
        words="nombres distintos adivinar cuentas spraying"),
    "security.ip_ban_names_window_minutes": Field(
        doc="La ventana, en minutos, de `security.ip_ban_names_threshold`.",
        label=_l("In (minutes)"),
        page="blocking",
        words="nombres ventana minutos"),
    "security.ip_ban_trap_names": Field(
        doc=("Nombres trampa: nombres que nadie usa aquí (`admin`, `root`, `test`…). Si no existe una cuenta con "
             "ese nombre, la dirección que lo intente queda bloqueada al momento; desde una dirección compartida, "
             "cuenta como una infracción más. Uno por línea, sin distinguir mayúsculas."),
        label=_l("Trap names"),
        page="blocking",
        words="nombres trampa admin root honeypot"),
    "security.ip_ban_shared_accounts": Field(
        doc=("Una dirección desde la que entraron bien al menos tantas personas distintas en los últimos 7 días es "
             "compartida (una oficina, una VPN): no se le aplican los reincidentes, probar muchos nombres ni los "
             "nombres trampa, solo el bloqueo normal. `0` = ninguna es compartida."),
        label=_l("A shared address: people who signed in from it (7 days)"),
        page="blocking",
        words="compartida oficina vpn nat falsos positivos"),
    "security.api_tokens_enabled": Field(
        doc="Permitir tokens de API personales (`Authorization: Bearer sw_…`) para scripts.",
        label=_l("Allow personal API tokens"),
        page="apps",
        words="api tokens scripts"),
    "security.webdav_enabled": Field(
        doc=("Unidad de red: servidor WebDAV en `/dav/` (Windows, macOS, Linux, rclone…). Se entra con el nombre "
             "de usuario y un token de API como contraseña. Necesita `api_tokens` salvo que se admita la "
             "contraseña de la cuenta."),
        label=_l("WebDAV"),
        page="apps",
        words="webdav unidad red network drive dav rclone mapear windows finder"),
    "security.api_explorer_enabled": Field(
        doc=("El **explorador de la API** en `/api/v1/docs`: cada operación con sus parámetros, sus respuestas, "
             "ejemplos para copiar (curl, Python, JavaScript, PHP…) y un botón para **probarla** contra este servidor "
             "con un token o con la propia sesión. Solo para quien ha iniciado sesión; lo que se prueba tiene los "
             "permisos de quien lo prueba. Apagado, la dirección da 404."),
        label=_l("API explorer"),
        page="apps",
        words="api explorador documentación probar swagger openapi scalar"),
    "security.admin_tokens_enabled": Field(
        doc=("Tokens de API de alcance **administración**: con uno, un programa usa la API de administración "
             "(`/api/v1/admin`: usuarios, grupos, roles, carpetas compartidas, sesiones, bloqueos de IP, auditoría, "
             "mantenimiento, copias y ajustes). **Apagado de forma predeterminada.** Solo los crean administradores, duran como mucho "
             "30 días, piden confirmar la verificación en dos pasos si la tienen, valen solo desde "
             "`security.admin_token_allowed_networks` si se ponen redes, y el Resumen avisa mientras haya alguno. Apagarlo "
             "deja sin valor los que existan para la administración (siguen valiendo para los archivos)."),
        label=_l("Allow administration API tokens"),
        page="apps",
        words="token api administración admin automatizar scim"),
    "security.admin_token_allowed_networks": Field(
        doc=("Desde qué direcciones o redes (CIDR) valen los tokens de administración; vacío = desde cualquiera. Desde "
             "otra, `403` con el motivo `network_not_allowed`. Pon aquí el servidor o la red desde la que se automatiza."),
        label=_l("Networks allowed for administration tokens"),
        page="apps",
        words="token administración redes ip permitidas cidr"),
    "security.api_token_max_days": Field(
        doc=("Días como mucho que puede durar un token de API; `0` = sin límite (se pueden crear sin caducidad). "
             "Con un límite no se pueden crear sin caducidad ni más largos, al rotarlos o conectar una aplicación se "
             "recortan, y los que ya existen dejan de valer al cumplir ese tiempo desde que se crearon."),
        label=_l("Longest API token lifetime (days)"),
        page="apps",
        words="tokens caducidad máximo días política expiry lifetime"),
    "security.api_token_unused_days": Field(
        doc=("Días sin usarse tras los que el Resumen avisa de los tokens de API que siguen valiendo (mejor "
             "revocarlos: si uno se filtra, sigue funcionando). `0` = sin aviso; de 0 a 3650."),
        label=_l("Warn about tokens unused for (days)"),
        page="apps",
        words="tokens sin usar aviso revocar días unused"),
    "security.api_token_keep_days": Field(
        doc=("Días que siguen en el histórico los tokens de API **revocados o caducados**, con cuándo terminaron, quién los "
             "revocó y por qué (*Personas → Sesiones y tokens → Tokens*, con *Mostrar revocados y caducados*); `0` = siempre. Lo "
             "que hicieron y su final siguen en la auditoría, que tiene su propio plazo."),
        label=_l("Keep revoked or expired API tokens (days)"),
        page="maintenance",
        words="tokens revocados caducados histórico historial motivo conservar borrar limpieza días retención"),
    "security.api_token_max_scope": Field(
        doc=("Lo más que puede pedir un token personal o el de una aplicación conectada (VS Code): `write` (lectura y "
             "escritura, de forma predeterminada) o `read` (solo listar y descargar: nadie crea uno que suba, mueva o borre; una "
             "aplicación que pide escribir recibe uno de lectura). Los que ya existen no cambian; los de "
             "administración, aparte."),
        label=_l("What personal tokens can ask for"),
        page="apps",
        words="tokens alcance lectura escritura solo lectura scope read write"),
    "security.api_token_max_per_user": Field(
        doc=("Cuántos tokens vigentes puede tener cada persona a la vez (los personales y los de las aplicaciones "
             "conectadas; los de administración, aparte). Al llegar, tiene que revocar uno para crear otro. `0` = sin "
             "límite."),
        label=_l("Tokens per person, at most"),
        page="apps",
        words="tokens máximo por persona límite cuántos"),
    "security.api_token_mfa": Field(
        doc=("Pedir la **verificación en dos pasos** para crear o rotar un token personal, a quien la tiene (como ya se "
             "pide para los de administración): una sesión abierta en un equipo ajeno no basta para sacar un token."),
        label=_l("Ask for the two-step verification to create one"),
        page="apps",
        words="tokens verificación dos pasos mfa crear rotar"),
    "security.app_connect_enabled": Field(
        doc=("Conectar una aplicación **desde el navegador** (`/connect/<aplicación>`: la extensión de VS Code abre "
             "esta web, la persona inicia sesión y vuelve con un token de lectura y escritura). Apagado, la página da "
             "404 y la aplicación se conecta con un token hecho a mano. Entrar con la cuenta de Windows es aparte "
             "(`desktop_login` de un Entra ID en `auth.oidc.providers`)."),
        label=_l("Connect from the browser"),
        page="vscode",
        words="conectar aplicación navegador vscode visual studio code connect"),
    "security.webdav_read_only": Field(
        doc=("La unidad de red **solo para ver y descargar**: subir, crear carpetas, renombrar, mover, copiar y borrar "
             "se rechazan (`403`, motivo `read_only`) para todos. La web sigue igual."),
        label=_l("Read only for everyone"),
        page="apps",
        words="webdav unidad red solo lectura read only"),
    "security.webdav_lock_minutes": Field(
        doc=("Lo más que dura **en uso** un archivo que un programa abre por la unidad de red (Word, Excel…), en "
             "minutos (1–1440). Mientras lo esté, nadie más lo cambia. El programa lo renueva solo mientras lo tenga "
             "abierto y lo suelta al cerrarlo; esto es lo que esperan los demás si se cuelga o se apaga el equipo."),
        label=_l("Keep a file in use for at most (minutes)"),
        page="apps",
        words="webdav unidad red bloqueo lock en uso office word excel minutos"),
    "security.webdav_allowed_networks": Field(
        doc=("Desde qué direcciones o redes (CIDR) se puede usar la unidad de red; vacío = desde cualquiera. Desde "
             "otra, `403` con el motivo `network_not_allowed` (no cuenta como intento fallido). Para dejarla solo en "
             "la oficina o la VPN."),
        label=_l("Networks it can be used from"),
        page="apps",
        words="webdav unidad red redes ip permitidas cidr oficina vpn"),
    "security.webdav_passwords_enabled": Field(
        doc=("Admitir también la contraseña de la cuenta (usuarios locales, PAM y LDAP) en WebDAV. Apagado: "
             "solo tokens, que se pueden revocar y limitar a lectura."),
        label=_l("Also accept the account password in WebDAV"),
        page="apps",
        words="webdav contraseña password"),
    "security.mfa_required": Field(
        doc=("Quién tiene que tener la **verificación en dos pasos** (TOTP): `off` (nadie, quien quiera la activa en *Mi "
             "perfil*), `admins` (los administradores) o `all` (todas las cuentas). Solo las cuentas con contraseña "
             "(locales y PAM): quien entra con Microsoft Entra ID usa el segundo factor de Microsoft. Quien la debe y "
             "no la tiene la configura al iniciar sesión; quien la tiene la usa siempre, diga lo que diga esto."),
        label=_l("Two-step verification required for"),
        page="auth",
        words="mfa 2fa totp verificación dos pasos segundo factor autenticador authenticator two-step"),
    "security.passkeys_enabled": Field(
        doc=("Permitir **passkeys** (WebAuthn: Windows Hello, Touch ID, el móvil o una llave de seguridad) como "
             "segundo paso, además de la aplicación de autenticación; cada cuenta puede tener varias. Necesitan que "
             "`network.public_url` tenga un nombre (no una IP) y HTTPS, salvo `localhost`: la passkey queda atada a "
             "ese nombre y no se puede mover a otro. Apagado, no se ofrecen ni se aceptan (las cuentas que solo "
             "tengan passkeys entran con sus códigos de recuperación)."),
        label=_l("Allow passkeys"),
        page="auth",
        words="passkey passkeys webauthn fido llave seguridad windows hello touch id huella security key"),
    "security.passkey_login_enabled": Field(
        doc=("**Entrar solo con una passkey**, sin escribir el usuario ni la contraseña: un botón *Entrar con una "
             "passkey* en la página de inicio de sesión. La passkey tiene que verificar a la persona (PIN, huella o "
             "cara), así que vale por los dos pasos. Solo para las cuentas que guardan aquí su contraseña (las "
             "locales): en las de PAM decide el sistema si la cuenta sigue valiendo, y eso solo se sabe con su "
             "contraseña. Necesita `security.passkeys_enabled`. Las passkeys añadidas con esto encendido se guardan en el "
             "dispositivo (*credencial residente*), que es lo que permite elegirlas sin escribir el usuario."),
        label=_l("Sign in with a passkey only, without the password"),
        page="auth",
        words="passkey sin contraseña passwordless entrar login usernameless residente"),
    "security.login_order": Field(
        doc=("El **orden de los métodos de inicio de sesión**: una lista de claves de método (`oidc-<uid>`, "
             "`local`, `pam`…). Ordena los botones de los proveedores (SSO) en la página de inicio de sesión y las filas "
             "de *Seguridad → Inicio de sesión → Métodos de inicio de sesión*, donde se cambia arrastrándolas. Los que no "
             "están van detrás, en su orden predeterminado; vacía, todos en el predeterminado. Puede nombrar un método que aún no existe: ocupa su sitio cuando "
             "llegue."),
        label=_l("Order of the sign-in methods"),
        page="auth",
        words="orden botones página entrada login proveedores sso arrastrar order buttons"),
    "security.password_reject_common": Field(
        doc=("Al poner una contraseña (crear una cuenta, cambiarla en *Mi perfil* o un administrador a otra persona), "
             "rechazar las **más comunes**: la lista de unas 19 000 que viaja con StorageWeb o, si se ha descargado o "
             "subido una en *Seguridad → Contraseñas* (o con `storageweb-admin common-passwords`), la propia del "
             "servidor (`<data_dir>/common_passwords.txt`). No se consulta nada fuera. Las contraseñas que ya existen "
             "no se tocan."),
        label=_l("Reject common passwords"),
        page="passwords",
        words="contraseña común débil filtrada lista password common weak breached blocklist"),
    "security.password_min_distinct": Field(
        doc=("Caracteres distintos que tiene que tener como mínimo una contraseña nueva, de `1` (sin comprobar) a "
             "`20`: `aaaaaaaaaa` o `abababababab` son largas, pero se adivinan enseguida."),
        label=_l("Different characters at least"),
        page="passwords",
        words="contraseña caracteres distintos repetidos password distinct"),
    "security.password_require": Field(
        doc=("Tipos de caracteres que tiene que tener una contraseña nueva: `lower` (minúscula), `upper` "
             "(mayúscula), `digit` (número) y `symbol` (cualquier otro). De forma predeterminada, ninguno: la longitud protege más "
             "y obligar a mezclar las hace difíciles de recordar más que de adivinar (NIST SP 800-63B)."),
        label=_l("It must contain"),
        page="passwords",
        words="contraseña mayúscula minúscula número símbolo complejidad password complexity uppercase digit"),
    "security.password_reject_username": Field(
        doc="Rechazar las contraseñas que contienen el nombre de usuario (sin distinguir mayúsculas).",
        label=_l("Reject passwords that contain the user name"),
        page="passwords",
        words="contraseña nombre usuario password username"),
    "security.password_reject_words": Field(
        doc=("Palabras propias que una contraseña nueva no puede **contener**, sin distinguir mayúsculas: el nombre "
             "de la empresa, del servicio, la ciudad… De 4 caracteres o más. Se aplica aunque las comunes estén "
             "apagadas."),
        label=_l("Forbidden words"),
        page="passwords",
        words="contraseña palabras prohibidas lista negra empresa password blocklist banned words"),
    "security.password_reject_breached": Field(
        doc=("Rechazar las contraseñas que aparecen en **filtraciones conocidas**, preguntando a Pwned Passwords de "
             "Have I Been Pwned (`api.pwnedpasswords.com`) al ponerlas. Solo se envían los 5 primeros caracteres de "
             "su SHA-1 (k-anonimato): ni la contraseña ni su hash completo salen del servidor. **Sale a internet**; "
             "si el servicio no contesta, la contraseña se acepta."),
        label=_l("Reject passwords that appear in known data breaches (Have I Been Pwned)"),
        page="passwords",
        words="contraseña filtrada filtraciones pwned hibp have i been pwned breach leaked"),
    "security.password_common_urls": Field(
        doc=("De dónde se descarga la lista propia de contraseñas comunes (*Descargar ahora* en *Seguridad → "
             "Contraseñas* o `storageweb-admin common-passwords --download`): direcciones `https://` de archivos de "
             "texto con una por línea, que se juntan. De forma predeterminada, las de SecLists de las que sale la lista predeterminada, en "
             "su versión actual. Solo se guardan las de 10 caracteres o más, en minúsculas, con un tope de 64 MB."),
        label=_l("Download the list from"),
        page="passwords",
        words="contraseñas comunes lista descargar actualizar seclists url password list download"),
    "security.password_min_length": Field(
        doc=("Longitud mínima de una contraseña nueva de las cuentas locales, de `10` (nunca menos) a `128`. Se aplica "
             "al ponerla (alta, *Mi perfil*, un administrador o la CLI); las que ya existen no se tocan."),
        label=_l("Minimum password length"),
        page="passwords",
        words="contraseña longitud mínima caracteres largo password length minimum"),
    "maintenance.audit_keep_days": Field(
        doc="Días que se conserva la auditoría; `0` = siempre. La limpieza se hace una vez al día.",
        label=_l("Keep the audit log (days)"),
        page="maintenance",
        words="auditoría retención días borrar"),
    "audit.min_level": Field(
        doc="Desde qué nivel se guarda cada suceso en la auditoría: `debug` (todo: también listar carpetas, buscar, "
            "abrir en el visor, favoritos, tema e idioma), `info` (lo normal: entrar, subir, descargar, cambios), "
            "`warning` (intentos rechazados), `error` (fallos) o `critical` (incidentes de seguridad y cambios que no "
            "se deshacen). Ver los niveles de cada acción en la [referencia de la auditoría](auditoria.md).",
        label=_l("Record in the audit log from level"),
        page="audit",
        words="auditoría nivel debug info warning error critical registrar guardar"),
    "audit.forward_min_level": Field(
        doc="Desde qué nivel se reenvía cada suceso al syslog o al archivo JSON (`audit.syslog`, `audit.file`); de "
            "forma predeterminada, desde `info`: lo de `debug` se guarda aquí pero no llena el SIEM.",
        label=_l("Send to the SIEM from level"),
        page="audit",
        words="siem syslog nivel reenviar debug info warning"),
    "audit.syslog": Field(
        doc="Reenviar cada suceso de la auditoría a un **syslog o SIEM**: `udp://host:514`, `tcp://host:514` o "
            "`tls://host:6514` (RFC 5425); vacío = no. Se envía desde una cola en segundo plano: un colector lento o "
            "caído nunca frena el servicio (la auditoría sigue completa en la base de datos).",
        label=_l("Send the audit log to syslog"),
        page="audit",
        words="siem syslog auditoría reenviar rsyslog splunk sentinel wazuh graylog qradar elastic"),
    "audit.syslog_format": Field(
        doc="Formato del mensaje (siempre con cabecera RFC 5424): `rfc5424` (datos estructurados), `json` (el suceso "
            "en JSON) o `cef` (Common Event Format: ArcSight, QRadar, Microsoft Sentinel).",
        label=_l("Message format"),
        page="audit",
        words="siem syslog formato json cef rfc5424"),
    "audit.syslog_facility": Field(
        doc="Facilidad syslog: `local0` … `local7`, `auth`, `authpriv` o `user`.",
        label=_l("Syslog facility"),
        page="audit",
        words="siem syslog facility facilidad"),
    "audit.syslog_ca_file": Field(
        doc="Con `tls://`: archivo PEM con la CA del colector, si no la firma una de las del sistema.",
        label=_l("CA of the collector (PEM)"),
        page="audit",
        words="siem syslog tls certificado ca"),
    "audit.syslog_tls_verify": Field(
        doc="Con `tls://`: comprobar el certificado del colector. Desactivarlo solo para pruebas.",
        label=_l("Check the certificate of the collector"),
        page="audit",
        words="siem syslog tls certificado verificar"),
    "audit.own_activity_enabled": Field(
        doc="Cada persona ve lo suyo de la auditoría en *Mi perfil → Mi actividad*: lo que hizo con archivos, enlaces y "
            "su cuenta, lo que otros hicieron con sus enlaces y lo que un administrador hizo sobre su cuenta (sin decir "
            "quién), y puede exportarlo. Apagado, la sección no sale; la auditoría lo sigue guardando todo.",
        label=_l("Each person sees their own activity"),
        page="audit",
        words="mi actividad historial registro perfil usuario exportar"),
    "audit.own_activity_level": Field(
        doc=("Desde qué nivel ve cada persona su actividad en *Mi perfil → Mi actividad* (`debug`, `info`, `warning`, "
             "`error` o `critical`): con `info`, por ejemplo, no ve lo de depuración (listar carpetas, buscar, abrir en "
             "el visor, favoritos). La auditoría lo sigue guardando según `audit.min_level`."),
        label=_l("Each person sees from level"),
        page="audit",
        words="mi actividad nivel depuración información aviso perfil"),
    "audit.file": Field(
        doc="Escribir también cada suceso en este archivo, uno en JSON por línea, para que lo lea un agente (Filebeat, "
            "Fluent Bit, Wazuh…); vacío = no. Se abre en cada escritura, así que se puede rotar con logrotate. Como el "
            "servidor añade líneas a ese archivo: fuera de la carpeta de datos (y nunca el config.json), dentro de "
            "`storage.allowed_folders` si las hay, y una ruta de red solo si está en ellas.",
        label=_l("Also write the audit log to a JSON file"),
        page="audit",
        words="siem auditoría archivo json filebeat fluent wazuh agente"),
}
