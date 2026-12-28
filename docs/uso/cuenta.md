# Entrar y tu cuenta

## Iniciar sesión

Abre la dirección que te haya dado tu organización (por ejemplo `https://files.midominio.com`). Verás los métodos de inicio de sesión que haya encendido tu organización:

- **Usuario y contraseña:** para cuentas locales, del sistema o del directorio de la empresa (LDAP o Active Directory).
- **Iniciar sesión con Entra ID** (o el nombre que le haya puesto tu organización): con tu cuenta del trabajo, la de Microsoft 365.
- **El botón de otro proveedor** (Google, Keycloak, Okta…): con tu cuenta de ese servicio.
- **Entrar con una passkey:** con la huella, la cara o el PIN de tu equipo o tu móvil, si antes has añadido una passkey en tu perfil.

![Página de inicio de sesión con un botón por cada proveedor de la organización y la cuenta local plegada](../img/uso/inicio-sesion.webp)

Si tu organización usa Microsoft, su botón va primero y el usuario y la contraseña quedan plegados en **Usar una cuenta local**. Arriba a la derecha puedes elegir el tema y el idioma.

Al entrar llegas a tu **[Inicio](inicio.md)**: tu espacio, tus carpetas compartidas, tus enlaces y lo nuevo, de un vistazo. Si venías de un enlace a una carpeta o un archivo, vuelves a él.

Si fallas la contraseña varias veces seguidas, el acceso se bloquea unos minutos. Es una protección contra ataques; espera y vuelve a intentarlo.

## Tu cuenta: idioma, tema y perfil

Pulsa tus iniciales, abajo en la barra de la izquierda, para abrir el menú de tu cuenta:

- **Mi perfil:** a la izquierda, un menú con sus secciones, como en la administración: **Cuenta** (nombre visible, correo, idioma y tema), **Seguridad** (cambio de contraseña —te pide la actual—, verificación en dos pasos y sesiones abiertas), **Tokens de API**, **WebDAV** (la dirección de la [unidad de red](unidad-de-red.md), lista para copiar), **Enlaces para compartir** (los tuyos), **Espacio** (lo que ocupa tu carpeta), **Mi actividad** (lo que has hecho) y **Notificaciones** (qué te llega y por dónde). Algunas solo aparecen si el administrador las tiene encendidas. Al cambiar la contraseña ves si cumple las reglas mientras la escribes, y *Generar* te propone una. Si tu cuenta no es local (entras con Microsoft o con otro proveedor, con el directorio de la empresa o con un usuario del sistema), tu nombre y tu contraseña se gestionan allí.
- **Idioma:** **EN** / **ES**. Si no eliges ninguno, se usa el de tu navegador, o el que haya configurado el administrador (de forma predeterminada, español).
- **Tema:** **Sistema** (sigue la configuración de tu equipo), **Claro** u **Oscuro**.
- **Salir.**

Tus preferencias se guardan en tu cuenta. En la página de inicio de sesión también puedes elegir el idioma y el tema.

### Verificación en dos pasos

Si entras con usuario y contraseña, puedes añadir un segundo paso: un código de seis dígitos que genera una aplicación del móvil (Microsoft Authenticator, Google Authenticator, FreeOTP…) o una **passkey** (Windows Hello, Touch ID, el móvil o una llave de seguridad, que confirmas con la huella, la cara o el PIN). Así, aunque alguien sepa tu contraseña, no puede entrar. Puedes tener las dos cosas y varias passkeys (la del portátil, la del móvil…).

**Con una passkey:** en *Mi perfil → Seguridad*, escribe un nombre para reconocerla y pulsa **Añadir una passkey**; el navegador te pide la huella, la cara o el PIN. Si es lo primero que activas, guarda los códigos de recuperación que aparecen. Al entrar, después de la contraseña pulsa **Usar una passkey**. (Si el botón no aparece, el servidor aún no tiene su dirección con HTTPS: avisa al administrador.)

**Con una aplicación:**

1. En *Mi perfil → Seguridad*, junto a *Verificación en dos pasos*, pulsa **Usar una aplicación de autenticación**.
2. Escanea el código QR con la aplicación (o escribe la clave que aparece debajo).
3. Escribe el código que muestra la aplicación y pulsa **Activar**.
4. **Guarda los códigos de recuperación** que aparecen: se enseñan una sola vez. Cada uno te deja entrar una vez si no tienes el móvil (o la passkey) a mano.

![Activar la verificación en dos pasos: el QR, la clave y el código](../img/uso/mfa-alta.webp)

![Al entrar, el código después de la contraseña](../img/uso/mfa-codigo.webp)

Desde entonces, al entrar se te pide el código después de la contraseña. Si tu organización la exige, se te pedirá configurarla la primera vez que entres. Para cambiar algo en el perfil (añadir o quitar la app o una passkey, renombrarla, generar códigos de recuperación nuevos —anulan los anteriores— o desactivarla) primero confirmas que eres tú con un código o una passkey; durante 5 minutos ya no se vuelve a pedir. Si pierdes el móvil, las passkeys y los códigos, pide a un administrador que te la quite. Con la verificación activada, la [unidad de red](unidad-de-red.md) solo admite tokens de API, no tu contraseña.

Si entras con Microsoft, la verificación en dos pasos la gestiona tu organización en Microsoft.

![Mi perfil → Seguridad: contraseña, verificación en dos pasos y sesiones abiertas](../img/uso/perfil.webp)

## Sesiones y tokens de API

En *Mi perfil → Seguridad* ves los dispositivos en los que tienes la sesión abierta y puedes cerrar los demás. Si cambias la contraseña, las otras sesiones se cierran solas.

Si necesitas usar tus archivos desde un script, crea un **token de API** en *Mi perfil → Tokens de API*: elige si solo puede leer o también escribir, y cuándo caduca. Si eres administrador, y está permitido, también puede ser de *Administración*, que dura como mucho 30 días. Se muestra una sola vez; guárdalo como una contraseña. El administrador puede limitar cuántos tienes, cuánto duran y que sean solo de lectura, y pedirte la verificación en dos pasos para crear uno ([API y WebDAV](../administracion/seguridad/aplicaciones.md#api)). Cómo usarlo, con ejemplos en `curl`, PowerShell y Python, en [Programas y scripts (API)](api.md).

![Mi perfil → Tokens de API: la lista, cada uno con Rotar y Revocar, y el formulario para crear otro](../img/uso/perfil-tokens.webp)

Un administrador también puede **prepararte un token**. Verás un aviso en tu *Inicio* y, en *Mi perfil → Tokens de API*, para qué es, qué permite y hasta cuándo puedes recogerlo. Pulsa **Recoger** cuando tengas a mano dónde lo vas a poner: el secreto se genera entonces y solo lo ves tú, una vez. Si no lo necesitas, pulsa **No lo quiero**.

Cada token tiene dos acciones: **Rotar** te da un secreto nuevo con el mismo nombre, alcance y caducidad (contada desde hoy) y anula el anterior en el acto; úsalo si crees que alguien lo ha visto, o para renovarlo antes de que caduque. Lo que lo use (un script, la unidad de red, la extensión de VS Code) necesitará el nuevo. Si la caducidad la fijó un administrador, se queda esa fecha. **Revocar** lo anula sin crear otro; puedes escribir el motivo. Si un administrador deja uno en pausa, sale como **Desactivado**, con el motivo: no vale, ni se puede rotar, hasta que lo active otra vez. Debajo de la lista, *Ver los … que terminaron* enseña los que ya no valen, cuándo dejaron de valer y por qué (también el motivo, si los revocó un administrador).

Con un token también puedes conectar tus carpetas como **unidad de red** en Windows, macOS o Linux: ver [Unidad de red](unidad-de-red.md). Y con la [extensión de VS Code](vscode.md) puedes trabajar con tus archivos desde el editor y sincronizar una carpeta del equipo; al **iniciar sesión en el navegador** desde ella, StorageWeb te pregunta si la permites y crea un token llamado «Visual Studio Code (*nombre del equipo*)», que puedes revocar aquí como cualquier otro.

## Mi actividad

En *Mi perfil → Mi actividad* ves lo que has hecho en StorageWeb: lo que subiste, descargaste, renombraste o borraste, los enlaces que creaste o quitaste, tus inicios de sesión, los cambios de contraseña, de la verificación en dos pasos o de tus tokens. También sale lo que otras personas hicieron **con tus enlaces** («Alguien descargó *Informe.pdf* con tu enlace») y lo que **un administrador** hizo sobre tu cuenta (te desactivó, te añadió a un grupo, cambió tu rol…), sin decir quién fue. Solo lo ves tú.

Arriba están las cifras de los últimos 7 días, un gráfico con cuántas cosas hiciste cada día y el estado de tu cuenta: el último inicio de sesión y desde dónde, y los intentos fallidos con tu nombre. Si hay alguno que no fuiste tú, cambia la contraseña y cierra las otras sesiones.

![Mi perfil → Mi actividad: las cifras de la semana, el gráfico, tu cuenta y la tabla](../img/uso/mi-actividad.webp)

Debajo puedes filtrar por tipo (*Archivos*, *Enlaces*, *Cuenta y seguridad*), buscar por nombre de archivo (sin importar tildes ni mayúsculas) y elegir el periodo (*Hoy*, *7 días*, *30 días*, *Todos*). Hay dos vistas, y StorageWeb recuerda la que elegiste:

- **Tabla**: cuándo, qué, dónde (con enlace a la carpeta) y desde dónde (la web, la unidad de red, VS Code, la API o un enlace) con la dirección IP, por páginas. Pulsa el título de una columna para ordenar por ella; el botón de recargar, junto a *Columnas*, la trae al día (aunque también se pone al día sola).
- **Línea de tiempo**: por días (*Hoy*, *Ayer*, la fecha) y con lo seguido junto: si subiste catorce archivos a la misma carpeta en pocos minutos, sale «Subiste 14 archivos» y *Ver los 14* los enseña. No va por páginas: al llegar abajo carga más.

![La línea de tiempo: por días, con lo seguido junto](../img/uso/mi-actividad-linea.webp)

Pulsa en cualquier entrada para ver su **detalle**: la fecha y hora exactas, la carpeta, desde dónde, la dirección IP y el tamaño si se sabe. Desde ahí puedes abrir la carpeta o, si lo borrado está en la [papelera](papelera.md), ir a buscarlo para recuperarlo.

![El detalle de una entrada](../img/uso/mi-actividad-detalle.webp)

**Exportar** descarga lo que ves, con los filtros que tengas puestos, en **CSV** (para Excel o una hoja de cálculo) o **JSON** (para programas). La actividad se guarda lo que el administrador tenga configurado para la auditoría; el pie de la página dice cuántos días. El administrador también elige desde qué nivel la ves: si no salen, por ejemplo, las carpetas que abriste o lo que buscaste, es que se enseña desde *Información* ([Auditoría → Ajustes → Niveles](../administracion/seguridad/auditoria.md#ajustes)). También puedes poner la pieza *Mi actividad* en tu [Inicio](inicio.md).

El administrador puede quitar esta sección a todos en *Seguridad → Auditoría* (*Cada persona ve su propia actividad*, [`audit.own_activity_enabled`](../referencia/configuracion.md)); aunque la quite, la auditoría sigue guardándolo todo.

## Notificaciones

Si el administrador las ha encendido, en *Mi perfil → Notificaciones* tienes arriba una ficha por canal: **Correo** (a la dirección de tu cuenta) y **Telegram** (si el administrador lo ofrece). Cada una se enciende o se apaga entera con *Encendido* y tiene su botón **Enviar una prueba**, que te manda una notificación de prueba solo por ese canal (con lo guardado). Debajo, agrupados por tema (*Tus enlaces*, *Tu cuenta*, *Tu espacio*), eliges **una por una por qué canal te llega cada notificación**: por ejemplo, la seguridad de tu cuenta por los dos y los archivos recibidos solo por Telegram. Las notificaciones son:

- **Archivos recibidos en un buzón**: alguien subió un archivo con uno de tus [buzones](compartir.md).
- **Descargas de tus enlaces**: cada vez que alguien descarga con uno de tus enlaces (apagado de forma predeterminada).
- **Un enlace está a punto de caducar**: dos días antes de que deje de funcionar, por si hay que crear otro.
- **Inicio de sesión desde una dirección nueva**: alguien entró en tu cuenta desde un sitio desde el que no entrabas. Si no has sido tú, cambia la contraseña y cierra las demás sesiones en *Mi perfil → Seguridad*.
- **Cambios en la seguridad de tu cuenta**: tu contraseña, la verificación en dos pasos, tus passkeys, un token de API nuevo o el inicio de sesión bloqueado por intentos fallidos.
- **Carpeta personal casi llena**: como mucho una vez por semana.

![Mi perfil → Notificaciones: una ficha por canal (Correo y Telegram) y, por temas, por qué canal te llega cada aviso](../img/uso/perfil-notificaciones.webp)

Llegan en el idioma que elegiste en *Cuenta*. Si tu cuenta no tiene correo, la página te lo dice: en las cuentas locales lo pones tú en *Cuenta*; en las de Microsoft viene de tu organización.

### Recibirlas por Telegram

1. Pulsa **Vincular Telegram** y luego **Abrir Telegram**: se abre el bot de StorageWeb.
2. Pulsa **Iniciar** en el bot.
3. Vuelve a la página: se vincula sola en unos segundos (si no, pulsa *Ya he pulsado Iniciar*) y el bot te escribe para confirmarlo.

El enlace vale diez minutos y una sola vez. Con Telegram vinculado puedes quitar *Encendido* en la ficha del correo y recibirlo todo solo allí. **Desvincular** lo quita: tus avisos dejan de llegar por Telegram.

## Cerrar sesión

Pulsa tus iniciales, abajo en la barra de la izquierda, y **Salir**. Si entraste con Microsoft y tu organización lo ha configurado, también se cierra tu sesión de Microsoft.
