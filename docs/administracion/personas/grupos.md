# Grupos

*Personas → Grupos* reúne los grupos que dan acceso a las carpetas compartidas. Cada grupo tiene un nombre visible, una descripción, un origen y un **identificador** que pone StorageWeb al darlo de alta (un uid, como `3f2c9a8e-5b1d-4e7a-9c0f-2a6b8d4e1c37`, que se copia desde la cabecera de su ficha): es lo que guardan las carpetas compartidas y las cuotas, y lo que se escribe en `config.json`. Así el nombre se puede cambiar cuando quieras, y un grupo nuevo nunca hereda el acceso de uno borrado aunque se llame igual. La [decisión 0023](../../arquitectura/decisiones/0023-grupos-por-uid.md) lo explica.

| Origen | Miembros |
|---|---|
| Local | Los añade el admin a mano: personas de cualquier origen (cuentas locales, de Entra ID, del servidor). |
| Entra ID | Se sincronizan en cada inicio de sesión desde el Object ID del grupo o el nombre del App Role. El id_token tiene que incluir el claim `groups` o `roles`. |
| OpenID Connect, SAML | Se sincronizan en cada inicio de sesión con los grupos que manda el proveedor ([OpenID Connect](oidc.md), [SAML](saml.md)). |
| LDAP o Active Directory | Se sincronizan en cada inicio de sesión con los grupos de la persona en el directorio ([LDAP](ldap.md)). |
| Sistema (PAM) | Miembros de un grupo del servidor, sincronizados en cada inicio de sesión. |

**Nuevo grupo** crea un grupo local: su nombre (obligatorio), una descripción de varias líneas, el rol que da a sus miembros, su cuota y sus **miembros**, con el mismo buscador *Añadir miembro* de su ficha (por nombre, usuario o correo; las elegidas quedan en una lista debajo, con ✕ para quitarlas, y se añaden al crearlo). Los demás grupos siguen a la vista a la izquierda. Un grupo de un proveedor o del sistema no se crea aquí: se da de alta desde **Grupos sin dar de alta** (los que traen las personas al iniciar sesión) o con **Importar de…** el directorio (Entra ID o LDAP), y el formulario llega con el vínculo puesto («Vinculado con un grupo de Entra ID» y su identificador); también ahí se pueden añadir personas a mano.

El grupo **Administradores** viene de serie y no se puede eliminar; de él solo se cambian el nombre visible y la descripción (en *Propiedades*; vacíos, los predeterminados). Sus miembros son los usuarios con rol `admin`: añadir a alguien le da el rol y quitarlo se lo retira, con las mismas protecciones que el rol (no puedes quitártelo a ti mismo y siempre queda un admin activo). Su identificador es siempre `00000000-0000-5000-8000-000000000001`, en todas las instalaciones. Si el rol lo da la tabla de grupos y roles de un método de inicio de sesión (`role_mappings`: PAM, LDAP, Entra ID, OpenID Connect y SAML), se vuelve a calcular en el siguiente inicio de sesión.

El **nombre y el correo** de los usuarios de Entra ID los pone Entra ID y se actualizan en cada inicio de sesión: en su ficha se ven pero no se pueden editar (se cambian en Entra ID). Si cambia su UPN, la cuenta se renombra al entrar; y las cuentas borradas o desactivadas en Entra ID se desactivan solas (ver [Cuentas al día con Entra ID](entra-id.md#cuentas-al-dia-con-entra-id)).

Un admin también puede añadir a mano a un usuario a un grupo de Entra ID o del sistema. Las pertenencias manuales **se conservan** al volver a iniciar sesión; las sincronizadas se cambian en el proveedor. En la ficha del usuario, los grupos sincronizados se ven con un candado.

Los grupos que llegan del proveedor o que usan las carpetas pero no están dados de alta están en la vista **Sin dar de alta** (la tercera del selector, con cuántos hay), con un botón para darlos de alta. Siguen funcionando igual mientras tanto: las carpetas pueden referenciar directamente un Object ID. Lo que una carpeta usa y no es de ningún grupo (un grupo borrado, un identificador mal escrito) también sale ahí, sin *Dar de alta*: se quita de la carpeta.

Con la lectura del directorio de Entra ID (permiso `Group.Read.All`, ver [Entra ID](entra-id.md)), al darlo de alta el formulario llega relleno con el **nombre** y la **descripción** del grupo en Entra ID, que puedes cambiar antes de guardar. **Dar de alta todos** los da de alta de una vez con esos datos; los App Roles, que no están en el directorio, usan su nombre como nombre visible.

**Importar de…** (Entra ID o LDAP; botón junto a *Nuevo grupo*, con el método y la lectura de su directorio encendidos; con varios directorios, un solo botón *Importar* con cada uno) busca grupos en el directorio mientras escribes, o los lista todos con *Mostrar todos*, y los da de alta igual que *Dar de alta*: con su nombre y descripción del directorio (con LDAP, el nombre queda en minúsculas y sin descripción: escríbelos después en su ficha). Se pueden marcar varios, también de búsquedas distintas, e importarlos de una vez. Así puedes darles carpetas, rol y cuota antes de que entre ninguno de sus miembros: los miembros llegan en cada inicio de sesión.

**Desactivar** un grupo (en su ficha o en Paneles) lo deja como está, con sus miembros, su rol, su cuota y su acceso a carpetas, pero no da nada a nadie mientras siga desactivado: es como si sus miembros no estuvieran en él, aunque Entra ID o el sistema los sigan mandando. *Activar* lo devuelve tal cual. El grupo de serie no se desactiva. Las personas que Entra ID o el sistema mandan en él siguen apareciendo como miembros sincronizados (sin efecto), así que al activarlo ya están dentro. El **mapeo de roles** y los **grupos permitidos para entrar** de Entra ID van aparte: miran los grupos que manda Microsoft al iniciar sesión, no los de StorageWeb, y siguen aplicándose aunque el grupo con ese identificador esté desactivado aquí. Ver [Los grupos en cada inicio de sesión](entra-id.md#los-grupos-en-cada-inicio-de-sesion). La búsqueda tiene un filtro de estado (*Todos*, *Activo*, *Desactivado*).

**Clonar** abre *Nuevo grupo* relleno con lo de otro grupo: el nombre «X (copia)», la descripción, el rol y la cuota, y dos casillas marcadas para copiar también **sus miembros** y **su acceso a las carpetas compartidas**. La copia es siempre un grupo local: sus miembros quedan como añadidos a mano, aunque el original venga de Entra ID o del sistema. Las carpetas definidas en `config.json` no se cambian desde la web: si el original tiene acceso a alguna, se avisa para que lo añadas allí.

Cada grupo se ve con un **cuadrado con sus iniciales** (las personas, con un círculo); el de un grupo o una persona desactivados sale en gris con un símbolo de prohibido en la esquina.

Hay tres vistas para elegir, con el selector *Lista · Paneles · Sin dar de alta* (se recuerda la última):

- **Lista:** tabla de grupos (con su estado); cada uno lleva a su ficha, con la lista de todos a la izquierda.
- **Paneles:** los filtros arriba, la lista a la izquierda y, a la derecha, la ficha del elegido, la misma que en su página: arriba quién es, con *Clonar* y *Desactivar*, y las pestañas *Miembros*, *Carpetas compartidas*, *Propiedades* (nombre y descripción; al final, *Eliminar el grupo*), *Rol* y *Cuota*. La barra *Cambios sin guardar* guarda las tres últimas a la vez.
- **Sin dar de alta:** los grupos que llegan al iniciar sesión o usan las carpetas sin estar dados de alta, con *Dar de alta* en cada uno y *Dar de alta todos*; y aparte los roles de la aplicación de Entra ID (App Roles), con el rol que dan y *Dar de alta como grupo*.

![Personas → Grupos: locales y de Entra ID, con sus miembros y carpetas](../../img/admin/grupos.webp)

La **matriz de accesos** es la vista *Matriz* de *Acceso → Carpetas compartidas*: una fila por grupo y una columna por carpeta compartida; cada celda es *—*, *Lectura* o *Escritura*. Guarda los cambios en los ajustes de las carpetas (`groups` y `read_only_groups`). Las carpetas abiertas a todos (`users: ["*"]`) no dependen de los grupos.

![Acceso → Carpetas compartidas, vista Matriz: una fila por grupo y una columna por carpeta](../../img/admin/matriz.webp)

Eliminar un grupo quita el acceso que da (también lo borra de las carpetas compartidas guardadas desde la web; las de `config.json` conservan su identificador, que ya no da acceso a nadie); no toca usuarios ni archivos. La [decisión 0011](../../arquitectura/decisiones/0011-grupos-gestionados.md) explica el modelo.
