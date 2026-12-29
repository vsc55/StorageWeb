"""Quién habla con internet: solo ``storageweb.httpclient`` (los proveedores pasan por él), el TLS, los
almacenamientos externos (cada tipo con su protocolo) y el envío al SIEM. Lo demás pide a un proveedor.

Así un cambio de un servicio (una URL, un formato, un error) se arregla en un sitio, y las pruebas lo cortan en uno
(``tests/conftest.no_internet``). Lo que aún no se ha pasado a un proveedor está en :data:`PENDING`, con su fase del
plan de estandarización: al pasarlo, se borra de ahí (y la prueba lo exige). El porqué, en el ADR 0021
(``docs/arquitectura/decisiones/0021-servicios-de-fuera-en-proveedores.md``)."""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "storageweb"

# Lo que abre conexiones o habla un protocolo de red (de la biblioteca estándar y de los extras)
NETWORK = {"urllib.request", "http.client", "smtplib", "socket", "ftplib", "requests", "httpx", "urllib3", "msal",
           "boto3", "botocore", "azure", "paramiko", "smbclient", "smbprotocol", "ldap3"}

# Donde se permite, y por qué
ALLOWED = {
    "httpclient.py": "el cliente HTTP común: todo lo de internet pasa por aquí",
    "tls.py": "el contexto TLS y no seguir redirecciones (lo usa httpclient)",
    "siem.py": "el proveedor de destino de la auditoría: syslog (UDP, TCP, TLS), no HTTP",
    "core/backends/": "los proveedores de almacenamiento, cada tipo con su protocolo (S3, Azure, SMB, SFTP, FTP…)",
    "providers/entraid/msal.py": "MSAL, la biblioteca opcional de Microsoft para iniciar sesión (habla por su cuenta)",
    "providers/smtp/": "el correo por SMTP (smtplib): un protocolo propio, no HTTP",
    "providers/ldap/client.py": "los directorios LDAP y Active Directory (ldap3): un protocolo propio, no HTTP",
    "cli/server.py": "abre el puerto en el que escucha StorageWeb: no llama a nadie",
    "cli/shared_socket.py": "ese puerto, entre varios procesos",
}

# Lo que aún no está en un proveedor (plan de estandarización): al pasarlo, fuera de aquí
PENDING: dict[str, str] = {}


def _imports(path: Path) -> set[str]:
    """Los módulos de red que importa ``path`` (también dentro de funciones: los extras se importan al usarlos)."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            # «from urllib.request import urlopen» y también «from urllib import request»
            names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        for name in names:
            for net in NETWORK:
                if name == net or name.startswith(net + "."):
                    found.add(net)
    return found


def _where(path: Path) -> str:
    return path.relative_to(PACKAGE).as_posix()


def _allowed(rel: str) -> bool:
    return any(rel == key or (key.endswith("/") and rel.startswith(key)) for key in ALLOWED)


def test_only_the_http_client_and_the_providers_talk_to_internet():
    talking = {_where(p): _imports(p) for p in PACKAGE.rglob("*.py")}
    talking = {rel: libs for rel, libs in talking.items() if libs}
    outside = {rel: sorted(libs) for rel, libs in talking.items() if not _allowed(rel) and rel not in PENDING}
    assert not outside, ("Esto habla con la red por su cuenta: que pida a un proveedor (storageweb/providers, que usan "
                         f"storageweb.httpclient): {outside}")
    # Lo pendiente que ya no habla con la red, fuera de la lista (para que se vaya vaciando)
    done = sorted(rel for rel in PENDING if rel not in talking)
    assert not done, f"Ya no hablan con la red por su cuenta: quítalos de PENDING: {done}"


def test_the_check_sees_every_way_of_importing():
    """``from urllib import request`` o ``from http import client`` es lo mismo que ``import urllib.request``."""
    import tempfile

    for code in ("import urllib.request", "from urllib import request", "from urllib.request import urlopen",
                 "from http import client", "import smtplib as mail"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "m.py"
            path.write_text(code + "\n", encoding="utf-8")
            assert _imports(path), code
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "m.py"
        path.write_text("from urllib import parse\nimport json\n", encoding="utf-8")
        assert not _imports(path)
