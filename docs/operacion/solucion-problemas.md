# Solución de problemas

Para quien administra el servidor. Los mensajes que ven las personas al usarlo, con qué significan, están en
[Preguntas frecuentes y mensajes](../uso/preguntas-frecuentes.md).

## Dónde mirar

| | |
|---|---|
| Log del servicio | `journalctl -u storageweb -f` · Docker: `docker logs -f storageweb` · Windows: `C:\StorageWeb\data\logs\service.log` · OpenRC: `/var/log/storageweb/storageweb.log`. Qué lleva y cómo buscar en él, en [Registros](registros.md) |
| Estado | `curl -s http://127.0.0.1:8080/healthz` → `{"status": "ok"}` (`restoring` mientras se restaura una copia) |
| Configuración efectiva | *Sistema → Información → Configuración efectiva*. `storageweb-admin config-check` comprueba solo `config.json` y el entorno |
| Qué es esta instalación | *Sistema → Información*: versión, cómo se ejecuta (servicio de Windows, contenedor, systemd…), desde cuándo, máquina, hora del servidor, base de datos (versión del esquema), carpetas (si existen, si se pueden escribir y el espacio libre) y las bibliotecas instaladas. **Descargar el informe** (texto o JSON, sin secretos) para adjuntarlo a una incidencia. Cada pestaña, explicada en [Primera configuración](../instalacion/configuracion.md#capas-de-configuracion) |
| Quién hizo qué | `storageweb-admin audit-list --limit 50 [--username ana]` o *Seguridad → Auditoría* |

## Inicio de sesión

**Introduzco bien la contraseña y vuelvo a la página de login, sin error.**
: La cookie de sesión no llega: `session.cookie_secure = true` y se accede por HTTP. Usa HTTPS o, solo para pruebas en localhost, pon `cookie_secure` a `false`.

**«Demasiados intentos fallidos».**
: Si dice *inténtalo de nuevo en N segundos*, es la espera de la cuenta tras unos fallos (cada uno hace esperar el doble, hasta un minuto): basta con esperar esos segundos. Si dice *Espera unos minutos*, es un bloqueo (`security.block_minutes`): de la IP tras `security.ip_max_failures` fallos o de la cuenta tras `security.account_max_failures`. Espera, o quítalo: *Quitar el freno* en *Seguridad → Bloqueos → Ahora* o, sin entrar, `storageweb-admin throttle-remove <ip o cuenta>` (`--all`, todo). Reiniciar ya no lo quita: los fallos se guardan en la base de datos. Si todos los usuarios aparecen bloqueados a la vez, puede que `behind_proxy` esté apagado detrás de un proxy: todas las peticiones parecen venir de la IP del proxy.

**Nadie puede entrar después de cambiar los ajustes web** (por ejemplo, desactivaste el login local y Entra ID está mal configurado).
: `sudo storageweb-admin settings-reset` descarta los ajustes web sin reiniciar: vuelven los valores predeterminados, salvo lo que fijan `config.json` y las variables de entorno.

**No hay ningún administrador.**
: `sudo storageweb-admin user-create admin --role admin`, o promociona uno existente con `user-update <usuario> --role admin`.

**Errores de Microsoft Entra ID.**
: Ver la tabla de errores en [Entra ID](../administracion/personas/entra-id.md#errores-frecuentes).

**El login con usuarios del sistema (PAM) siempre falla.**
: Comprueba estas tres cosas: que está instalado `python-pam`; que el usuario del servicio puede leer `/etc/shadow` (grupo `shadow`); y que el usuario pertenece a `allowed_groups`, si lo definiste. El log indica `auth.pam is on but the python-pam package is missing` o `no pertenece a allowed_groups`.

## Archivos

**«La carpeta configurada no existe en el servidor».**
: La ruta de la carpeta compartida no existe. Créala con permisos para el usuario del servicio, o activa `storage.create_shares`. El log del servicio dice cuál es y dónde debería estar: `The folder … cannot be opened` (como mucho, una vez cada 10 minutos por carpeta).

**«El servicio no tiene permisos para leer esta carpeta»** o errores al escribir.
: El usuario `storageweb` (uid 10001 en Docker) no tiene permisos sobre la ruta. Corrige el propietario o las ACL. Con systemd, comprueba además que la ruta está en `ReadWritePaths` y no la oculta `ProtectHome` ([cómo añadirla](../instalacion/configuracion.md#carpetas-compartidas)).

**`413 Request Entity Too Large` al subir.**
: Lo devuelve el proxy: en nginx, `client_max_body_size`; en Apache, `LimitRequestBody` (desde la 2.4.54 limita a 1 GB de forma predeterminada). Debe ser al menos 33 MB para las subidas por partes, y al menos `server.max_request_mb` para la subida sin JavaScript y la unidad de red.

**«El archivo supera el máximo permitido».**
: `uploads.max_file_size_mb`.

**«No hay espacio suficiente en el servidor» (507).**
: El disco no tiene espacio para el archivo más un margen de 64 MB.

**Las descargas grandes se cortan en torno a 1 GB.**
: Faltan `proxy_buffering off` y `proxy_max_temp_file_size 0` en nginx.

**Con Apache, las subidas lentas fallan a los 20 s (408 o conexión cortada).**
: `mod_reqtimeout` corta un cuerpo de petición que llega despacio. Pon `RequestReadTimeout header=20-40,MinRate=500 body=300,MinRate=1` (está en la plantilla).

**Quedan archivos `.sw-upload-*.part`.**
: Son subidas interrumpidas. Se borran solos a las 24 horas de inactividad (`uploads.keep_unused_hours`, en *Sistema → Mantenimiento → Cuánto se guarda*): lo hace la tarea *Subidas a medias*, cada hora, y también quien empieza otra subida. Se pueden borrar a mano con el servicio en marcha.

## Servicio

**No arranca: `Error de configuración: …`.**
: El mensaje indica la opción incorrecta. Valida con `storageweb-admin config-check`.

**No arranca: «La base de datos … es de una versión anterior de StorageWeb y no se puede actualizar».**
: Es de la 0.9.0 o anterior. Con el servicio parado, mueve `<data_dir>/storageweb.db` a otra carpeta y vuelve a arrancar: se crea una nueva, y hay que volver a crear las cuentas y los ajustes. Los archivos de las carpetas no se tocan.

**No arranca: «La base de datos … está bloqueada y no se puede usar».**
: La tiene abierta otro programa, o está en un disco de red que no sabe bloquear archivos. Muévela a un disco del servidor: [cómo](../referencia/rutas.md#la-base-de-datos-en-un-disco-del-servidor).

**No arranca: «No se puede usar la base de datos postgresql://…» (o `mysql://…`).**
: El mensaje acaba con el motivo que da el servidor: no contesta, la contraseña no vale, el certificado no se puede comprobar o es una versión que no se admite. Las direcciones, los permisos y los certificados están en [Base de datos en un servidor](../instalacion/base-de-datos.md). «Falta la biblioteca para conectar» pide instalar su [extra](../instalacion/index.md#extras-opcionales).

**El índice de *Buscar* está dañado, o quieres empezarlo de cero.**
: Si no se puede abrir, StorageWeb lo crea de nuevo al arrancar y lo dice en el registro (`The search index … cannot be used`). A mano: con el servicio parado, borra `storageweb-finder.db`, `storageweb-finder.db-wal` y `storageweb-finder.db-shm`, que están junto a la base de datos. La tarea *Índice de búsqueda* lo vuelve a llenar. Se pierden también las huellas de *Integridad*: las nuevas dan por bueno lo que haya en ese momento.

**No arranca: «La base de datos … es de una versión más nueva de StorageWeb».**
: Se ha instalado una versión anterior a la que había. Vuelve a instalar la más nueva o, si quieres quedarte en la anterior, [vuelve atrás con una copia](../instalacion/actualizacion.md#volver-a-la-version-anterior).

**No arranca: «Un secreto no se puede descifrar con esta clave de cifrado».**
: Hay un secreto cifrado (`enc:v1:…`) en `config.json` o en una variable, y la clave de este servidor no es la que lo cifró. Pasa al traer el `config.json` de otro servidor. Recupera la clave de entonces o cifra el secreto otra vez con `storageweb-admin secret-encrypt` ([Recuperar el servidor](recuperacion.md)).

**El servidor se ha perdido.**
: Ver [Recuperar el servidor](recuperacion.md).

**Docker: el contenedor queda `unhealthy`.**
: Revisa `docker logs`. Si cambiaste el puerto en `config.json`, define también `STORAGEWEB_PORT` para que el healthcheck use el mismo.

**«El servidor está ocupado» (503).**
: Algo ha llegado a su tope: los ZIP y las ubicaciones remotas, las carpetas enormes por la unidad de red o lo que espera en segundo plano. *Sistema → Mantenimiento → En segundo plano* dice cuál y cuántas peticiones se han quedado sin sitio. Si pasa a menudo y hay procesadores libres, pon [más procesos](../instalacion/configuracion.md#varios-procesos).

**«La ubicación … no responde» (503).**
: El otro servidor no contesta. Tras tres fallos seguidos se le deja de preguntar 30 segundos, y vuelve sola. *Sistema → Almacenamiento* dice cuál y por qué: [Si una no responde](../administracion/sistema/ubicaciones.md#si-una-no-responde).

**«Demasiado que guardar a la vez» (503), o `database is locked` en el registro.**
: Un cambio ha esperado 10 segundos a la base de datos. Suele ser otro programa que la tiene bloqueada, por ejemplo una copia manual con `sqlite3`: usa `storageweb backup-create`, que no bloquea. Si no, el disco es muy lento.
