# Arranque rápido

De cero a entrar en unos minutos, para probarlo. Para un servidor de verdad, sigue después [Instalación](../instalacion/index.md) y la [Lista para producción](../operacion/produccion.md).

=== "Ubuntu / Debian"

    ```bash
    sudo apt install ./storageweb_X.Y.Z_amd64.deb
    sudo storageweb-admin user-create admin --role admin
    ```

=== "Docker"

    ```bash
    docker run -d -p 8080:8080 -v storageweb-data:/data \
      -e STORAGEWEB_ADMIN_USER=admin -e STORAGEWEB_ADMIN_PASSWORD='una-clave-larga' \
      ghcr.io/vsc55/storageweb:latest
    ```

=== "Windows / macOS"

    ```bash
    pip install storageweb-X.Y.Z-py3-none-any.whl
    storageweb --config config.json user-create admin --role admin
    storageweb --config config.json serve
    ```

Después, entra con el usuario admin y abre el **Resumen** de la administración (o pulsa Ctrl+K para buscar un ajuste).

!!! warning "HTTPS"
    En producción pon delante un proxy con HTTPS ([guía de nginx, Apache o Caddy](../instalacion/https.md); en Windows, [Caddy](../instalacion/windows.md)). Sin HTTPS, la cookie de sesión no se envía (`session.cookie_secure`) y Microsoft Entra ID rechaza la URL de vuelta.

## Y después

1. Lee [Conceptos](conceptos.md) si aún no lo has hecho: carpetas, ubicaciones, roles, grupos y tokens.
2. Crea las [carpetas compartidas](../administracion/acceso/carpetas.md) y da acceso a [personas](../administracion/personas/usuarios.md) o [grupos](../administracion/personas/grupos.md).
3. Si tu organización usa Microsoft 365, conecta [Microsoft Entra ID](../administracion/personas/entra-id.md).
4. Antes de abrirlo a la red, repasa la [Lista para producción](../operacion/produccion.md).
