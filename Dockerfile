# syntax=docker/dockerfile:1
# Imagen de StorageWeb.
#
#   docker build -t storageweb .
#   docker run -d -p 8080:8080 -v storageweb-data:/data \
#     -e STORAGEWEB_ADMIN_USER=admin -e STORAGEWEB_ADMIN_PASSWORD='cambia-esta-clave' storageweb
#
# Todo lo persistente vive en el volumen /data (config.json, base de datos y archivos).

ARG PYTHON_VERSION=3.15
# Las dependencias son las fijadas en requirements/app.txt (versión exacta y hashes; tools/deps.py): la aplicación y
# los extras de la imagen (ubicaciones de fuera, miniaturas, los PDF en Buscar, SAML, LDAP y MSAL: DOCKER_EXTRAS en
# tools/deps.py)

# --------------------------------------------------------------------------- build
FROM python:${PYTHON_VERSION}-slim AS build
ARG VERSION=""
WORKDIR /src
COPY requirements ./requirements
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# La extensión de VS Code, empaquetada dentro (el Inicio de cada persona la ofrece para descargar)
COPY clients/vscode ./clients/vscode
RUN if [ -n "$VERSION" ]; then \
        sed -i "s/^__version__ = .*/__version__ = \"$VERSION\"/" src/storageweb/__init__.py; \
    fi \
 && python -c "import importlib.util as u; s = u.spec_from_file_location('vsix', 'src/storageweb/vsix.py'); \
m = u.module_from_spec(s); s.loader.exec_module(m); print(m.build(m.BUNDLED))" \
 && pip install --no-cache-dir --disable-pip-version-check --require-hashes --only-binary=:all: -r requirements/build.txt \
 && pip wheel --no-cache-dir --disable-pip-version-check --require-hashes --only-binary=:all: --wheel-dir /wheels -r requirements/app.txt \
 && pip wheel --no-cache-dir --disable-pip-version-check --no-deps --no-build-isolation --wheel-dir /wheels .

# --------------------------------------------------------------------------- runtime
FROM python:${PYTHON_VERSION}-slim
ARG VERSION=""
LABEL org.opencontainers.image.title="StorageWeb" \
      org.opencontainers.image.description="Servidor web para subir, descargar y compartir archivos (usuarios locales, LDAP, OpenID Connect, Microsoft Entra ID y SAML)" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STORAGEWEB_CONFIG=/data/config.json

RUN groupadd --system --gid 10001 storageweb \
 && useradd --system --uid 10001 --gid storageweb --home-dir /data --no-create-home \
            --shell /usr/sbin/nologin storageweb \
 && install -d -o storageweb -g storageweb -m 0750 /data

# Solo los wheels de la etapa anterior (ya comprobados con sus hashes): sin índice, sin resolver nada más. Se montan, no
# se copian: lo que se copia se queda en su capa aunque la siguiente lo borre, y son 60 MB más de descarga
RUN --mount=type=bind,from=build,source=/wheels,target=/tmp/wheels \
    pip install --no-cache-dir --disable-pip-version-check --no-index --no-deps /tmp/wheels/*.whl \
 && pip check
COPY --chmod=0755 packaging/docker/entrypoint.sh /usr/local/bin/storageweb-entrypoint

USER storageweb
WORKDIR /data
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request; p=os.environ.get('STORAGEWEB_PORT','8080'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{p}/healthz', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["storageweb-entrypoint"]
CMD ["serve"]
