# Arranque rápido

De cero a entrar en unos minutos, para probarlo. Para un servidor de verdad, sigue después [Instalación](../instalacion/index.md) y la [Lista para producción](../operacion/produccion.md).

=== "Ubuntu / Debian"

    ```bash
    sudo apt install ./storageweb_X.Y.Z_amd64.deb
    sudo storageweb-admin user-create admin --role admin
    ```

    Para probarlo sin HTTPS, pon `"cookie_secure": false` y `"behind_proxy": false` en `/etc/storageweb/config.json` y ejecuta `sudo systemctl restart storageweb`.

=== "Docker"

    ```bash
    docker run -d -p 8080:8080 -v storageweb-data:/data \
      -e STORAGEWEB_ADMIN_USER=admin -e STORAGEWEB_ADMIN_PASSWORD='una-clave-larga' \
      -e STORAGEWEB_COOKIE_SECURE=false -e STORAGEWEB_BEHIND_PROXY=false \
      ghcr.io/vsc55/storageweb:latest
    ```

    Las dos últimas variables son solo para probarlo sin HTTPS: quítalas en un servidor de verdad.

=== "Windows"

    En PowerShell, en una carpeta vacía con el wheel dentro:

    ```powershell
    python -m venv venv
    venv\Scripts\pip install storageweb-X.Y.Z-py3-none-any.whl
    '{"session": {"cookie_secure": false}, "server": {"behind_proxy": false}}' | Set-Content config.json
    venv\Scripts\storageweb --config config.json user-create admin --role admin
    venv\Scripts\storageweb --config config.json serve
    ```

    El `config.json` de la tercera línea es solo para probarlo sin HTTPS. Los datos y los archivos quedan en `data`, al lado.

Después, abre <http://127.0.0.1:8080>, entra con el usuario admin y abre el **Resumen** de la administración (o pulsa Ctrl+K para buscar un ajuste).

!!! warning "HTTPS"
    En producción pon delante un proxy con HTTPS ([guía de nginx, Apache o Caddy](../instalacion/https.md); en Windows, [Caddy](../instalacion/windows.md)). Sin HTTPS, la cookie de sesión no se envía (`session.cookie_secure`) y Microsoft Entra ID rechaza la URL de vuelta.

## Y después

1. Lee [Conceptos](conceptos.md) si aún no lo has hecho: carpetas, ubicaciones, roles, grupos y tokens.
2. Crea las [carpetas compartidas](../administracion/acceso/carpetas.md) y da acceso a [personas](../administracion/personas/usuarios.md) o [grupos](../administracion/personas/grupos.md).
3. Si tu organización usa Microsoft 365, conecta [Microsoft Entra ID](../administracion/personas/entra-id.md).
4. Antes de abrirlo a la red, repasa la [Lista para producción](../operacion/produccion.md).
