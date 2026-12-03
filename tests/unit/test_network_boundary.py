"""Quién habla con internet: solo ``storageweb.httpclient`` (los proveedores pasan por él), el TLS, los
almacenamientos externos (cada tipo con su protocolo) y el envío al SIEM. Lo demás pide a un proveedor.

Así un cambio de un servicio (una URL, un formato, un error) se arregla en un sitio, y las pruebas lo cortan en uno
(``tests/conftest.no_internet``). Lo que aún no se ha pasado a un proveedor está en :data:`PENDING`, con su fase del
plan de estandarización: al pasarlo, se borra de ahí (y la prueba lo exige)."""
from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "storageweb"

# Lo que abre conexiones o habla un protocolo de red (de la biblioteca estándar y de los extras)
NETWORK = {"urllib.request", "http.client", "smtplib", "socket", "ftplib", "requests", "httpx", "urllib3", "msal",
           "boto3", "botocore", "azure", "paramiko", "smbclient", "smbprotocol"}

# Donde se permite, y por qué
ALLOWED = {
    "httpclient.py": "el cliente HTTP común: todo lo de internet pasa por aquí",
    "tls.py": "el contexto TLS y no seguir redirecciones (lo usa httpclient)",
    "siem.py": "el envío del registro de auditoría por syslog (UDP, TCP, TLS): un destino, no una fuente",
    "core/backends/": "los almacenamientos externos: cada tipo con su protocolo (S3, Azure, SMB, SFTP, FTP, WebDAV)",
}

# Lo que aún no está en un proveedor (plan de estandarización): al pasarlo, fuera de aquí
PENDING = {
    "providers/local/breach.py": "fase 2: Have I Been Pwned, a providers/hibp",
    "core/passwords.py": "fase 2: la lista de contraseñas comunes (SecLists), a providers/seclists",
    "providers/entra/check.py": "fase 3: las peticiones de Entra ID, por httpclient",
    "providers/entra/oauth2.py": "fase 3: las peticiones de Entra ID, por httpclient",
    "providers/entra/register.py": "fase 3: las peticiones de Entra ID, por httpclient",
    "providers/entra/msal.py": "fase 3: MSAL, la biblioteca opcional de Microsoft para el inicio de sesión",
    "core/notify/channels.py": "fase 4: el correo SMTP (y Teams, el webhook), a sus proveedores",
}


def _imports(path: Path) -> set[str]:
    """Los módulos de red que importa ``path`` (también dentro de funciones: los extras se importan al usarlos)."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names = [node.module]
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
