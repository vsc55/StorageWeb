"""Qué es cada tabla y cada columna de la base de datos, en palabras.

De aquí sale ``docs/referencia/base-de-datos.md`` (``tools/gen_docs.py``): los tipos, las claves y los índices los
lee del esquema, y lo que significa cada cosa, de :data:`TABLES`. No va en las migraciones porque una que ya ha corrido
no se edita. ``tests/unit/test_dictionary.py`` falla si una tabla o una columna no está aquí, o si sobra.

No lo usa el programa: es la documentación del esquema, al lado del esquema.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Table:
    """Una tabla: su tema (:data:`AREAS`), qué guarda, lo que significa cada columna suya y cuánto dura una fila."""
    area: str
    doc: str
    columns: dict[str, str] = field(default_factory=dict)
    kept: str = ""


# Los temas, en el orden de la página
AREAS = {
    "accounts": "Cuentas, grupos y roles",
    "access": "Sesiones y tokens de API",
    "mfa": "Verificación en dos pasos",
    "blocking": "Bloqueos e intentos fallidos",
    "settings": "Ajustes y estado",
    "folders": "Carpetas y ubicaciones",
    "processes": "Varios procesos (`storageweb-shared.db`)",
    "links": "Enlaces para compartir",
    "personal": "Lo de cada persona",
    "trash": "Papelera",
    "finder": "Índice del buscador (`storageweb-finder.db`)",
    "integrity": "Integridad y vulnerabilidades",
    "operation": "Operación",
}

# Las que lleva casi cualquier tabla, siempre con el mismo significado: se explican una vez
COMMON = {
    "created_at": "Cuándo se creó la fila.",
    "updated_at": "El último cambio de la fila; vacío si no ha cambiado nunca.",
    "created_by": "Quién la creó: el nombre que tenía entonces, `system` (StorageWeb) o `cli` (la línea de comandos).",
    "created_by_id": "La cuenta de quien la creó; vacío si fue `system` o `cli`, o si esa cuenta ya no existe.",
    "updated_by": "Quién la cambió por última vez, como `created_by`.",
    "updated_by_id": "La cuenta de quien la cambió por última vez, como `created_by_id`.",
}

_PLACE = ("El almacenamiento: su tipo y su descripción, con una barra vertical en medio (el disco del servidor, con su "
          "ruta; una ubicación, con su dirección).")
_ROOT = "La carpeta de StorageWeb: `home` (la personal de cada uno) o el uid de la compartida. Nunca su dirección."
_PROFILE = "El perfil de ajustes al que pertenece (`settings_profile`)."
_ROW = "Identificador interno de la fila."

TABLES: dict[str, Table] = {
    # ----------------------------------------------------------------------- cuentas
    "users": Table("accounts", "Las cuentas, de cualquier método de inicio de sesión.", {
        "id": "Clave interna de las relaciones. No sale nunca en una dirección.",
        "uid": "Identificador público (UUID): el de las direcciones, los formularios y la API.",
        "username": "Nombre de usuario. No distingue mayúsculas. Puede cambiar si lo cambia su proveedor.",
        "display_name": "Nombre visible.",
        "email": "Dirección de correo, para las notificaciones personales.",
        "source": "Clave de su método de inicio de sesión: `local`, `pam`, `oidc-<uid>`…",
        "external_id": "Su identidad en el proveedor (el `oid` de Entra ID). Única junto con `source`.",
        "role": "`admin`, `user`, `none` o la clave de un rol propio.",
        "password_hash": "Hash de la contraseña, solo en las cuentas locales. No se puede recuperar.",
        "external_groups": "Los grupos tal como los da el proveedor, separados por comas.",
        "effective_groups": "Esos más los uid de sus grupos activos, separados por comas: "
                            "los que dan carpetas, rol y cuota.",
        "home_path": "Ruta propia de su carpeta personal; vacío = la de la plantilla (`storage.home_template`).",
        "home_quota_mb": "Cuota de su carpeta personal, en MB; vacío = la de sus grupos o "
                         "la predeterminada; `0` = sin cuota.",
        "enabled": "`1` = puede entrar.",
        "disabled_reason": "Por qué no puede: vacío = desactivada a mano; `directory` = ya no la deja entrar su "
                           "proveedor; `blocked` = bloqueada un tiempo.",
        "blocked_until": "Hasta cuándo dura el bloqueo; vacío = hasta que se desbloquee.",
        "blocked_note": "El motivo del bloqueo, que se le dice al intentar entrar.",
        "blocked_at": "Desde cuándo está bloqueada.",
        "blocked_by": "Quién la bloqueó.",
        "blocked_by_id": "La cuenta de quien la bloqueó.",
        "locale": "Idioma elegido; vacío = el del navegador.",
        "theme": "Tema elegido (`system`, `light` o `dark`).",
        "last_login_at": "Último inicio de sesión.",
        "home_widgets": "Las piezas de su *Inicio* y su orden (lista JSON); vacío = las predeterminadas.",
        "notification_choices": "Qué notificaciones personales quiere y por qué canales (JSON).",
        "telegram_chat_id": "Su chat de Telegram, si lo ha vinculado.",
        "ui_prefs": "Cómo quiere ver las páginas: columnas, vistas, historial de búsquedas… (JSON).",
    }, "Hasta que se elimina la cuenta."),
    "groups": Table("accounts", "Los grupos: los creados aquí y los que llegan de un proveedor.", {
        "id": "Clave interna de las relaciones.",
        "uid": "Identificador público (UUID): con él los nombran las carpetas, las cuotas y `config.json`.",
        "label": "Nombre visible; en el grupo de serie, vacío = el traducido.",
        "description": "Descripción.",
        "source": "`local` o la clave del método que lo trae.",
        "external_id": "Su identidad en el proveedor: Object ID, App Role o grupo del sistema.",
        "builtin": "`1` = el grupo de serie *Administradores*. Sus miembros son las cuentas con rol `admin`.",
        "home_quota_mb": "Cuota que da a la carpeta personal de sus miembros, en MB; "
                         "vacío = no da ninguna; `0` = sin cuota.",
        "role": "Rol que suma a sus miembros. Nunca `admin`.",
        "enabled": "`0` = desactivado: se conserva entero, pero no da nada.",
    }, "Hasta que se elimina el grupo."),
    "user_groups": Table("accounts", "Quién está en cada grupo.", {
        "user_id": "La cuenta.",
        "group_id": "El grupo.",
        "origin": "`manual` (lo puso un administrador) o `sync` (llegó al iniciar sesión: solo esas se reemplazan).",
    }, "Mientras dure la pertenencia."),
    "roles": Table("accounts", "Los roles propios. Los de serie (`admin`, `user`, `none`) no están aquí.", {
        "id": _ROW,
        "key": "La clave con la que se asigna en `users.role` y `groups.role`.",
        "label": "Nombre visible.",
        "description": "Descripción.",
        "permissions": "Sus [permisos](permisos.md), separados por comas.",
    }, "Hasta que se elimina el rol."),

    # ----------------------------------------------------------------------- sesiones y tokens
    "sessions": Table("access", "Las sesiones abiertas en la web. Borrar la fila cierra la sesión.", {
        "id": "El identificador que lleva la cookie, firmada con `secret_key`.",
        "user_id": "De quién es.",
        "provider_sid": "La sesión en el proveedor (`sid`), para cerrarla cuando se cierra allí.",
        "last_seen_at": "Última actividad.",
        "ip": "Dirección desde la que se usó la última vez.",
        "user_agent": "El navegador, recortado.",
    }, "Hasta que se cierra o caduca (`session.idle_hours`, sin usarla; `session.max_hours`, desde que se inició)."),
    "api_tokens": Table("access", "Los tokens de API, también los que ya no valen.", {
        "id": _ROW,
        "user_id": "De quién es; vacío si su cuenta ya no existe.",
        "username": "El nombre de su dueño, que se conserva si se elimina la cuenta.",
        "user_uid": "El uid de su dueño, que se conserva igual.",
        "label": "El nombre que le puso.",
        "token_hash": "SHA-256 del token. El token completo no se guarda.",
        "prefix": "El principio del token, para reconocerlo.",
        "scope": "Alcance: `read`, `write` o `admin`.",
        "last_used_at": "Último uso.",
        "last_ip": "Dirección del último uso.",
        "last_user_agent": "Programa del último uso, recortado.",
        "expires_at": "Cuándo caduca; vacío = no caduca por fecha.",
        "expiry_locked": "`1` = la caducidad la fijó un administrador: al renovarlo, se conserva.",
        "expired_at": "Cuándo dejó de valer por su fecha o por la política de días.",
        "revoked_at": "Cuándo se revocó.",
        "revoked_by": "Quién lo revocó.",
        "revoked_by_id": "La cuenta de quien lo revocó.",
        "revoke_reason": "Por qué: `owner` (su dueño), `admin`, `rotated` (sustituido al renovarlo), `reconnected` "
                         "(sustituido al volver a conectar la aplicación) o `account_deleted`.",
        "revoke_note": "El motivo que escribió quien lo revocó.",
        "disabled_at": "Desde cuándo está en pausa; vacío = no lo está.",
        "disabled_by": "Quién lo desactivó.",
        "disabled_by_id": "La cuenta de quien lo desactivó.",
        "disable_note": "El motivo que escribió.",
    }, "Los que ya no valen, `security.api_token_keep_days` días más; `0` = siempre."),
    "api_token_offers": Table("access", "Los tokens que un administrador ha preparado y su dueño aún no ha recogido. "
                                        "No llevan ningún secreto: se genera al recogerlo.", {
        "id": _ROW,
        "user_id": "Para quién es.",
        "label": "El nombre que tendrá.",
        "scope": "El alcance que tendrá: `read` o `write`.",
        "expires_at": "Cuándo caducará el token; vacío = nunca.",
        "expiry_locked": "`1` = su dueño no podrá cambiar esa fecha al renovarlo.",
        "note": "Lo que el administrador le dice a su dueño.",
        "collect_until": "Hasta cuándo se puede recoger.",
    }, "Hasta que se recoge, se retira o pasa `collect_until`."),

    # ----------------------------------------------------------------------- dos pasos
    "one_time_values": Table("access", "Lo que vale una sola vez y unos minutos: los códigos para conectar una "
                                       "aplicación, los inicios de sesión a medias, los retos de las passkeys, las "
                                       "respuestas SAML ya usadas, los códigos de recuperación hasta que se enseñan y "
                                       "de dónde era lo que un programa aparta al guardar por la unidad de red. "
                                       "No va en las copias de seguridad.", {
        "id": _ROW,
        "kind": "Qué es.",
        "key_hash": "SHA-256 de lo que lo nombra (el código, el reto…), que no se guarda.",
        "user_id": "De quién es, si ya se sabe.",
        "value_enc": "Lo que hay que recuperar, **cifrado** (`enc:v1:…`) y atado a su fila. `NULL` = solo dice que "
                     "ya se usó.",
        "expires_at": "Hasta cuándo vale. Pasada esa hora no vale, aunque la fila siga.",
    }, "Hasta que se usa o caduca. Las caducadas las quita cada 15 minutos la tarea `one_time_cleanup`."),
    "mfa_factors": Table("mfa", "La aplicación de códigos (TOTP) de cada cuenta: una como mucho.", {
        "user_id": "De quién es.",
        "method": "El tipo de factor; hoy, solo `totp`.",
        "secret": "La semilla, **cifrada** (`enc:v1:…`).",
        "confirmed": "`0` = el alta está a medias y no cuenta como factor.",
        "last_step": "El último intervalo de 30 s aceptado, para que un código no valga dos veces.",
    }, "Hasta que se quita."),
    "mfa_recovery_codes": Table("mfa", "Los códigos de recuperación de cada cuenta, de un solo uso.", {
        "id": _ROW,
        "user_id": "De quién es.",
        "code_hash": "Hash del código. El código solo se enseña al generarlo.",
        "used_at": "Cuándo se usó; vacío = sigue valiendo.",
    }, "Hasta que se generan otros o se quita la verificación."),
    "mfa_passkeys": Table("mfa", "Las passkeys de cada cuenta. Sus claves son públicas, así que no se cifran.", {
        "id": _ROW,
        "user_id": "De quién es.",
        "credential_id": "Identificador de la credencial, único en todo el servidor.",
        "public_key": "Clave pública (COSE, en base64url).",
        "alg": "Algoritmo, fijado al registrarla (ES256, EdDSA o RS256).",
        "sign_count": "Último contador de firmas: si deja de avanzar, la credencial se ha clonado.",
        "label": "El nombre que le puso su dueño.",
        "aaguid": "Modelo del autenticador, si lo dice.",
        "last_used_at": "Último uso.",
    }, "Hasta que se quita."),

    # ----------------------------------------------------------------------- bloqueos
    "ip_rules": Table("blocking", "Las direcciones y redes bloqueadas o permitidas siempre.", {
        "id": _ROW,
        "kind": "`ban` (bloqueada) o `allow` (nunca se bloquea).",
        "network": "La IP o la red, en notación CIDR.",
        "note": "Nota o motivo.",
        "automatic": "`1` = la bloqueó StorageWeb solo.",
        "services": "En qué servicios vale (`web`, `webdav`, `api`, `links`), separados por comas; vacío = en todos.",
        "expires_at": "Hasta cuándo; vacío = para siempre.",
        "reviewed_at": "Cuándo lo revisó un administrador; vacío en uno automático = por revisar.",
        "reviewed_by": "Quién lo revisó.",
        "reviewed_by_id": "La cuenta de quien lo revisó.",
    }, "Hasta que se quita o caduca."),
    "ip_offenses": Table("blocking", "Las infracciones recientes de cada dirección, con las "
                                     "que se decide el bloqueo automático.", {
        "ip": "La dirección.",
        "at": "Cuándo.",
        "kind": "Qué hizo: un intento fallido, un formulario sin su CSRF, un token que no vale…",
    }, "`security.ip_ban_window_minutes` minutos: las que cuentan para bloquear."),
    "login_failures": Table("blocking", "Los intentos fallidos que frenan una dirección o una cuenta.", {
        "id": _ROW,
        "key": "Qué se frena: `<entrada>:ip:<dirección>` o `<entrada>:user:<cuenta>`. Sin entrada, la web; `webdav`, "
               "la unidad de red; `links`, los enlaces con contraseña.",
        "at": "Cuándo, en **segundos desde 1970** con decimales: es la única fecha que no es texto, porque el freno "
              "cuenta esperas de un segundo.",
    }, "Solo los de la última ventana de bloqueo (`security.block_minutes`)."),

    # ----------------------------------------------------------------------- ajustes
    "settings_profiles": Table("settings", "Los perfiles de ajustes que usan esta base de datos.", {
        "name": "El nombre del perfil (`settings_profile`; `default` si no se dice otro).",
        "revision": "Sube en cada guardado: así cada proceso sabe que tiene que volver a leer los ajustes.",
    }, "Siempre."),
    "settings_values": Table("settings", "Los ajustes guardados desde la web: solo los que no tienen su valor "
                                         "predeterminado.", {
        "profile": _PROFILE,
        "field": "La ruta del ajuste (`storage.hidden_patterns`).",
        "value": "Su valor en JSON; los secretos, **cifrados** (`enc:v1:…`).",
        "is_secret": "`1` = lleva algún secreto cifrado.",
    }, "Hasta que el ajuste vuelve a su valor predeterminado."),
    "state": Table("settings", "Estado interno: cuándo corrió cada tarea, los servicios cerrados, el último inicio "
                               "de sesión de cada método…", {
        "key": "`state:<qué>`.",
        "value": "El contenido, en JSON.",
        "revision": "Sube en cada cambio.",
    }, "Siempre."),

    # ----------------------------------------------------------------------- carpetas
    "shares": Table("folders", "Las carpetas compartidas creadas desde la web. Las de `config.json` no están aquí.", {
        "profile": _PROFILE,
        "uid": "Su identidad (UUID). No cambia, y es lo que guardan los favoritos, los enlaces y la papelera.",
        "address": "Su dirección (`/f/<address>/`, la unidad de red, la API). Se puede cambiar.",
        "label": "Nombre visible.",
        "location_uid": "El uid de su ubicación; vacío = el disco del servidor.",
        "path": "Ruta absoluta en el disco, o dentro de la ubicación.",
        "read_only": "`1` = nadie puede escribir en ella.",
        "quota_mb": "Cuota en MB; `0` = sin cuota.",
        "position": "Orden en la lista.",
        "trash_enabled": "`1` = tiene papelera, si está encendida (`trash.enabled`).",
    }, "Hasta que se elimina la carpeta."),
    "share_access": Table("folders", "Quién entra en cada carpeta compartida.", {
        "profile": _PROFILE,
        "share_uid": "La carpeta.",
        "kind": "`all` (todos), `user` o `group`.",
        "ref": "`*`, el uid de la persona o el del grupo.",
        "access_level": "`read` o `write`.",
    }, "Hasta que se quita el acceso o la carpeta."),
    "locations": Table("folders", "Las ubicaciones de almacenamiento remoto creadas desde la web.", {
        "profile": _PROFILE,
        "uid": "Su identidad (UUID).",
        "label": "Nombre visible.",
        "type": "`s3`, `smb`, `sftp`, `ftp`, `azure` o `webdav`.",
        "position": "Orden en la lista.",
    }, "Hasta que se elimina la ubicación."),
    "location_options": Table("folders", "Las opciones de cada ubicación: dependen de su "
                                         "tipo, así que va una por fila.", {
        "profile": _PROFILE,
        "location_uid": "La ubicación.",
        "name": "El nombre de la opción (`host`, `bucket`…).",
        "value": "Su valor en JSON; los secretos, **cifrados**.",
        "is_secret": "`1` = es un secreto cifrado.",
    }, "Lo que dure la ubicación."),
    "uploads": Table("folders", "Las subidas por partes en curso. Lo recibido no se guarda aquí: es el tamaño del "
                                "archivo `.part`.", {
        "id": "Identificador de la subida.",
        "user_id": "Quién sube.",
        "root_key": _ROOT,
        "dir_rel": "La carpeta de destino, dentro de ella.",
        "staging_dir": "Dónde está el `.part` en el disco del servidor.",
        "name": "El nombre que tendrá el archivo.",
        "size": "Tamaño total, en bytes.",
    }, "Hasta que termina o pasa `uploads.keep_unused_hours` sin recibir nada."),

    "file_locks": Table("folders", "Lo que alguien tiene en uso por la unidad de red (`LOCK` de WebDAV): nadie más lo "
                                "cambia hasta que lo suelta o caduca.", {
        "id": _ROW,
        "uid": "Su identificador público: el token de WebDAV es `urn:uuid:<uid>`.",
        "place_key": "El sitio de verdad: el tipo de almacenamiento y la ruta completa. El mismo desde cualquier "
                     "carpeta compartida que llegue a él.",
        "root_key": _ROOT,
        "rel": "La ruta dentro de esa carpeta, por donde se pidió.",
        "shared": "1 = lo pueden tener varios a la vez; 0 = es solo suyo.",
        "whole": "1 = también todo lo que hay dentro de la carpeta.",
        "user_id": "Quién lo tiene.",
        "client_owner": "Lo que el programa dice de quién lo pide (el XML `<owner>`).",
        "expires_at": "Hasta cuándo, si no se renueva.",
    }, "Hasta que se suelta, se borra o se mueve lo bloqueado, o caduca. `updated_at` dice cuándo se renovó."),
    "file_properties": Table("folders", "Lo que un programa le apunta a un archivo o a una carpeta por la unidad de "
                                        "red (`PROPPATCH` de WebDAV). Windows pone así sus fechas y sus atributos.", {
        "id": _ROW,
        "place_key": "El sitio de verdad, como en `file_locks`.",
        "props": "Las propiedades, en JSON: su nombre, con su espacio de nombres, y su XML.",
        "version": "Cómo era el archivo al apuntarlas (fecha y tamaño). Si ha cambiado, las fechas de Windows no se "
                   "devuelven. `NULL` en una carpeta.",
    }, "Mientras exista el archivo; lo sigue al moverlo, al copiarlo y en la papelera. Las de lo que se borró fuera de "
       "StorageWeb las quita cada día la tarea `property_cleanup`."),
    "pending_operations": Table("folders", "Lo que se está moviendo, sustituyendo o borrando ahora mismo. Se apunta "
                                           "antes de empezar, para terminarlo si el servidor se corta a mitad.", {
        "id": _ROW,
        "action": "`move`, `copy` (encima de algo) o `delete`.",
        "user_id": "Quién lo hace.",
        "root_key": _ROOT,
        "rel": "Lo que se mueve, se copia o se borra, dentro de ella.",
        "new_root_key": "La carpeta de destino. `NULL` al borrar.",
        "new_rel": "La ruta que tendrá allí.",
        "incoming_rel": "Con qué nombre se prepara lo nuevo. `NULL` si no se sustituye nada.",
        "aside_rel": "Con qué nombre se aparta lo de antes mientras se sustituye. Al borrar, solo si se restaura algo "
                     "en su lugar y no hay papelera.",
        "place_key": "El sitio de verdad de lo que se mueve o se borra, como en `file_locks`: mientras dura, nadie lo "
                     "bloquea.",
        "new_place_key": "El del destino.",
    }, "Hasta que termina. `updated_at` se renueva mientras dura; la que lleva unos minutos sin renovarse es de un "
       "servidor que se cortó, y se resuelve sola."),

    # ----------------------------------------------------------------------- procesos
    "processes": Table("processes", "Los procesos que están sirviendo, si son varios. Con uno solo, el archivo no "
                                    "existe.", {
        "id": "Un nombre al azar, nuevo en cada arranque.",
        "os_pid": "Su número en el sistema operativo.",
        "is_restoring": "`1` = está restaurando una copia.",
        "is_paused": "`1` = ha parado mientras otro restaura una copia.",
        "in_use": "Lo que tiene ocupado y lo que gasta, en JSON, para las métricas.",
    }, "Mientras sirve."),
    "background_work": Table("processes", "Los trabajos en segundo plano y las búsquedas de cada proceso, para "
                                          "seguirlos y cancelarlos desde otro.", {
        "id": "El del trabajo o el de la búsqueda.",
        "kind": "`job` (un trabajo) o `search` (una búsqueda).",
        "process_id": "El proceso que lo hace.",
        "user_id": "Quién lo pidió.",
        "is_running": "`0` = ha acabado.",
        "cancel_requested": "`1` = alguien ha pedido pararlo. Lo ve quien lo hace.",
        "value": "Cómo va, en JSON.",
    }, "Una hora después de acabar (una búsqueda, diez minutos), o hasta que se quita de la lista."),
    "search_results": Table("processes", "Lo que lleva encontrado cada búsqueda.", {
        "work_id": "De qué búsqueda.",
        "position": "En qué orden se encontró, desde 0.",
        "value": "El archivo o la carpeta, en JSON.",
    }, "Lo que dura su búsqueda."),
    "process_counters": Table("processes", "Los contadores de las métricas de cada proceso, para sumarlos.", {
        "name": "La métrica.",
        "labels": "Sus etiquetas, en JSON.",
        "process_id": "De qué proceso es. Vacío = lo que sumaron los que ya no están.",
        "value": "Lo que lleva contado.",
    }, "Hasta volver a arrancar."),
    "change_marks": Table("processes", "Lo que ha cambiado, para las páginas que se ponen al día solas.", {
        "id": "Crece con cada cambio: la versión de una página es el mayor de lo que mira.",
        "watch_id": "Lo que ha cambiado (una carpeta, la papelera…), como resumen: no dice cuál es.",
    }, "Un día."),
    "claims": Table("processes", "Lo que alguien está haciendo ahora mismo y no puede hacer nadie más a la vez.", {
        "claim_key": "Qué es: el sitio donde se guarda (el mismo desde cualquier carpeta que llegue a él) o una "
                     "tarea de mantenimiento, entre otras.",
        "process_id": "El proceso que lo hace. Si muere, queda libre.",
    }, "Lo que tarda en hacerse."),
    "process_turns": Table("processes", "Quién hace lo que hace un solo proceso.", {
        "name": "`tasks` (las tareas de mantenimiento) o `notifications` (enviar las notificaciones).",
        "process_id": "El que lo hace.",
        "expires_mono": "Hasta cuándo, en segundos desde que arrancó el equipo. Lo renueva mientras sirve; si no, "
                        "pasa a otro.",
    }, "Mientras sirve."),
    "shown_values": Table("processes", "Cómo va lo que hay una vez para todos, para enseñarlo desde cualquiera.", {
        "name": "`tasks` (el programador), `vulnerabilities` (la comprobación de vulnerabilidades) o el nombre de "
                "una ubicación (si está cortada).",
        "value": "Cómo va, en JSON.",
    }, "Hasta volver a arrancar."),
    "written_paths": Table("processes", "Lo que ha escrito StorageWeb: el índice de *Buscar* repasa su carpeta, e "
                                        "Integridad no lo cuenta como cambiado por fuera.", {
        "place": "En qué almacenamiento y carpeta.",
        "rel": "La ruta dentro de `place`.",
        "is_pending": "`1` = el índice todavía no ha repasado su carpeta.",
        "written_mono": "Cuándo se escribió, en segundos desde que arrancó el equipo.",
    }, "Seis horas."),
    "seats": Table("processes", "Los sitios ocupados de lo que tiene un límite entre todos: trabajos, búsquedas, "
                                "operaciones con cada ubicación e intentos de inicio de sesión a medias.", {
        "id": "Uno por sitio.",
        "name": "De qué es: `jobs`, `searches`, una ubicación o la dirección o la cuenta de un intento.",
        "who": "De quién es o de qué clase, para repartir. Vacío si da igual.",
        "process_id": "El proceso que lo ocupa. Si muere, queda libre.",
        "is_waiting": "`1` = espera su turno.",
        "since_mono": "Desde cuándo, en segundos desde que arrancó el equipo.",
    }, "Lo que dura lo que lo ocupa."),
    "folder_usage": Table("processes", "Lo que ocupa cada carpeta con cuota: la última medida y lo apuntado desde "
                                       "entonces.", {
        "folder_key": "La ubicación y la ruta de la carpeta, o la que tenga en común con otras.",
        "used_bytes": "Lo que ocupa.",
        "size_complete": "`0` = no dio tiempo a contarla entera: ocupa al menos eso.",
        "is_stale": "`1` = hay que volver a medirla.",
        "is_unknown": "`1` = todavía no se ha podido medir.",
        "measured_mono": "Cuándo se midió, en segundos desde que arrancó el equipo.",
        "measured_at": "Cuándo se midió.",
        "retry_mono": "Si no se pudo medir, hasta cuándo no se vuelve a probar, en segundos desde que arrancó el "
                      "equipo.",
    }, "Hasta volver a arrancar."),
    "quota_reservations": Table("processes", "Lo que se está guardando ahora en cada carpeta con cuota: ya cuenta, "
                                             "aunque no haya acabado.", {
        "id": "Uno por cada cosa que se guarda.",
        "folder_key": "En qué carpeta (`folder_usage`).",
        "process_id": "El proceso que lo guarda. Si muere, se devuelve.",
        "held_bytes": "Cuánto se ha apartado.",
    }, "Lo que tarda en guardarse."),
    "quota_measures": Table("processes", "Las medidas en marcha, con lo que se escribe y se borra mientras tanto.", {
        "id": "Uno por medida.",
        "folder_key": "De qué carpeta (`folder_usage`).",
        "process_id": "El proceso que la hace.",
        "added_bytes": "Lo que se ha escrito desde que empezó.",
        "removed_bytes": "Lo que se ha borrado desde que empezó.",
        "is_doubtful": "`1` = ha cambiado algo que no se sabe cuánto ocupa: al acabar, se mide otra vez.",
    }, "Lo que dura la medida."),

    # ----------------------------------------------------------------------- enlaces
    "share_links": Table("links", "Los enlaces para compartir con gente sin cuenta.", {
        "id": _ROW,
        "uid": "Identificador público del enlace. No es su dirección.",
        "owner_id": "Quién lo creó. Valen sus permisos de **ahora**, no los de entonces.",
        "token_hash": "SHA-256 del token de la dirección, para encontrarlo.",
        "token_enc": "El token, **cifrado**, para que su dueño pueda volver a copiarlo.",
        "root_key": _ROOT,
        "rel": "Lo que comparte, dentro de ella.",
        "is_dir": "`1` = es una carpeta.",
        "mode": "`download` (ver y descargar) o `upload` (buzón: solo subir).",
        "password_hash": "Hash de la contraseña del enlace, si la tiene.",
        "expires_at": "Cuándo caduca; vacío = nunca.",
        "max_downloads": "Cuántas descargas admite; vacío = sin límite.",
        "downloads": "Cuántas lleva.",
        "uploads": "Cuántos archivos ha recibido.",
        "note": "Nota de quien lo creó.",
        "last_used_at": "Último uso.",
        "revoked_at": "Cuándo se revocó.",
        "revoked_by": "Quién lo revocó.",
        "revoked_by_id": "La cuenta de quien lo revocó.",
        "revoke_reason": "Por qué: `owner`, `admin` o `deleted` (se eliminó lo compartido).",
    }, "Los revocados o caducados, `links.keep_days` días más; `0` = siempre."),
    "share_link_events": Table("links", "Lo que ha pasado con cada enlace. No depende de que el enlace o la cuenta "
                                        "sigan existiendo.", {
        "id": _ROW,
        "link_uid": "El enlace.",
        "owner": "El nombre de su dueño.",
        "owner_id": "La cuenta de su dueño.",
        "target_key": "Lo que compartía: `<clave de la carpeta>:/<ruta>`.",
        "event": "`created`, `updated`, `opened`, `password_failed`, `unlocked`, `download`, `zip`, `upload`, "
                 "`refused` o `revoked`.",
        "rel": "El archivo, dentro de lo compartido.",
        "ip": "Dirección de quien lo usó.",
        "user_agent": "Su navegador o programa.",
        "detail": "Lo demás que se sabe del suceso.",
        "at": "Cuándo.",
    }, "`links.history_keep_days` días; `0` = siempre."),

    # ----------------------------------------------------------------------- lo de cada persona
    "favorites": Table("personal", "Las carpetas y los archivos que cada persona marca con la estrella.", {
        "id": _ROW,
        "user_id": "De quién es.",
        "root_key": _ROOT,
        "rel": "La ruta dentro de ella.",
        "is_dir": "`1` = es una carpeta.",
    }, "Hasta que se quita o se elimina el archivo."),
    "recent_items": Table("personal", "Lo último que cada persona abrió, descargó, subió, copió o editó en la web: una "
                                      "fila por archivo.", {
        "id": "Su número, nuevo cada vez que se usa: dentro del mismo segundo, el mayor es lo último.",
        "user_id": "De quién es.",
        "root_key": _ROOT,
        "rel": "La ruta dentro de ella.",
        "rel_fold": "La ruta sin mayúsculas ni tildes, para buscar.",
        "action": "Lo último que hizo: `download`, `upload`, `edit` o `copy`.",
        "last_used_at": "Cuándo.",
    }, "`storage.recent_keep_days` días; `0` = siempre."),
    "alert_snoozes": Table("personal", "Los avisos del Resumen que cada administrador ha pospuesto.", {
        "user_id": "Quién lo pospuso.",
        "key": "La clave del [aviso](avisos.md).",
        "snoozed_until": "Hasta cuándo no lo ve.",
    }, "Hasta que se reactiva o el aviso se vuelve a posponer. Pasada la fecha, la fila sigue pero no cuenta."),

    # ----------------------------------------------------------------------- papelera
    "trash_items": Table("trash", "Lo borrado de cada carpeta. El archivo está en `.sw-trash/` de esa misma carpeta. "
                                  "La fila no depende de que la cuenta o la carpeta sigan existiendo.", {
        "id": _ROW,
        "uid": "Identificador público.",
        "root_key": _ROOT,
        "owner_id": "Si era de una carpeta personal, de quién.",
        "owner": "Su nombre.",
        "location_uid": "La ubicación donde está; vacío = el disco del servidor.",
        "base": "La ruta de la carpeta de StorageWeb cuando se borró. Con `location_uid`, dice dónde está de verdad.",
        "rel": "Dónde estaba.",
        "name": "Su nombre.",
        "name_fold": "El nombre sin mayúsculas ni tildes, para ordenar y buscar.",
        "ext": "La extensión en mayúsculas, para ordenar por tipo; vacío en carpetas o sin extensión.",
        "is_dir": "`1` = es una carpeta.",
        "size": "Lo que ocupaba, en bytes; en una carpeta, la suma.",
        "size_complete": "`0` = se midió solo una parte: ocupa «al menos» eso.",
        "deleted_at": "Cuándo se borró.",
        "deleted_by": "Quién lo borró.",
        "deleted_by_id": "La cuenta de quien lo borró.",
        "via": "Por dónde se borró: `web`, `webdav`…",
        "job_id": "El trabajo que lo borró, si se borraron varios a la vez.",
        "state": "`trash` (en la papelera) o `purged` (eliminado para siempre).",
        "purged_at": "Cuándo se eliminó para siempre.",
        "purged_by": "Quién lo eliminó.",
        "purged_by_id": "La cuenta de quien lo eliminó.",
        "purge_reason": "Por qué: `user` (quien la ve), `days` o `size` (los límites), `missing` (ya no estaba), "
                        "`direct` (esa carpeta no tiene papelera) o `forever` (se eliminó sin pasar por ella).",
        "stored_rel": "Dónde está dentro de `.sw-trash/`.",
    }, "En la papelera, lo que digan sus límites (`trash.*`); eliminado, lo que la auditoría "
       "(`maintenance.audit_keep_days`)."),
    "trash_favorites": Table("trash", "Las estrellas de lo que está en la papelera, por si se restaura.", {
        "trash_id": "Lo borrado.",
        "user_id": "De quién es la estrella.",
        "root_key": _ROOT,
        "sub": "La ruta dentro de lo borrado; vacío = lo borrado mismo.",
        "is_dir": "`1` = es una carpeta.",
    }, "Lo que esté en la papelera."),
    "trash_usage": Table("trash", "Cuánto hay en la papelera de cada carpeta. La mantienen tres disparadores de "
                                  "`trash_items`: no se escribe desde el código.", {
        "location_uid": "La ubicación, como en `trash_items`.",
        "base": "La ruta, como en `trash_items`.",
        "root_key": _ROOT,
        "owner_id": "Si es una carpeta personal, de quién.",
        "owner": "Su nombre.",
        "items": "Cuántos elementos hay.",
        "size": "Cuánto ocupan, en bytes.",
        "partial_items": "Cuántos están sin terminar de medir.",
    }, "Mientras quede algo en esa papelera."),

    # ----------------------------------------------------------------------- buscador
    "finder_folders": Table("finder", "Las carpetas de cada almacenamiento y cuándo se miraron por última vez.", {
        "place": _PLACE,
        "rel": "La carpeta; vacío = la raíz.",
        "listed_at": "Cuándo se listó por última vez; vacío = nunca.",
        "dirty": "`1` = algo ha cambiado y hay que volver a listarla.",
    }, "Se puede vaciar: el índice se rehace solo."),
    "finder_files": Table("finder", "Los archivos y las carpetas del índice: lo que se "
                                    "busca sin abrir nada, y su huella.", {
        "id": _ROW,
        "place": _PLACE,
        "rel": "La ruta dentro de él.",
        "parent": "La carpeta que lo contiene.",
        "name": "El nombre.",
        "name_fold": "El nombre sin mayúsculas ni tildes.",
        "ext": "La extensión.",
        "is_dir": "`1` = es una carpeta.",
        "size": "Tamaño en bytes.",
        "mtime": "Fecha del archivo según su almacenamiento, en segundos desde 1970.",
        "text_state": "Si se ha leído su texto: vacío = todavía no, `done` = sí, `none` = "
                      "no tiene, `skip` = no se guarda.",
        "etag": "Marca de cambio del almacenamiento (S3, Azure, WebDAV).",
        "storage_id": "Identificador que sobrevive a moverlo o renombrarlo.",
        "head_hash": "SHA-256 de los primeros 64 KB, solo de los que comparten tamaño con otro.",
        "hash": "La huella del contenido.",
        "hash_kind": "Cuál es: `sha256` (la calcula StorageWeb) o la del servicio (`md5`, `sha1`, `s3-etag`).",
        "gone_at": "Cuándo dejó de estar; se guarda un rato por si aparece en otro sitio.",
        "verified_at": "La última vez que se leyó entero y coincidía con su huella.",
    }, "Lo que exista el archivo, y `finder.gone_keep_hours` más."),
    "finder_text": Table("finder", "El texto de dentro de los archivos. Es una tabla virtual FTS5 (trigramas): "
                                   "`rowid` es el `id` de `finder_files`. SQLite crea para ella otras cinco, "
                                   "`finder_text_*`, que no se tocan.", {
        "body": "El texto sin mayúsculas ni tildes, para buscar.",
        "raw": "El texto tal cual, para enseñar el trozo que coincide.",
    }, "Lo que dure su archivo en el índice."),
    "finder_moves": Table("finder", "Los archivos que el índice reconoció en otro sitio, movidos o renombrados, desde "
                                    "StorageWeb o fuera.", {
        "id": _ROW,
        "place": _PLACE,
        "rel": "Dónde estaba.",
        "new_rel": "Dónde está.",
        "at": "Cuándo se vio.",
    }, "`finder.moves_keep_days` días; `0` = siempre."),

    # ----------------------------------------------------------------------- integridad
    "integrity_events": Table("integrity", "Lo que hay que revisar en *Integridad*, un caso por fila.", {
        "id": _ROW,
        "kind": "`modified` o `created` (fuera de StorageWeb), `mismatch` (mismo tamaño y fecha, otro contenido), "
                "`mass` (muchos cambios en poco tiempo) o `review` (en cuarentena a mano).",
        "place": _PLACE,
        "root_key": _ROOT,
        "root_label": "El nombre visible que tenía la carpeta.",
        "rel": "El archivo; vacío en `mass`, que es la carpeta.",
        "seen_at": "Cuándo se vio.",
        "changed_at": "Cuándo cambió el archivo.",
        "before_size": "Tamaño de lo último comprobado bien.",
        "before_mtime": "Su fecha.",
        "before_hash": "Su huella.",
        "before_verified_at": "Cuándo se comprobó.",
        "after_size": "Tamaño de ahora.",
        "after_mtime": "Fecha de ahora.",
        "after_hash": "Huella de ahora.",
        "count": "En `mass`, cuántos archivos.",
        "detail": "En `mass`, los datos del cambio (JSON); en `review`, quién lo puso.",
        "state": "`open` o `closed`.",
        "closed_reason": "`accepted` (*Es correcto*) o `gone` (el archivo ya no está).",
        "closed_at": "Cuándo se cerró.",
        "closed_by": "Quién lo cerró.",
        "closed_by_id": "La cuenta de quien lo cerró.",
    }, "Abierto, hasta que se cierra; cerrado, `integrity.closed_keep_days` días más (`0` = siempre)."),
    "integrity_activity": Table("integrity", "Cuántos archivos han cambiado fuera de StorageWeb o se han comprobado, "
                                             "por trozos de 10 minutos.", {
        "place": _PLACE,
        "bucket": "El trozo, en UTC (`2026-12-05T02:40`).",
        "kind": "`modified`, `created`, `removed`, `verified` o `mismatch`.",
        "count": "Cuántos.",
    }, "`integrity.activity_keep_days` días; `0` = siempre."),
    "advisory_checks": Table("integrity", "Cada comprobación de vulnerabilidades de las bibliotecas.", {
        "id": _ROW,
        "at": "Cuándo acabó.",
        "packages": "Bibliotecas comprobadas.",
        "vulnerable": "Cuántas tienen vulnerabilidades.",
        "advisories": "Vulnerabilidades en total.",
        "ready": "Bibliotecas listas para actualizar.",
        "wait": "Bibliotecas con una versión nueva que aún no cumple el plazo.",
        "data": "El detalle de cada una (JSON).",
    }, "`vulnerabilities.history_keep_days` días; `0` = siempre."),

    # ----------------------------------------------------------------------- operación
    "audit_log": Table("operation", "La [auditoría](auditoria.md): quién ha hecho qué.", {
        "id": _ROW,
        "at": "Cuándo pasó.",
        "username": "Quién lo hizo: el nombre que tenía entonces.",
        "user_uid": "Quién lo hizo, por su uid, que no cambia.",
        "action": "Qué hizo ([las acciones](auditoria.md)).",
        "target": "Sobre qué: una ruta, una cuenta, un ajuste…",
        "target_uid": "Si es sobre una persona, su uid.",
        "ip": "Desde qué dirección.",
        "detail": "Lo demás, como `clave=valor`.",
        "level": "`debug`, `info`, `warning`, `error` o `critical`.",
    }, "`maintenance.audit_keep_days` días; `0` = siempre."),
    "notifications": Table("operation", "La cola de notificaciones y su historial: una fila por suceso y canal.", {
        "id": _ROW,
        "event": "El [tipo de notificación](../administracion/sistema/notificaciones.md#que-se-avisa).",
        "channel": "`email`, `teams`, `telegram` o `webhook`.",
        "audience": "`admin` (a los destinatarios del canal) o `user` (a una persona).",
        "user_id": "A quién, si es personal.",
        "dedupe_key": "Lo que identifica el suceso, para no repetirlo.",
        "payload": "Los datos para escribirla (JSON).",
        "state": "`pending`, `sent`, `failed` (agotó los intentos) o `skipped` (no había a quién enviarla).",
        "tries": "Cuántas veces se ha intentado.",
        "next_try_at": "Cuándo se vuelve a intentar.",
        "sent_at": "Cuándo salió.",
        "recipient": "A quién se envió.",
        "error": "El último fallo.",
    }, "`notifications.history_keep_days` días; `0` = siempre."),
    "maintenance_runs": Table("operation", "Las últimas ejecuciones de cada tarea de mantenimiento, enteras.", {
        "id": _ROW,
        "task": "La clave de la tarea.",
        "started_at": "Cuándo empezó.",
        "finished_at": "Cuándo acabó.",
        "duration_seconds": "Cuánto tardó.",
        "by_hand": "`1` = la lanzó una persona con *Ejecutar ahora*.",
        "result": "Lo que encontró: cifras, notas y error (JSON).",
    }, "Las últimas `maintenance.max_history_runs` de cada tarea."),
    "maintenance_hours": Table("operation", "El resumen por hora de las tareas de mantenimiento.", {
        "task": "La clave de la tarea.",
        "hour": "La hora, en punto y en UTC.",
        "runs": "Cuántas veces se ejecutó.",
        "fixed": "Cuántas cambiaron algo.",
        "warn": "Cuántas dejaron algo por revisar.",
        "failed": "Cuántas fallaron.",
        "manual_runs": "Cuántas se lanzaron a mano.",
        "duration_seconds": "Lo que tardaron en total.",
        "figures": "La suma de cada cifra (JSON).",
    }, "`maintenance.summary_keep_days` días; `0` = siempre."),
    "metrics_reads": Table("operation", "Quién lee `/metrics`, sumado por hora.", {
        "hour": "La hora, en punto y en UTC.",
        "ip": "Desde qué dirección.",
        "access_method": "Cómo entró: `token`, `network`, `local` o `refused`.",
        "reason": "Si se rechazó, por qué: `token_invalid` o `network_not_allowed`; vacío = se dejó leer.",
        "reads": "Cuántas lecturas.",
        "duration_seconds": "Lo que se tardó en responder, en total.",
        "bytes": "Lo que se envió, en total.",
        "user_agent": "El programa de la última lectura.",
        "last_at": "Cuándo llegó la última.",
    }, "`metrics.reads_keep_days` días; `0` = siempre."),
}
