"""Generación del overlay de Gentoo y coherencia de las plantillas de empaquetado."""
import hashlib
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests.helpers import load_tool

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "packaging"

make_overlay = load_tool("packaging/gentoo/make_overlay.py")


@pytest.mark.parametrize("version, expected", [
    ("1.2.0", "1.2.0"),
    ("1.2.0-rc1", "1.2.0_rc1"),
    ("1.2.0-beta.2", "1.2.0_beta2"),
    ("2.0.0-alpha", "2.0.0_alpha"),
])
def test_gentoo_version(version, expected):
    assert make_overlay.gentoo_version(version) == expected


@pytest.mark.parametrize("version", ["1.2.0-dev", "v1.2.0", "1.2.0-rc1+build"])
def test_gentoo_version_invalid(version):
    with pytest.raises(ValueError):
        make_overlay.gentoo_version(version)


def test_the_trial_version_of_the_release_can_be_built():
    """La que propone *Run workflow*: con un sufijo que Gentoo no admite, la prueba fallaba sin overlay."""
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert make_overlay.gentoo_version(re.search(r'default: "([^"]+)"', release)[1])


def test_overlay(tmp_path):
    tarball = tmp_path / "storageweb-1.4.0-rc2.tar.gz"
    tarball.write_bytes(b"contenido de prueba")
    out = make_overlay.build("1.4.0-rc2", "https://github.com/org/storageweb/", "all-rights-reserved",
                             tarball, tmp_path / "overlay.tar.gz")
    with tarfile.open(out) as tar:
        names = tar.getnames()
        ebuild = tar.extractfile("storageweb-overlay/www-apps/storageweb/storageweb-1.4.0_rc2.ebuild").read().decode()
        manifest = tar.extractfile("storageweb-overlay/www-apps/storageweb/Manifest").read().decode()
    for required in ("metadata/layout.conf", "profiles/repo_name", "acct-user/storageweb/storageweb-0.ebuild",
                     "acct-group/storageweb/storageweb-0.ebuild", "www-apps/storageweb/files/storageweb.initd",
                     "www-apps/storageweb/metadata.xml"):
        assert f"storageweb-overlay/{required}" in names
    assert not any(n.endswith((".in", ".py")) for n in names)
    assert not re.search(r"@[A-Z_]+@", ebuild.split("src_prepare")[0])  # sin marcadores en la cabecera
    assert 'SRC_URI="https://github.com/org/storageweb/releases/download/v1.4.0-rc2/storageweb-1.4.0-rc2.tar.gz"' in ebuild
    assert 'S="${WORKDIR}/storageweb-1.4.0-rc2"' in ebuild and 'LICENSE="all-rights-reserved"' in ebuild
    data = b"contenido de prueba"
    assert manifest == (f"DIST storageweb-1.4.0-rc2.tar.gz {len(data)} BLAKE2B {hashlib.blake2b(data).hexdigest()} "
                        f"SHA512 {hashlib.sha512(data).hexdigest()}\n")


def test_ebuild_depends_on_every_python_dependency():
    """Cada dependencia de pyproject.toml está en el RDEPEND del ebuild (las opcionales, tras su USE): el deb y el rpm
    instalan con pip y las traen solas, pero en Gentoo una que falte solo se nota al arrancar (la 0.3.0, sin
    cryptography)."""
    import tomllib
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    names = {re.match(r"[A-Za-z0-9_.-]+", d).group(0).lower() for d in deps}
    ebuild = (PKG / "gentoo" / "www-apps" / "storageweb" / "storageweb.ebuild.in").read_text(encoding="utf-8")
    rdepend = ebuild.split('RDEPEND="', 1)[1].split('"', 1)[0]
    missing = {n for n in names if not re.search(rf"dev-python/{re.escape(n)}\b", rdepend)}
    assert not missing, missing


def test_templates_use_known_placeholders():
    """Todas las plantillas usan solo marcadores que build.sh, install.sh y el ebuild sustituyen."""
    known = {"APP_USER", "APP_GROUP", "APP_DIR", "STORAGEWEB_BIN", "CONF_DIR", "DATA_DIR", "STORAGE_DIR"}
    for tpl in (*sorted((PKG / "systemd").glob("storageweb*")), PKG / "bin" / "storageweb-admin"):
        used = set(re.findall(r"@([A-Z_]+)@", tpl.read_text(encoding="utf-8")))
        assert used <= known, (tpl.name, used - known)
        for renderer in (PKG / "build.sh", PKG / "install.sh",
                         PKG / "gentoo" / "www-apps" / "storageweb" / "storageweb.ebuild.in"):
            text = renderer.read_text(encoding="utf-8")
            missing = {u for u in used if f"@{u}@" not in text}
            assert not missing, (renderer.name, tpl.name, missing)


def test_the_backup_unit_can_send_the_copy_off_the_server():
    """La copia del timer va también a la ubicación de fuera (S3, SMB…): su unidad necesita la red del servicio."""
    def unit(name):
        lines = (PKG / "systemd" / name).read_text(encoding="utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    backup, service = unit("storageweb-backup.service"), unit("storageweb.service")
    assert backup["RestrictAddressFamilies"] == service["RestrictAddressFamilies"] == "AF_INET AF_INET6 AF_UNIX"
    assert "network-online.target" in backup["After"] and backup["Wants"] == "network-online.target"


def test_every_file_of_the_release_has_its_checksum():
    """``SHA256SUMS`` se calcula al final de build.sh, y la release no añade nada a dist/ después: la extensión de VS Code
    se publicaba sin su suma."""
    build = (ROOT / "packaging" / "build.sh").read_text(encoding="utf-8")
    after = build.split("sha256sum -- * > SHA256SUMS")[1]
    assert "build_vsix.py\" --out \"$DIST\"" in build and "$DIST/" not in after and "--out" not in after
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "sha256sum -c SHA256SUMS" in release and "--out dist" not in release


def test_dockerfile_and_entrypoint():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "USER storageweb" in dockerfile and "HEALTHCHECK" in dockerfile and "/healthz" in dockerfile
    # Copiados, los wheels se quedarían en una capa de la imagen aunque la siguiente los borrara
    assert "--mount=type=bind,from=build,source=/wheels" in dockerfile and "COPY --from=build" not in dockerfile
    entry = (PKG / "docker" / "entrypoint.sh").read_text(encoding="utf-8")
    assert "--password-stdin" in entry and 'exec storageweb "$@"' in entry


def test_the_release_keeps_the_image_labels_of_the_dockerfile():
    """Una etiqueta puesta al publicar tapa la del Dockerfile: la descripción salía vacía y la licencia, otra."""
    own = set(re.findall(r"(org\.opencontainers\.image\.\w+)=", (ROOT / "Dockerfile").read_text(encoding="utf-8")))
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    added = set(re.findall(r"(org\.opencontainers\.image\.\w+)=", release))
    assert own and added and not own & added
    assert "steps.meta.outputs.labels" not in release


@pytest.mark.parametrize("template", ["nginx/storageweb.conf", "apache/storageweb.conf", "caddy/Caddyfile"])
def test_proxy_templates_are_shipped_everywhere(template):
    """Las plantillas de proxy (nginx, Apache y Caddy) van en los paquetes, en el ebuild de Gentoo y en install.sh."""
    assert (PKG / template).is_file()
    shipped = f"packaging/{template}"
    assert shipped in (PKG / "nfpm.yaml").read_text(encoding="utf-8")
    assert shipped in (PKG / "gentoo" / "www-apps" / "storageweb" / "storageweb.ebuild.in").read_text(encoding="utf-8")
    assert f'"$PKG/{template}"' in (PKG / "install.sh").read_text(encoding="utf-8")


def test_apache_template_essentials():
    """Lo que no puede faltar para subidas grandes, WebDAV y las URLs que genera la aplicación."""
    conf = (PKG / "apache" / "storageweb.conf").read_text(encoding="utf-8")
    for directive in ("LimitRequestBody", "ProxyPreserveHost On", "ProxyPass        / http://127.0.0.1:8080/ nocanon",
                      "AllowEncodedSlashes NoDecode", 'RequestHeader set X-Forwarded-Proto "https"',
                      "RequestReadTimeout", "ProxyTimeout 300",
                      "RewriteRule ^ https://%{SERVER_NAME}%{REQUEST_URI} [R=301,L]"):
        assert directive in conf, directive
    assert not any(line.strip().startswith("SetEnv proxy-sendchunked") for line in conf.splitlines())
    for directive in ("RequestHeader unset X-Forwarded-Prefix", "SSLProtocol -all +TLSv1.2 +TLSv1.3",
                      "ServerSignature Off", "ErrorLog", "CustomLog"):
        assert directive in conf, directive


def test_caddy_template_essentials():
    """Lo que Caddy no hace solo: tamaño máximo, quitar la subruta del cliente y no retener las descargas."""
    conf = (PKG / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    for directive in ("reverse_proxy 127.0.0.1:8080", "header_up -X-Forwarded-Prefix", "flush_interval -1",
                      "max_size", "tls internal"):
        assert directive in conf, directive


def test_caddy_compose_essentials():
    """compose.caddy.yaml: Caddy con el Caddyfile dentro, StorageWeb sin puerto publicado y detrás del proxy."""
    import yaml

    compose = yaml.safe_load((PKG / "docker" / "compose.caddy.yaml").read_text(encoding="utf-8"))
    caddy, app = compose["services"]["caddy"], compose["services"]["storageweb"]
    assert caddy["configs"] == [{"source": "caddyfile", "target": "/etc/caddy/Caddyfile"}]
    caddyfile = compose["configs"]["caddyfile"]["content"]
    for directive in ("${STORAGEWEB_DOMAIN} {", "reverse_proxy storageweb:8080", "header_up -X-Forwarded-Prefix",
                      "flush_interval -1", "max_size"):
        assert directive in caddyfile, directive
    assert caddyfile.count("{") == caddyfile.count("}")
    assert "ports" not in app and app["environment"]["STORAGEWEB_BEHIND_PROXY"] == "true"
    assert "caddy-data:/data" in caddy["volumes"]                # los certificados sobreviven
    assert app["image"] == "ghcr.io/vsc55/storageweb:latest" and "build" not in app   # sin el código


def test_traefik_compose_essentials():
    """compose.traefik.yaml: HTTPS con Traefik sin publicar StorageWeb, subidas grandes (readTimeout), nombres con
    caracteres codificados y la subruta del cliente quitada."""
    import yaml

    compose = yaml.safe_load((PKG / "docker" / "compose.traefik.yaml").read_text(encoding="utf-8"))
    traefik, app = compose["services"]["traefik"], compose["services"]["storageweb"]
    flags = set(traefik["command"])
    for flag in ("--providers.docker.exposedByDefault=false",
                 "--entryPoints.web.http.redirections.entryPoint.to=websecure",
                 "--entryPoints.websecure.transport.respondingTimeouts.readTimeout=0",
                 "--entryPoints.websecure.http.encodedCharacters.allowEncodedPercent=true",
                 "--entryPoints.websecure.http.encodedCharacters.allowEncodedHash=true",
                 "--entryPoints.websecure.http.encodedCharacters.allowEncodedQuestionMark=true"):
        assert flag in flags, flag
    assert "/var/run/docker.sock:/var/run/docker.sock:ro" in traefik["volumes"]
    assert "ports" not in app                                    # solo a través de Traefik
    assert app["environment"]["STORAGEWEB_BEHIND_PROXY"] == "true"
    labels = set(app["labels"])
    assert "traefik.http.middlewares.storageweb-noprefix.headers.customrequestheaders.X-Forwarded-Prefix=" in labels
    assert "traefik.http.routers.storageweb.middlewares=storageweb-noprefix" in labels
    assert "traefik.http.services.storageweb.loadbalancer.server.port=8080" in labels
    assert app["image"] == "ghcr.io/vsc55/storageweb:latest" and "build" not in app   # sin el código


def test_nginx_template_essentials():
    conf = (PKG / "nginx" / "storageweb.conf").read_text(encoding="utf-8")
    for directive in ('proxy_set_header X-Forwarded-Prefix "";', "ssl_protocols TLSv1.2 TLSv1.3;", "server_tokens off;",
                      "access_log", "error_log", "client_max_body_size", "proxy_request_buffering off",
                      "proxy_buffering off", "proxy_max_temp_file_size 0"):
        assert directive in conf, directive


def test_installing_with_pam_turns_it_on_only_for_its_group(tmp_path, pam_simulated):
    """``install.sh --pam``: el trozo de Python que cambia el config.json, sobre el de ejemplo, que no trae la sección
    ``auth``. PAM encendido y solo para ``storageweb-users``, el grupo que crea el instalador."""
    import sys

    from storageweb.settings import load_config
    text = (PKG / "install.sh").read_text(encoding="utf-8")
    [code] = re.findall(r"\"\$PYTHON\" - \"\$CONF_DIR/config\.json\" <<'EOF'\n(.*?)\nEOF\n", text, re.S)
    path = tmp_path / "config.json"
    path.write_text((ROOT / "config" / "config.example.json").read_text(encoding="utf-8")
                    .replace("/var/lib/storageweb", (tmp_path / "data").as_posix()), encoding="utf-8")
    subprocess.run([sys.executable, "-", str(path)], input=code, text=True, check=True)
    pam = load_config(path, environ={})["auth"]["pam"]
    assert pam["enabled"] is True and pam["allowed_groups"] == ["storageweb-users"]
    assert "groupadd storageweb-users" in text


# --------------------------------------------------------------------------- el Python de los paquetes (python.sh)

PYTHON_SH = PKG / "scripts" / "python.sh"
WORKS, OLD = "#!/bin/sh\nexit 0\n", "#!/bin/sh\nexit 1\n"        # un Python que vale y uno de otra versión


@pytest.fixture
def python_sh(tmp_path):
    """``python.sh`` en una carpeta con un sistema (``sys/``) y un ``curl`` de mentira, que copia ``served.tar.gz``. El
    archivo de Python que se sirve lleva el hash que espera el script, salvo con ``wrong_hash``."""
    if not shutil.which("sh"):
        pytest.skip("sin sh")
    for name in ("sys", "bin", "app"):
        (tmp_path / name).mkdir()

    def script(path, text):
        path.write_text(text, encoding="utf-8", newline="\n")
        path.chmod(0o755)
    content = tmp_path / "content"
    (content / "python" / "bin").mkdir(parents=True)
    (content / "python" / "lib" / "python3.15").mkdir(parents=True)
    script(content / "python" / "bin" / "python3.15", WORKS)
    served = tmp_path / "served.tar.gz"
    with tarfile.open(served, "w:gz") as tar:
        tar.add(content / "python", "python", filter=lambda i: i.replace(mode=0o755, deep=False))
    digest = hashlib.sha256(served.read_bytes()).hexdigest()
    script(tmp_path / "bin" / "curl", '#!/bin/sh\necho pedido >> asked\nwhile [ "$1" != -o ]; do shift; done\n'
                                      '[ -f served.tar.gz ] && cp served.tar.gz "$2"\n')

    def run(system=None, wrong_hash=False):
        expected = "0" * 64 if wrong_hash else digest
        text = re.sub(r"(?m)^(SHA256_\w+)=.*$", rf"\1={expected}", PYTHON_SH.read_text(encoding="utf-8"))
        script(tmp_path / "python.sh", text)
        for name, body in (system or {}).items():
            script(tmp_path / "sys" / name, body)
        # El PATH se cambia dentro: el sh de Git para Windows pone delante sus carpetas, y con ellas el curl de verdad
        env = {**os.environ, "APP_DIR": "app", "SYSTEM_PATH": "sys"}
        done = subprocess.run([shutil.which("sh"), "-c", 'PATH="$PWD/bin:$PATH" sh python.sh'], cwd=tmp_path, env=env,
                              capture_output=True, timeout=60)
        return done.returncode, done.stdout.decode().strip(), done.stderr.decode("utf-8", "replace")
    return run


def test_the_python_of_the_system_is_used_when_it_is_the_right_one(python_sh, tmp_path):
    code, path, _error = python_sh({"python3": WORKS})
    assert code == 0 and path.endswith("sys/python3")
    assert not (tmp_path / "asked").exists() and not (tmp_path / "app" / "python").exists()


def test_python_is_downloaded_once_when_the_system_has_another(python_sh, tmp_path):
    own = tmp_path / "app" / "python"
    assert python_sh({"python3": OLD})[:2] == (0, "app/python/bin/python3.15")
    assert (own / "lib" / "python3.15" / "sitecustomize.py").is_file()       # las autoridades de certificación
    assert python_sh()[:2] == (0, "app/python/bin/python3.15")
    assert (tmp_path / "asked").read_text().split() == ["pedido"]            # la segunda vez ya estaba
    assert [p.name for p in (tmp_path / "app").iterdir()] == ["python"]      # sin temporales
    (own / ".build").write_text("3.15.0+antes")                              # otra versión fijada: se baja de nuevo
    assert python_sh()[0] == 0 and (tmp_path / "asked").read_text().split() == ["pedido", "pedido"]


def test_a_python_with_another_hash_is_not_installed(python_sh, tmp_path):
    code, path, error = python_sh(wrong_hash=True)
    assert (code, path) == (1, "") and "SHA-256" in error and "python-build-standalone" in error
    assert not list((tmp_path / "app").iterdir())


def test_without_internet_the_file_can_be_left_by_hand(python_sh, tmp_path):
    served = tmp_path / "served.tar.gz"
    data = served.read_bytes()
    served.unlink()
    code, path, error = python_sh()
    assert (code, path) == (1, "")
    asked = re.search(r"/download/\d+/(\S+\.tar\.gz)", error).group(1).replace("%2B", "+")
    (tmp_path / "app" / asked).write_bytes(data)
    (tmp_path / "asked").unlink()
    assert python_sh()[:2] == (0, "app/python/bin/python3.15") and not (tmp_path / "asked").exists()


def test_a_failed_download_keeps_the_python_there_was(python_sh, tmp_path):
    assert python_sh()[0] == 0
    (tmp_path / "app" / "python" / ".build").write_text("3.15.0+antes")
    (tmp_path / "served.tar.gz").unlink()
    code, path, error = python_sh()
    assert (code, path) == (0, "app/python/bin/python3.15") and "AVISO" in error


def test_the_packages_and_the_project_ask_for_the_same_python():
    """La versión de ``requires-python`` es la que busca o descarga ``python.sh``, la de los wheels de los paquetes y la
    del ebuild."""
    import tomllib
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    values = dict(re.findall(r"(?m)^(PYTHON_\w+|SHA256_\w+)=(\S+)$", PYTHON_SH.read_text(encoding="utf-8")))
    minor = values["PYTHON_MINOR"]
    assert project["requires-python"] == f">={minor}" and values["PYTHON_VERSION"].startswith(minor + ".")
    assert all(re.fullmatch(r"[0-9a-f]{64}", values[f"SHA256_{arch}"]) for arch in ("X86_64", "AARCH64"))
    ebuild = (PKG / "gentoo" / "www-apps" / "storageweb" / "storageweb.ebuild.in").read_text(encoding="utf-8")
    assert f"PYTHON_COMPAT=( python{minor.replace('.', '_')} )" in ebuild
    assert f"$APP_DIR/python/bin/python{minor}" in (PKG / "scripts" / "postinstall.sh").read_text(encoding="utf-8")
    assert "packaging/scripts/python.sh" in (PKG / "nfpm.yaml").read_text(encoding="utf-8")
