#!/bin/sh
# Escribe la ruta del Python con el que se crea el entorno de StorageWeb, que solo admite la 3.15:
#   1. el del sistema, si tiene esa versión y puede crear entornos;
#   2. si no, uno propio en $APP_DIR/python, que se descarga la primera vez y cuando cambia la versión fijada aquí.
#      No toca el Python del sistema.
# Lo usan postinstall.sh (los .deb y .rpm) e install.sh (desde el código). Los mensajes van por la salida de errores.
#
# Sin salida a Internet: deja el archivo que nombra el error en $APP_DIR y repite la instalación.
#
# Variables (con valores por defecto):
#   APP_DIR      dónde está la aplicación
#   SYSTEM_PATH  dónde se busca el Python del sistema (no en las carpetas personales: el servicio no las ve)
set -e

APP_DIR="${APP_DIR:-/opt/storageweb}"
SYSTEM_PATH="${SYSTEM_PATH:-/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin}"

# El de https://github.com/astral-sh/python-build-standalone. Al cambiarlo, los dos hashes (docs/desarrollo/releases.md)
PYTHON_MINOR=3.15
PYTHON_VERSION=3.15.3
PYTHON_BUILD=20261215
SHA256_X86_64=8b24d2ebd7326059c68fabc9101526523421fc54b3a56e89e77b113111677da5
SHA256_AARCH64=f3cc37a6c2bc9e6e7b1dbae6c4b831a9c40721e06030b8421d0dc1669057e46d

OWN="$APP_DIR/python"
OWN_BIN="$OWN/bin/python$PYTHON_MINOR"

log() { echo "storageweb: $*" >&2; }

usable() {  # usable <python>: es la versión pedida y trae lo que hace falta (Debian reparte venv y ensurepip aparte)
  "$1" -c "import ensurepip, sqlite3, ssl, sys, venv; sys.exit('%d.%d' % sys.version_info[:2] != '$PYTHON_MINOR')" \
    >/dev/null 2>&1
}

# --- el del sistema ----------------------------------------------------------------
for name in "python$PYTHON_MINOR" python3; do
  found="$(PATH="$SYSTEM_PATH"; command -v "$name" || true)"
  if [ -n "$found" ] && usable "$found"; then
    log "se usa el Python $PYTHON_MINOR del sistema ($found)"
    echo "$found"
    exit 0
  fi
done

# --- el propio, si ya está -----------------------------------------------------------
BUILD="$PYTHON_VERSION+$PYTHON_BUILD"
if [ "$(cat "$OWN/.build" 2>/dev/null)" = "$BUILD" ] && usable "$OWN_BIN"; then
  echo "$OWN_BIN"
  exit 0
fi

# --- el propio, descargado -----------------------------------------------------------
give_up() {  # give_up <motivo>: se sigue con el propio de antes, si lo hay; si no, se para
  if usable "$OWN_BIN"; then
    log "AVISO: $1; se sigue con el Python que ya había en $OWN"
    echo "$OWN_BIN"
    exit 0
  fi
  log "ERROR: $1"
  log "StorageWeb necesita Python $PYTHON_MINOR y este sistema no lo tiene. Haz una de estas dos cosas:"
  log "  - instala Python $PYTHON_MINOR en el sistema (con su módulo venv), o"
  log "  - descarga $URL y déjalo en $APP_DIR"
  log "y repite la instalación (en Debian y Ubuntu: dpkg --configure -a; en RHEL y Fedora: dnf reinstall)"
  exit 1
}

case "$(uname -m)" in
  x86_64|amd64)  ARCH=x86_64;  SHA256="$SHA256_X86_64" ;;
  aarch64|arm64) ARCH=aarch64; SHA256="$SHA256_AARCH64" ;;
  *) log "ERROR: no hay un Python $PYTHON_MINOR preparado para $(uname -m): instálalo en el sistema"; exit 1 ;;
esac
SUFFIX="$ARCH-unknown-linux-gnu-install_only_stripped.tar.gz"
ARCHIVE="cpython-$PYTHON_VERSION+$PYTHON_BUILD-$SUFFIX"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PYTHON_BUILD/cpython-$PYTHON_VERSION%2B$PYTHON_BUILD-$SUFFIX"

[ -d "$APP_DIR" ] || install -d -m 0755 "$APP_DIR"
TMP="$(mktemp -d "$APP_DIR/.python.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

if [ -f "$APP_DIR/$ARCHIVE" ]; then
  log "el sistema no tiene Python $PYTHON_MINOR: se usa $APP_DIR/$ARCHIVE"
  cp "$APP_DIR/$ARCHIVE" "$TMP/python.tar.gz"
else
  log "el sistema no tiene Python $PYTHON_MINOR: se descarga para StorageWeb (unos 30 MB)"
  curl -fsSL --retry 3 --connect-timeout 20 --max-time 900 -o "$TMP/python.tar.gz" "$URL" \
    || give_up "no se pudo descargar Python"
fi
[ "$(sha256sum < "$TMP/python.tar.gz" | cut -d' ' -f1)" = "$SHA256" ] \
  || give_up "el archivo de Python no es el esperado (su SHA-256 no coincide)"
tar -xzf "$TMP/python.tar.gz" -C "$TMP" --no-same-owner || give_up "no se pudo descomprimir Python"
usable "$TMP/python/bin/python$PYTHON_MINOR" || give_up "el Python descargado no funciona en este sistema"

# Busca las autoridades de certificación donde las pone Debian. En RHEL, Fedora y openSUSE están en otro sitio, y sin
# decírselo fallaría todo lo que va por HTTPS (Entra ID, OpenID Connect, los avisos…). Vale también en el venv
cat > "$TMP/python/lib/python$PYTHON_MINOR/sitecustomize.py" <<'EOF'
import os

if "SSL_CERT_FILE" not in os.environ:
    for _path in ("/etc/ssl/certs/ca-certificates.crt",                     # Debian, Ubuntu
                  "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",      # RHEL, Fedora
                  "/etc/ssl/ca-bundle.pem"):                                # openSUSE
        if os.path.isfile(_path):
            os.environ["SSL_CERT_FILE"] = _path
            break
EOF
chmod 0644 "$TMP/python/lib/python$PYTHON_MINOR/sitecustomize.py"
echo "$BUILD" > "$TMP/python/.build"

rm -rf "$OWN"
mv "$TMP/python" "$OWN"
log "Python $PYTHON_VERSION instalado en $OWN"
echo "$OWN_BIN"
