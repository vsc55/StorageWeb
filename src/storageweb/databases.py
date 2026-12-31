"""Dónde está la base de datos (ADR 0026). ``database`` es la ruta de un archivo de SQLite o la dirección de un servidor
(``postgresql://storageweb@bd.ejemplo.com/storageweb``, ``mysql://…``). La dirección no lleva la contraseña: así se
puede enseñar. La contraseña y la carpeta de los archivos que siguen siendo de SQLite se apuntan aquí al leer los
ajustes."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from .tls import authorities_file

SQLITE, POSTGRESQL, MYSQL, MARIADB = "sqlite", "postgresql", "mysql", "mariadb"
# El motor que dice una dirección. Si es MySQL o MariaDB se sabe al conectar: van por el mismo sitio (``db/mysql.py``)
SCHEMES = {"postgresql": POSTGRESQL, "postgres": POSTGRESQL, "mysql": MYSQL, "mariadb": MYSQL}
ENGINE_NAMES = {POSTGRESQL: "PostgreSQL", MYSQL: "MySQL / MariaDB"}
_HERE = ("", "localhost", "127.0.0.1", "::1")


@dataclass(frozen=True)
class Server:
    """Cómo se llega a uno."""

    url: str
    password: str = field(default="", repr=False)
    folder: str = ""                 # la del índice de Buscar y la del archivo que comparten los procesos

    @property
    def options(self) -> dict[str, str]:
        """Lo que se dice al conectar, con los nombres de PostgreSQL. A otro equipo se va siempre con TLS y
        mirando su certificado, si la dirección no dice otra cosa (``?sslmode=…``)."""
        at = urlsplit(self.url)
        found = {"host": at.hostname or "", "port": str(at.port or ""), "user": unquote(at.username or ""),
                 "dbname": unquote(at.path.strip("/")), "password": self.password}
        given = dict(parse_qsl(at.query))
        host = given.get("host", found["host"])
        if host not in _HERE and not host.startswith("/"):
            found |= {"sslmode": "verify-full", "sslrootcert": "system"}
            if given.get("sslmode", "verify-full") != "verify-full":
                del found["sslrootcert"]         # «system» solo vale mirando el certificado entero
        said = {name: value for name, value in {**found, **given}.items() if value}
        if said.get("sslrootcert") == "system" and self.folder and engine_of(self.url) == POSTGRESQL:
            said["sslrootcert"] = authorities_file(self.folder)
        return said


_known: dict[str, Server] = {}       # por su dirección


def configure(url: str, password: str, folder: str) -> None:
    """Apunta cómo se llega a un servidor. Al leer los ajustes, antes de abrir ninguna conexión; al leerlos otra vez, la
    contraseña ya no está en ellos y vale la de antes."""
    _known[url] = Server(url, password or server_of(url).password, folder)


def engine_of(database: str) -> str:
    """El motor de ``database``: ``sqlite`` si es una ruta."""
    return SCHEMES.get(database.partition("://")[0].lower(), SQLITE) if "://" in database else SQLITE


def has_password(url: str) -> bool:
    at = urlsplit(url)
    return at.password is not None or any(name == "password" for name, _value in parse_qsl(at.query))


def server_of(url: str) -> Server:
    return _known.get(url) or Server(url)


def file_beside(database: str) -> str:
    """El archivo junto al que van el índice de Buscar y lo que comparten los procesos: el de SQLite, o el que habría en
    la carpeta de datos."""
    if engine_of(database) == SQLITE:
        return database
    return str(Path(server_of(database).folder or ".") / "storageweb.db")
