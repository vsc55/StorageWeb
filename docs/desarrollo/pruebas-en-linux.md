# Pruebas en Linux

Algunas cosas solo se pueden comprobar en Linux y con programas de verdad: los bloqueos de WebDAV con litmus, HTTPS con nginx y Caddy, un almacenamiento S3 y los discos de red. Aquí se prepara un equipo para eso, desde cero y siempre igual.

## Qué hace falta

- Una máquina con **Debian 13** recién instalada, de 64 bits (x86_64). Mejor una virtual, que se pueda tirar.
- 4 procesadores, 4 GB de memoria y 20 GB libres.
- Salida a internet mientras se prepara.
- Entrar como `root` o poder usar `sudo`.

!!! warning "No uses un equipo en el que trabaje alguien"
    Se instalan servidores web y de archivos, y las pruebas montan discos.

## Prepararla

Con una copia del código en la máquina:

```bash
sudo bash tools/linux/prepare.sh
```

Se puede repetir. Tarda unos cuatro minutos y deja esto:

| Qué | De dónde sale |
|---|---|
| litmus, nginx, Caddy, Chromium, Node.js, Samba, el servidor NFS y Docker | Los paquetes de Debian. Ninguno se queda arrancado |
| Python 3.15 y las dependencias fijadas | Los mismos que en una instalación (`packaging/scripts/python.sh` y `tools/deps.py`) |
| SeaweedFS, que hace de S3 | Su página de descargas, con la versión y la huella fijadas en el script |
| El usuario `storageweb-test` | Se crea. Las pruebas no van como `root`, que se salta los permisos |

Todo menos los paquetes está en `/opt/storageweb-tests`.

## Pasar las pruebas

```bash
sudo /opt/storageweb-tests/venv/bin/python tools/linux/check.py                 # todo
sudo /opt/storageweb-tests/venv/bin/python tools/linux/check.py litmus proxy    # solo eso
```

| Grupo | Qué comprueba |
|---|---|
| `litmus` | La unidad de red, con los cinco grupos de [litmus](http://www.webdav.org/neon/litmus/) |
| `proxy` | HTTPS con nginx y con Caddy delante, con los archivos de `packaging/`: archivos grandes, mover y copiar, la cookie y la dirección de quien entra |
| `s3` | Una ubicación en SeaweedFS, y qué pasa si se queda colgado, si se cae y cuando vuelve |
| `network-disk` | Los archivos en un disco NFS y en otro SMB, y el aviso si está ahí la base de datos |
| `systemd` | El servicio de los paquetes, con tres procesos: si uno muere entra otro, y al parar acaba lo que estaba llegando |
| `docker` | Lo mismo en el contenedor. Construye la imagen, y necesita internet |
| `tests` | La batería de pruebas, sin las de navegador |
| `browser` | Las pruebas de navegador |
| `load` | La prueba de carga, con hasta 250 clientes |

Cada grupo arranca lo suyo en `127.0.0.1`, en puertos libres, y lo para al acabar. En todos se comprueba además que StorageWeb para bien con la señal `SIGTERM` y que no deja errores en su registro.

Al final salen los fallos, y la orden acaba con `1` si hay alguno. Lo que ha escrito cada programa queda en `/opt/storageweb-tests/results` hasta la vez siguiente.

Las cifras de carga no se dan por buenas ni por malas: solo falla si alguna petición falla. Se comparan a mano, en la misma máquina.

## Lo que no se prueba aquí

- El Explorador de Windows y Office con la unidad de red: hacen falta equipos con Windows.
- La red de verdad: el cliente y el servidor están en la misma máquina.
- `Dockerfile` y `compose.yaml`: se prueban en la CI.

## Quitarlo

Lo más sencillo es borrar la máquina. Si no:

```bash
sudo rm -r /opt/storageweb-tests
sudo userdel storageweb-test
```

Los paquetes de Debian se quitan con `apt`; la lista está al principio de `tools/linux/prepare.sh`.
