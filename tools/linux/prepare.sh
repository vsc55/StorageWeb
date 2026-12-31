#!/bin/bash
# Prepara un Debian 13 recién instalado para las pruebas que necesitan Linux (docs/desarrollo/pruebas-en-linux.md):
#
#   sudo bash tools/linux/prepare.sh
#
# Se lanza desde una copia del código, y se puede repetir. Es para un equipo de pruebas, no para uno que se usa:
#   - instala con apt lo que hace falta, sin arrancar ningún servicio ni dejarlo para el siguiente arranque;
#   - pone lo demás en $BASE: Python 3.15, el entorno con las dependencias fijadas y SeaweedFS (S3);
#   - crea el usuario $TEST_USER, sin contraseña ni entrada: las pruebas no van como root, que se salta los permisos.
set -euo pipefail

BASE="${BASE:-/opt/storageweb-tests}"
TEST_USER="${TEST_USER:-storageweb-test}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

# https://github.com/seaweedfs/seaweedfs/releases. Al cambiar la versión, el hash que da la misma página
SEAWEEDFS_VERSION=4.59
SEAWEEDFS_SHA256=6d4d63ecde9772b34aea4a23d159179dab050ad5d0163d2718d619c88728d8ab

PACKAGES=(
  ca-certificates curl git build-essential pkg-config libffi-dev libssl-dev   # Python y lo que se compila
  nodejs chromium                                                            # las pruebas de navegador
  litmus                                                                     # WebDAV
  nginx-light caddy openssl                                                  # HTTPS y proxy
  nfs-kernel-server nfs-common samba cifs-utils                              # discos de red
  docker.io docker-cli docker-buildx                                         # el contenedor
)

log() { echo "== $*"; }
[ "$(id -u)" = 0 ] || { echo "Hace falta ser root" >&2; exit 1; }
. /etc/os-release
[ "$ID $VERSION_ID" = "debian 13" ] || { echo "Es para Debian 13, y esto es $PRETTY_NAME" >&2; exit 1; }
[ "$(uname -m)" = x86_64 ] || { echo "Solo está preparado para x86_64" >&2; exit 1; }

log "Paquetes de Debian"
missing=()
for name in "${PACKAGES[@]}"; do
  dpkg-query -W -f '${Status}' "$name" 2>/dev/null | grep -q "ok installed" || missing+=("$name")
done
if [ "${#missing[@]}" -gt 0 ]; then
  # Nada de lo que se instala arranca: cada prueba arranca lo suyo, en 127.0.0.1, y lo para
  [ -e /usr/sbin/policy-rc.d ] && { echo "Ya hay un /usr/sbin/policy-rc.d: no se toca" >&2; exit 1; }
  trap 'rm -f /usr/sbin/policy-rc.d' EXIT
  printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d
  chmod 0755 /usr/sbin/policy-rc.d
  before="$(systemctl list-unit-files --state=enabled --no-legend --plain | cut -d' ' -f1 | sort)"
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "${missing[@]}" > /dev/null
  after="$(systemctl list-unit-files --state=enabled --no-legend --plain | cut -d' ' -f1 | sort)"
  comm -13 <(echo "$before") <(echo "$after") | xargs -r systemctl disable -q
  rm -f /usr/sbin/policy-rc.d
  trap - EXIT
fi

log "Usuario $TEST_USER"
id "$TEST_USER" >/dev/null 2>&1 || useradd --system --home-dir "$BASE/home" --shell /usr/sbin/nologin "$TEST_USER"
install -d -m 0755 "$BASE" "$BASE/bin"
install -d -m 0750 -o "$TEST_USER" -g "$TEST_USER" "$BASE/home" "$BASE/work"

log "Python 3.15 y las dependencias fijadas"
PYTHON="$(APP_DIR="$BASE" sh "$ROOT/packaging/scripts/python.sh")"
[ -x "$BASE/venv/bin/python" ] || "$PYTHON" -m venv "$BASE/venv"
(cd "$ROOT" && "$BASE/venv/bin/python" tools/deps.py sync)

log "SeaweedFS $SEAWEEDFS_VERSION"
if ! "$BASE/bin/weed" version 2>/dev/null | grep -q " $SEAWEEDFS_VERSION "; then
  archive="$(mktemp)"
  curl -fsSL --retry 3 -o "$archive" \
    "https://github.com/seaweedfs/seaweedfs/releases/download/$SEAWEEDFS_VERSION/linux_amd64.tar.gz"
  echo "$SEAWEEDFS_SHA256  $archive" | sha256sum --check --quiet
  tar -xzf "$archive" -C "$BASE/bin" weed
  rm -f "$archive"
fi

log "Listo: $BASE/venv/bin/python tools/linux/check.py"
