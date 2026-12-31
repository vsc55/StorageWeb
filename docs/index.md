# StorageWeb

StorageWeb es un servidor web para **subir y descargar archivos** desde el navegador. Está escrito en Python, funciona en Linux y Windows, y se despliega en Ubuntu (`.deb`), RHEL/Fedora (`.rpm`), Gentoo (ebuild), Windows (como servicio) o Docker.

- **Inicio de sesión:** usuarios locales, usuarios del sistema operativo (PAM), directorios LDAP o Active Directory, **Microsoft Entra ID** y otros proveedores OpenID Connect y SAML 2.0.
- **Roles y grupos:** *Administrador* (gestiona usuarios y ajustes desde la web), *Usuario* y roles propios con los permisos que se elijan, por persona o por grupo.
- **Almacenamiento:** una carpeta personal por usuario y carpetas compartidas por usuario o grupo, que pueden ser de solo lectura. Pueden estar en el disco del servidor, en un montaje (NFS, SMB, rclone) o directamente en S3, SMB, SFTP, WebDAV, FTP o Azure Blob Storage ([almacenamiento remoto](administracion/sistema/ubicaciones.md)).
- **Inicio para cada persona:** su espacio, sus compartidas, sus enlaces, lo nuevo y la extensión de VS Code, en piezas que elige y ordena ([Tu Inicio](uso/inicio.md)).
- **Archivos grandes:** subidas por partes reanudables y descargas reanudables, sin límite de tamaño.
- **Operación:** auditoría de todas las acciones, copias de seguridad con un comando, `/healthz` para la monitorización y servicio endurecido con systemd.
- **A la medida del servidor:** un proceso y SQLite, sin nada más que instalar; o [varios procesos](instalacion/configuracion.md#varios-procesos), para atender a más gente a la vez, y la base de datos en [PostgreSQL, MySQL o MariaDB](instalacion/base-de-datos.md).

## ¿Qué estás buscando?

| Soy… | Empieza por |
|---|---|
| **Nuevo** y quiero entender cómo funciona | [Conceptos](empezar/conceptos.md) → [Arranque rápido](empezar/arranque-rapido.md) |
| **Usuario** y quiero subir o descargar archivos | [Guía de uso](uso/index.md) |
| Quien lo va a **instalar** | [Instalación](instalacion/index.md) → [HTTPS y proxy inverso](instalacion/https.md) → [Primera configuración](instalacion/configuracion.md) |
| Quien lo **administra** día a día | [La administración](administracion/index.md): personas, acceso, seguridad y sistema, en el mismo orden que la aplicación |
| Responsable de un servidor **en producción** | [Lista para producción](operacion/produccion.md), [Copias de seguridad](administracion/sistema/copias.md) y [Solución de problemas](operacion/solucion-problemas.md) |
| Busco un ajuste, un comando, un endpoint o un código de error | [Referencia](referencia/configuracion.md) |
| **Desarrollador** | [Arquitectura](arquitectura/index.md) y [Desarrollo](desarrollo/index.md) |
