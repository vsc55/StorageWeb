# Usuarios del sistema (PAM)

1. Activa `auth.pam.enabled`. **Quién entra y con qué rol** se decide por los grupos del sistema, como en Entra ID: con
   `allowed_groups` limitas quién entra (vacío = cualquier cuenta del servidor), con `role_mappings` cada grupo da un rol
   (`admin`, `user`, `none` o uno propio; con varios gana `admin`, luego uno propio, luego `user`), `default_role` es el
   de quien no está en ningún grupo con rol y `sync_role_on_login` dice si el rol se vuelve a mirar en cada inicio de sesión
   (desactivado, se respeta el que se ponga a mano en *Personas*). En la web, una tabla de grupos con *Puede entrar* y
   *Rol* en [Seguridad → Inicio de sesión → PAM](../seguridad/inicio-sesion.md#pam).
2. `pam_unix` necesita leer `/etc/shadow`, y el servicio no puede usar `unix_chkpwd` porque corre con `NoNewPrivileges`. En Debian/Ubuntu añade el usuario del servicio al grupo `shadow`: `usermod -aG shadow storageweb` (lo hace `install.sh --pam`).
3. Para usar el home real (`/home/<usuario>`):
   - activa `use_system_home` o pon `home_template = "/home/{username}"`;
   - da acceso al servicio: `setfacl -R -m u:storageweb:rwx -m d:u:storageweb:rwx /home/ana`;
   - en la unidad systemd, cambia `ProtectHome=true` a `false` y añade `/home` a `ReadWritePaths` (`systemctl edit storageweb`).

Todos los archivos se escriben con el usuario del servicio, no con el del usuario que inicia sesión; ver el [ADR 0009](../../arquitectura/decisiones/0009-usuario-de-servicio.md).
