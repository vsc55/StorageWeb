# Gentoo

Cada release incluye `storageweb-gentoo-overlay-X.Y.Z.tar.gz`, un overlay de Portage con:

| Paquete | Contenido |
|---|---|
| `www-apps/storageweb` | La aplicación (distutils-r1, PEP 517), unidades systemd, script OpenRC y CLI |
| `acct-user/storageweb`, `acct-group/storageweb` | Usuario y grupo del servicio |

## Instalación

```bash
sudo tar -xzf storageweb-gentoo-overlay-X.Y.Z.tar.gz -C /var/db/repos
printf '[storageweb]\nlocation = /var/db/repos/storageweb-overlay\n' \
  | sudo tee /etc/portage/repos.conf/storageweb.conf
# En ARM, ~arm64 en vez de ~amd64
printf 'www-apps/storageweb ~amd64\ndev-lang/python:3.15 ~amd64\n' \
  | sudo tee /etc/portage/package.accept_keywords/storageweb
# StorageWeb solo admite Python 3.15, que en Gentoo aún no está en la rama estable
echo '*/* PYTHON_TARGETS: python3_15' | sudo tee /etc/portage/package.use/storageweb
sudo mkdir -p /etc/portage/profile
echo '-python_targets_python3_15' | sudo tee -a /etc/portage/profile/use.stable.mask
sudo emerge -av www-apps/storageweb
```

Python 3.15 se añade al que ya usa el sistema, no lo sustituye. Parte de las dependencias se compila, porque los paquetes binarios de Gentoo son para su Python predeterminado.

El ebuild descarga `storageweb-X.Y.Z.tar.gz` de la release de GitHub y comprueba su `Manifest` (BLAKE2B y SHA512).

## USE flags

| Flag | Efecto |
|---|---|
| `msal` | Instala `dev-python/msal` para un Entra ID con `"sso_library": "msal"`. El proveedor `oauth2` de forma predeterminada no lo necesita. |
| `pam` | Instala `dev-python/python-pam` para el login con usuarios del sistema. |

## Puesta en marcha

```bash
sudo storageweb-admin user-create admin --role admin
```

=== "OpenRC"

    ```bash
    sudo rc-update add storageweb default
    sudo rc-service storageweb start
    ```

    Opciones en `/etc/conf.d/storageweb` (`STORAGEWEB_CONFIG`, `STORAGEWEB_USER`, `STORAGEWEB_GROUP`, `STORAGEWEB_LOG`, `STORAGEWEB_OPTS`). El log va a `/var/log/storageweb/storageweb.log`. Las copias diarias se programan con cron; ver [Copias de seguridad](../administracion/sistema/copias.md#programar-las-copias).

=== "systemd"

    ```bash
    sudo systemctl enable --now storageweb
    sudo systemctl enable --now storageweb-backup.timer    # copias diarias (opcional)
    ```

Rutas: `/etc/storageweb/config.json`, `/var/lib/storageweb` (datos) y `/srv/storageweb` (archivos). Las plantillas de nginx, Apache y Caddy están en `/usr/share/storageweb/nginx-storageweb.conf`, `/usr/share/storageweb/apache-storageweb.conf` y `/usr/share/storageweb/Caddyfile` (ver [HTTPS con nginx, Apache o Caddy](https.md)).

## Versiones

Las versiones previas se convierten al formato de Gentoo: `1.2.0-rc1` → `storageweb-1.2.0_rc1.ebuild`.
