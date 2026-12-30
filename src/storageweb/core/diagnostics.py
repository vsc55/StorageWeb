"""Qué es esta instalación, sacado del proceso en el que corre: *Sistema → Información* y su informe.

Contesta lo que se pregunta primero cuando algo falla: qué versión es, sobre qué corre, cómo se ejecuta, qué le falta
y dónde escribe. Basado en el diagnóstico de ServiceSentry (mismo autor).

* **Sin Flask, sin red.** Todo sale del proceso, del sistema de ficheros y de la base de datos que se le pasa; lo que
  ve la petición (proxy, HTTPS) ya lo cuenta *Red y HTTPS* (``core/network.diagnose``).
* **Nada lanza.** Una página de diagnóstico que falla es la única cuyo fallo no se puede diagnosticar: cada dato que
  no se puede averiguar dice ``""`` (la página enseña «desconocido»), nunca un 500.
* **Ningún secreto.** Versiones, rutas, cuentas y banderas. Las rutas ya las ve quien puede ver esta página.
* **Nada se escribe.** Si una carpeta se puede escribir se le pregunta al sistema (``os.access``), sin crear nada.
"""
from __future__ import annotations

from importlib import metadata
from importlib.util import find_spec
import functools
import os
from pathlib import Path
import platform
import re
import shutil
import sys
import time

from .. import __version__, metrics, versions
from . import alerts, processes
from ..clock import iso_from_ts
from ..databases import SQLITE, engine_of
from ..db.connection import available_migrations, engine_name, finder_path, journal_mode, schema_version, size_of
from ..db.types import Connection, DatabaseError
from ..i18n import _, _l, ngettext
from ..settings import location_types


DISTRIBUTION = "storageweb"
# El tipo de cada componente según su ecosistema (el de OSV.dev, PyPI y npm): la columna «Tipo» de *Información*.
# Un tipo nuevo (p. ej. un binario) es una línea aquí y su ecosistema en core/advisories
ECOSYSTEM_KINDS = {"PyPI": "Python", "npm": "JavaScript"}
# Extras de pyproject que no son del servidor (herramientas de desarrollo y documentación)
_TOOL_EXTRAS = frozenset({"dev", "docs"})
# Lo que activa cada extra que no es un tipo de ubicación (esos dicen su nombre: location_types)
EXTRA_FEATURES = {"thumbnails": _l("Thumbnails"), "search": _l("Search inside PDF files"), "saml": _l("SAML 2.0"),
                  "ldap": _l("LDAP / AD"), "msal": _l("Entra ID with MSAL"), "postgresql": _l("Database in PostgreSQL"),
                  "mysql": _l("Database in MySQL or MariaDB")}


def _safe(fn, default=""):
    """``fn()``, o ``default`` si lanza lo que sea o no devuelve nada. Amplio a propósito: ``platform`` y ``os``
    fallan distinto en cada sistema (``OSError``, ``AttributeError`` si solo existe en Linux…) y un dato desconocido
    nunca puede costar los demás."""
    try:
        value = fn()
    except Exception:  # noqa: BLE001
        return default
    return default if value in (None, "") else value


# --------------------------------------------------------------------------- el proceso y la máquina

def container() -> str:
    """``docker``, ``podman``, ``container`` (otro) o ``""``. Cambia lo que significa todo lo demás: una carpeta
    que «existe» está dentro de una imagen que puede recrearse mañana."""
    if os.path.exists("/.dockerenv"):
        return "docker"
    if os.path.exists("/run/.containerenv"):
        return "podman"
    try:
        with open("/proc/1/cgroup", encoding="utf-8") as fh:
            blob = fh.read()
    except OSError:
        return ""
    return "container" if any(k in blob for k in ("docker", "kubepods", "containerd", "lxc")) else ""


def run_mode(debug: bool = False) -> str:
    """Cómo se ejecuta: ``windows_service`` (``storageweb service``), ``container``, ``systemd``, ``dev``
    (``serve --dev``) o ``process`` (a mano o con otro supervisor)."""
    if Path(sys.argv[0] if sys.argv else "").name == "service_boot.py":
        return "windows_service"
    if container():
        return "container"
    if os.environ.get("INVOCATION_ID"):            # lo pone systemd a cada servicio que arranca
        return "systemd"
    return "dev" if debug else "process"


def _distribution_name() -> str:
    """El nombre que se da la distribución (``Debian GNU/Linux 12``), o el del sistema y su versión."""
    reader = getattr(platform, "freedesktop_os_release", None)       # Linux
    if reader is not None:
        data = _safe(reader, default={})
        if isinstance(data, dict) and data.get("PRETTY_NAME"):
            return data["PRETTY_NAME"]
    if platform.system() == "Windows":
        return " ".join(x for x in (_safe(platform.system), _safe(platform.release), _safe(platform.version)) if x)
    return " ".join(x for x in (_safe(platform.system), _safe(platform.release)) if x)


def memory_total() -> int:
    """Memoria física del equipo en bytes, o 0 si no se sabe (sin dependencias)."""
    if hasattr(os, "sysconf"):
        total = _safe(lambda: os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"), default=0)
        if total:
            return int(total)
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415

        class _Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        def _read():
            status = _Status()
            status.dwLength = ctypes.sizeof(_Status)
            return status.ullTotalPhys if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else 0
        return int(_safe(_read, default=0))
    return 0


def _short_zone() -> str:
    """El nombre corto de la zona horaria (CET, UTC…), o ``""``: Windows da uno largo y traducido por el sistema
    («Hora estándar romance»), que saldría en ese idioma sea cual sea el de la página. El desfase va aparte."""
    name = str(_safe(lambda: time.strftime("%Z")))
    return name if name and len(name) <= 6 and name.replace("+", "").replace("-", "").isalnum() else ""


def system(debug: bool = False, threads: int = 0) -> dict:
    """El proceso y la máquina debajo."""
    now = time.time()
    load = _safe(os.getloadavg, default=None) if hasattr(os, "getloadavg") else None
    return {
        "version": __version__,
        "run_mode": run_mode(debug),
        "container": container(),
        "pid": os.getpid(),
        "started_at": iso_from_ts(metrics.service_start()),
        "uptime_seconds": int(now - metrics.service_start()),
        "threads": int(threads or 0),
        "process": processes.number(),
        "processes": processes.count(),
        "python": _safe(platform.python_version),
        "python_impl": _safe(platform.python_implementation),
        "python_exe": sys.executable or "",
        "hostname": _safe(platform.node),
        "os": _distribution_name(),
        "kernel": " ".join(x for x in (_safe(platform.system), _safe(platform.release)) if x),
        "arch": _safe(platform.machine),
        "cpus": os.cpu_count() or 0,
        "memory": memory_total(),
        "load": [round(x, 2) for x in load] if load else [],
        # El desfase y no solo el nombre: es contra lo que se lee una hora que no cuadra (y los códigos de la app
        # de verificación dependen del reloj)
        "timezone": _short_zone(),
        "utc_offset": _safe(lambda: time.strftime("%z")),
        "now": iso_from_ts(now),
    }


# --------------------------------------------------------------------------- base de datos

# Los sistemas de ficheros de red de Linux, como salen en /proc/self/mountinfo, y con «fuse.» delante los que van por
# FUSE. ``9p`` es una carpeta de Windows dentro de WSL o de Docker Desktop: tampoco comparte memoria entre los dos lados
_NETWORK_FILESYSTEMS = frozenset({"nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "afs", "ceph", "glusterfs", "lustre",
                                  "beegfs", "davfs", "sshfs", "rclone", "s3fs", "vboxsf", "grpcfuse"})
_MOUNT_ESCAPE_RE = re.compile(r"\\([0-7]{3})")          # un espacio en la ruta de un montaje va como \040
_DRIVE_REMOTE = 4                                       # GetDriveTypeW


def _mounted_as(path: str, mountinfo: str) -> str:
    """El sistema de ficheros en el que está ``path`` (absoluta) según ``mountinfo``: el del montaje más cercano y, si
    hay varios en el mismo sitio, el último, que tapa a los otros."""
    best, kind = -1, ""
    for line in mountinfo.splitlines():
        before, _sep, after = line.partition(" - ")
        fields = before.split()
        if len(fields) < 5 or not after:
            continue
        point = _MOUNT_ESCAPE_RE.sub(lambda m: chr(int(m[1], 8)), fields[4]).rstrip("/")
        if len(point) >= best and (path == point or path.startswith(f"{point}/")):
            best, kind = len(point), after.split()[0]
    return kind


@functools.cache
def network_disk(path: str) -> str:
    """Cómo llega a ``path`` si está en un disco de red (``nfs4``, ``cifs``…; en Windows, ``SMB``), o ``""`` si es del
    propio equipo, si está en un servidor o si no se sabe. Se mira una vez por proceso: con la base de datos abierta no
    cambia de disco."""
    if engine_of(path) != SQLITE:
        return ""
    if sys.platform == "win32":
        import ctypes  # noqa: PLC0415
        # Tal como se escribió (Z:\, \\nas\datos) y a dónde lleva de verdad, por si pasa por un enlace
        for where in (lambda: path, lambda: os.path.realpath(path)):
            drive = str(_safe(lambda where=where: os.path.splitdrive(where())[0]))
            shared = drive.startswith("\\\\") and not drive.startswith(("\\\\?\\", "\\\\.\\"))
            if shared or drive and ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\") == _DRIVE_REMOTE:
                return "SMB"
        return ""
    kind = str(_safe(lambda: _mounted_as(os.path.realpath(path),
                                         Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace"))))
    return kind if kind.removeprefix("fuse.") in _NETWORK_FILESYSTEMS else ""


def database(conn: Connection, path: str) -> dict:
    """El motor, la versión del esquema frente a las migraciones que trae esta versión, el modo, el tamaño y si está en
    un disco de red (:func:`network_disk`)."""
    wal = Path(f"{path}-wal")
    latest = _safe(lambda: available_migrations()[-1][0], default=0)
    schema = _safe(lambda: schema_version(conn), default=0)
    return {"engine": _safe(lambda: engine_name(conn)), "path": path, "finder_path": finder_path(path),
            "on_server": engine_of(path) != SQLITE, "size": _safe(lambda: size_of(conn), default=0),
            "wal_size": _safe(lambda: wal.stat().st_size, default=0),
            "schema_version": int(schema), "latest_migration": int(latest),
            "journal": str(_safe(lambda: journal_mode(conn))).upper(),
            "network_disk": network_disk(path)}


# --------------------------------------------------------------------------- carpetas

def folders(entries: list[dict]) -> list[dict]:
    """Por cada carpeta ``{key, path, on_demand}``: si existe, si se puede escribir y el espacio libre.

    Una carpeta que se crea la primera vez que hace falta (``on_demand``) y aún no existe no es un fallo. El espacio
    se da solo en la PRIMERA carpeta de cada sistema de ficheros: cinco veces el mismo disco no son cinco respuestas,
    y lo que es noticia es una carpeta en un disco propio."""
    out, seen = [], set()
    for e in entries:
        path = str(e.get("path") or "")
        row = {"key": e["key"], "path": path, "on_demand": bool(e.get("on_demand")), "exists": False,
               "writable": False, "free": 0, "total": 0}
        if path:
            row["exists"] = os.path.isdir(path)
            row["writable"] = bool(row["exists"] and os.access(path, os.W_OK))
            if row["exists"]:
                dev = _safe(lambda p=path: os.stat(p).st_dev, default=None)
                if dev is None or dev not in seen:
                    seen.add(dev)
                    usage = _safe(lambda p=path: shutil.disk_usage(p), default=None)
                    if usage is not None:
                        row["free"], row["total"] = int(usage.free), int(usage.total)
        out.append(row)
    return out


def data_folders(boot: dict, cfg: dict) -> list[dict]:
    """Las carpetas donde escribe StorageWeb en este servidor, con :func:`folders`. Las que se crean al hacer falta,
    ``on_demand``."""
    from . import backends, backups  # noqa: PLC0415 (importan este módulo)
    rows = [{"key": "data", "path": boot["data_dir"]},
            {"key": "backups", "path": str(backups.backup_dir(boot)), "on_demand": True},
            {"key": "uploads", "path": str(backends.staging_dir(boot)), "on_demand": True},
            {"key": "logs", "path": str(backends.staging_dir(boot).parent / "logs"), "on_demand": True}]
    homes = None if cfg["storage"].get("home_location") else home_base(cfg["storage"]["home_template"])
    if homes is not None:                               # en una ubicación remota no hay carpeta en este disco
        rows.insert(1, {"key": "homes", "path": str(homes), "on_demand": True})
    return folders(rows)


def folder_bad(row: dict) -> bool:
    """Una carpeta que falla: existe y no se puede escribir, o no existe y no es de las que se crean al hacer falta."""
    return (row["exists"] and not row["writable"]) or (not row["exists"] and not row["on_demand"])


def home_base(template: str) -> Path | None:
    """La carpeta que contiene las personales: lo que hay en ``storage.home_template`` antes de la parte con
    ``{username}`` (``/srv/homes/u-{username}`` → ``/srv/homes``); ``None`` si no hay nada antes."""
    parts = Path(template or "").parts
    for i, part in enumerate(parts):
        if "{username}" in part:
            return Path(*parts[:i]) if i else None
    return None


# --------------------------------------------------------------------------- componentes

REQUIREMENT_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*([^;]*?)\s*(?:;\s*(.*))?$")


def _marker(text: str) -> tuple[str, bool]:
    """``(extra, aplica)`` de un marcador de pyproject: el extra que lo pide (``""`` si es necesaria) y si aplica en
    este sistema. Solo lo que usa StorageWeb: ``extra == "x"`` y ``sys_platform ==/!= "x"``."""
    extra = re.search(r"""extra\s*==\s*["']([^"']+)["']""", text or "")
    platform_check = re.search(r"""sys_platform\s*(==|!=)\s*["']([^"']+)["']""", text or "")
    applies = True
    if platform_check:
        same = sys.platform == platform_check.group(2)
        applies = same if platform_check.group(1) == "==" else not same
    return (extra.group(1) if extra else ""), applies


INSTALLED_CACHE_SECONDS = 60      # cuánto se recuerda la versión instalada de una biblioteca (cambia al instalar)
_installed_seen: dict[str, tuple[float, str]] = {}
_digests: dict[str, tuple[tuple[int, int], str]] = {}


def _installed(name: str) -> str:
    """La versión instalada de ``name`` («» si no está), recordada un minuto: *Información* pregunta por todas en cada
    visita y cada una lee los metadatos del disco (~4 ms)."""
    now = time.monotonic()
    seen = _installed_seen.get(name)
    if seen is not None and now - seen[0] < INSTALLED_CACHE_SECONDS:
        return seen[1]
    value = str(_safe(lambda: metadata.version(name)))
    _installed_seen[name] = (now, value)
    return value


def _digest(path: Path) -> str:
    """El SHA-256 de un fichero, recalculado solo si cambió su fecha o su tamaño (los de static/vendor ocupan megas:
    leerlos en cada visita a *Información* costaba ~50 ms)."""
    st = path.stat()
    key = (st.st_mtime_ns, st.st_size)
    known = _digests.get(str(path))
    if known is not None and known[0] == key:
        return known[1]
    import hashlib  # noqa: PLC0415
    value = hashlib.sha256(path.read_bytes()).hexdigest()
    _digests[str(path)] = (key, value)
    return value


def components() -> dict:
    """Las bibliotecas que declara StorageWeb (pyproject) con lo instalado al lado: ``required`` (necesarias en este
    sistema: ``ok`` o ``missing``) y ``optional`` (los extras, cada uno con lo que activa; los tipos de ubicación
    los nombra su propio esquema). Sin metadatos (código sin instalar), ``found`` es False."""
    requires = _safe(lambda: metadata.requires(DISTRIBUTION), default=None)
    # Los metadatos instalados son de otra versión que el código (``pip install -e .`` de hace tiempo, o un paquete
    # a medias): la lista de abajo es la de entonces, y lo que se añadió después no sale como «falta»
    dist_version = _installed(DISTRIBUTION)
    stale = bool(dist_version) and dist_version != __version__
    if not requires:
        return {"found": False, "required": [], "optional": [], "tools": [], "missing": 0,
                "dist_version": dist_version, "stale": stale}
    required, optional, tools = [], [], []
    for line in requires:
        match = REQUIREMENT_RE.match(line)
        if not match:
            continue
        name, spec, marker = match.group(1), match.group(2).strip(), match.group(3) or ""
        extra, applies = _marker(marker)
        if not applies:
            continue
        if extra in _TOOL_EXTRAS:            # no son del servidor: solo su nombre (el origen en Vulnerabilidades)
            tools.append(name)
            continue
        have = _installed(name)
        row = {"name": name, "spec": spec, "installed": have, "state": "ok" if have else "missing",
               "ecosystem": "PyPI", "kind": ECOSYSTEM_KINDS["PyPI"]}
        if extra:
            schema = location_types.get(extra)
            row.update(extra=extra, feature=str(schema.label if schema else EXTRA_FEATURES.get(extra, extra)))
            optional.append(row)
        else:
            required.append(row)
    required.sort(key=lambda r: (r["state"] == "ok", r["name"].lower()))
    optional.sort(key=lambda r: (r["extra"], r["name"].lower()))
    return {"found": True, "required": required, "optional": optional, "tools": tools,
            "missing": sum(1 for r in required if r["state"] == "missing"), "dist_version": dist_version,
            "stale": stale}


def vendored_versions(vendor_dir: Path) -> dict[str, str]:
    """La versión de cada biblioteca copiada en ``static/vendor`` (``vendor.json``), sin comprobar sus ficheros (eso
    es :func:`vendored`): para decirla en una página. Sin el manifiesto, ``{}``."""
    import json  # noqa: PLC0415
    data = _safe(lambda: json.loads((vendor_dir / "vendor.json").read_text(encoding="utf-8")), default={})
    return {name: str(lib.get("version") or "") for name, lib in (data or {}).items() if isinstance(lib, dict)}


def vendored(vendor_dir: Path) -> list[dict]:
    """Las bibliotecas de JavaScript copiadas en ``static/vendor`` (``vendor.json``, lo escribe ``tools/vendor.py``):
    nombre, paquete, versión, el ajuste que las usa y ``state``: ``ok``, ``modified`` (algún fichero no es el
    copiado: alguien lo cambió a mano) o ``missing`` (falta alguno). Sin el manifiesto, ``[]``."""
    import json  # noqa: PLC0415
    data = _safe(lambda: json.loads((vendor_dir / "vendor.json").read_text(encoding="utf-8")), default={})
    out = []
    for name, lib in sorted((data or {}).items()):
        state = "ok"
        for rel, digest in (lib.get("files") or {}).items():
            path = vendor_dir / rel
            if not path.is_file():
                state = "missing"
                break
            if _safe(lambda p=path: _digest(p)) != digest:
                state = "modified"
        package = str(lib.get("package") or name)
        out.append({"name": name, "package": package, "advisories": str(lib.get("advisories") or package),
                    "ecosystem": "npm", "kind": ECOSYSTEM_KINDS["npm"],
                    "version": str(lib.get("version") or ""), "field": str(lib.get("field") or ""),
                    "state": state})
    return out


# Un nombre de paquete como los compara PEP 503 (storageweb/versions: también lo usan los proveedores)
canonical = versions.canonical


def installed_packages() -> list[dict]:
    """Todo lo instalado en el entorno de Python (``{name, version}``), una vez cada uno: lo que se ejecuta en este
    servidor, también lo que nadie pidió a mano (las dependencias de las dependencias), que también puede tener
    avisos. El primero de cada nombre gana: es el que se importa."""
    out, seen = [], set()
    for dist in _safe(lambda: list(metadata.distributions()), default=[]):
        try:
            name, version = str((dist.metadata or {}).get("Name") or ""), str(dist.version or "")
        except Exception:  # noqa: BLE001 (un .dist-info a medias es una fila menos, nunca una página que falla)
            continue
        key = canonical(name)
        if key and version and key not in seen:
            seen.add(key)
            out.append({"name": name, "version": version})
    return sorted(out, key=lambda r: canonical(r["name"]))


def importable(module: str) -> bool:
    """Si un módulo se puede importar, sin importarlo (``find_spec``: importar para saberlo cuesta la importación)."""
    try:
        return find_spec(module) is not None
    except (ImportError, ValueError):
        return False


# --------------------------------------------------------------------------- el informe

def as_text(data: dict) -> str:
    """El informe en texto, para pegarlo en una incidencia: una sección por bloque, ``clave: valor``."""
    lines = [f"StorageWeb {data['system']['version']} — {data['generated']}", ""]
    for section, value in data.items():
        if section == "generated":
            continue
        lines.append(f"[{section}]")
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(item, list) and item and isinstance(item[0], dict):
                    lines.append(f"{key}:")
                    lines += [f"  - {_row(r)}" for r in item]
                else:
                    lines.append(f"{key}: {item}")
        elif isinstance(value, list):
            lines += [f"- {_row(r)}" for r in value]
        lines.append("")
    return "\n".join(lines)


def _row(row) -> str:
    return ", ".join(f"{k}={v}" for k, v in row.items()) if isinstance(row, dict) else str(row)


VENDOR_DIR = Path(__file__).resolve().parent.parent / "web" / "static" / "vendor"   # la carpeta static de la web


@functools.cache
def _installed_state() -> tuple[int, bool, int]:
    """Lo instalado no cambia sin reiniciar: (bibliotecas necesarias que faltan, metadatos de otra versión, bibliotecas
    de JavaScript que faltan o se cambiaron a mano), una vez por proceso."""
    comp = components()
    return comp["missing"], bool(comp["stale"]), sum(1 for lib in vendored(VENDOR_DIR) if lib["state"] != "ok")


@alerts.source("system_info", order=86)
def _alerts(ctx: alerts.Context) -> list[dict]:
    """Lo que pone en rojo o naranja una pestaña de *Sistema → Información*: componentes que faltan (aviso) o de otra
    versión (informativo con punto), el esquema de la base de datos atrasado, la base de datos en un disco de red y las
    carpetas de datos que fallan (avisos). Los problemas de red tienen los suyos (``network``), que marcan también esta
    página."""
    out = []
    missing, stale, js_bad = _installed_state()
    if missing or js_bad:
        out.append(alerts.alert("warn", "components_missing",
                                ngettext("%(num)s component is missing", "%(num)s components are missing",
                                         missing + js_bad),
                                _("Install StorageWeb again with its dependencies."), "about", _("See which")))
    elif stale:
        out.append(alerts.alert("info", "components_stale", _("The installed metadata are of another version"),
                                _("Install StorageWeb again so the list of components is the right one."), "about",
                                _("See it"), mark=True))
    if ctx.cfg.get("database"):
        try:
            with ctx.database() as conn:
                have, want = int(schema_version(conn)), int(available_migrations()[-1][0])
        except (DatabaseError, IndexError):
            have = want = 0
        if have < want:
            out.append(alerts.alert("warn", "schema_behind", _("The database schema is behind"),
                                    _("Schema %(have)s, expects %(want)s.", have=have, want=want), "about",
                                    _("See it")))
        kind = network_disk(ctx.cfg["database"])
        if kind:
            out.append(alerts.alert("warn", "database_on_network", _("The database is on a network disk"),
                                    _("It can be damaged there (%(kind)s). Move it to a disk of this server.",
                                      kind=kind), "about", _("See it")))
    if ctx.boot and ctx.boot.get("data_dir") and "home_template" in (ctx.cfg.get("storage") or {}):
        bad = [r["key"] for r in data_folders(ctx.boot, ctx.cfg) if folder_bad(r)]
        if bad:
            out.append(alerts.alert("warn", "data_folders", ngettext("%(num)s folder of StorageWeb has problems",
                                                                     "%(num)s folders of StorageWeb have problems",
                                                                     len(bad)),
                                    ", ".join(bad), "about", _("See them")))
    return out
