# Usuarios

## Orígenes de usuario

| Origen | Cómo entra | Quién lo crea |
|---|---|---|
| **Local** | Usuario y contraseña (hash scrypt en la base de datos; mínimo 10 caracteres o los de `security.password_min_length`) | Un admin, desde la web o la CLI |
| **Sistema (PAM)** | Usuario y contraseña del sistema operativo | Automático en su primer login (`auth.pam.enabled`) |
| **Entra ID** | Botón *Iniciar sesión con* y el nombre del proveedor | Automático (`auto_provision`) o un admin por adelantado |
| **OpenID Connect** o **SAML** | El botón de su proveedor (Google, Keycloak, Okta, AD FS…; ver [OpenID Connect](oidc.md) y [SAML](saml.md)) | Automático en su primer inicio de sesión o un admin por adelantado |
| **LDAP o Active Directory** | Usuario y contraseña de su directorio ([LDAP](ldap.md)) | Automático en su primer inicio de sesión o un admin por adelantado |
| **Cuenta de servicio** | No inicia sesión: solo funciona con tokens de API | Un admin, al [darle un token](sesiones.md#para-una-cuenta-de-servicio), o desde la CLI (`--source service`) |

## Gestión

=== "Web"

    *Personas → Usuarios*: crear, **importar de Entra ID o de LDAP** (buscar en el directorio y dar de alta antes de que entren; el método tiene que estar encendido; ver [Entra ID](entra-id.md#importar-personas-antes-de-que-entren) y [LDAP](ldap.md)), editar (rol, grupos, carpeta, estado), cambiar la contraseña, activar o desactivar y eliminar.
    Hay dos vistas para elegir con el selector *Lista · Paneles* (se recuerda la última):

    - **Lista:** filtros por estado, origen, rol y grupo, paginación y **acciones en bloque** (añadir a un grupo, cambiar el rol, activar, desactivar). Cada acción se aplica a cada usuario con sus protecciones; los que no se pueden cambiar se listan.
    - **Paneles:** los filtros arriba, la lista a la izquierda y, a la derecha, la ficha del elegido, la misma que en su página.

    ![Personas → Usuarios, vista de lista](../../img/admin/usuarios.webp)

    La ficha de cada usuario muestra su **acceso efectivo** (qué carpetas ve, con qué permiso y por qué: su carpeta, abierta a todos, por su nombre o por un grupo) y su **actividad** más reciente en la auditoría.

    ![La ficha de una usuaria de Entra ID, en la pestaña Perfil: su nombre y su correo, de solo lectura, y su rol](../../img/admin/usuario.webp)
    La lista se puede filtrar por estado (*Todos*, *Activo*, *Desactivado*), se busca en ella por usuario, nombre o correo, sin distinguir mayúsculas ni tildes («garcia» encuentra a *García*), y cada fila tiene sus acciones como iconos: **Editar** (lápiz), **Cambiar contraseña** (llave; desactivada en las cuentas de Entra ID o PAM, cuya contraseña se gestiona allí) y **Desactivar**/**Activar**; con el ratón encima se ve qué hace cada uno. *Cambiar contraseña* también está en la vista de paneles, y no dentro de *Editar*. El servidor vuelve a comprobarlo todo: un botón desactivado no se salta con una petición hecha a mano. La ficha de cada usuario tiene a la izquierda la lista de todos (con un buscador), arriba quién es (rol, origen, estado, alta y último acceso, con *Cambiar contraseña* y *Desactivar*) y debajo sus pestañas: *Perfil* (nombre, correo y rol; al final, *Eliminar usuario*), *Grupos* (que le dan sus carpetas compartidas), *Carpeta personal* (ruta, cuota y lo que ocupa), *Seguridad* (verificación en dos pasos y quitarla, sesiones y tokens, con **Nuevo token**), *Favoritos* (los enlaces de arriba de su explorador: todos, también los que ya no le sirven porque perdió el acceso o están ocultos; quitar uno o todos y añadirle uno de sus carpetas que exista, sin tocar sus archivos; auditado), *Acceso efectivo* (qué ve y por qué) y *Actividad*. La barra *Cambios sin guardar* solo aparece al tocar algo y guarda lo de todas las pestañas a la vez; si se sale o se elige a otra persona sin guardar, avisa. Activar o desactivar se hace solo con su botón, no al editar. *Cambiar contraseña* se abre en una ventana encima de la lista o de los paneles, sin salir de ellos, con la contraseña nueva dos veces (si no cumple las reglas o no coinciden, el aviso sale en la misma ventana; sin JavaScript, en su propia página); al guardarla se cierran todas las sesiones de esa persona (`password_reset_by_admin` en la auditoría), pero sus tokens de API siguen valiendo; para cortarle el paso del todo, desactívala o revoca sus tokens en la ficha. La propia se cambia en *Mi perfil*, que pide la actual.

=== "CLI"

    ```bash
    sudo storageweb-admin user-create ana --role user --groups rrhh,it   # grupos manuales; se crean si no existen
    sudo storageweb-admin user-update ana --role admin
    sudo storageweb-admin user-update ana --disable
    sudo storageweb-admin user-update ana --locale en      # idioma preferido de la interfaz
    sudo storageweb-admin user-password ana
    sudo storageweb-admin user-create juan@contoso.com --source oidc-<uid>     # alta previa de Entra ID (la clave de su proveedor)
    sudo storageweb-admin user-list
    sudo storageweb-admin user-exists ana && echo "ya existe"   # para scripts: lo dice el código de salida
    sudo storageweb-admin user-delete ana                       # la cuenta; sus archivos se quedan
    ```

### Nombres de usuario

Un nombre de usuario lleva letras, números y `. _ @ + -`, empieza por letra o número y **no acaba en punto**. Con la plantilla de las carpetas personales (`storage.home_template`, `{username}`), el nombre se convierte en el de la carpeta: en minúsculas, con `_` en lugar de lo que no vale en un nombre de carpeta (como `+`) y sin puntos al final. Por eso dos nombres distintos podrían dar la misma carpeta («a+b» y «a_b»), y una cuenta vería y cambiaría los archivos de la otra. StorageWeb no lo permite por ninguna vía: al crear una cuenta (web, API o CLI), al importarla del directorio, en el alta automática de Entra ID o PAM y cuando el proveedor cambia el nombre de alguien, un nombre que daría la carpeta de otra cuenta se rechaza (`user_rename_failed` en la auditoría si era un cambio de nombre).

Los campos de ruta de la administración (la carpeta personal, los favoritos, la ruta de una carpeta compartida y la carpeta de las copias fuera del servidor) tienen un botón **Examinar** para ir por las carpetas y elegir, y se autocompletan mientras se escribe con lo que hay en la carpeta escrita. Miran a donde corresponde: las carpetas de esa persona, la ubicación de almacenamiento elegida o, sin ella, el disco del servidor (ahí, solo carpetas y, si las hay, solo dentro de las [carpetas del servidor permitidas](../sistema/ubicaciones.md#carpetas-permitidas)). Solo lo usan administradores y solo desde la propia página (pide el token CSRF en una cabecera); en las carpetas de una persona y en una ubicación no se sale de ellas (ni con `..` ni siguiendo un enlace simbólico) ni enseña lo oculto para todos, y en el disco nunca lista rutas de red (`\\equipo\recurso`) ni de dispositivo: el servidor se conectaría a otro equipo con su cuenta.

![Examinar en los favoritos de una persona: sus carpetas y archivos para elegir](../../img/admin/examinar.webp)

### Desactivar en lugar de eliminar

Desactivar funciona con **cualquier origen**: local, Entra ID o PAM. Una cuenta desactivada no puede iniciar sesión aunque Microsoft o el sistema la sigan autenticando: StorageWeb rechaza el acceso con «Tu cuenta está desactivada» (también con usuario y contraseña, si la contraseña es la buena: no cuenta como intento fallido). Sus archivos, grupos y preferencias se conservan para cuando se active de nuevo.

**Qué pasa en ese momento** (y, salvo la sesión, también cuando alguien pierde el acceso a una carpeta, por ejemplo al desactivar el grupo que se la daba):

| | Qué pasa |
|---|---|
| Sesiones en la web | Se cierran al momento. Si tenía una página abierta, su siguiente clic lleva a la página de inicio de sesión; lo que pida el JavaScript de la página avisa «Tu sesión ha terminado» y lleva a la página de inicio de sesión, y al volver se regresa a la misma página. Un envío de esa página (guardar, borrar…) no da «token CSRF no válido» ni cuenta para bloquear la IP. |
| Editor | Si estaba guardando, lo escrito no se pierde: al volver al archivo se ofrece recuperarlo. |
| Tokens de API, unidad de red y extensión de VS Code | Dejan de valer en la siguiente petición (vuelven a valer si se activa de nuevo). El programa recibe el motivo (`X-StorageWeb-Reason: account_disabled`) y la extensión lo dice tal cual. Los reintentos de un token que fue bueno no cuentan para bloquear la IP. |
| Descargas en curso (archivo, ZIP, unidad de red, enlaces) | Se comprueba cada 30 segundos mientras se envían: si ya no puede, **se cortan** a mitad (el cliente sabe que no la tiene entera) y queda `download_cut` en la auditoría. |
| Subidas por partes (archivos grandes) | La parte siguiente se rechaza y lo subido a medias **se borra** al momento. Las que nadie sigue se borran solas a las `uploads.keep_unused_hours` (cada hora). |
| Subida o descarga de una sola vez ya empezada | Termina. |
| Enlaces para compartir que creó | Dejan de funcionar al momento (y su descarga en curso se corta). |

Al eliminar un usuario, **sus archivos se conservan** en el disco, pero se pierde la cuenta. Sus tokens de API se revocan y siguen en el [histórico](sesiones.md#el-historico-de-los-tokens) con su nombre.

!!! warning "Usuarios de Entra ID con alta automática"
    Si el `auto_provision` de su Entra ID está activo, **eliminar** a un usuario de Entra ID no le bloquea: en su siguiente inicio de sesión se crea otra vez con el rol predeterminado. Para bloquearle, desactívalo.

Las dos acciones quedan en la [auditoría](../../referencia/auditoria.md) como `user_disabled` y `user_enabled`. Un admin no puede desactivarse a sí mismo, ni desactivar al último admin activo. (Un directorio sí puede: ver [Roles](roles.md#roles).)
