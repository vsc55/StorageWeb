# Usuarios

## Orígenes de usuario

| Origen | Cómo entra | Quién lo crea |
|---|---|---|
| **Local** | Usuario y contraseña (hash scrypt en SQLite; mínimo 10 caracteres o los de `security.password_min_length`) | Un admin, desde la web o la CLI |
| **Sistema (PAM)** | Usuario y contraseña del sistema operativo | Automático en su primer login (`auth.pam.enabled`) |
| **Entra ID** | Botón *Iniciar sesión con Microsoft* | Automático (`auto_provision`) o un admin por adelantado |

## Gestión

=== "Web"

    *Personas → Usuarios*: crear, **importar de Entra ID** (buscar en el directorio y dar de alta antes de que entren; ver [Entra ID](entra-id.md#importar-personas-antes-de-que-entren)), editar (rol, grupos, carpeta, estado), cambiar la contraseña, activar o desactivar y eliminar.
    Hay dos vistas para elegir con el selector *Lista · Paneles* (se recuerda la última):

    - **Lista:** filtros por estado, origen, rol y grupo, paginación y **acciones en bloque** (añadir a un grupo, cambiar el rol, activar, desactivar). Cada acción se aplica a cada usuario con sus protecciones; los que no se pueden cambiar se listan.
    - **Paneles:** lista a la izquierda y detalle con lo mismo que la ficha: arriba quién es (origen, alta y último acceso) con *Desactivar*, *Cambiar contraseña* y *Eliminar usuario*, y las pestañas *Perfil* (nombre, correo, rol, carpeta personal, cuota y lo que ocupa), *Grupos*, *Acceso efectivo*, *Favoritos*, *Seguridad* (verificación en dos pasos, sesiones y tokens) y *Actividad*.

    ![Personas → Usuarios, vista de lista](../../img/admin/usuarios.webp)

    La ficha de cada usuario muestra su **acceso efectivo** (qué carpetas ve, con qué permiso y por qué: su carpeta, abierta a todos, por su nombre o por un grupo) y su **actividad reciente** en la auditoría.

    ![La ficha de una usuaria de Entra ID: datos de solo lectura, acceso efectivo, sesiones y actividad](../../img/admin/usuario.webp)
    La lista se puede filtrar por estado (*Todos*, *Activos*, *Desactivados*) y cada fila tiene sus acciones como iconos: **Editar** (lápiz), **Cambiar contraseña** (llave; desactivada en las cuentas de Entra ID o PAM, cuya contraseña se gestiona allí) y **Desactivar**/**Activar**; con el ratón encima se ve qué hace cada uno. *Cambiar contraseña* también está en la vista de paneles, y no dentro de *Editar*. El servidor vuelve a comprobarlo todo: un botón desactivado no se salta con una petición hecha a mano. La ficha de cada usuario se ordena por lo que se viene a hacer: arriba, quién es (rol, origen, estado, alta y último acceso); después lo que se edita, *Perfil* (nombre y correo), *Acceso* (el rol y los grupos, que deciden juntos qué puede hacer y qué ve; el resultado, en *Acceso efectivo* al lado) y *Carpeta personal* (ruta, cuota y lo que ocupa), con una barra *Cambios sin guardar* que solo aparece al tocar algo (y avisa si se sale sin guardar); luego *Inicio de sesión y seguridad* (verificación en dos pasos y quitarla, sesiones y tokens), *Favoritos* (los enlaces de arriba de su explorador: todos, también los que ya no le sirven porque perdió el acceso o están ocultos; quitar uno o todos y añadirle uno de sus carpetas que exista, sin tocar sus archivos; auditado) y, al final, la zona peligrosa: desactivar y eliminar. Activar o desactivar se hace solo con su botón, no al editar. Se abre en una ventana encima de la lista o de los paneles, sin salir de ellos, con la contraseña nueva dos veces (si no cumple las reglas o no coinciden, el aviso sale en la misma ventana; sin JavaScript, en su propia página); al guardarla se cierran todas las sesiones de esa persona (`password_reset_by_admin` en la auditoría), pero sus tokens de API siguen valiendo; para cortarle el paso del todo, desactívala o revoca sus tokens en la ficha. La propia se cambia en *Mi perfil*, que pide la actual.

=== "CLI"

    ```bash
    sudo storageweb-admin user-create ana --role user --groups rrhh,it   # grupos manuales; se crean si no existen
    sudo storageweb-admin user-update ana --role admin
    sudo storageweb-admin user-update ana --disable
    sudo storageweb-admin user-update ana --locale en      # idioma preferido de la interfaz
    sudo storageweb-admin user-password ana
    sudo storageweb-admin user-create juan@contoso.com --source oidc-<uid>     # alta previa de Entra ID (la clave de su proveedor)
    sudo storageweb-admin user-list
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

Al eliminar un usuario, **sus archivos se conservan** en el disco, pero se pierde la cuenta.

!!! warning "Usuarios de Entra ID con alta automática"
    Si el `auto_provision` de su Entra ID está activo, **eliminar** a un usuario de Entra ID no le bloquea: en su siguiente inicio de sesión se crea otra vez con el rol predeterminado. Para bloquearle, desactívalo.

Las dos acciones quedan en la [auditoría](../../referencia/auditoria.md) como `user_disabled` y `user_enabled`. Un admin no puede desactivarse a sí mismo, ni desactivar al último admin activo.
