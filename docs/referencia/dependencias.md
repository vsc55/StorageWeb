<!-- Generado por tools/gen_docs.py: no editar a mano -->

# Dependencias

Lo que usa StorageWeb y para qué. `pyproject.toml` declara los **rangos** que se aceptan (es lo que necesita quien instala el paquete con pip, deb o rpm); el entorno de desarrollo, el CI y la imagen Docker instalan las versiones **fijadas** en `requirements/`, con el hash de cada archivo, y nada se actualiza solo: cómo se revisan y se actualizan está en [Dependencias fijadas](../desarrollo/index.md#dependencias-fijadas).

## La aplicación

Siempre se instalan.

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [Babel](https://pypi.org/project/Babel/) | Los idiomas: traducciones (gettext) y fechas y números en el formato de cada idioma. | `>=2.12,<3` | 2.19.0 |
| [Flask](https://pypi.org/project/Flask/) | El servidor web: rutas, plantillas (Jinja2), sesiones firmadas y respuestas. | `>=3.0,<4` | 3.1.3 |
| [Werkzeug](https://pypi.org/project/Werkzeug/) | La base HTTP de Flask. StorageWeb usa además sus utilidades: rangos de descarga, el hash de las contraseñas de las cuentas locales y de los enlaces, y las cabeceras de un proxy. | `>=3.0,<4` | 3.1.9 |
| [waitress](https://pypi.org/project/waitress/) | El servidor HTTP de producción (también el del servicio de Windows). | `>=3.0,<4` | 3.0.2 |
| [cryptography](https://pypi.org/project/cryptography/) | Cifrar los secretos guardados (AES-256-GCM) y verificar firmas: las passkeys (WebAuthn) y los tokens de Microsoft de *Entrar con la cuenta de Windows* (RS256). | `>=42` | 51.0.1 |
| [tzdata](https://pypi.org/project/tzdata/) | La base de datos de zonas horarias (IANA) para la hora de StorageWeb y las tareas programadas a una hora: Windows y las imágenes *slim* no la traen. | `>=2024.1` | 2026.6 |
| [python-pam](https://pypi.org/project/python-pam/) | Inicio de sesión con las cuentas del servidor (PAM). Solo en Linux. **Sin ella:** el método *Sistema (PAM)* sale como no disponible. | `>=2.0,<3` | 2.1.3 |

## Extras opcionales

Se instalan con `pip install 'storageweb[<extra>]'`; la imagen Docker lleva `s3`, `smb`, `sftp`, `azure`, `thumbnails`, `search`, `saml`, `ldap`, `msal`, `postgresql`, `mysql`. Cada uno se carga solo al usar lo que lo necesita.

### `s3`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [boto3](https://pypi.org/project/boto3/) | Ubicaciones de tipo S3 (Amazon S3, MinIO, Wasabi, Backblaze B2…). **Sin ella:** las ubicaciones S3 dicen que falta la biblioteca; lo demás funciona igual. | `>=1.28` | 1.45.8 |

### `smb`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [smbprotocol](https://pypi.org/project/smbprotocol/) | Ubicaciones de tipo SMB (carpetas compartidas de Windows o Samba). **Sin ella:** las ubicaciones SMB dicen que falta la biblioteca; lo demás funciona igual. | `>=1.12` | 1.18.0 |

### `sftp`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [paramiko](https://pypi.org/project/paramiko/) | Ubicaciones de tipo SFTP. **Sin ella:** las ubicaciones SFTP dicen que falta la biblioteca; lo demás funciona igual. | `>=3.4` | 5.1.0 |

### `azure`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [azure-storage-blob](https://pypi.org/project/azure-storage-blob/) | Ubicaciones de tipo Azure Blob Storage. **Sin ella:** las ubicaciones de Azure dicen que falta la biblioteca; lo demás funciona igual. | `>=12.19` | 12.31.1 |

### `thumbnails`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [Pillow](https://pypi.org/project/Pillow/) | Las miniaturas de las imágenes en el explorador de archivos (y los tests que las prueban). **Sin ella:** no hay miniaturas: se ve el icono del tipo de archivo. | `>=11` | 13.0.0 |

### `search`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [pypdf](https://pypi.org/project/pypdf/) | Leer el texto de los PDF para buscar dentro de ellos en la página Buscar (y los tests que lo prueban). **Sin ella:** los PDF se buscan solo por el nombre, el tamaño y la fecha. | `>=6` | 7.4.2 |

### `saml`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [signxml](https://pypi.org/project/signxml/) | Comprobar la firma XML (XML-DSig) de las respuestas de los proveedores SAML 2.0 (AD FS…) al entrar. Usa lxml. **Sin ella:** los proveedores SAML salen como no disponibles; los OAuth2 / OIDC funcionan igual. | `>=4,<5` | 4.5.1 |
| [lxml](https://pypi.org/project/lxml/) | Leer el XML de los proveedores SAML 2.0 (sus metadatos y sus respuestas, cuya firma comprueba signxml). **Sin ella:** los proveedores SAML salen como no disponibles; los OAuth2 / OIDC funcionan igual. | `>=5.2.1,<7` | 6.2.1 |

### `ldap`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [ldap3](https://pypi.org/project/ldap3/) | Entrar con un directorio LDAP o Active Directory: enlazar con la cuenta de servicio y la de la persona, buscarla y leer sus grupos (LDAPS o StartTLS), importar personas y grupos y la revisión periódica. Usa pyasn1. **Sin ella:** los directorios LDAP salen como no disponibles; lo demás funciona igual. | `>=2.9,<3` | 2.9.1 |

### `msal`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [msal](https://pypi.org/project/msal/) | Inicio de sesión con Microsoft Entra ID con la biblioteca de Microsoft (un Entra ID con `sso_library` = `msal`). La implementación de serie (`oauth2`) no la necesita. **Sin ella:** un Entra ID con `msal` sale como no disponible; con `oauth2` funciona igual. | `>=1.28,<2` | 1.40.0 |

### `postgresql`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [psycopg](https://pypi.org/project/psycopg/) | Guardar los datos en un servidor PostgreSQL en lugar de SQLite (y las pruebas con él). **Sin ella:** con `database` en un servidor, StorageWeb no arranca y dice qué falta; con SQLite no se usa. | `[binary]>=3.3,<4` | 3.3.11 |

### `mysql`

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [PyMySQL](https://pypi.org/project/PyMySQL/) | Guardar los datos en un servidor MySQL o MariaDB en lugar de SQLite (y las pruebas con ellos). **Sin ella:** con `database` en un servidor, StorageWeb no arranca y dice qué falta; con SQLite no se usa. | `>=1.2,<2` | 1.2.4 |

## Desarrollo, documentación y construcción

Solo para trabajar en StorageWeb: `dev` (tests), `docs` (esta documentación) y lo que construye el paquete (`[build-system]`).

| Paquete | Para qué | Rango (`pyproject.toml`) | Fijada |
|---|---|---|---|
| [pytest](https://pypi.org/project/pytest/) | Los tests. | `>=8,<10` | 9.2.0 |
| [ruff](https://pypi.org/project/ruff/) | Revisar el código (`ruff check`): imports y variables sin usar, nombres que no existen y errores comunes. No le da formato. | `>=0.17,<0.18` | 0.17.8 |
| [pyyaml](https://pypi.org/project/pyyaml/) | Leer la especificación OpenAPI (tools/gen_docs.py y los tests) y la configuración de MkDocs. | `>=6` | 6.0.5 |
| [Pillow](https://pypi.org/project/Pillow/) | Las miniaturas de las imágenes en el explorador de archivos (y los tests que las prueban). **Sin ella:** no hay miniaturas: se ve el icono del tipo de archivo. | `>=11` | 13.0.0 |
| [pypdf](https://pypi.org/project/pypdf/) | Leer el texto de los PDF para buscar dentro de ellos en la página Buscar (y los tests que lo prueban). **Sin ella:** los PDF se buscan solo por el nombre, el tamaño y la fecha. | `>=6` | 7.4.2 |
| [signxml](https://pypi.org/project/signxml/) | Comprobar la firma XML (XML-DSig) de las respuestas de los proveedores SAML 2.0 (AD FS…) al entrar. Usa lxml. **Sin ella:** los proveedores SAML salen como no disponibles; los OAuth2 / OIDC funcionan igual. | `>=4,<5` | 4.5.1 |
| [lxml](https://pypi.org/project/lxml/) | Leer el XML de los proveedores SAML 2.0 (sus metadatos y sus respuestas, cuya firma comprueba signxml). **Sin ella:** los proveedores SAML salen como no disponibles; los OAuth2 / OIDC funcionan igual. | `>=5.2.1,<7` | 6.2.1 |
| [ldap3](https://pypi.org/project/ldap3/) | Entrar con un directorio LDAP o Active Directory: enlazar con la cuenta de servicio y la de la persona, buscarla y leer sus grupos (LDAPS o StartTLS), importar personas y grupos y la revisión periódica. Usa pyasn1. **Sin ella:** los directorios LDAP salen como no disponibles; lo demás funciona igual. | `>=2.9,<3` | 2.9.1 |
| [psycopg](https://pypi.org/project/psycopg/) | Guardar los datos en un servidor PostgreSQL en lugar de SQLite (y las pruebas con él). **Sin ella:** con `database` en un servidor, StorageWeb no arranca y dice qué falta; con SQLite no se usa. | `[binary]>=3.3,<4` | 3.3.11 |
| [PyMySQL](https://pypi.org/project/PyMySQL/) | Guardar los datos en un servidor MySQL o MariaDB en lugar de SQLite (y las pruebas con ellos). **Sin ella:** con `database` en un servidor, StorageWeb no arranca y dice qué falta; con SQLite no se usa. | `>=1.2,<2` | 1.2.4 |
| [mkdocs](https://pypi.org/project/mkdocs/) | Construir esta documentación. | `>=1.6,<2` | 1.6.1 |
| [mkdocs-material](https://pypi.org/project/mkdocs-material/) | El tema de esta documentación. | `>=9.5,<10` | 9.8.3 |
| [setuptools](https://pypi.org/project/setuptools/) | Construir el paquete (el wheel) y la instalación editable del entorno de desarrollo. | `>=77` | 84.2.1 |

## Las que llegan con otras

No las pide StorageWeb directamente: las necesita otra dependencia. También están fijadas (versión y hashes).

| Paquete | Fijada | La pide | Solo en |
|---|---|---|---|
| [azure-core](https://pypi.org/project/azure-core/) | 1.41.0 | azure-storage-blob | — |
| [backrefs](https://pypi.org/project/backrefs/) | 8.3.3 | mkdocs-material | — |
| [bcrypt](https://pypi.org/project/bcrypt/) | 5.1.0 | paramiko | — |
| [blinker](https://pypi.org/project/blinker/) | 1.9.0 | flask | — |
| [botocore](https://pypi.org/project/botocore/) | 1.45.8 | boto3, s3transfer | — |
| [certifi](https://pypi.org/project/certifi/) | 2026.11.20 | requests, signxml | — |
| [cffi](https://pypi.org/project/cffi/) | 2.1.1 | cryptography, pynacl | — |
| [charset-normalizer](https://pypi.org/project/charset-normalizer/) | 3.5.3 | requests | — |
| [click](https://pypi.org/project/click/) | 8.5.1 | flask, mkdocs | — |
| [colorama](https://pypi.org/project/colorama/) | 0.4.6 | mkdocs, mkdocs-material, pytest | — |
| [ghp-import](https://pypi.org/project/ghp-import/) | 2.1.0 | mkdocs | — |
| [idna](https://pypi.org/project/idna/) | 3.22 | requests | — |
| [iniconfig](https://pypi.org/project/iniconfig/) | 2.3.1 | pytest | — |
| [invoke](https://pypi.org/project/invoke/) | 3.0.3 | paramiko | — |
| [isodate](https://pypi.org/project/isodate/) | 0.7.2 | azure-storage-blob | — |
| [itsdangerous](https://pypi.org/project/itsdangerous/) | 2.2.0 | flask | — |
| [jinja2](https://pypi.org/project/jinja2/) | 3.1.6 | flask, mkdocs, mkdocs-material | — |
| [jmespath](https://pypi.org/project/jmespath/) | 1.1.0 | boto3, botocore | — |
| [markdown](https://pypi.org/project/markdown/) | 3.11.5 | mkdocs, mkdocs-material, pymdown-extensions | — |
| [markupsafe](https://pypi.org/project/markupsafe/) | 3.0.4 | flask, jinja2, mkdocs, werkzeug | — |
| [mergedeep](https://pypi.org/project/mergedeep/) | 1.3.4 | mkdocs, mkdocs-get-deps | — |
| [mkdocs-get-deps](https://pypi.org/project/mkdocs-get-deps/) | 0.2.2 | mkdocs | — |
| [mkdocs-material-extensions](https://pypi.org/project/mkdocs-material-extensions/) | 1.3.1 | mkdocs-material | — |
| [packaging](https://pypi.org/project/packaging/) | 26.4 | mkdocs, pytest | — |
| [paginate](https://pypi.org/project/paginate/) | 0.5.7 | mkdocs-material | — |
| [pathspec](https://pypi.org/project/pathspec/) | 1.1.1 | mkdocs | — |
| [platformdirs](https://pypi.org/project/platformdirs/) | 4.16.0 | mkdocs-get-deps | — |
| [pluggy](https://pypi.org/project/pluggy/) | 1.7.0 | pytest | — |
| [psycopg-binary](https://pypi.org/project/psycopg-binary/) | 3.3.11 | psycopg | — |
| [pyasn1](https://pypi.org/project/pyasn1/) | 0.6.5 | ldap3 | — |
| [pycparser](https://pypi.org/project/pycparser/) | 3.12 | cffi | — |
| [pygments](https://pypi.org/project/pygments/) | 2.21.1 | mkdocs-material, pytest | — |
| [pyjwt](https://pypi.org/project/pyjwt/) | 2.15.1 | msal | — |
| [pymdown-extensions](https://pypi.org/project/pymdown-extensions/) | 14.0.1 | mkdocs-material | — |
| [pynacl](https://pypi.org/project/pynacl/) | 1.6.2 | paramiko | — |
| [pyspnego](https://pypi.org/project/pyspnego/) | 0.13.0 | smbprotocol | — |
| [python-dateutil](https://pypi.org/project/python-dateutil/) | 4.0.0 | botocore, ghp-import | — |
| [pyyaml-env-tag](https://pypi.org/project/pyyaml-env-tag/) | 1.1 | mkdocs | — |
| [requests](https://pypi.org/project/requests/) | 2.34.2 | azure-core, mkdocs-material, msal | — |
| [s3transfer](https://pypi.org/project/s3transfer/) | 0.19.5 | boto3 | — |
| [sspilib](https://pypi.org/project/sspilib/) | 0.6.0 | pyspnego | Windows |
| [typing-extensions](https://pypi.org/project/typing-extensions/) | 4.16.0 | azure-core, azure-storage-blob | — |
| [urllib3](https://pypi.org/project/urllib3/) | 2.8.1 | botocore, requests | — |
| [watchdog](https://pypi.org/project/watchdog/) | 7.1.1 | mkdocs | — |

## Bibliotecas JavaScript

Copiadas en `static/vendor/` sin npm (`tools/vendor.py`): versión fija, huella del paquete comprobada y la de cada archivo, que comprueban los tests. Se ven también en *Sistema → Información*.

| Biblioteca | Para qué | Versión | Ajuste que la usa | Licencia |
|---|---|---|---|---|
| [highlight.js](https://www.npmjs.com/package/@highlightjs/cdn-assets) | Los colores del código en el visor y en el editor de texto. | 11.13.0 | `preview.highlight` | BSD-3-Clause |
| [mermaid](https://www.npmjs.com/package/mermaid) | Dibuja los diagramas de los Markdown (bloques de código «mermaid») en el visor, dentro de un marco aislado. | 13.0.0 | `preview.diagrams` | MIT |
| [scalar](https://www.npmjs.com/package/@scalar/api-reference) | El explorador de la API (/api/v1/docs): la referencia de openapi.yaml con ejemplos y «probar». | 1.89.0 | `security.api_explorer_enabled` | MIT |
