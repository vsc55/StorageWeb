# Roles y permisos

## Roles

| Rol | Puede |
|---|---|
| `admin` | Todo sobre archivos (menos descargar lo que está en cuarentena, que se da aparte), y además *Administración*: usuarios, ajustes y auditoría |
| `user` | Los permisos de `permissions.user`. De forma predeterminada: subir, descargar y crear carpetas |
| `none` | *Sin permisos*: entra y ve qué hay en las carpetas a las que tiene acceso, pero no puede descargar ni cambiar nada; lo demás se lo dan sus grupos. Es el de las cuentas nuevas de forma predeterminada |

Hay tres protecciones: un admin no puede quitarse el rol, ni desactivarse, ni borrarse a sí mismo, y siempre debe quedar **al menos un admin activo**.

La última vale también para el rol que da un proveedor o un directorio (la tabla de grupos y roles al entrar, o la tarea *Revisar las cuentas*): si el único administrador activo deja de estar en el grupo que le daba el rol, **se queda de administrador** y se apunta en la auditoría como `role_kept`. En cuanto haya otro, lo pierde al entrar o en la siguiente revisión.

!!! warning "Ten al menos una cuenta local de administrador"
    Dos cosas sí pueden dejar el servidor sin administradores:

    - **El directorio desactiva o borra la cuenta**, o la deja fuera de los grupos que pueden entrar: *Revisar las cuentas* la desactiva aunque sea la última, porque esa persona ya no puede entrar por ahí. El [registro del servicio](../../operacion/registros.md) lo dice.
    - **La línea de comandos**, a propósito: es la vía de rescate.

    Si te quedas sin ninguno, `storageweb-admin user-create <nombre> --role admin` crea otro.

## Permisos sobre archivos

| Permiso | `admin` | `user` (predeterminado) | Carpeta de solo lectura |
|---|---|---|---|
| Descargar | ✔ | ✔ | ✔ |
| Subir | ✔ | ✔ | ✘ |
| Crear carpetas | ✔ | ✔ | ✘ |
| Renombrar | ✔ | ✘ | ✘ |
| Eliminar | ✔ | ✘ | ✘ |
| Editar archivos de texto | ✔ | ✘ | ✘ |
| Compartir con enlaces | ✔ | ✘ | ✔ (solo para descargar) |
| Ver la papelera | ✔ (todas) | ✘ | ✘ |
| Descargar lo que está en cuarentena | ✘ (se da con un rol propio) | ✘ | ✔ |

Qué hace falta para cada acción concreta (mover, reemplazar, restaurar, crear un buzón…), y qué deja hacer un token de solo lectura, está en [Qué permiso pide cada acción](../../referencia/permisos.md).

*Editar archivos de texto* deja cambiar y guardar desde el visor los archivos de texto en UTF-8 que se pueden ver (botón **Editar**); es aparte de *Subir* y *Eliminar*, que son los que pide la unidad de red para sobrescribir. Con un token de solo lectura no se edita.

Ver el contenido de una carpeta (sus nombres, tamaños y fechas) y buscar por el nombre no piden ningún permiso: basta con
tener acceso a ella. **Buscar dentro de los archivos** pide *Descargar*, porque enseña trozos de su texto.

*Descargar lo que está en cuarentena* solo vale para administradores. Lo trae **Analista de cuarentena**, un rol propio
que ya viene creado y que se le da a un administrador con un grupo (ver [Integridad](../seguridad/integridad.md)).

*Ver la papelera* deja ver, restaurar y eliminar para siempre lo borrado en la carpeta personal propia y lo que
uno mismo borró en las compartidas ([Papelera](../sistema/papelera.md)). Sin él, lo borrado también va a la papelera,
pero solo lo restaura un administrador. Para dárselo a un grupo, un rol propio con el permiso y ese rol al grupo.
Quien lo tiene (y los administradores) puede además **eliminar para siempre sin pasar por la papelera** al borrar: lo
mismo que podría hacer borrando y vaciándola después. A los demás, la papelera les protege también de un borrado
malintencionado.

*Compartir con enlaces* deja crear [enlaces para gente sin cuenta](../acceso/enlaces.md#enlaces-para-compartir) de lo que la persona
puede descargar (y buzones donde puede subir). En una carpeta de solo lectura, solo enlaces para descargar.

Los permisos del rol `user` se cambian en *Acceso → Roles*, en la ficha de *Usuario* (los fijados en `config.json` o en el entorno salen bloqueados). El servidor los comprueba en cada acción, también en la API: la interfaz solo oculta los botones.

*Acceso → Roles* tiene dos vistas, como *Personas → Usuarios* y *Grupos*: **Lista** (una tabla con los permisos, cuántas personas y grupos tienen cada rol y sus acciones) y **Paneles** (los roles a la izquierda y la ficha del elegido a la derecha), con una búsqueda por nombre o descripción y por tipo (de serie o propios). Se recuerda la última vista; al crear un rol se vuelve a ella. **Clonar** abre *Nuevo rol* con los permisos y la descripción de otro (también de *Usuario* o *Sin permisos*, no de *Administrador*) y el nombre «X (copia)»: se cambia lo que haga falta y se crea, sin tocar el original. El nombre de un rol abre su ficha en su propia página, la misma que en *Paneles*; la de *Administrador* y la de *Sin permisos* se ven, pero no se editan.

Arriba, una **banda** dice cuántos roles hay, cuál reciben las cuentas nuevas, cuántas personas no pueden hacer nada con los archivos y los roles propios que no tiene nadie; en naranja si las cuentas nuevas son administradoras (lo avisa también el Resumen, con el punto en el menú). En la ficha de un rol, los **permisos van por temas** (Archivos, Compartir, Papelera, Integridad), cada uno con lo que hace, y la pestaña **Comparar** lo pone al lado de otro rol, permiso a permiso, con las diferencias marcadas.

### Roles propios

En *Acceso → Roles* se crean **roles propios**: un nombre y los permisos de la tabla de arriba que quieras (por
ejemplo, *Lectores* solo descarga; *Editores* además sube, renombra y edita textos). Se asignan:

- **a una persona**, en su ficha (pestaña *Perfil*), en bloque desde la lista de personas o con
  `storageweb-admin user-update ana --role editores`: es su rol, uno solo;
- **a un grupo**, en la ficha del grupo (*Rol de los miembros*): todos sus miembros reciben también esos permisos.

![Acceso → Roles: los integrados y uno propio, con sus permisos, cuántas personas y grupos lo tienen y la estrella del rol de las cuentas nuevas](../../img/admin/roles.webp)

Lo que puede hacer una persona es la **suma** de su rol y de los roles de sus grupos. *Administrador* sigue siendo
especial: lo da el rol de cada persona o la tabla de grupos y roles de su método de inicio de sesión (PAM, LDAP,
[Entra ID](entra-id.md), OpenID Connect o SAML), nunca un grupo local (si no, añadir a alguien a un grupo lo haría
administrador). En esa tabla también se puede elegir un rol propio.

El **rol de las cuentas nuevas** (`permissions.default_role`) es el que lleva la **estrella** rellena delante del
nombre, en las dos vistas; se cambia pulsando la estrella de otro (cualquiera, también *Administrador*: la página lo
confirma antes y *Seguridad → Estado de la seguridad* lo marca como un problema mientras siga así). Es el que reciben las cuentas que se dan de alta desde la web o con `user-create` sin `--role`, las
importadas y las que crea un método de inicio de sesión al entrar si el suyo está vacío (en Entra ID, *Rol de quien
no está en ninguna fila con rol* vacío = este). De forma predeterminada, **Sin permisos**: una cuenta nueva no puede hacer nada con los archivos
hasta que un grupo o un rol se lo da. Para que puedan subir y descargar desde el primer día, elige *Usuario*.

Borrar un rol deja a sus personas **sin permisos** (rol *Sin permisos*: nunca ganan permisos porque se borre un rol) y
sus grupos dejan de dar rol. En las carpetas de solo lectura,
diga lo que diga el rol, solo se descarga (y se comparte para descargar). Cada cambio queda en la auditoría
(`role_created`, `role_updated`, `role_deleted`, `group_role_changed`).
