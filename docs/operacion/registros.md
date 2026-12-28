# Registros

StorageWeb deja tres rastros distintos. Conviene saber cuál mirar:

| Qué | Para qué | Dónde |
|---|---|---|
| **El registro del servicio** (esta página) | Por qué no arranca, qué ha fallado y con qué error | El sistema: journald, Docker o un archivo |
| [La auditoría](../administracion/seguridad/auditoria.md) | Quién ha hecho qué y desde dónde | La base de datos, en *Seguridad → Auditoría* |
| El registro del proxy | Cada petición HTTP, con su código y su tiempo | nginx, Apache, Caddy o Traefik |

StorageWeb **no apunta cada petición** en su registro: eso lo hace el proxy.

## Dónde está

| Instalación | Dónde | Cómo se ve | Se rota solo |
|---|---|---|---|
| systemd (deb, rpm, desde el código, Gentoo) | journald | `journalctl -u storageweb -f` | Sí, journald |
| Copias del timer de systemd | journald, aparte | `journalctl -u storageweb-backup.service` | Sí, journald |
| OpenRC | `/var/log/storageweb/storageweb.log` (`STORAGEWEB_LOG` en `/etc/conf.d/storageweb`) | `tail -f` | **No** ([cómo](#openrc-rotarlo)) |
| Docker | La salida del contenedor | `docker logs -f storageweb` | Según Docker ([cómo](#docker-ponerle-un-limite)) |
| Servicio de Windows | `<data_dir>\logs\service.log` (en la guía, `C:\StorageWeb\data\logs\`) | `Get-Content -Wait -Tail 50` | Sí: 5 MB por archivo y los 5 anteriores |
| `storageweb serve` a mano | La consola | — | — |

En Windows, si `config.json` no se puede leer, el servicio no sabe dónde está su carpeta de datos y escribe en `storageweb-service.log`, en la carpeta temporal de su cuenta.

## Qué lleva

Cada línea tiene la fecha, el nivel, la parte de StorageWeb y el mensaje, en inglés:

```text
2026-12-27 09:14:02,381 INFO storageweb.app: Applied migrations: 001, 002, 003, 004, 005
2026-12-27 09:20:45,902 WARNING storageweb.core.storage.roots: The folder rrhh (/srv/rrhh) cannot be opened: …
```

| Nivel | Qué es |
|---|---|
| `INFO` | Lo normal: el arranque, las migraciones aplicadas, las subidas abandonadas que se borran |
| `WARNING` | Algo no va, pero el servicio sigue: un ajuste que no existe, una carpeta que no se abre, un envío que falla |
| `ERROR` | Ha fallado una acción. Suele llevar debajo la traza completa de Python |

El nivel es siempre `INFO`: no hay un ajuste para cambiarlo.

No se escriben contraseñas, secretos ni tokens, pero sí **nombres de cuentas y rutas de archivos**. Míralo antes de adjuntarlo a una incidencia pública. Para eso está mejor el informe de *Sistema → Información*, que va sin secretos.

## Buscar en él

```bash
journalctl -u storageweb --since "1 hour ago" | grep -E " (WARNING|ERROR) "
docker logs --since 1h storageweb 2>&1 | grep -E " (WARNING|ERROR) "
```

```powershell
Select-String -Path C:\StorageWeb\data\logs\service.log -Pattern " (WARNING|ERROR) " | Select-Object -Last 20
```

## OpenRC: rotarlo

El archivo crece sin límite. Con `logrotate` instalado:

```text
# /etc/logrotate.d/storageweb
/var/log/storageweb/storageweb.log {
    weekly
    rotate 8
    compress
    missingok
    notifempty
    copytruncate
}
```

`copytruncate` hace falta porque el servicio tiene el archivo abierto y no lo vuelve a abrir.

## Docker: ponerle un límite

Con el controlador de serie de Docker (`json-file`), el registro tampoco tiene límite. Se pone al crear el contenedor:

```bash
docker run -d --log-opt max-size=10m --log-opt max-file=5 …
```

En Compose, dentro del servicio `storageweb`:

```yaml
logging:
  driver: json-file
  options: {max-size: "10m", max-file: "5"}
```

## Llevarlo fuera

El registro del servicio lo recoge el agente que ya uses para journald, Docker o archivos. La auditoría se puede enviar directamente a un [SIEM](../administracion/seguridad/auditoria.md) por syslog o en un archivo JSON, y las [métricas](../administracion/sistema/monitorizacion.md), a Prometheus.
