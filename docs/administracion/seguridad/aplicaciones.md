# API y WebDAV

*Seguridad → API y WebDAV* reúne cómo entran los programas: los **tokens de API** (scripts, WebDAV, VS Code), la
**API de administración**, **WebDAV** y lo que necesitan **otras aplicaciones** (rclone, Cyberduck, WinSCP…); la
extensión de Visual Studio Code tiene su propia página, [VS Code](vscode.md). Arriba, una banda dice si la API y WebDAV
están encendidos, cuántos tokens
valen (y cuántos de administración), cuántos equipos tienen VS Code conectado y cuántas operaciones se hicieron por
WebDAV en 24 horas; se pone naranja si a las aplicaciones les falta algo o si la última prueba de WebDAV falló. Debajo, cuatro pestañas. La página **se pone al día sola** (cada `storage.live_seconds` mientras está a la vista) con lo que hacen los programas (por WebDAV o con un token), los tokens que se crean, revocan o rotan y las aplicaciones que se conectan; cambian solo las cifras, los gráficos y las listas con algo nuevo, y lo que estés escribiendo o tengas desplegado se queda como está (si lo que cambia es justo eso, avisa con *Actualizar*).

Los tokens de cada persona y sus acciones (revocar) siguen en [*Personas → Sesiones y tokens*](../personas/sesiones.md);
cómo se crean, en [*Mi perfil → Tokens de API*](../../uso/api.md).

## Ahora

Solo datos, nada se cambia. Arriba se elige el **periodo** (24 horas, 7 días —predeterminado—, 30 días o todo, como en
[Bloqueos](intentos.md)): el gráfico, con qué se conectan y la cronología son de ese periodo; las cifras, de ahora. A la izquierda,
**Actualizar** vuelve a pedir los datos sin recargar la página.

- **Cifras:** tokens vigentes (de lectura y de lectura y escritura), los de **administración** (quién y cuándo caduca,
  en naranja mientras haya uno), los que **caducan en 30 días** y los que **nadie usa** desde hace
  `security.api_token_unused_days` días (mejor revocarlos).
- **Uso** (por horas en 24 horas, por días o, en periodos muy largos, por semanas) en columnas apiladas por vía:
  **API** (cualquier token), **unidad de red** y **VS Code** (los tokens de la extensión). Sale de la
  [auditoría](../../referencia/auditoria.md): lo que hicieron los programas (subir, descargar, mover, borrar…). Listar
  carpetas por la unidad de red no se apunta, así que no cuenta.
- **Última actividad**, una cronología por días como la de [Inicio de sesión](inicio-sesion.md): quién, con qué token
  (o la unidad de red con la contraseña de la cuenta), con qué programa, por qué vía, qué hizo (lo seguido del mismo
  token, junto) y desde qué dirección; también los tokens creados, renovados, revocados, caducados, desactivados, activados y con la caducidad cambiada. Sin la extensión de VS Code,
  que tiene la suya, con sus equipos, en [VS Code](vscode.md) (el gráfico sí la cuenta).
- **Con qué se conectan** (en el periodo): cuántas personas por programa (el Explorador de Windows, el Finder, rclone,
  VS Code, un script…). Se sabe por el último programa con el que se usó cada token (su `User-Agent`); la contraseña de
  una cuenta en la unidad de red no cuenta.

## API

- **Tokens personales:**
    - Permitirlos (`security.api_tokens_enabled`). Apagado, no vale ninguno: ni scripts, ni la unidad de red con token, ni VS
      Code.
    - **Qué pueden pedir** (`security.api_token_max_scope`): *Lectura y escritura* (predeterminado) o *Solo lectura*. Con
      solo lectura, nadie crea uno que pueda subir, mover o borrar, y una aplicación que pide escribir (VS Code)
      recibe uno de lectura. Los que ya existen no cambian. Un token nunca puede más que su dueño: qué permiso pide
      cada acción, en [Permisos](../../referencia/permisos.md).
    - **Duración máxima** (`security.api_token_max_days`, 0 = sin límite) y **aviso de los que nadie usa**
      (`security.api_token_unused_days`).
    - **Como mucho, por persona** (`security.api_token_max_per_user`, 0 = sin límite): cuántos vigentes a la vez, con los
      de las aplicaciones conectadas (los de administración, aparte). Al llegar, hay que revocar uno para crear otro;
      rotar no cuenta como uno más.
    - **Pedir la verificación en dos pasos para crear uno** (`security.api_token_mfa`): quien la tiene la confirma
      antes de crear o rotar un token (un código en el mismo formulario o una passkey confirmada en *Seguridad*),
      como ya se pide para los de administración. Una sesión abierta en un equipo ajeno no basta para sacar un token.
- **API de administración:** los tokens de alcance *Administración* (`security.admin_tokens_enabled`, **apagado de forma predeterminada**),
  con los que un programa usa la [API de administración](../../uso/api.md#administracion), y desde qué redes valen
  (`security.admin_token_allowed_networks`). Solo los crean administradores, duran como mucho 30 días y el *Resumen* avisa
  mientras haya alguno; la tarjeta dice cuántos valen y cuándo caduca el primero. Si no se va a automatizar la
  administración, déjalo apagado.
- **Explorador de la API** (`/api/v1/docs`, `security.api_explorer_enabled`): cada operación con ejemplos y un botón para
  probarla, con los permisos de quien la prueba. El botón *Abrir* lleva a él. No llama a nada de fuera del servidor.
  Apagado, la dirección da 404.

## WebDAV

- **Cómo se conecta:** la dirección para copiar, los pasos de Windows, macOS, Linux y rclone, y **Probar la
  conexión**: StorageWeb pregunta a esa dirección como lo haría un cliente (`OPTIONS`) y dice si contesta como una
  unidad de red, si va por HTTPS y cuánto tarda. Si falla (un proxy que no deja pasar WebDAV, una dirección pública
  mal puesta), la pestaña lleva el punto naranja. Queda en la auditoría como `webdav_tested`.
- **Ajustes:**
    - Encendida (`security.webdav_enabled`) y si se admite la contraseña de la cuenta (`security.webdav_passwords_enabled`,
      apagado de forma predeterminada: mejor tokens).
    - **Solo lectura para todos** (`security.webdav_read_only`): por la unidad de red se ve y se descarga, pero subir,
      crear carpetas, renombrar, mover, copiar y borrar se rechazan (`403`, motivo `read_only`). La web sigue igual.
    - **Redes desde las que se puede usar** (`security.webdav_allowed_networks`, vacío = desde cualquiera; una dirección o red
      e Intro para añadirla): desde otra dirección, `403` con el motivo `network_not_allowed`, sin mirar las credenciales ni contar como intento fallido.
    - **Cuánto dura en uso un archivo abierto** (`security.webdav_lock_minutes`, 60 minutos): quien abre un documento por la
      unidad de red (Word, Excel…) lo tiene para él y nadie más lo cambia, tampoco en la web ni con la API. Su programa lo
      renueva mientras lo tiene abierto; si se cuelga, los demás esperan esto. Un administrador puede liberarlo antes,
      desde el panel de detalles del explorador (`lock_released` en la auditoría).
    - **Las carpetas reemplazadas van a la papelera** (`trash.keep_replaced_folders`): copiar o mover una carpeta encima de
      otra con el mismo nombre y elegir *Reemplazar* la elimina entera; encendido, va a la papelera. Solo pasa por la
      unidad de red (y VS Code), por eso está aquí y no en *Papelera*.

Con los tokens apagados y sin admitir la contraseña, **nadie puede entrar** por WebDAV.

### Si alguien no consigue conectar

1. Mira la [auditoría](auditoria.md). Un `login_failed` con `reason=password_not_allowed via=webdav` es quien usa la
   contraseña de su cuenta sin estar admitida: que cree un token. No cuenta como intento fallido.
2. Los tokens y contraseñas erróneos sí cuentan, con un **contador propio**: una unidad mal configurada, que reintenta
   sola, no bloquea el inicio de sesión en la web. También cuentan para el [bloqueo automático de IPs](intentos.md).
3. Pulsa **Probar la conexión**. Si falla, suele ser el proxy: su tamaño máximo de petición tiene que ser al menos
   `server.max_request_mb` ([HTTPS con nginx, Apache o Caddy](../../instalacion/https.md)). Los métodos de WebDAV
   (`PROPFIND`, `MOVE`…) pasan por los tres sin configurar nada más.
4. Si el Explorador entra pero Word o Excel no abren los documentos, falta
   [permitir el servidor en Office](#permitir-el-servidor-en-office).

### Permitir el servidor en Office

Con Microsoft 365, y con Office 2016, 2019 y 2021 que no sean de licencia por volumen, Word, Excel y PowerPoint **no abren
documentos directamente desde la unidad de red** hasta que se permite el servidor. Es una protección de Office para Windows:
no pide usuario y contraseña a un servidor que no conoce
([lo que dice Microsoft](https://learn.microsoft.com/microsoft-365-apps/security/basic-authentication-prompts-blocked)).
El Explorador no la necesita: copiar, mover y borrar funcionan igual sin ella.

=== "En toda la organización"

    1. Instala las [plantillas administrativas de Microsoft 365](https://www.microsoft.com/download/details.aspx?id=49030),
       versión 5359.1000 o posterior.
    2. En la *Consola de administración de directivas de grupo*, ve a *User Configuration → Policies → Administrative
       Templates → Microsoft Office 2016 → Security Settings*. Vale también para Microsoft 365.
    3. Abre **Allow specified hosts to show Basic Authentication prompts to Office apps**, ponla en *Enabled* y escribe el
       nombre del servidor, sin `https://` ni `/dav/`: `files.empresa.es`. Si hay varios, sepáralos con `;`.
    4. En el equipo, ejecuta `gpupdate /force` y vuelve a abrir Office.

    También se puede poner con *Cloud Policy*, sin directivas de grupo.

    **Para desactivarla**, ponla en *Not Configured*, o quita el servidor de la lista.

=== "En un solo equipo"

    La directiva es de cada usuario, y solo la puede escribir un administrador. Primero, con el usuario que va a abrir los
    documentos, mira su identificador (empieza por `S-1-`):

    ```powershell
    whoami /user
    ```

    Después, en una consola **de administrador** y sin que ese usuario cierre la sesión, con su identificador en lugar de
    `<SID>`:

    ```powershell
    reg add "HKU\<SID>\Software\Policies\Microsoft\Office\16.0\Common\Identity" /v basichostallowlist /t REG_EXPAND_SZ /d files.empresa.es /f
    ```

    Vuelve a abrir Office. Microsoft no documenta el nombre de ese valor: es el que se usó al probarlo con StorageWeb.

    **Para desactivarla**, igual, en una consola de administrador:

    ```powershell
    reg delete "HKU\<SID>\Software\Policies\Microsoft\Office\16.0\Common\Identity" /v basichostallowlist /f
    ```

    **Para saber si está puesta**, con el usuario:

    ```powershell
    reg query "HKCU\Software\Policies\Microsoft\Office\16.0\Common\Identity" /v basichostallowlist
    ```

Permite solo tu servidor, y siempre por HTTPS: Office le manda el usuario y la contraseña en cada petición. Por eso es
mejor un token que la contraseña de la cuenta: se revoca sin cambiarla. Con una dirección `http://` la directiva no basta.

Más detalles para quien la usa, en [Unidad de red](../../uso/unidad-de-red.md).

## Aplicaciones

- **Visual Studio Code** tiene su propia página, [VS Code](vscode.md): la extensión para descargar,
  conectar desde el navegador, los equipos conectados, las plantillas de directivas y lo que cada servidor propone u
  obliga. Aquí, solo el camino.
- **Lo que necesitan:** la dirección pública (`network.public_url`: los enlaces «Abrir en VS Code» y las passkeys),
  HTTPS (las aplicaciones envían su token en cada petición; este mismo equipo vale sin él para probar), los tokens de
  API y la unidad de red. Lo que falte pone el punto naranja en la pestaña y lleva a su página.
- **Otros programas:** la dirección para Cyberduck o WinSCP y un ejemplo de `curl` contra la API, listos para copiar.

![Seguridad → API y WebDAV, pestaña Ahora: el periodo, las cifras de los tokens, el uso, con qué se conectan y la última actividad](../../img/admin/aplicaciones.webp)
