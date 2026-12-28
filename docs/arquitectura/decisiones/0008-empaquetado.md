# 0008. Paquetes con wheel + venv y dependencias incluidas

- **Estado:** Aceptada
- **Fecha:** 2026-11-12

## Contexto

Las dependencias (Flask, Werkzeug…) existen en las distribuciones, pero en versiones distintas y a veces antiguas. Depender de los paquetes del sistema obligaría a probar cada combinación. Además, algunos servidores no tienen salida a Internet en el momento de la instalación.

## Decisión

- **Instalación en venv:** los `.deb` y `.rpm` instalan StorageWeb en un venv propio (`/opt/storageweb/venv`) creado en el *postinstall*.
- **Python 3.15:** se usa el del sistema si lo tiene. Si no, el *postinstall* descarga uno autónomo (python-build-standalone) en `/opt/storageweb/python`, con la versión y el SHA-256 fijados en `packaging/scripts/python.sh`. Desde diciembre de 2026: antes se usaba el del sistema, desde la 3.9, aunque solo se probaba la 3.15.
- **Wheels incluidos:** el paquete trae el wheel de la aplicación y los de sus dependencias para Python 3.15 y la arquitectura correspondiente (manylinux). Si falta alguno, el paquete no se construye.
- **Recreación del venv:** si cambia el Python con el que se creó, el venv se recrea.
- **Gentoo:** se usan las dependencias del sistema (distutils-r1), como manda la convención de la distribución.
- **Docker:** imagen multi-etapa que construye los wheels y los instala en `python:slim`.

## Alternativas consideradas

- **Dependencias de la distribución en deb/rpm:** versiones dispares entre distribuciones y más difíciles de probar.
- **Binario congelado (PyInstaller):** muy grande, y dificulta los parches de seguridad de Python.
- **Solo PyPI en el postinstall:** falla sin conexión.
- **Python 3.15 dentro del paquete:** se instalaría siempre sin conexión, pero cada paquete ocuparía unos 30 MB más, también donde el sistema ya lo tiene.

## Consecuencias

- Mismo Python y mismas dependencias en todas las distribuciones.
- La instalación necesita Internet solo si el sistema no tiene Python 3.15. Sin salida, se deja el archivo a mano en `/opt/storageweb`.
- Los parches de seguridad del Python descargado llegan con una nueva release de StorageWeb.
- Paquetes de varios MB y específicos por arquitectura (amd64 y arm64).
- Las actualizaciones de seguridad de las dependencias llegan con una nueva release de StorageWeb, no con las actualizaciones del sistema. Hay que publicar releases cuando una dependencia tenga un CVE.
