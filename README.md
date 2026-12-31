# ![StorageWeb](docs/img/banner.svg)

[![Python](https://img.shields.io/badge/Python-3.15%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![Plataforma](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-0078D6)](docs/instalacion/index.md)
[![Release](https://img.shields.io/github/v/release/vsc55/StorageWeb)](https://github.com/vsc55/StorageWeb/releases)
[![Descargas](https://img.shields.io/github/downloads/vsc55/StorageWeb/total)](https://github.com/vsc55/StorageWeb/releases)
[![CI](https://img.shields.io/github/actions/workflow/status/vsc55/StorageWeb/ci.yml?branch=master&label=CI&logo=github)](https://github.com/vsc55/StorageWeb/actions/workflows/ci.yml)
[![Último commit](https://img.shields.io/github/last-commit/vsc55/StorageWeb)](https://github.com/vsc55/StorageWeb/commits)
[![Tamaño del código](https://img.shields.io/github/languages/code-size/vsc55/StorageWeb)](https://github.com/vsc55/StorageWeb)
[![Licencia](https://img.shields.io/github/license/vsc55/StorageWeb)](LICENSE)
[![Lenguaje principal](https://img.shields.io/github/languages/top/vsc55/StorageWeb)](https://github.com/vsc55/StorageWeb)
[![Docker](https://img.shields.io/badge/docker-ghcr.io-2496ED?logo=docker&logoColor=white)](https://github.com/vsc55/StorageWeb/pkgs/container/storageweb)
[![Documentación](https://img.shields.io/badge/docs-GitHub%20Pages-blue?logo=materialformkdocs&logoColor=white)](https://vsc55.github.io/StorageWeb/)
[![Mantenido](https://img.shields.io/badge/maintained-yes-brightgreen)](https://github.com/vsc55/StorageWeb/commits)
[![Autor](https://img.shields.io/badge/author-VSC55-lightgrey)](https://github.com/vsc55)
[![Ask DeepWiki](https://img.shields.io/badge/Ask-DeepWiki-1f6feb?logo=data%3Aimage%2Fsvg%2Bxml%3Bbase64%2CPHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0ibm9uZSIgc3Ryb2tlPSJ3aGl0ZSIgc3Ryb2tlLXdpZHRoPSIyIiBzdHJva2UtbGluZWNhcD0icm91bmQiIHN0cm9rZS1saW5lam9pbj0icm91bmQiPjxwYXRoIGQ9Ik00IDVoMTZ2MTFIOWwtNSA0eiIvPjxwYXRoIGQ9Ik0xMCA5YTIgMiAwIDEgMSAyLjYgMS45Yy0uNC4xLS42LjUtLjYuOXYuNCIvPjxwYXRoIGQ9Ik0xMiAxNC41aC4wMSIvPjwvc3ZnPg%3D%3D)](https://deepwiki.com/vsc55/StorageWeb)
[![Stars](https://img.shields.io/github/stars/vsc55/StorageWeb?style=social)](https://github.com/vsc55/StorageWeb/stargazers)

Servidor de archivos propio: cada persona tiene su carpeta (si se quiere) y las carpetas compartidas que le tocan, y las usa desde el **navegador**, como **unidad de red** (WebDAV), desde **VS Code** o con la **API**. Está escrito en Python (Flask + Waitress), funciona en Linux y Windows, y se despliega en Ubuntu/Debian, RHEL/Fedora, Gentoo, Windows (como servicio) o Docker.

- **Archivos:** explorador web con subidas por partes reanudables y descargas con `Range` (sin límite de tamaño), mover y copiar entre carpetas, ZIP, búsqueda (también dentro de los archivos), duplicados, favoritos y recientes, **papelera** para deshacer un borrado, visor (texto con colores, Markdown con diagramas, imágenes, PDF, vídeo y audio) con miniaturas y editor de texto, y un **Inicio** para cada persona.
- **Compartir:** **enlaces** para quien no tiene cuenta (con caducidad, contraseña y límite de descargas, o como buzón para recibir archivos), con el historial de cada acceso.
- **Fuera del navegador:** **unidad de red** (WebDAV, con tokens), la **extensión de VS Code** (abrir y sincronizar carpetas, entrar con el navegador o con la cuenta de Windows) y una **API REST** (`/api/v1`, también para la administración) con su explorador en cada servidor.
- **Cuentas:** usuarios locales, del sistema (PAM), de un directorio **LDAP** o Active Directory, de **Microsoft Entra ID** (SSO por OAuth2/OIDC propio o MSAL, con importación y revisión contra el directorio) y de otros proveedores **OpenID Connect** y **SAML 2.0**; **verificación en dos pasos** (aplicación de autenticación o passkeys, también para entrar sin contraseña); grupos y roles con los permisos que se quieran, y acceso a cada carpeta compartida por persona o grupo (también de solo lectura). Los programas entran con **cuentas de servicio** y tokens.
- **Almacenamiento:** en el disco del servidor, en montajes (NFS, SMB, rclone) o directamente en S3, SMB, SFTP, WebDAV, FTP o Azure Blob Storage, con cuotas por persona, grupo o carpeta.
- **Seguridad:** auditoría completa (también hacia un SIEM por syslog), bloqueo de IPs, comprobación de la **integridad** de los archivos con aviso de posible cifrado (ransomware), vulnerabilidades de las bibliotecas y una lista de lo que falta por proteger.
- **Administración y operación:** panel web por zonas (personas, acceso, seguridad y sistema) con un resumen de lo que necesita atención y **un interruptor para cada función**, para dejar encendido solo lo que se usa; **notificaciones** por correo, Microsoft Teams, Telegram o webhook, copias de seguridad automáticas (también fuera del servidor), tareas de mantenimiento programadas, métricas de Prometheus, `/healthz` y servicio systemd endurecido.
- **A la medida del servidor:** un proceso y SQLite, sin nada más que instalar; o **varios procesos** para atender a más gente a la vez, y la base de datos en **PostgreSQL, MySQL o MariaDB**.

![El explorador de archivos: carpetas en la barra lateral, la lista con la selección y el detalle del archivo elegido](docs/img/uso/explorador.webp)

<table>
  <tr>
    <td width="33%"><a href="docs/img/uso/inicio.webp"><img src="docs/img/uso/inicio.webp" alt="El Inicio de cada persona"></a></td>
    <td width="33%"><a href="docs/img/uso/visor-markdown.webp"><img src="docs/img/uso/visor-markdown.webp" alt="El visor de Markdown con un diagrama"></a></td>
    <td width="33%"><a href="docs/img/admin/resumen.webp"><img src="docs/img/admin/resumen.webp" alt="El Resumen de la administración"></a></td>
  </tr>
  <tr>
    <td align="center">El <b>Inicio</b> de cada persona</td>
    <td align="center">El <b>visor</b> (Markdown con diagramas)</td>
    <td align="center">El <b>Resumen</b> de la administración</td>
  </tr>
</table>

## Instalación rápida

```bash
# Ubuntu / Debian (paquete de la release)
sudo apt install ./storageweb_X.Y.Z_amd64.deb
sudo storageweb-admin user-create admin --role admin

# Docker
docker run -d -p 8080:8080 -v storageweb-data:/data \
  -e STORAGEWEB_ADMIN_USER=admin -e STORAGEWEB_ADMIN_PASSWORD='una-clave-larga' \
  -e STORAGEWEB_COOKIE_SECURE=false -e STORAGEWEB_BEHIND_PROXY=false \
  ghcr.io/vsc55/storageweb:latest
```

En Docker, las dos últimas variables son solo para probarlo sin HTTPS. En producción, quítalas y ponlo detrás de un proxy con HTTPS ([guía](docs/instalacion/https.md)).

## Documentación

La documentación completa se publica en GitHub Pages con cada release. También se puede leer en [`docs/`](docs/index.md) o servir en local con `mkdocs serve`.

| Para | Documentación |
|---|---|
| **Empezar** | [Qué es](docs/index.md) · [Conceptos](docs/empezar/conceptos.md) · [Arranque rápido](docs/empezar/arranque-rapido.md) |
| **Usar** | [Guía de uso](docs/uso/index.md) · [Compartir](docs/uso/compartir.md) · [Papelera](docs/uso/papelera.md) · [Unidad de red](docs/uso/unidad-de-red.md) · [Extensión de VS Code](docs/uso/vscode.md) · [Programas y scripts (API)](docs/uso/api.md) · [Ejemplos paso a paso](docs/uso/ejemplos.md) · [Preguntas frecuentes](docs/uso/preguntas-frecuentes.md) |
| **Instalar** | [Requisitos y método](docs/instalacion/index.md) · [Docker](docs/instalacion/docker.md) · [Windows](docs/instalacion/windows.md) · [Gentoo](docs/instalacion/gentoo.md) · [HTTPS](docs/instalacion/https.md) · [Primera configuración](docs/instalacion/configuracion.md) · [Base de datos en un servidor](docs/instalacion/base-de-datos.md) · [Actualizar](docs/instalacion/actualizacion.md) · [Desinstalar](docs/instalacion/desinstalar.md) |
| **Administrar** | [La administración](docs/administracion/index.md): personas, acceso, seguridad y sistema, en el mismo orden que la aplicación |
| **Operar** | [Lista para producción](docs/operacion/produccion.md) · [Recuperar el servidor](docs/operacion/recuperacion.md) · [Registros](docs/operacion/registros.md) · [Solución de problemas](docs/operacion/solucion-problemas.md) |
| **Referencia** | [Ajustes](docs/referencia/configuracion.md) · [CLI](docs/referencia/cli.md) · [API](docs/referencia/api.md) · [Códigos de error](docs/referencia/codigos-de-error.md) · [Auditoría](docs/referencia/auditoria.md) · [Permisos](docs/referencia/permisos.md) · [Avisos](docs/referencia/avisos.md) · [Rutas](docs/referencia/rutas.md) · [Base de datos](docs/referencia/base-de-datos.md) |
| **Arquitectura** | [Visión general](docs/arquitectura/index.md) · [Flujos](docs/arquitectura/flujos.md) · [Datos](docs/arquitectura/datos.md) · [Integraciones](docs/arquitectura/integraciones.md) · [Modelo de amenazas](docs/arquitectura/seguridad.md) · [Decisiones (ADR)](docs/arquitectura/decisiones/index.md) |
| **Desarrollar** | [Entorno](docs/desarrollo/index.md) · [Normas de código](CODING_STANDARDS.md) · [Sistema de diseño](DESIGN_SYSTEM.md) · [Añadir una función](docs/desarrollo/funcion-nueva.md) · [Extender](docs/desarrollo/extender.md) · [Pruebas en Linux](docs/desarrollo/pruebas-en-linux.md) · [Documentación](docs/desarrollo/documentacion.md) · [Releases](docs/desarrollo/releases.md) |

## Desarrollo

```bash
python -m venv .venv && .venv/bin/python tools/deps.py sync       # dependencias fijadas; en Windows: .venv\Scripts\python
storageweb --config config/config.dev.json user-create admin --role admin
storageweb --config config/config.dev.json serve --dev     # http://127.0.0.1:5080, con recarga automática
python -m pytest -q                                        # todas las pruebas (unos minutos); tests/unit, las rápidas
```

Antes de proponer un cambio: las pruebas, `python tools/gen_docs.py --check`, `python tools/i18n.py check` y `mkdocs build --strict` (detalles en [CONTRIBUTING.md](CONTRIBUTING.md)).

En VS Code hay tareas para todo esto (*Tasks: Run Task → StorageWeb: …*) y **Ctrl+Shift+B** lanza el servidor de pruebas.

Más: [CONTRIBUTING.md](CONTRIBUTING.md) · [CHANGELOG.md](CHANGELOG.md) · [SECURITY.md](SECURITY.md)

## Licencia

StorageWeb es software libre: puedes usarlo, estudiarlo, modificarlo y redistribuirlo bajo los términos de la [GNU General Public License](LICENSE), versión 3 o (a tu elección) cualquier versión posterior. Si distribuyes StorageWeb, modificado o no, tienes que hacerlo con su código fuente y bajo esta misma licencia. Se ofrece **sin ninguna garantía**; consulta [LICENSE](LICENSE) para los detalles.
