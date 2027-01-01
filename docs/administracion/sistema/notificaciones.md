# Notificaciones

StorageWeb puede avisar de lo que pasa sin que nadie tenga que entrar en la web: una IP bloqueada, una copia automática que falla, el secreto de Entra ID a punto de caducar, una carpeta compartida que ya no existe… Se avisa por **correo** (por un servidor SMTP o por **Microsoft 365**), en un canal de **Microsoft Teams**, por **Telegram** o con un **webhook** propio. Además, cada persona puede recibir por correo o por Telegram lo que tiene que ver con ella: las [notificaciones personales](#notificaciones-personales).

Todo se configura en *Sistema → Notificaciones*, con una pestaña para ver cómo va ([*Ahora*](#ahora)), una por canal y otras para qué se avisa, las notificaciones personales y el historial. De forma predeterminada no hay ningún canal encendido, así que no se envía nada. La franja de arriba dice por dónde se avisa ahora, el canal que no llega y lo enviado en los últimos 7 días.

## Ahora

La pestaña **Ahora** resume lo enviado en un periodo (24 horas, 7 días, 30 días o todo; los que caben en lo que se guarda del [historial](#el-historial)):

- **Cuatro cifras**: las enviadas (y cuántas eran personales), las que esperan ahora mismo, las que fallaron y por qué canal, y las que no se enviaron y por qué.
- **Cada día** (o cada hora), un gráfico con cómo acabó cada envío.
- **Por canal**: cuántas salieron por cada uno, cuántas fallaron y si ahora llega.
- **Lo que más se avisa**.
- **Qué ha pasado**: cada notificación una vez, con los canales por los que salió y, si por alguno no llegó, el motivo. Las iguales y seguidas van en una línea.

![Sistema → Notificaciones → Ahora: las cifras, lo de cada día, cómo va cada canal y lo que ha pasado](../../img/admin/notificaciones-ahora.webp)

## Los canales

Cada canal tiene su botón **Enviar una notificación de prueba**, que usa los ajustes guardados: guarda antes de probar. Sale en cuanto lo guardado tiene lo necesario para enviar (en el correo, según el modo: el servidor SMTP y el remitente, la aplicación de Entra ID y el remitente, o la cuenta conectada; si falta algo, la página dice qué), también con el canal **sin activar**, para comprobarlo antes de encenderlo. La página no se recarga: el resultado sale como un aviso y queda en la [auditoría](../../referencia/auditoria.md) como `notification_tested`. La prueba no pasa por la cola: si falla, el motivo se ve al momento.

### Correo

Se envía de una de estas dos formas (`notifications.email.method`):

- **Microsoft 365** (`graph`): sin SMTP, con Microsoft Graph. Es lo que Microsoft recomienda ahora que retira la autenticación básica de SMTP en Exchange Online.
- **Servidor SMTP** (`smtp`, de forma predeterminada): el servidor de correo saliente que ya uses (Gmail, el relé de la empresa, otro proveedor…).

Valga como vaya, estos ajustes son comunes:

| Ajuste | Para qué |
|---|---|
| `notifications.email.enabled` | Encender el canal. |
| `notifications.email.to` | A quién van las notificaciones para la administración (un buzón compartido, una lista de distribución…). Si son varias direcciones, cada una en copia oculta. En la página es una lista de etiquetas: escribe un nombre y elige entre las sugerencias, o escribe una dirección y pulsa Intro. |
| `notifications.email.to_admins` | Y también a cada administrador que tenga un correo en su cuenta (encendido de forma predeterminada). |

Cada correo lleva texto y HTML, con un botón que abre la página donde se resuelve. Los enlaces usan la [dirección pública](../../instalacion/https.md) (`network.public_url`): sin ella, las notificaciones llegan sin enlace.

#### Microsoft 365

StorageWeb entra en Microsoft 365 de una de estas dos maneras (`notifications.email.graph_auth`):

![Sistema → Notificaciones → Correo con Microsoft 365: una aplicación registrada en Entra ID o una cuenta que inicia sesión](../../img/admin/notificaciones-correo.webp)

**Con una aplicación registrada en Entra ID** (`app`). Envía como un buzón (`notifications.email.sender`) con el permiso `Mail.Send` **de aplicación** y un secreto. Nadie tiene que iniciar sesión, pero el secreto hay que renovarlo cuando caduque (24 meses de forma predeterminada).

- **Registrar la aplicación en Entra ID** la crea sola, como el [registro en un clic](../personas/entra-id.md) del inicio de sesión, todo en un modal y sin recargar la página:
    1. Primero, cómo será: el **nombre** de la aplicación en Entra ID («Notificaciones de *StorageWeb*» de forma predeterminada; cámbialo si tienes varias instalaciones), **cuántos meses dura el secreto** (se guarda también en `graph_secret_months`, para los que se creen después) y el **resumen de lo que se va a crear**: con `Mail.Send` de aplicación y secreto, para enviar como un buzón.
    2. *Iniciar sesión con Microsoft y registrar*: el modal da un código; pulsa **Abrir microsoft.com/devicelogin** (otra pestaña) y pégalo allí.
    3. Inicia sesión con una cuenta que pueda registrar aplicaciones y dar el consentimiento de administrador (*Administrador de aplicaciones* o *Administrador global*).
    4. Vuelve a la pestaña de StorageWeb, que sigue sola: crea la aplicación con sus permisos y el consentimiento y guarda el tenant, el cliente y el secreto. El modal enseña entonces la lista de lo que ha hecho y la comprobación de después, y se queda abierto hasta que lo cierras. *Cancelar* (o Esc), antes de iniciar sesión, lo deja como estaba.
    
    Un permiso recién concedido tarda unos minutos en llegar a los tokens de Microsoft: mientras, la comprobación lo marca como «aplicándose» y se repite sola. Con la aplicación ya configurada, el botón de registrar desaparece: quedan *Renovar secreto*, *Reparar la aplicación* y *Abrir en Entra ID*.
    5. Escribe el buzón en *Dirección del remitente*, activa el canal y envía una prueba. Un secreto recién creado puede tardar un minuto en valer.
- **A mano**: crea una aplicación de un solo tenant y dale *Microsoft Graph → Permisos de aplicación → Mail.Send* con el consentimiento de administrador. Después crea un secreto y rellena `graph_tenant_id`, `graph_client_id` y `graph_client_secret`.
- **Con una credencial guardada** (`notifications.email.graph_credential`): el secreto sale de una [credencial](../seguridad/credenciales.md) de esa misma aplicación, en vez de `graph_client_secret`. *Renovar secreto* lo cambia en la credencial.

Con la aplicación ya configurada, la tarjeta tiene lo mismo que la de Entra ID del inicio de sesión:

- **Probar la conexión** comprueba, sin enviar nada:
    - que el tenant responde;
    - que la aplicación existe y su secreto vale;
    - que tiene `Mail.Send` con el consentimiento;
    - si tiene permisos que no usa;
    - el remitente;
    - cuándo caduca el secreto.

    El estado lo resume en una línea (*Conexión correcta* o cuántos problemas hay); **Ver detalles** abre la lista completa en un modal y **Ocultar** la quita, sin recargar la página. Si algo falla y tiene arreglo, ofrece **Reparar automáticamente**. Un secreto recién creado que Microsoft aún no acepta se vuelve a comprobar solo a los pocos segundos.
- **Renovar secreto** crea uno nuevo, lo guarda con su caducidad y deja el anterior valiendo hasta que caduque; bórralo en Entra ID cuando ya no haga falta.
- **Reparar la aplicación** revisa la aplicación y arregla lo que falte, sin tocar lo que está bien:
    - los permisos `Mail.Send` (de aplicación y delegado) y `offline_access`;
    - el consentimiento;
    - los flujos de cliente público;
    - la aplicación empresarial;
    - si la prueba dijo que el secreto no vale, uno nuevo.
- **Abrir en Entra ID** lleva a la aplicación en el Centro de administración de Entra.

Renovar y reparar piden iniciar sesión con una cuenta de administrador, igual que al registrar; al terminar, el modal enseña lo que se hizo (o por qué falló) hasta que lo cierras. El inicio de sesión pendiente se guarda 15 minutos, cifrado, en la base de datos: aunque el servidor se reinicie, puedes terminarlo. Pasado ese tiempo hay que empezar de nuevo. La caducidad del secreto (`graph_secret_expires_at`) no se escribe: se ve en el estado, con los días que quedan; la guardan registrar y renovar, y si el secreto lo pegaste a mano, *Reparar la aplicación* la lee de Entra ID (lo reconoce por sus tres primeros caracteres). Hasta entonces, el estado dice que no se sabe. Desde `graph_secret_warn_days` días antes (*Avisar antes de que caduque el secreto*, 30 de forma predeterminada), el Resumen avisa (*El secreto de la aplicación de correo caduca en…*) y la barra del secreto se pone en ámbar; si caduca, el aviso es urgente. **Desvincular la aplicación** (en el estado) deja de usarla: borra el tenant, el cliente y el secreto y, si el correo estaba encendido con ella, lo apaga; la aplicación sigue en Entra ID. Los secretos nuevos duran `graph_secret_months` meses: 24 de forma predeterminada, lo que ofrece el portal de Entra; por la API pueden durar más, y menos si las directivas del tenant lo piden.

!!! warning "Limita la aplicación a su buzón"
    `Mail.Send` de aplicación puede enviar como **cualquier** buzón de la organización. Limítalo al que usa con una directiva de acceso de aplicaciones de Exchange Online (PowerShell, módulo *ExchangeOnlineManagement*). Para ello, crea un grupo de seguridad con habilitación de correo que contenga solo ese buzón y ejecuta:

    ```powershell
    New-ApplicationAccessPolicy -AppId <graph_client_id> -PolicyScopeGroupId avisos-storageweb@empresa.es `
        -AccessRight RestrictAccess -Description "StorageWeb solo envía como avisos@empresa.es"
    Test-ApplicationAccessPolicy -AppId <graph_client_id> -Identity avisos@empresa.es
    ```

    Otra forma es *RBAC para aplicaciones* de Exchange, con el rol *Application Mail.Send* sobre un ámbito con ese buzón.

**Iniciando sesión con una cuenta** (`user`). Alguien inicia sesión una vez con la cuenta que envía: un buzón de servicio como `avisos@empresa.es`, o la suya. StorageWeb envía solo como esa cuenta y no hay nada que registrar.

1. Pulsa **Iniciar sesión con la cuenta**: un modal da un código para pegar en `microsoft.com/devicelogin`, en otra pestaña. Es el mismo código de dispositivo del [registro en un clic](../personas/entra-id.md) del inicio de sesión.
2. Inicia sesión con esa cuenta y acepta. StorageWeb pide `Mail.Send` (delegado) y `offline_access`, y guarda el token de renovación **cifrado** con la [clave de cifrado](../seguridad/secretos.md). Lo vuelve a cifrar si se rota la clave, y viaja en las copias de seguridad.
3. La página dice como quién se envía. **Probar la conexión** comprueba que Microsoft sigue renovando el token y que permite enviar correo, sin enviar nada. **Desconectar** borra el token.

El apartado va en dos pasos:

1. **Con qué aplicación se inicia sesión.** Para pedir a Microsoft el inicio de sesión hace falta una aplicación de Entra ID:
    - **El cliente público de Microsoft** (*Recomendado*, de forma predeterminada): «Microsoft Graph Command Line Tools», el mismo del registro en un clic. No hay que registrar nada; la primera vez Microsoft puede pedir el consentimiento.
    - **Una aplicación propia**, solo para iniciar sesión: lleva `Mail.Send` y `offline_access` delegados y no tiene secreto que renovar. Sirve cuando tu organización no permite el cliente de Microsoft o quieres que el consentimiento muestre su nombre. No es el modo *Aplicación*: no puede enviar como cualquier buzón. Elige la tarjeta y pulsa **Registrarla en Entra ID** (el mismo primer paso de registrar, para esta aplicación); su tenant e identificador se guardan en `graph_user_tenant_id` y `graph_user_client_id`, aparte de los del modo *Aplicación* (`graph_tenant_id`, `graph_client_id`): cada modo conserva su aplicación al cambiar de uno a otro.

    Para volver al cliente de Microsoft, elige su tarjeta y pulsa **Volver al cliente de Microsoft**, o **Desvincular la aplicación** en el estado. La cuenta conectada se desconecta (su token era de esa aplicación) y la aplicación sigue en Entra ID: bórrala allí si ya no la necesitas (*Abrir en Entra ID*).
2. **La cuenta que envía**: quién está conectado. *Iniciar sesión con la cuenta* está en el estado, con las demás acciones.

Microsoft va renovando el token mientras se use. Deja de valer si la cuenta cambia la contraseña o se desactiva, si se revocan sus sesiones o tras 90 días sin enviar nada. Entonces los envíos fallan con *sign in with the account again*, el Resumen lo avisa y hay que volver a iniciar sesión.

#### Servidor SMTP

| Ajuste | Para qué |
|---|---|
| `notifications.email.host`, `port`, `security` | El servidor SMTP y cómo se protege la conexión: `starttls` (puerto 587, de forma predeterminada), `tls` (465) o `none` (25, solo a un relé de la red interna). |
| `notifications.email.username`, `password` | La cuenta del servidor SMTP. Sin usuario, se envía sin iniciar sesión (un relé que acepta al servidor por su IP). La contraseña nunca se muestra; vacía al guardar = se conserva. |
| `notifications.email.credential` | O, en *Con qué entra*, **una credencial guardada** de usuario y contraseña ([Credenciales](../seguridad/credenciales.md), su `uid`): manda sobre los dos de arriba y se cambia allí, una vez para todos los sitios que la usan. |
| `notifications.email.sender` | La dirección del remitente, una que esa cuenta pueda usar. Como nombre lleva el de la aplicación. Al escribir un nombre, la página sugiere las direcciones de las cuentas de StorageWeb y del directorio de Entra ID (si se pueden importar personas de él); también vale cualquier dirección escrita a mano. |
| `notifications.email.tls_verify` | Comprobar el certificado del servidor SMTP. Desactívalo solo con un servidor interno con un certificado propio. |

!!! note "Microsoft 365 por SMTP"
    `smtp.office365.com` (puerto 587, STARTTLS) con usuario y contraseña es autenticación básica, que Microsoft está retirando de Exchange Online. Mejor el método *Microsoft 365* de arriba.

### Microsoft Teams

Cada notificación es una tarjeta en un canal. Teams ya no acepta los antiguos *conectores* de Office 365; se usa un flujo de **Workflows**:

1. En Teams, en el canal: **⋯ → Flujos de trabajo** (*Workflows*).
2. Elige la plantilla **Publicar en un canal cuando se recibe una solicitud de webhook** y sigue los pasos.
3. Al terminar te da una dirección (`https://….logic.azure.com/workflows/…` o `…powerplatform.com…`). Pégala en `notifications.teams.url` y enciende el canal.

La dirección lleva su propia firma, así que se guarda como un secreto: nunca vuelve a mostrarse, solo el nombre de su servidor.

### Telegram

Un bot escribe cada notificación a una persona, un grupo o un canal.

1. En Telegram, habla con **@BotFather**, envía `/newbot` y sigue los pasos. Te da el **token** del bot (`123456789:AA…`). Pégalo en `notifications.telegram.token` y guarda.
2. Escribe al bot desde la cuenta que recibirá las notificaciones, o añádelo al grupo o al canal (en un canal, como administrador) y escribe algo allí.
3. En la tarjeta **Chats que han escrito al bot**, pulsa **Buscar chats**: salen los chats que le han escrito hace poco y aún no están en la lista, con su número. **Añadir a «Chats»** lo pone en `notifications.telegram.chats`. Al escribir en *Chats* también te sugiere esos mismos chats. Vale además el `@nombre` de un canal público.
4. Pulsa **Probar conexión**: comprueba, sin enviar nada, que el token vale y que el bot puede escribir en cada chat (en un grupo, que sigue dentro; en un canal, que es administrador con permiso para publicar). El resultado sale en una línea en el panel de estado y el detalle en *Ver detalles*.
5. Activa el canal, guarda y envía una prueba.

![Sistema → Notificaciones → Telegram: el token, los chats y sus opciones con el panel de estado; debajo, «Chats que han escrito al bot» y los temas](../../img/admin/notificaciones-telegram.webp)

Los grupos tienen números negativos (los supergrupos empiezan por `-100`). Si un chat falla (el bot salió del grupo, la persona lo bloqueó), los demás lo reciben igual y el historial dice a cuál no llegó. El token nunca se muestra (se guarda cifrado).

Basta el token para encender el canal: sin chats, las notificaciones de la administración no van a ninguno, pero las [personales](#notificaciones-personales) sí llegan a quien haya vinculado su Telegram. Menos una: *Un enlace está a punto de caducar* necesita además algún chat u otro canal encendido.

**Sin sonido salvo lo urgente** (`notifications.telegram.quiet`, encendido de forma predeterminada): solo suena lo que pide atención ya (una IP bloqueada, una copia que falla…); lo demás llega en silencio.

**Temas**: en un grupo con temas, cada tipo de notificación puede ir a su tema (*Seguridad*, *Cuentas*, *Sistema*, *Resumen*; `notifications.telegram.topics`). El número del tema es el que se ve en el enlace de uno de sus mensajes (`t.me/c/…/<tema>/…`); vacío, al tema general. Se aplica a los chats que son grupos con temas; en los demás llegan como siempre.

### Webhook

Un `POST` con un JSON a una dirección tuya: un programa propio, n8n, Home Assistant, o Slack o Discord con un adaptador. Se acepta `https://` y, solo dentro de tu red, `http://`. Se guarda como un secreto, porque estas direcciones suelen llevar un token. Nunca se siguen redirecciones.

```json
{
  "kind": "notification",
  "app": "StorageWeb",
  "url": "https://files.example.com",
  "sent_at": "2026-12-01T10:15:00+00:00",
  "more_count": 0,
  "items": [{
    "event": "ip_banned",
    "tone": "bad",
    "title": "IP 203.0.113.7 bloqueada",
    "text": "",
    "at": "2026-12-01T10:14:41+00:00",
    "link": "https://files.example.com/admin/settings/blocking",
    "facts": [{"name": "Cuándo", "value": "1/12/26, 11:14"}, {"name": "Detalle", "value": "trigger=auto reason=login_failed count=20"}],
    "data": {"action": "ip_banned", "target": "203.0.113.7", "target_uid": null, "username": null, "user_uid": null,
             "ip": "203.0.113.7", "detail": "trigger=auto reason=login_failed count=20", "level": "critical",
             "at": "2026-12-01T10:14:41+00:00"}
  }]
}
```

- `kind` es `notification`, o `test` para la prueba. También llega en la cabecera `X-StorageWeb-Kind`.
- `items` trae las notificaciones que llegaron juntas (hasta 25; `more_count` dice cuántas más no caben).
- `tone` es `bad`, `warn`, `info` u `ok`.
- `title`, `text` y `facts` van escritos en el idioma de las notificaciones.
- `data` trae los datos tal cual: el suceso de la auditoría, o el aviso del Resumen con su `key` y su `state` (`new`, `worse`, `reminder` o `resolved`).

Si rellenas el **secreto de firma** (`notifications.webhook.secret`), cada envío lleva dos cabeceras para comprobar que viene de StorageWeb:

- `X-StorageWeb-Timestamp`: el momento del envío, en segundos Unix;
- `X-StorageWeb-Signature`: `sha256=` seguido del HMAC-SHA256, en hexadecimal, de `<timestamp>.<cuerpo>`.

Recházalo si la firma no coincide o si el momento es de hace demasiado.

Con una dirección HTTPS se comprueba el certificado de quien recibe. `notifications.webhook.tls_verify` lo desactiva: solo para un servidor interno con un certificado propio.

```python
import hashlib, hmac, time

def valido(secreto: str, cabeceras, cuerpo: bytes) -> bool:
    marca = cabeceras["X-StorageWeb-Timestamp"]
    esperada = "sha256=" + hmac.new(secreto.encode(), marca.encode() + b"." + cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperada, cabeceras["X-StorageWeb-Signature"]) and abs(time.time() - int(marca)) < 300
```

## Qué se avisa

La pestaña **Qué se avisa** tiene arriba los canales con su estado (pulsa uno para ir a configurarlo) y, por grupos, una fila por suceso con **un chip por canal**: encendido, su notificación sale por ese canal. Lo que se cambia se guarda en `notifications.events`; lo que no, va a donde está predeterminado (cada una, a todos los canales o a ninguno). Otras páginas enseñan, solo para verlo, por dónde llegan sus notificaciones y lo último que salió (por ejemplo [*Seguridad → Bloqueos → Notificaciones*](../seguridad/intentos.md#bloqueo-de-ips)); su enlace lleva a su fila de aquí, resaltada.

- Una notificación que no va como la predeterminada lleva la **raya de color** a la izquierda y **↺** para volver a su valor predeterminado.
- *Todos a todos* y *Ninguno*, junto al nombre de cada grupo, encienden o apagan todos los chips del grupo.
- Un canal apagado no envía nada aunque esté marcado: su chip sale con el borde discontinuo y, si una notificación solo está marcada en canales apagados, la fila avisa de que **no llega a nadie**.

![Sistema → Notificaciones → Qué se avisa: la matriz de notificaciones por canal, agrupadas en Seguridad, Cuentas y Sistema](../../img/admin/notificaciones.webp)

La **clave** es la que se usa en `notifications.events` y la que lleva el [webhook](#webhook).

| Notificación | Clave | Predeterminado | Cuándo |
|---|---|---|---|
| IP bloqueada | `ip_banned` | todos | Se bloqueó una dirección, a mano o automáticamente. |
| Inicio de sesión bloqueado | `login_blocked` | todos | Una cuenta o una dirección no puede entrar un rato tras demasiados intentos. |
| Posible ransomware: cambio masivo de archivos | `integrity_mass_changed` | todos | [Integridad](../seguridad/integridad.md) vio cambiar fuera de StorageWeb muchos archivos de una carpeta en poco tiempo. |
| Un archivo ya no coincide con su huella | `integrity_mismatch` | todos | Su contenido cambió sin cambiar su tamaño ni su fecha. |
| Archivo cambiado fuera de StorageWeb | `integrity_changed` | ninguno | Un archivo cambió, apareció o desapareció por fuera. |
| Un administrador ha entrado | `admin_login` | ninguno | Cada inicio de sesión de una cuenta con el rol de administrador. |
| Contraseña o verificación en dos pasos restablecida | `credentials_reset` | ninguno | Un administrador las restableció en una cuenta. |
| Cuenta nueva | `user_created` | ninguno | Creada a mano, importada o al entrar por primera vez con Entra ID o PAM. |
| Cuenta desactivada | `user_disabled` | todos | Por un administrador o porque su proveedor ya no la deja entrar (la [revisión del directorio](../personas/usuarios.md)). |
| Cuenta eliminada | `user_deleted` | todos | |
| Copia de seguridad fallida | `backup_failed` | todos | La copia automática no se hizo, o no se pudo [enviar fuera del servidor](copias.md). |
| Tarea de mantenimiento fallida | `maintenance_failed` | todos | Una [tarea](mantenimiento.md) terminó con un error. |
| Copia de seguridad restaurada | `backup_restored` | todos | |
| Cambios que no se deshacen | `critical_change` | todos | Se descartaron los ajustes web, se rotó la clave de cifrado o se purgó la auditoría. |
| Elementos que faltan en la papelera | `trash_missing` | ninguno | La revisión de la [papelera](papelera.md) encontró elementos cuyos archivos ya no están. |
| Aviso nuevo en el Resumen | `alert` | todos | Lo que pide atención en el [Resumen](../index.md) ([todos sus avisos](../../referencia/avisos.md)): un secreto a punto de caducar, una carpeta compartida que no existe, copias antiguas, vulnerabilidades, una papelera casi llena… |
| Aviso resuelto | `alert_resolved` | ninguno | Un aviso del Resumen ha desaparecido. |

Los **avisos del Resumen** los revisa la tarea de mantenimiento *Notificaciones* (`notify_alerts`, cada 5 minutos mientras haya un canal encendido). Avisa de cada aviso nuevo (los urgentes y los de atención; ni los informativos ni los de la red, que solo se ven al abrir el Resumen), de uno que pasa a urgente y, mientras siga pendiente, lo recuerda cada `notifications.remind_hours` horas (24 de forma predeterminada; 0 = nunca). La primera vez que se enciende un canal llegan los que ya había. Posponer un aviso en el Resumen solo lo esconde de esa vista, no de las notificaciones.

**Lo que llega junto va en un solo mensaje.** Una notificación espera unos 30 segundos por si llegan más al mismo destino: una ráfaga de bloqueos es un correo, no veinte. En un mensaje caben 25; del resto se dice cuántos son.

El **idioma** de las notificaciones para la administración es `notifications.language`; vacío = el [idioma predeterminado](general.md). Las fechas van en la zona horaria de StorageWeb.

## Notificaciones personales

Cada persona recibe lo que tiene que ver con ella y elige, una por una, por qué canal le llega cada uno, en *Mi perfil → Notificaciones* (ver [Tu cuenta](../../uso/cuenta.md#notificaciones)): por **correo**, a la dirección de su cuenta, y por **Telegram**, si lo ha vinculado. Necesitan `notifications.personal_enabled` (encendido de forma predeterminada) y el canal de correo o el de Telegram con **También las notificaciones personales por Telegram** (`notifications.telegram.personal_enabled`, encendido de forma predeterminada).

Para vincular su Telegram, la persona pulsa *Vincular Telegram*: se abre el bot con un código de un solo uso que caduca en diez minutos; al pulsar *Iniciar* allí, la página lo detecta y queda vinculado (`telegram_connected` en la auditoría; `telegram_disconnected` al desvincularlo).

En la pestaña **Personales** se eligen cuáles se ofrecen (`notifications.personal_not_offered`, los que no), agrupados por tema (*Sus enlaces*, *Su cuenta*, *Su espacio*). A la derecha, el panel de estado dice si están encendidas (*Ofrecer notificaciones personales*), por qué canales salen (con *Configurar*, que lleva a su pestaña), a cuántas personas pueden llegar (con correo, con Telegram vinculado y sin ningún canal; *Ver quiénes* las nombra, cada una con lo que le falta y un enlace a su ficha) y cuántos se enviaron la última semana (con *Ver en el historial*).

![Sistema → Notificaciones → Personales: las que se ofrecen, por temas, y el panel de estado con los canales, las personas y la última semana](../../img/admin/notificaciones-personales.webp)

Las notificaciones personales son:

| Notificación | Clave | Predeterminado | Cuándo |
|---|---|---|---|
| Archivos recibidos en un buzón | `link_uploaded` | sí | Alguien subió un archivo con uno de sus [buzones](../acceso/enlaces.md). |
| Descargas de sus enlaces | `link_downloaded` | no | Cada descarga con uno de sus enlaces. |
| Un enlace está a punto de caducar | `link_expiring` | sí | Dos días antes de que uno de sus enlaces deje de funcionar (una vez por enlace). |
| Inicio de sesión desde una dirección nueva | `new_login` | sí | Alguien entró en su cuenta desde una IP que no aparece en sus inicios de sesión de los últimos 120 días. El primer inicio de sesión no cuenta: no hay con qué comparar. Hace falta que la auditoría guarde los inicios de sesión (`audit.min_level` en `info` o `debug`). |
| Cambios en la seguridad de su cuenta | `account_security` | sí | Su contraseña cambiada o restablecida, la verificación en dos pasos activada, desactivada o restablecida, una passkey añadida o quitada, un token de API nuevo, uno que un administrador le ha preparado y está por recoger, y la entrada bloqueada por intentos. |
| Carpeta personal casi llena | `quota_near` | sí | Su carpeta personal pasó el [aviso de la cuota](../acceso/cuotas.md) (`quotas.warn_percent`); como mucho una vez por semana. Lo comprueba la tarea que mide las cuotas. |

Van en el idioma que cada persona eligió en su perfil (sin elegir, el de las notificaciones). Quien no tiene correo en su cuenta ni Telegram vinculado no recibe nada: su perfil se lo dice y el panel de la pestaña *Personales* lo cuenta. Las cuentas de Entra ID traen el correo de Microsoft.

## El historial

La pestaña **Historial** enseña los últimos 100 envíos:

- **Enviada**: con a quién fue.
- **Pendiente**: esperando a juntarse con otros o a su reintento.
- **Fallida**: agotó los reintentos.
- **Sin enviar**: el canal se apagó, la persona ya no tiene correo o ya no lo quiere.

Las cuentas de un periodo están en [*Ahora*](#ahora); bajo cada canal, si su último envío llegó.

Los envíos se guardan 30 días (**Historial de envíos (días)**, `notifications.history_keep_days`, en [*Mantenimiento → Cuánto se guarda*](mantenimiento.md#cuanto-se-guarda); `0` = siempre); lo más antiguo lo borra la tarea *Notificaciones*.

![Sistema → Notificaciones → Historial: cada envío con su canal, a quién fue y su estado](../../img/admin/notificaciones-historial.webp)

Lo que falla se reintenta a los 1, 5 y 15 minutos, a la hora y a las 3 horas. Si un canal encendido no entrega, el Resumen avisa (*Las notificaciones no llegan por…*). Los demás canales también lo cuentan, si esa notificación les llega.

Lo que se apunta mientras el servicio está parado, o desde la CLI, se envía cuando el servicio vuelve.

## En config.json o variables de entorno

Como cualquier ajuste: `notifications.email.host` es `STORAGEWEB_NOTIFICATIONS__EMAIL__HOST`, y lo que se fija así queda bloqueado en la web. Los secretos (`notifications.email.password`, `notifications.email.graph_client_secret`, `notifications.teams.url`, `notifications.telegram.token`, `notifications.webhook.url`, `notifications.webhook.secret`) se pueden escribir cifrados con `storageweb secret-encrypt`. La [referencia de los ajustes](../../referencia/configuracion.md) los describe todos.
