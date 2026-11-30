# StorageWeb

Servidor web para **subir y descargar archivos** desde el navegador. Está escrito en Python (Flask + Waitress), funciona en Linux, Windows y macOS, y se despliega en Ubuntu/Debian, RHEL/Fedora, Gentoo o Docker.

- **Inicio de sesión:** usuarios locales, usuarios del sistema (PAM) y **Microsoft Entra ID** (SSO por OAuth2/OIDC propio o MSAL).
- **Roles:** `admin` y `user`, con permisos configurables y un panel web de usuarios, ajustes y auditoría.
- **Almacenamiento:** carpeta personal por usuario y carpetas compartidas por usuario o grupo (también de solo lectura), en el disco del servidor, en montajes (NFS, SMB, rclone) o directamente en S3, SMB, SFTP, WebDAV, FTP o Azure Blob Storage.
- **Archivos grandes:** subidas por partes reanudables y descargas con `Range`, sin límite de tamaño.
- **Operación:** auditoría completa, `storageweb backup`/`restore`, `/healthz` y servicio systemd endurecido.

## Instalación rápida

```bash
# Ubuntu / Debian (paquete de la release)
sudo apt install ./storageweb_X.Y.Z_amd64.deb
sudo storageweb-admin user-add admin --role admin

# Docker
docker run -d -p 8080:8080 -v storageweb-data:/data \
  -e STORAGEWEB_ADMIN_USER=admin -e STORAGEWEB_ADMIN_PASSWORD='una-clave-larga' \
  ghcr.io/vsc55/storageweb:latest
```

En producción, ponlo detrás de un proxy con HTTPS ([guía](docs/instalacion/https.md)).

## Documentación

La documentación completa se publica en GitHub Pages con cada release. También se puede leer en [`docs/`](docs/index.md) o servir en local con `mkdocs serve`.

| Para | Documentación |
|---|---|
| **Empezar** | [Qué es](docs/index.md) · [Conceptos](docs/empezar/conceptos.md) · [Arranque rápido](docs/empezar/arranque-rapido.md) |
| **Usar** | [Guía de uso](docs/uso/index.md) · [Unidad de red](docs/uso/unidad-de-red.md) · [Extensión de VS Code](docs/uso/vscode.md) |
| **Instalar** | [Requisitos y método](docs/instalacion/index.md) · [Docker](docs/instalacion/docker.md) · [Windows](docs/instalacion/windows.md) · [Gentoo](docs/instalacion/gentoo.md) · [HTTPS](docs/instalacion/https.md) · [Primera configuración](docs/instalacion/configuracion.md) · [Actualizar](docs/instalacion/actualizacion.md) |
| **Administrar** | [La administración](docs/administracion/index.md): personas, acceso, seguridad y sistema, en el mismo orden que la aplicación |
| **Operar** | [Lista para producción](docs/operacion/produccion.md) · [Solución de problemas](docs/operacion/solucion-problemas.md) |
| **Referencia** | [Ajustes](docs/referencia/configuracion.md) · [CLI](docs/referencia/cli.md) · [API](docs/referencia/api.md) · [Códigos de error](docs/referencia/codigos-de-error.md) · [Auditoría](docs/referencia/auditoria.md) · [Rutas](docs/referencia/rutas.md) |
| **Arquitectura** | [Visión general](docs/arquitectura/index.md) · [Flujos](docs/arquitectura/flujos.md) · [Datos](docs/arquitectura/datos.md) · [Modelo de amenazas](docs/arquitectura/seguridad.md) · [Decisiones (ADR)](docs/arquitectura/decisiones/index.md) |
| **Desarrollar** | [Entorno y convenciones](docs/desarrollo/index.md) · [Extender](docs/desarrollo/extender.md) · [Documentación](docs/desarrollo/documentacion.md) · [Releases](docs/desarrollo/releases.md) |

## Desarrollo

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev,docs]"
storageweb --config config/config.dev.json user-add admin --role admin
storageweb --config config/config.dev.json serve --dev     # http://127.0.0.1:8080, con recarga automática
python -m pytest -q
```

En VS Code hay tareas para todo esto (*Tasks: Run Task → StorageWeb: …*) y **Ctrl+Shift+B** lanza el servidor de pruebas.

Más: [CONTRIBUTING.md](CONTRIBUTING.md) · [CHANGELOG.md](CHANGELOG.md) · [SECURITY.md](SECURITY.md)

## Licencia

StorageWeb es software libre: puedes usarlo, estudiarlo, modificarlo y redistribuirlo bajo los términos de la [GNU General Public License](LICENSE), versión 3 o (a tu elección) cualquier versión posterior. Si distribuyes StorageWeb, modificado o no, tienes que hacerlo con su código fuente y bajo esta misma licencia. Se ofrece **sin ninguna garantía**; consulta [LICENSE](LICENSE) para los detalles.
