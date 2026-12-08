# Aplicaciones y API

*Seguridad → Aplicaciones y API* reúne cómo entran los programas: los **tokens de API** (scripts, la unidad de red,
VS Code), la **API de administración**, la **unidad de red** (WebDAV) y las **aplicaciones conectadas** como la
extensión de Visual Studio Code. Arriba, una banda dice si la API y la unidad de red están encendidas, cuántos tokens
valen (y cuántos de administración), cuántos equipos tienen VS Code conectado y cuántas operaciones se hicieron por la
unidad de red en 24 horas; se pone naranja si a las aplicaciones les falta algo o si la última prueba de la unidad de
red falló. Debajo, cuatro pestañas. La página **se pone al día sola** (cada `storage.live_seconds` mientras está a la vista) con lo que hacen los programas (por la unidad de red o con un token), los tokens que se crean, revocan o rotan y las aplicaciones que se conectan; si estás a medias de algo (escribiendo, con una ventana abierta o cambios sin guardar), avisa con *Actualizar* en vez de cambiarla.

Los tokens de cada persona y sus acciones (revocar) siguen en [*Personas → Sesiones y tokens*](../personas/sesiones.md);
cómo se crean, en [*Mi perfil → Tokens de API*](../../uso/api.md).

## Ahora

Solo datos, nada se cambia:

- **Cifras:** tokens vigentes (de lectura y de lectura y escritura), los de **administración** (quién y cuándo caduca,
  en naranja mientras haya uno), los que **caducan en 30 días** y los que **nadie usa** desde hace
  `security.api_token_unused_days` días (mejor revocarlos).
- **Uso por día** (30 días) en columnas apiladas por vía: **API** (cualquier token), **unidad de red** y **VS Code**
  (los tokens de la extensión). Sale de la [auditoría](../../referencia/auditoria.md): lo que hicieron los programas
  (subir, descargar, mover, borrar…). Listar carpetas por la unidad de red no se apunta, así que no cuenta.
- **Tokens usados últimamente:** cuál, de quién, su alcance, con qué programa, cuándo y desde qué dirección.
- **Con qué se conectan** (7 días): cuántas personas por programa (el Explorador de Windows, el Finder, rclone,
  VS Code, un script…). Se sabe por el último programa con el que se usó cada token (su `User-Agent`); la contraseña de
  una cuenta en la unidad de red no cuenta.

## API

- **Tokens personales:**
    - Permitirlos (`security.api_tokens`). Apagado, no vale ninguno: ni scripts, ni la unidad de red con token, ni VS
      Code.
    - **Qué pueden pedir** (`security.api_token_max_scope`): *Lectura y escritura* (de serie) o *Solo lectura*. Con
      solo lectura, nadie crea uno que pueda subir, mover o borrar, y una aplicación que pide escribir (VS Code)
      recibe uno de lectura. Los que ya existen no cambian.
    - **Duración máxima** (`security.api_token_max_days`, 0 = sin límite) y **aviso de los que nadie usa**
      (`security.api_token_unused_days`).
    - **Como mucho, por persona** (`security.api_tokens_per_user`, 0 = sin límite): cuántos vigentes a la vez, con los
      de las aplicaciones conectadas (los de administración, aparte). Al llegar, hay que revocar uno para crear otro;
      rotar no cuenta como uno más.
    - **Pedir la verificación en dos pasos para crear uno** (`security.api_token_mfa`): quien la tiene la confirma
      antes de crear o rotar un token (un código en el mismo formulario o una passkey confirmada en *Seguridad*),
      como ya se pide para los de administración. Una sesión abierta en un equipo ajeno no basta para sacar un token.
- **API de administración:** los tokens de alcance *Administración* (`security.admin_tokens`, **apagado de serie**),
  con los que un programa usa la [API de administración](../../uso/api.md#administracion), y desde qué redes valen
  (`security.admin_token_networks`). Solo los crean administradores, duran como mucho 30 días y el *Resumen* avisa
  mientras haya alguno; la tarjeta dice cuántos valen y cuándo caduca el primero.
- **Explorador de la API** (`/api/v1/docs`, `security.api_explorer`): cada operación con ejemplos y un botón para
  probarla, con los permisos de quien la prueba. El botón *Abrir* lleva a él.

## Unidad de red

- **Cómo se conecta:** la dirección para copiar, los pasos de Windows, macOS, Linux y rclone, y **Probar la
  conexión**: StorageWeb pregunta a esa dirección como lo haría un cliente (`OPTIONS`) y dice si contesta como una
  unidad de red, si va por HTTPS y cuánto tarda. Si falla (un proxy que no deja pasar WebDAV, una dirección pública
  mal puesta), la pestaña lleva el punto naranja. Queda en la auditoría como `webdav_checked`.
- **Ajustes:**
    - Encendida (`security.webdav`) y si se admite la contraseña de la cuenta (`security.webdav_passwords`,
      apagado de serie: mejor tokens).
    - **Solo lectura para todos** (`security.webdav_read_only`): por la unidad de red se ve y se descarga, pero subir,
      crear carpetas, renombrar, mover, copiar y borrar se rechazan (`403`, motivo `read_only`). La web sigue igual.
    - **Redes desde las que se puede usar** (`security.webdav_networks`, vacío = desde cualquiera; una dirección o red
      e Intro para añadirla): desde otra dirección, `403` con el motivo `network_not_allowed`, sin mirar las credenciales ni contar como intento fallido.
    - **Las carpetas reemplazadas van a la papelera** (`trash.replaced_folders`): copiar o mover una carpeta encima de
      otra con el mismo nombre y elegir *Reemplazar* la elimina entera; encendido, va a la papelera. Solo pasa por la
      unidad de red (y VS Code), por eso está aquí y no en *Papelera*.

Más detalles para quien la usa, en [Unidad de red](../../uso/unidad-de-red.md).

## Aplicaciones

- **Visual Studio Code:** descargar la extensión (la que trae el servidor) y:
    - **Conectar desde el navegador** (`security.app_connect`, encendido de serie): la extensión abre esta web, la
      persona inicia sesión y vuelve con un token. Apagado, `/connect/vscode` da 404 y se conecta con un token hecho a
      mano.
    - **Entrar con la cuenta del equipo** (solo lectura aquí): sin navegador, con la cuenta de Microsoft de Windows. Se
      enciende en *Inicio de sesión*, en la tarjeta de su método ([Entra ID](../personas/entra-id.md#entrar-desde-vs-code-con-la-cuenta-de-windows), `auth.entraid.desktop_sign_in`).
    - **Los equipos conectados:** cada uno con su persona, cómo se conectó (navegador o cuenta del equipo), cuándo se
      usó y cuándo caduca, y **Desconectar** (su token deja de valer y la extensión pide entrar otra vez; auditoría
      `api_token_revoked`).
- **Lo que necesitan:** la dirección pública (`network.public_url`: los enlaces «Abrir en VS Code» y las passkeys),
  HTTPS (las aplicaciones envían su token en cada petición; este mismo equipo vale sin él para probar), los tokens de
  API y la unidad de red. Lo que falte pone el punto naranja en la pestaña y lleva a su página.
- **Otros programas:** la dirección para Cyberduck o WinSCP y un ejemplo de `curl` contra la API, listos para copiar.

Más detalles para quien la usa, en [Visual Studio Code](../../uso/vscode.md).

![Seguridad → Aplicaciones y API, pestaña Aplicaciones: VS Code con los equipos conectados, lo que necesitan y otros programas](../../img/admin/aplicaciones-equipos.webp)

![Seguridad → Aplicaciones y API, pestaña Ahora: las cifras de los tokens, el uso por día y con qué se conectan](../../img/admin/aplicaciones.webp)
