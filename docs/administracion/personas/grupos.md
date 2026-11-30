# Grupos

*Personas → Grupos* reúne los grupos que dan acceso a las carpetas compartidas. Cada grupo tiene un **identificador** (el que usan las carpetas, p. ej. `rrhh`), un nombre visible y un origen:

| Origen | Miembros |
|---|---|
| Local | Los añade el admin a mano. |
| Entra ID | Se sincronizan en cada inicio de sesión desde el Object ID del grupo o el nombre del App Role (*Grupo externo*). El id_token debe incluir el claim `groups` o `roles`. |
| Sistema (PAM) | Miembros de un grupo del servidor, sincronizados en cada inicio de sesión. |

El grupo **Administradores** (`admins`) viene de serie y no se puede editar ni eliminar. Sus miembros son los usuarios con rol `admin`: añadir a alguien le da el rol y quitarlo se lo retira, con las mismas protecciones que el rol (no puedes quitártelo a ti mismo y siempre queda un admin activo). Las carpetas compartidas pueden usarlo con el identificador `admins`. Si el rol viene de Entra ID (`role_mappings`) o de PAM (`admin_groups`), se recalcula en el siguiente inicio de sesión.

El **nombre y el email** de los usuarios de Entra ID los pone Entra ID y se actualizan en cada inicio de sesión: en su ficha se ven pero no se pueden editar (se cambian en Entra ID). Si cambia su UPN, la cuenta se renombra al entrar; y las cuentas borradas o desactivadas en Entra ID se desactivan solas (ver [Cuentas al día con Entra ID](entra-id.md#cuentas-al-dia-con-entra-id)).

Un admin también puede añadir a mano a un usuario a un grupo de Entra ID o del sistema. Las pertenencias manuales **se conservan** al volver a iniciar sesión; las sincronizadas se cambian en el proveedor. En la ficha del usuario, los grupos sincronizados se ven con un candado.

Los grupos que llegan del proveedor o que usan las carpetas pero no están dados de alta aparecen como **grupos sin dar de alta**, con un botón para darlos de alta. Siguen funcionando igual mientras tanto: las carpetas pueden referenciar directamente un Object ID.

Con la lectura del directorio de Entra ID (permiso `Group.Read.All`, ver [Entra ID](entra-id.md)), al darlo de alta el formulario llega relleno con el **nombre** y la **descripción** del grupo en Entra ID y un **identificador** sacado del nombre («Permitir Instalación» → `permitir-instalacion`; si ya existe, `-2`…), que puedes cambiar antes de guardar. **Dar de alta todos** los da de alta de una vez con esos datos; los App Roles, que no están en el directorio, usan su nombre como identificador. Al elegir un grupo con el buscador del alta se rellenan igual.

**Importar de Entra ID** (botón junto a *Nuevo grupo*, con la lectura del directorio activada) busca grupos en el directorio mientras escribes, o los lista todos con *Mostrar todos*, y los da de alta igual que *Dar de alta*: con su nombre y descripción de Entra ID y un identificador sacado del nombre. Se pueden marcar varios, también de búsquedas distintas, e importarlos de una vez. Así puedes darles carpetas, rol y cuota antes de que entre ninguno de sus miembros: los miembros llegan en cada inicio de sesión.

**Desactivar** un grupo (en su ficha o en Paneles) lo deja como está, con sus miembros, su rol, su cuota y su acceso a carpetas, pero no da nada a nadie mientras siga desactivado: es como si sus miembros no estuvieran en él, aunque Entra ID o el sistema los sigan mandando. *Activar* lo devuelve tal cual. El grupo de serie no se desactiva. Las personas que Entra ID o el sistema mandan en él siguen apareciendo como miembros sincronizados (sin efecto), así que al activarlo ya están dentro. El **mapeo de roles** y los **grupos permitidos para entrar** de Entra ID van aparte: miran los grupos que manda Microsoft al iniciar sesión, no los de StorageWeb, y siguen aplicándose aunque el grupo con ese identificador esté desactivado aquí. Ver [Los grupos en cada inicio de sesión](entra-id.md#los-grupos-en-cada-inicio-de-sesion). La búsqueda tiene un filtro de estado (*Todos*, *Activos*, *Deshabilitados*).

**Clonar** abre *Nuevo grupo* relleno con lo de otro grupo: el nombre «X (copia)», la descripción, el rol y la cuota, y dos casillas marcadas para copiar también **sus miembros** y **su acceso a las carpetas compartidas**. La copia es siempre un grupo local: sus miembros quedan como añadidos a mano, aunque el original venga de Entra ID o del sistema. Las carpetas definidas en `config.json` no se cambian desde la web: si el original tiene acceso a alguna, se avisa para que lo añadas allí.

Cada grupo se ve con un **cuadrado con sus iniciales** (las personas, con un círculo); el de un grupo o una persona desactivados sale en gris con un símbolo de prohibido en la esquina.

Hay dos vistas para elegir, con el selector *Lista · Paneles* (se recuerda la última):

- **Lista:** tabla de grupos (con su estado) y una ficha por grupo con sus datos, miembros, carpetas, *Clonar*, *Desactivar* y baja.
- **Paneles:** lista a la izquierda y detalle con *Clonar*, *Desactivar*, *Eliminar* y las pestañas *Miembros*, *Carpetas* y *Ajustes*.

![Personas → Grupos: locales y de Entra ID, con sus miembros y carpetas](../../img/admin/grupos.webp)

La **matriz de accesos** está en *Acceso → Matriz de accesos*: una fila por grupo y una columna por carpeta compartida; cada celda es *—*, *Lectura* o *Escritura*. Guarda los cambios en los ajustes de las carpetas (`groups` y `read_only_groups`). Las carpetas abiertas a todos (`users: ["*"]`) no dependen de los grupos.

![Acceso → Matriz de accesos: una fila por grupo y una columna por carpeta](../../img/admin/matriz.webp)

Eliminar un grupo quita el acceso que da; no toca usuarios ni archivos. La [decisión 0011](../../arquitectura/decisiones/0011-grupos-gestionados.md) explica el modelo.
