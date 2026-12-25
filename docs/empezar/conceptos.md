# Conceptos

Las palabras que usa el resto de la documentación, en una página. Si es tu primera vez con StorageWeb, empieza aquí.

```mermaid
flowchart LR
  P["Persona<br/>(usuario)"] -- "tiene un" --> R["Rol"]
  P -- "es miembro de" --> G["Grupos"]
  G -- "pueden dar un" --> R
  R -- "da" --> PE["Permisos<br/>subir, descargar, borrar…"]
  P -- "entra en" --> C["Carpetas de StorageWeb<br/>la personal y las compartidas"]
  G -- "dan acceso a" --> C
  C -- "guardan sus archivos en" --> D["El disco del servidor,<br/>un montaje o una ubicación<br/>(S3, SMB, SFTP…)"]
```

## Personas y acceso

Usuario (persona)
:   Una cuenta para entrar. Tiene un **origen**: *local* (StorageWeb guarda su contraseña), *PAM* (la cuenta del sistema operativo del servidor), *Microsoft Entra ID* (entra con la cuenta de su organización) un proveedor [OAuth2 / OpenID Connect](../administracion/personas/oidc.md) o [SAML 2.0](../administracion/personas/saml.md) dado de alta (Google, Keycloak, Okta, AD FS…: `oidc-<uid>`, `saml-<uid>`) o un [directorio LDAP o Active Directory](../administracion/personas/ldap.md) (`ldap-<uid>`: entra con su usuario y su contraseña del directorio). Se pueden desactivar sin borrarlas. Ver [Usuarios](../administracion/personas/usuarios.md).

Grupo
:   Un conjunto de personas, para dar acceso a carpetas, un rol o una cuota a todas a la vez. Los hay hechos a mano y los que llegan del directorio (Entra ID); un grupo desactivado no da nada. Ver [Grupos](../administracion/personas/grupos.md).

Rol y permisos
:   Qué puede hacer una persona con los archivos: **subir**, **descargar**, **crear carpetas**, **renombrar**, **eliminar**, **editar** textos, **compartir** con un enlace y **ver la papelera**. De forma predeterminada hay tres roles: *Administrador* (todo, y la administración), *Usuario* y *Sin permisos*; se pueden crear otros. Una persona suma los permisos de su rol y de los de sus grupos. Ver [Roles y permisos](../administracion/personas/roles.md).

Inicio
:   La primera página de cada persona al entrar: piezas con su espacio, sus carpetas compartidas, sus enlaces, lo nuevo en lo que comparte, sus favoritos y, para quien programa, la extensión de VS Code y sus tokens. Cada uno elige qué piezas ve y en qué orden. Ver [Tu Inicio](../uso/inicio.md). (El **Resumen** es otra cosa: la portada de la administración.)

## Carpetas y almacenamiento

Carpeta de StorageWeb
:   Cada una de las carpetas que alguien ve en la columna de la izquierda: su **carpeta personal** («Mi carpeta», solo suya) y las **carpetas compartidas** a las que tiene acceso. Nada sale nunca de ellas: no se puede subir de nivel con `..` ni seguir un enlace que lleve fuera.

Carpeta compartida
:   Una carpeta que ven varias personas o grupos, cada uno con su nivel: ver y descargar (**solo lectura**) o también escribir. Ver [Carpetas compartidas](../administracion/acceso/carpetas.md).

Ubicación
:   Una conexión con nombre a un almacenamiento que no es el disco del servidor: S3, SMB, SFTP, WebDAV, FTP o Azure Blob Storage. Una carpeta compartida, o las personales, pueden guardar sus archivos en ella. Ver [Almacenamiento y ubicaciones](../administracion/sistema/ubicaciones.md).

Credencial
:   Un usuario con su contraseña (o una clave SSH, una clave de acceso de S3, una cuenta de Azure) guardado una vez en *Seguridad → Credenciales* y elegido por las ubicaciones que entran con él: cambiarla allí la cambia en todas. Ver [Credenciales](../administracion/seguridad/credenciales.md).

Cuota
:   Lo que puede ocupar una carpeta (la personal de cada persona, por persona o por grupo, o una compartida). Ver [Cuotas](../administracion/acceso/cuotas.md).

Papelera
:   Lo que se elimina va a la papelera de su carpeta y se puede restaurar durante un tiempo. Ver [La papelera](../uso/papelera.md) y su [configuración](../administracion/sistema/papelera.md).

Huella
:   El SHA-256 del contenido de un archivo (o la que da el propio almacenamiento, como el MD5 de S3): dos archivos con la misma huella son iguales aunque se llamen distinto. Con el índice de búsqueda, la pestaña *Duplicados* de *Buscar* las usa para encontrar lo repetido. Ver [Duplicados](../uso/buscar.md#duplicados).

Ocultos para todos
:   Nombres que no se ven ni se pueden abrir en ninguna carpeta (`*.env`, `Thumbs.db`…), con la sintaxis de `.gitignore`. Ver [Ocultos para todos](../administracion/sistema/archivos.md#ocultos).

## Conectarse desde fuera de la web

Token de API
:   Una clave personal (`sw_…`) para que un programa entre en nombre de una persona: la [unidad de red](../uso/unidad-de-red.md), la [extensión de VS Code](../uso/vscode.md) o un script. De solo lectura o de lectura y escritura, con caducidad, y se puede revocar. Ver [Entrar y tu cuenta](../uso/cuenta.md).

Enlace para compartir
:   Una dirección (`/s/…`) para que alguien **sin cuenta** descargue un archivo o una carpeta, o suba archivos a una carpeta (un buzón). Puede llevar contraseña y caducidad. Ver [Compartir con un enlace](../uso/compartir.md).

Unidad de red (WebDAV)
:   Las carpetas de StorageWeb como una unidad más del Explorador de Windows, el Finder o el gestor de archivos de Linux. Ver [Unidad de red](../uso/unidad-de-red.md).

## Administración y operación

Ajustes y sus capas
:   Casi todo se configura desde la web (*Administración*). Un ajuste también puede venir de `config.json` o de una variable de entorno: entonces manda ese valor y en la web sale **bloqueado**. Ver [Primera configuración](../instalacion/configuracion.md).

Auditoría
:   El registro de todo lo que pasa: quién entró, qué subió, borró o compartió, qué cambió un administrador. Se puede enviar a un SIEM. Ver [Auditoría y SIEM](../administracion/seguridad/auditoria.md) y la [lista de acciones](../referencia/auditoria.md).

Notificaciones
:   Avisos por correo (SMTP o Microsoft 365), en un canal de Microsoft Teams, por Telegram o a un webhook cuando algo necesita atención (una IP bloqueada, una copia que falla, un aviso nuevo del Resumen), y los **personales** que cada persona recibe por correo o Telegram sobre lo suyo (archivos recibidos en un buzón, un inicio de sesión desde una dirección nueva…). Ver [Notificaciones](../administracion/sistema/notificaciones.md).

Tareas de mantenimiento
:   Lo que el servicio hace solo, cada cierto tiempo o a una hora: copias de seguridad, vaciar lo antiguo de la papelera y los enlaces caducados, revisar las cuentas del directorio… Ver [Mantenimiento](../administracion/sistema/mantenimiento.md).
