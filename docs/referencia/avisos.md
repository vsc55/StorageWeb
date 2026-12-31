# Avisos del Resumen

Todo lo que puede decir el [Resumen](../administracion/index.md) de la administración, cuándo sale cada aviso y qué hacer. Un aviso no se cierra: desaparece solo cuando se arregla lo que lo causa.

La **clave** es la que lleva la auditoría al posponerlo (`alert_snoozed`). Las que acaban en `:…` llevan detrás de qué ubicación, credencial, método o canal se trata.

## Los tonos

| Tono | Qué significa | Cuenta en el número rojo | Llega por las [notificaciones](../administracion/sistema/notificaciones.md#que-se-avisa) | Se puede posponer |
|---|---|---|---|---|
| **Urgente** (`bad`) | Algo ya no funciona o hay un riesgo ahora | Sí | Sí | No |
| **Atención** (`warn`) | Hay que arreglarlo pronto | Sí | Sí | 1, 7 o 30 días |
| **Informativo** (`info`) | Una sugerencia o algo pendiente sin prisa. Casi todos ponen un punto ámbar en su página del menú | No | No | 1, 7 o 30 días |

Posponer uno solo lo esconde para quien lo pospone, no para los demás administradores ni en las notificaciones.

## Inicio de sesión y cuentas

| Aviso | Clave | Tono | Cuándo sale | Qué hacer |
|---|---|---|---|---|
| El secreto de cliente de Entra ID caduca en… días | `secret_expiring:…` | Atención; urgente con 7 días o menos | Faltan 30 días o menos (*Avisar antes de que caduque el secreto (días)*, en su pestaña). También con el método desactivado | [Renovarlo](../administracion/personas/entra-id.md#caducidad-y-renovacion-del-secreto) |
| El secreto de cliente de Entra ID ha caducado | `secret_expired:…` | Urgente | Pasó su fecha: nadie puede entrar con Microsoft | Igual. Mientras tanto, entra con una cuenta local de administrador |
| El certificado de firma de… caduca en… días, o ha caducado | `saml_certificate:…` | Atención; urgente con 7 días o menos, o caducado | El certificado del proveedor SAML está a punto de caducar | Volver a [leer sus metadatos](../administracion/personas/saml.md#la-pestana-de-cada-proveedor) cuando el proveedor publique el nuevo |
| *(El nombre del método)* | `auth_state:…` | Atención o informativo | El proveedor de OpenID Connect no contesta o al de SAML le faltan los metadatos (atención); LDAP va sin cifrar o sin comprobar el certificado (informativo) | Abrir su pestaña en *Seguridad → Inicio de sesión*: [OpenID Connect](../administracion/personas/oidc.md), [SAML](../administracion/personas/saml.md), [cifrado de LDAP](../administracion/personas/ldap.md#el-cifrado) |
| … está activado pero aquí no puede funcionar | `auth_unavailable:…` | Atención | Al servidor le falta lo que ese método necesita (una biblioteca, o PAM fuera de Linux) | El aviso dice qué falta: instálalo o desactiva el método |
| No hay ningún método de inicio de sesión activado | `auth_none` | Informativo | Todos están desactivados o no funcionan aquí | Activar uno en [*Seguridad → Inicio de sesión*](../administracion/seguridad/inicio-sesion.md) **antes de cerrar tu sesión** |
| … cuentas aún deben la verificación en dos pasos | `mfa_owed` | Informativo | La política la exige y esas cuentas activas no la tienen | Nada: se les pide al entrar. Quiénes son, en [*Dos pasos*](../administracion/seguridad/verificacion.md) |
| Las cuentas nuevas son administradoras | `default_role_admin` | Informativo | El rol de las cuentas nuevas es *Administrador* | Elegir otro en [*Acceso → Roles*](../administracion/personas/roles.md#roles-propios) |
| No se comprueban las contraseñas comunes | `password_check_off` | Informativo | `security.password_reject_common` está apagado | Encenderlo en [*Seguridad → Contraseñas*](../administracion/seguridad/contrasenas.md) |
| … tokens de API de administración valen | `admin_tokens` | Atención | Hay alguno que vale. Sale **siempre** que lo haya: con él, un programa lo puede administrar todo | Revocar los que no se usen; si hace falta, posponer el aviso |
| … tokens de API sin usar desde hace más de… días | `tokens_unused` | Informativo | Nadie los usa desde hace `security.api_token_unused_days` días (90; `0` = sin aviso) | [Revocarlos](../administracion/personas/sesiones.md#cerrar-sesiones-y-revocar-tokens) |

## Seguridad

| Aviso | Clave | Tono | Cuándo sale | Qué hacer |
|---|---|---|---|---|
| Posible cifrado de archivos (ransomware) en «…» | `integrity_mass_changed` | Urgente | Muchos archivos de una carpeta cambiaron fuera de StorageWeb en pocos minutos | Desconectar del servidor los equipos que escriben ahí **antes** de mirar nada más, y seguir en [Integridad](../administracion/seguridad/integridad.md) |
| … archivos cuyo contenido ya no coincide con su huella | `integrity_mismatch` | Urgente | Mismo tamaño y fecha, otro contenido: un fallo del disco o una manipulación | Revisar el disco y recuperar el archivo de una copia |
| … archivos cambiados fuera de StorageWeb | `integrity_modified` | Atención | Cambiaron, aparecieron o desaparecieron sin pasar por StorageWeb | [Revisarlos](../administracion/seguridad/integridad.md) y aceptar los que sean correctos |
| … archivos en cuarentena a mano | `integrity_review` | Informativo | Un administrador puso su carpeta en cuarentena | Aceptarlos: siguen bloqueados hasta entonces |
| … vulnerabilidades conocidas en las bibliotecas instaladas | `vulnerable_packages` | Atención; urgente si alguna es alta o crítica | Las encontró la última comprobación | [Actualizar](../administracion/seguridad/vulnerabilidades.md) y volver a comprobar |
| … bibliotecas listas para actualizar | `ready_to_update` | Informativo | Su versión nueva ya pasó el plazo de espera | Actualizarlas cuando convenga |
| … bibliotecas con versión nueva esperando | `waiting_to_update` | Informativo | Hay versión nueva, pero es demasiado reciente | Nada: el aviso dice cuándo estará lista la primera |
| La credencial «…» ya tenía que estar cambiada | `credential_late:…` | Urgente | Pasó la fecha en la que tocaba cambiarla | Cambiarla en el servicio y en [*Seguridad → Credenciales*](../administracion/seguridad/credenciales.md) |
| Cambia pronto la credencial «…» | `credential_due:…` | Atención | Está dentro de sus días de aviso | Igual |
| La credencial «…» no entra | `credential_failing:…` | Atención | Su última prueba falló en alguno de los sitios que la usan | El aviso dice dónde: revisar la contraseña o la clave y probarla |
| El bloqueo automático de IPs está apagado | `blocking_off` | Informativo | `security.ip_ban_enabled` está apagado | Encenderlo en [*Seguridad → Bloqueos*](../administracion/seguridad/intentos.md#bloqueo-de-ips) |
| Los intentos fallidos parecen venir de un proxy | `blocking_proxy` | Informativo | En 24 horas hubo al menos 20 fallos y 8 de cada 10 vienen de una dirección de este equipo o de una red privada | Decirle a StorageWeb que se fíe de ese proxy ([HTTPS y proxies](../instalacion/https.md)): si no, al bloquear una dirección se bloquea a todos |
| … bloqueos automáticos por revisar | `blocking_review` | Informativo | Hay direcciones bloqueadas por StorageWeb, aún activas, que nadie ha visto | Marcarlas como vistas o quitarlas |
| Cuentas que ahora no pueden entrar | `blocking_accounts` | Informativo | Hay cuentas bloqueadas, o frenadas un rato por intentos fallidos | Desbloquearlas o esperar |
| Las notificaciones de los bloqueos no le llegan a nadie | `blocking_unheard` | Informativo | Ningún canal encendido lleva *IP bloqueada* ni *Inicio de sesión bloqueado* | Elegir uno en [*Qué se avisa*](../administracion/sistema/notificaciones.md#que-se-avisa) |
| Servicio cerrado: … | `service_closed:…` | Informativo | Alguien cerró la API, WebDAV o los enlaces para compartir | Abrirlo en *Seguridad → Bloqueos* cuando toque |
| La auditoría no está llegando al SIEM | `audit_forward_failing` | Atención | El último envío falló | El aviso lleva el error: revisar la dirección y el puerto en [*Seguridad → Auditoría*](../administracion/seguridad/auditoria.md) |

## Archivos y espacio

| Aviso | Clave | Tono | Cuándo sale | Qué hacer |
|---|---|---|---|---|
| La carpeta compartida «…» no existe en el servidor | `share_missing` | Atención | No está en el disco. No sale con `storage.create_shares`, que las crea, ni en las ubicaciones remotas | Montar el disco que falta o corregir su ruta en [*Carpetas compartidas*](../administracion/acceso/carpetas.md) |
| Alguna carpeta del disco del servidor no se abre | `server_disk_folders` | Atención | Una carpeta en uso está fuera de las permitidas, o una personal no existe o no se puede escribir | Revisar las [carpetas permitidas](../administracion/sistema/ubicaciones.md) y los permisos del usuario del servicio |
| El disco del servidor no tiene carpetas permitidas | `server_disk_open` | Informativo | Vale cualquier carpeta del servidor | Permitir solo las que se usan |
| Queda poco espacio en el disco del servidor | `server_disk_space` | Atención | Un disco con algo de StorageWeb está al 90 % o más | Hacer sitio: con el disco lleno no se puede subir y, si es el de los datos, tampoco guardar nada |
| Queda poco espacio en «…» | `location_space:…` | Atención | A la [ubicación](../administracion/sistema/ubicaciones.md) le queda menos del 10 % libre (`low_space_percent`; `0` = sin aviso) | Hacer sitio o ampliar la ubicación. Con historial, el aviso calcula cuándo se llenará |
| «…» no conecta | `location_failing:…` | Atención | Falló su última prueba. No sale si está en mantenimiento | El aviso lleva el error: revisar el servidor, la red y la credencial |
| «…» está en mantenimiento, o en solo lectura por ahora | `location_mode:…` | Informativo | Alguien la puso así | Volver a abrirla cuando toque |
| Alguna carpeta pasa de su cuota | `quota_over` | Atención | Ocupa más de lo que tiene | Ampliar la [cuota](../administracion/acceso/cuotas.md) o pedir que se haga sitio: ahí no se puede subir |
| Alguna carpeta está cerca de su cuota | `quota_near` | Informativo | Pasa del 90 % (`quotas.warn_percent`) | Igual, sin prisa |
| La papelera de… carpetas está casi llena | `trash_near_limit` | Atención | Pasa del 90 % de su límite de tamaño | Subir el límite o vaciarla: al llegar, la limpieza elimina lo más antiguo **para siempre** ([Papelera](../administracion/sistema/papelera.md)) |
| Solo los administradores ven la papelera | `trash_only_admins` | Informativo | Ningún otro rol tiene *Ver la papelera*: nadie más puede restaurar lo que borró | Dar ese [permiso](permisos.md) a un rol |

## Sistema

| Aviso | Clave | Tono | Cuándo sale | Qué hacer |
|---|---|---|---|---|
| La última copia no se ha podido enviar fuera del servidor | `backup_offsite_failed` | Urgente | Falló el último envío | El aviso lleva el error: revisar el destino en [*Copias de seguridad*](../administracion/sistema/copias.md) |
| No se están haciendo las copias automáticas | `backup_stale` | Atención | La más nueva tiene más del doble de lo que hay entre una y otra | Mirar la tarea en [*Mantenimiento*](../administracion/sistema/mantenimiento.md) y el [registro](../operacion/registros.md) |
| Ninguna copia de seguridad se puede restaurar aquí | `backups_unusable` | Atención | Todas son de otra versión o están dañadas | Crear una nueva ahora |
| Faltan los archivos de… copias | `backups_missing` | Atención | Se borraron o se movieron fuera de StorageWeb | Devolverlos a su sitio o quitarlas de la lista |
| … tareas que revisar | `maintenance_review` | Informativo | Su última vuelta acabó con avisos o con un error | Abrirlas en [*Mantenimiento*](../administracion/sistema/mantenimiento.md) |
| Las tareas programadas no están en marcha | `scheduler_stopped` | Informativo | El programador está parado: ni copias, ni limpiezas, ni índice | Reiniciar el servicio |
| El índice de búsqueda no se mantiene al día | `finder_index_off` | Atención | Se busca con el índice, pero su tarea está en *Nunca* | Darle una frecuencia: sin él, Integridad tampoco ve lo que cambia por fuera ([Buscador](../administracion/sistema/buscador.md)) |
| La tarea del índice de búsqueda falló | `finder_index_failed` | Atención | Su última vuelta acabó con un error | El aviso lo dice |
| El índice de búsqueda no se está poniendo al día | `finder_index_stale` | Atención | Lleva tres vueltas sin acabar ninguna (una hora como mínimo) | Mirar si el programador está parado o la tarea, atascada |
| *(Lo que falla en la red)* | `network` | Atención o urgente | La petición con la que se abre la página llega mal: sin HTTPS, por un proxy en el que no se confía, con la cookie insegura… Comparten clave: posponer uno los pospone todos. Solo salen aquí: no llegan por las notificaciones | [HTTPS y proxies](../instalacion/https.md) |
| No hay dirección pública | `public_url_missing` | Informativo | `network.public_url` está vacío | Ponerla: la usan las notificaciones, las passkeys y *Abrir en VS Code* |
| Las notificaciones no llegan por… | `notify_failing:…` | Atención | Falló el último envío de un canal encendido | El aviso lleva el error; probar el canal en [*Notificaciones*](../administracion/sistema/notificaciones.md#los-canales) |
| El secreto de la aplicación de correo caduca en… días, o caducó | `notify_mail_secret` | Atención; urgente si caducó | Se envía por Microsoft 365 con una aplicación y le quedan 30 días o menos (`notifications.email.graph_secret_warn_days`) | [Renovarlo](../administracion/sistema/notificaciones.md#microsoft-365) |
| Falta… componente | `components_missing` | Atención | Falta una biblioteca necesaria, o una de JavaScript no es la original | Volver a instalar StorageWeb con sus dependencias |
| Los metadatos instalados son de otra versión | `components_stale` | Informativo | El paquete de Python no se reinstaló al cambiar el código | Volver a instalarlo |
| El esquema de la base de datos está atrasado | `schema_behind` | Atención | Falta aplicar alguna migración | Reiniciar el servicio, que las aplica al arrancar; si sigue, mirar el [registro](../operacion/registros.md) |
| La base de datos está en un disco de red | `database_on_network` | Atención | `storageweb.db` está en NFS, SMB u otro disco compartido (el aviso dice cuál): SQLite no puede proteger ahí lo que escribe | [Pasarla a un disco del servidor](rutas.md#la-base-de-datos-en-un-disco-del-servidor). Los archivos de los usuarios sí pueden estar en uno de red |
| … carpetas de StorageWeb tienen problemas | `data_folders` | Atención | Una de sus carpetas de datos no existe o no se puede escribir | Revisar la ruta y los permisos ([Rutas](rutas.md)) |
| A las aplicaciones les falta algo | `apps_missing` | Informativo | No hay dirección pública, no es HTTPS o están apagados los tokens de API o WebDAV | Lo que diga el aviso, en [*API y WebDAV*](../administracion/seguridad/aplicaciones.md). Si no se usan aplicaciones, posponerlo |
| La última prueba de WebDAV falló | `webdav_check_failed` | Informativo | Falló *Probar la conexión* en *API y WebDAV* | El aviso lleva el error; al arreglarlo, volver a probar |
| VS Code no puede sincronizar: WebDAV está apagado | `vscode_no_webdav` | Informativo | `security.webdav_enabled` está apagado | Encenderlo si alguien usa la [extensión](../administracion/seguridad/vscode.md) |
| Esta instalación no trae la extensión de VS Code | `vscode_unknown` | Informativo | No se encuentra el archivo de la extensión | Instalar StorageWeb desde un paquete que la traiga |
| Las miniaturas están encendidas, pero no se puede hacer ninguna | `thumbnails_unavailable` | Informativo | Falta la biblioteca Pillow | Instalar el [extra](dependencias.md#extras-opcionales) `thumbnails` o apagarlas |
| Ya nadie lee las métricas | `metrics_silent` | Informativo | Antes se leían y llevan más de 30 minutos sin que nadie las pida | Mirar si Prometheus está parado o cambió su token ([Monitorización](../administracion/sistema/monitorizacion.md)) |
| … ajustes están bloqueados | `locked` | Informativo | Están fijados en `config.json` o en el entorno | Nada: es para saber por qué no se cambian desde la web |
