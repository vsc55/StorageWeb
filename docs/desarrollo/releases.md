# Releases

## Versionado

[Versionado semántico](https://semver.org/lang/es/) `MAYOR.MENOR.PARCHE`, con sufijos de *pre-release* (`1.3.0-rc1`). Se consideran **API pública**, y por tanto un cambio incompatible en ellos sube la versión mayor:

- las opciones de `config.json`;
- los comandos de la CLI;
- la API HTTP (`openapi.yaml`);
- el formato de las copias de seguridad;
- las rutas de instalación.

Mientras el proyecto esté en la serie **0.x** (desarrollo inicial), un cambio incompatible sube la versión **menor** (`0.1.0` → `0.2.0`) y las correcciones la de parche (`0.2.1`), siempre con su aviso en el `CHANGELOG.md`. La `1.0.0` será la primera versión estable, con el compromiso de arriba.

La extensión de VS Code tiene **su propia versión**, la de `clients/vscode/package.json`, y la release la adjunta con ella (`storageweb-sync-<versión de la extensión>.vsix`). Súbela cuando cambie la extensión: VS Code no reinstala un `.vsix` con la misma versión.

## Publicar una versión

1. Mueve las entradas de `## [Sin publicar]` del `CHANGELOG.md` a `## [X.Y.Z] - AAAA-MM-DD`. Esa sección es el texto de la release (`python tools/release_notes.py X.Y.Z` la muestra); sin ella, el workflow se para antes de publicar nada. GitHub admite 125 000 caracteres: si no cabe, la release acaba en la última entrada que cabe y enlaza al registro completo.
2. Actualiza `__version__` en `src/storageweb/__init__.py`.
3. Haz commit en la rama principal y crea la etiqueta:
   ```bash
   git tag vX.Y.Z && git push origin HEAD vX.Y.Z
   ```

El workflow `release.yml` hace el resto:

| Job | Qué hace |
|---|---|
| `ci-previo` | Espera al CI de ese mismo commit, si lo hay: si terminó bien, no se repiten los tests; si falló, la release se para |
| `tests` | Toda la CI, solo si ese commit no tenía ya un CI terminado: tests en Ubuntu y Windows (en macOS, los de la extensión), otra vez con PostgreSQL, MySQL y MariaDB, scripts, wheel, imagen Docker, extensión de VS Code, documentación y traducciones |
| `build` | Wheel, zip y tar.gz, `.deb` y `.rpm` (amd64 y arm64), overlay de Gentoo y la extensión de VS Code (`storageweb-sync-<versión>.vsix`, con la suya). Instala el `.deb` en el runner y lo prueba |
| `install` | Prueba que cada paquete se instala y arranca, como lo haría quien lo instala: el `.rpm` en Rocky Linux 9 y Fedora, el `.deb` en Debian 13 y en Ubuntu 26.04 ARM (arm64, con systemd), el wheel en Windows (instalado como **servicio de Windows**: `service install`, `start`, `status`, `stop`, `remove`) y el `.zip` de código fuente. En cada uno: contesta en `/login` (`tools/install_smoke.py`), se crea un administrador, se revisa la configuración y se desinstala. Si alguno falla, no se publica la release |
| `docker` | Imagen multi-arquitectura en `ghcr.io/vsc55/storageweb` (`X.Y.Z`, `X.Y`, `latest`) |
| `gentoo` | `emerge` del ebuild en `gentoo/stage3`. Informativo: no bloquea la release |
| `docs` | Publica la documentación en GitHub Pages |
| `release` | Crea la release de GitHub con los archivos y, como texto, la sección de la versión del `CHANGELOG.md` |

**El Python que descargan los paquetes** está fijado en `packaging/scripts/python.sh`: la versión, la fecha de [python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases) y el SHA-256 de los dos archivos `install_only_stripped` (`x86_64` y `aarch64`), que GitHub enseña junto a cada uno. Antes de una release, mira si hay un parche nuevo de la 3.15: no se actualiza solo.

Cada job tiene un tiempo máximo (`timeout-minutes`): si se queda parado, se corta solo. Entonces, *Re-run failed jobs* en esa ejecución lo repite sin volver a empezar.

Los tags con sufijo se publican como *pre-release* y no mueven `latest`.

Si una release ya publicada necesita rehacerse (por ejemplo, un fallo del propio workflow), se puede mover su tag al commit nuevo (`git tag -f vX.Y.Z && git push -f origin vX.Y.Z`): el job `release` ve que ya existe y la **actualiza** (texto, archivos nuevos y fuera los que ya no se generan) en lugar de fallar. La imagen Docker de esa versión se sustituye.

## Probar sin publicar

*Actions → Release → Run workflow*, con una versión de prueba (por ejemplo `0.0.0-rc1`; el sufijo, uno que admita Gentoo: `alpha`, `beta`, `pre` o `rc`). Genera todos los artefactos como *artifact* del workflow, sin crear la release ni subir la imagen.

En local, en Linux con `nfpm`:

```bash
packaging/build.sh 1.2.0 amd64
```

## Requisitos del repositorio

- *Settings → Pages → Source: GitHub Actions*, para la documentación.
- Permisos de *packages* para `GITHUB_TOKEN` (de forma predeterminada en repositorios personales), para GHCR.
