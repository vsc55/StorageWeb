"""Dependencias fijadas: requirements/*.txt con la versión exacta de cada paquete y el hash SHA-256 de cada archivo
publicado de esa versión. Se instalan con ``pip --require-hashes``: ninguna instalación (el .venv, el CI, la imagen
Docker) toma una versión distinta de la probada ni un archivo distinto del que se fijó (ataques a la cadena de
suministro: una versión nueva maliciosa, un archivo cambiado o añadido después, un mirror manipulado).

``pyproject.toml`` sigue declarando rangos (quien instala el paquete con pip, deb o rpm los necesita); estos archivos
fijan, dentro de esos rangos, lo que se usa aquí:

- ``requirements/dev.txt``: todo (la aplicación, sus extras, ``dev``, ``docs`` y lo que construye el paquete). El .venv
  y el CI.
- ``requirements/app.txt``: la aplicación con los extras de la imagen Docker (``DOCKER_EXTRAS``).
- ``requirements/build.txt``: lo que construye el wheel (``[build-system] requires``).

Cubren Windows y Linux con las versiones de Python de ``PYTHONS``: un paquete que solo se usa en uno lleva su marcador
(``; sys_platform == "linux"``).

Uso (con el Python del .venv; las tareas de VS Code lo hacen):

    python tools/deps.py outdated     # qué tiene versión nueva y desde cuándo (no cambia nada)
    python tools/deps.py review       # lista lo nuevo, preguntas cuáles y fija solo esas (y sync)
    python tools/deps.py update       # lo último que permiten los rangos de pyproject.toml: rehace los .txt y sync
    python tools/deps.py lock         # rehace los .txt sin cambiar lo fijado (tras añadir una dependencia)
    python tools/deps.py sync         # deja este entorno exactamente como requirements/dev.txt
    python tools/deps.py check        # los .txt cubren pyproject.toml y todo lleva hash (sin red)

``update`` y ``outdated`` preguntan a PyPI (solo nombres y versiones de paquetes públicos). ``update`` no acepta
versiones publicadas hace menos de ``--min-days`` días (7 de serie, el mismo plazo que ``tools/vendor.py`` y la página
Vulnerabilidades): una versión maliciosa suele detectarse y retirarse en los primeros días. ``review`` enseña la
última aunque sea más reciente (marcada) y, entonces, recomienda la más nueva que ya cumple el plazo: es la que se
fija al elegirla, salvo que se pida la última con ``+`` (``3+``).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from pathlib import Path

# packaging, el que trae pip: sin instalar nada
from pip._vendor.packaging.markers import Marker, default_environment
from pip._vendor.packaging.requirements import Requirement
from pip._vendor.packaging.utils import canonicalize_name
from pip._vendor.packaging.version import Version

ROOT = Path(__file__).resolve().parent.parent
REQ_DIR = ROOT / "requirements"
PYPROJECT = ROOT / "pyproject.toml"
# Los extras de pyproject.toml que lleva la imagen Docker (Dockerfile: se instala requirements/app.txt)
DOCKER_EXTRAS = ("s3", "smb", "sftp", "azure", "thumbnails", "search", "saml", "ldap", "msal", "postgresql", "mysql")
# Dónde tienen que valer: Windows (desarrollo, CI) y Linux (CI, Docker), con las versiones de Python que se
# usan: la 3.15 en todo lo que elige el proyecto (.venv, CI, imagen Docker y Release)
PLATFORMS = (("win32", "nt", "Windows", "AMD64"), ("linux", "posix", "Linux", "x86_64"))
PYTHONS = ("3.15",)
PYPI = "https://pypi.org/pypi"
USER_AGENT = "storageweb-deps (+https://github.com/vsc55/StorageWeb)"
NEVER_REMOVED = {"pip", "storageweb"}            # lo que sync nunca quita del entorno

# Para qué usa StorageWeb cada dependencia directa de pyproject.toml (docs/referencia/dependencias.md, generada por
# tools/gen_docs.py): (para qué, qué pasa sin ella o "" si no es opcional). Una dependencia nueva en pyproject.toml
# tiene que tener aquí su línea: lo exige `check` (y tests/unit/test_deps.py)
PURPOSE = {
    "flask": ("El servidor web: rutas, plantillas (Jinja2), sesiones firmadas y respuestas.", ""),
    "werkzeug": ("La base HTTP de Flask. StorageWeb usa además sus utilidades: rangos de descarga, el hash de las "
                 "contraseñas de las cuentas locales y de los enlaces, y las cabeceras de un proxy.", ""),
    "waitress": ("El servidor HTTP de producción (también el del servicio de Windows).", ""),
    "babel": ("Los idiomas: traducciones (gettext) y fechas y números en el formato de cada idioma.", ""),
    "cryptography": ("Cifrar los secretos guardados (AES-256-GCM) y verificar firmas: las passkeys (WebAuthn) y los "
                     "tokens de Microsoft de *Entrar con la cuenta de Windows* (RS256).", ""),
    "tzdata": ("La base de datos de zonas horarias (IANA) para la hora de StorageWeb y las tareas programadas a una "
               "hora: Windows y las imágenes *slim* no la traen.", ""),
    "msal": ("Inicio de sesión con Microsoft Entra ID con la biblioteca de Microsoft (un Entra ID con "
             "`sso_library` = `msal`). La implementación de serie (`oauth2`) no la necesita.",
             "Un Entra ID con `msal` sale como no disponible; con `oauth2` funciona igual."),
    "python-pam": ("Inicio de sesión con las cuentas del servidor (PAM). Solo en Linux.",
                   "El método *Sistema (PAM)* sale como no disponible."),
    "boto3": ("Ubicaciones de tipo S3 (Amazon S3, MinIO, Wasabi, Backblaze B2…).",
              "Las ubicaciones S3 dicen que falta la biblioteca; lo demás funciona igual."),
    "smbprotocol": ("Ubicaciones de tipo SMB (carpetas compartidas de Windows o Samba).",
                    "Las ubicaciones SMB dicen que falta la biblioteca; lo demás funciona igual."),
    "paramiko": ("Ubicaciones de tipo SFTP.", "Las ubicaciones SFTP dicen que falta la biblioteca; lo demás funciona "
                 "igual."),
    "azure-storage-blob": ("Ubicaciones de tipo Azure Blob Storage.",
                           "Las ubicaciones de Azure dicen que falta la biblioteca; lo demás funciona igual."),
    "pillow": ("Las miniaturas de las imágenes en el explorador de archivos (y los tests que las prueban).",
               "No hay miniaturas: se ve el icono del tipo de archivo."),
    "pypdf": ("Leer el texto de los PDF para buscar dentro de ellos en la página Buscar (y los tests que lo prueban).",
              "Los PDF se buscan solo por el nombre, el tamaño y la fecha."),
    "signxml": ("Comprobar la firma XML (XML-DSig) de las respuestas de los proveedores SAML 2.0 (AD FS…) al entrar. "
                "Usa lxml.", "Los proveedores SAML salen como no disponibles; los OAuth2 / OIDC funcionan igual."),
    "lxml": ("Leer el XML de los proveedores SAML 2.0 (sus metadatos y sus respuestas, cuya firma comprueba signxml).",
             "Los proveedores SAML salen como no disponibles; los OAuth2 / OIDC funcionan igual."),
    "ldap3": ("Entrar con un directorio LDAP o Active Directory: enlazar con la cuenta de servicio y la de la persona, "
              "buscarla y leer sus grupos (LDAPS o StartTLS), importar personas y grupos y la revisión periódica. Usa "
              "pyasn1.", "Los directorios LDAP salen como no disponibles; lo demás funciona igual."),
    "pytest": ("Los tests.", ""),
    "psycopg": ("Guardar los datos en un servidor PostgreSQL en lugar de SQLite (y las pruebas con él).",
                "Con `database` en un servidor, StorageWeb no arranca y dice qué falta; con SQLite no se usa."),
    "pymysql": ("Guardar los datos en un servidor MySQL o MariaDB en lugar de SQLite (y las pruebas con ellos).",
                "Con `database` en un servidor, StorageWeb no arranca y dice qué falta; con SQLite no se usa."),
    "ruff": ("Revisar el código (`ruff check`): imports y variables sin usar, nombres que no existen y errores comunes. "
             "No le da formato.", ""),
    "pyyaml": ("Leer la especificación OpenAPI (tools/gen_docs.py y los tests) y la configuración de MkDocs.", ""),
    "mkdocs": ("Construir esta documentación.", ""),
    "mkdocs-material": ("El tema de esta documentación.", ""),
    "setuptools": ("Construir el paquete (el wheel) y la instalación editable del entorno de desarrollo.", ""),
}


# --------------------------------------------------------------------------- pyproject.toml

def project() -> dict:
    """``{"app": [...], "extras": {nombre: [...]}, "build": [...]}`` (cadenas de requisito, con sus marcadores)."""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return {"app": list(data["project"]["dependencies"]),
            "extras": {k: list(v) for k, v in data["project"].get("optional-dependencies", {}).items()},
            "build": list(data["build-system"]["requires"])}


def targets(proj: dict) -> dict[str, list[str]]:
    """Las raíces de cada archivo de requirements/."""
    extras = proj["extras"]
    every = [r for name in extras for r in extras[name]]
    docker = [r for name in DOCKER_EXTRAS for r in extras[name]]
    return {"dev": proj["app"] + every + proj["build"], "app": proj["app"] + docker, "build": proj["build"]}


# --------------------------------------------------------------------------- resolver (con pip)

def environments() -> list[dict]:
    """Los entornos de marcadores (PEP 508) en los que tienen que valer los archivos."""
    base = default_environment()
    out = []
    for sys_platform, os_name, system, machine in PLATFORMS:
        for py in PYTHONS:
            out.append({**base, "sys_platform": sys_platform, "os_name": os_name, "platform_system": system,
                        "platform_machine": machine, "python_version": py, "python_full_version": py + ".0",
                        "implementation_name": "cpython", "platform_python_implementation": "CPython"})
    return out


def env_key(env: dict) -> tuple[str, str]:
    return env["sys_platform"], env["python_version"]


def pip_resolve(reqs: list[str], pins: dict[str, str], min_days: int) -> dict[str, dict]:
    """Lo que pip instalaría aquí para ``reqs`` (sin marcadores: también lo de otros sistemas), respetando ``pins``:
    ``{nombre: {"version", "requires": [...]}}``. No instala nada (``--dry-run``)."""
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        constraints = Path(tmp) / "pins.txt"
        constraints.write_text("".join(f"{n}=={v}\n" for n, v in sorted(pins.items())), encoding="utf-8")
        # Solo versiones con wheel (sync instala con --only-binary=:all:)
        args = [sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed", "--quiet",
                "--disable-pip-version-check", "--only-binary=:all:", "--report", str(report), "-c", str(constraints)]
        if min_days:
            # Solo versiones publicadas hace al menos min_days días (pip ≥ 25.1)
            cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=min_days)
            args += ["--uploaded-prior-to", cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")]
        args += [str(Requirement(r)).split(";")[0].strip() for r in reqs]
        done = subprocess.run(args, capture_output=True, text=True)
        if done.returncode != 0:
            raise SystemExit(f"pip no pudo resolver las dependencias:\n{done.stderr.strip()}")
        data = json.loads(report.read_text(encoding="utf-8"))
    found = {}
    for item in data["install"]:
        meta = item["metadata"]
        found[canonicalize_name(meta["name"])] = {"version": meta["version"],
                                                  "requires": list(meta.get("requires_dist") or [])}
    return found


def needs(req: Requirement, env: dict, extras: set[str]) -> bool:
    """Si ``req`` hace falta en ``env`` para quien pide los extras ``extras`` (``""`` = sin extra)."""
    if req.marker is None:
        return True
    return any(req.marker.evaluate({**env, "extra": e}) for e in (extras | {""}))


def closure(roots: list[str], found: dict[str, dict], env: dict) -> tuple[set[str], set[str]]:
    """Los paquetes que hacen falta en ``env`` partiendo de ``roots`` (y los que faltan en ``found``)."""
    wanted: dict[str, set[str]] = {}
    missing: set[str] = set()
    stack: list[tuple[Requirement, set[str]]] = [(Requirement(r), set()) for r in roots]
    while stack:
        req, parent_extras = stack.pop()
        if not needs(req, env, parent_extras):
            continue
        name = canonicalize_name(req.name)
        extras = set(req.extras)
        if name in wanted and extras <= wanted[name]:
            continue
        wanted[name] = wanted.get(name, set()) | extras
        if name not in found:
            missing.add(name)
            continue
        for dep in found[name]["requires"]:
            stack.append((Requirement(dep), wanted[name]))
    return set(wanted), missing


def marker_for(envs: set[tuple[str, str]], every: set[tuple[str, str]]) -> str:
    """El marcador de un paquete que solo hace falta en ``envs`` (``""`` si en todos)."""
    if envs == every:
        return ""
    platforms = sorted({p for p, _ in every})
    pythons = sorted({v for _, v in every})
    on = [p for p in platforms if all((p, v) in envs for v in pythons)]
    if {(p, v) for p in on for v in pythons} == envs:
        return " or ".join(f'sys_platform == "{p}"' for p in on)
    # Depende también de la versión de Python
    return " or ".join(f'(sys_platform == "{p}" and python_version == "{v}")' for p, v in sorted(envs))


def resolve_all(proj: dict, min_days: int, keep: dict[str, str] | None = None) -> tuple[dict, dict]:
    """Una versión por paquete para todos los archivos y entornos: ``(found, por_archivo)`` con
    ``por_archivo[nombre_archivo][paquete] = marcador``."""
    roots = targets(proj)
    all_roots = roots["dev"]
    pins = dict(keep or {})
    found = pip_resolve(all_roots, pins, min_days)
    for _ in range(6):                    # lo que solo usan otros sistemas, hasta que no falte nada
        missing: set[str] = set()
        for env in environments():
            _wanted, miss = closure(all_roots, found, env)
            missing |= miss
        if not missing:
            break
        pins = {n: d["version"] for n, d in found.items()}
        found.update(pip_resolve(all_roots + sorted(missing), pins, min_days))
    else:
        raise SystemExit(f"Faltan dependencias sin resolver: {', '.join(sorted(missing))}")
    every = {env_key(e) for e in environments()}
    files = {}
    for target, reqs in roots.items():
        where: dict[str, set[tuple[str, str]]] = {}
        for env in environments():
            wanted, _miss = closure(reqs, found, env)
            for name in wanted:
                where.setdefault(name, set()).add(env_key(env))
        files[target] = {name: marker_for(envs, every) for name, envs in where.items()}
    return found, files


# --------------------------------------------------------------------------- PyPI

def pypi(path: str) -> dict:
    req = urllib.request.Request(f"{PYPI}/{path}/json", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:  # PyPI, https fijo
        return json.load(resp)


def hashes_of(name: str, version: str) -> list[str]:
    """Los SHA-256 de todos los archivos publicados de esa versión (wheels de cada sistema y el código fuente)."""
    files = pypi(f"{name}/{version}")["urls"]
    found = sorted({f["digests"]["sha256"] for f in files if not f.get("yanked")})
    if not found:
        raise SystemExit(f"PyPI no tiene archivos de {name} {version}")
    return found


# --------------------------------------------------------------------------- los archivos

HEADER = """\
# Dependencias fijadas de StorageWeb ({what}). NO editar a mano: python tools/deps.py update
# (tarea de VS Code «StorageWeb: actualizar dependencias»). Versión exacta y hashes de cada archivo publicado:
# se instala con pip --require-hashes. Los rangos que se aceptan están en pyproject.toml.
"""
WHAT = {"dev": "desarrollo y CI: todo", "app": "la aplicación y los extras de la imagen Docker",
        "build": "construir el paquete"}


def via(name: str, packages: dict, found: dict, roots: list[str]) -> list[str]:
    """Quién pide ``name`` entre ``packages``: otros paquetes (solo lo que se aplica: no lo de un extra suyo que
    nadie pide) y, si es directa, «pyproject.toml»."""
    asked: dict[str, set[str]] = {}               # los extras que pide pyproject.toml de cada una: psycopg[binary]
    for root in map(Requirement, roots):
        asked.setdefault(canonicalize_name(root.name), set()).update(root.extras)
    who = sorted(other for other in packages
                 if other != name and any(canonicalize_name(r.name) == name
                                          and any(needs(r, env, asked.get(other, set())) for env in environments())
                                          for r in map(Requirement, found[other]["requires"])))
    if any(canonicalize_name(Requirement(r).name) == name for r in roots):
        who.insert(0, "pyproject.toml")
    return who


def write(files: dict, found: dict) -> None:
    REQ_DIR.mkdir(exist_ok=True)
    cache: dict[str, list[str]] = {}
    roots = targets(project())
    for target, packages in files.items():
        lines = [HEADER.format(what=WHAT[target])]
        for name in sorted(packages):
            version = found[name]["version"]
            if name not in cache:
                cache[name] = hashes_of(name, version)
            marker = packages[name]
            spec = f"{name}=={version}" + (f" ; {marker}" if marker else "")
            lines.append(spec + " \\\n" + " \\\n".join(f"    --hash=sha256:{h}" for h in cache[name]) + "\n")
            lines.append("    # via " + ", ".join(via(name, packages, found, roots[target])) + "\n")
        (REQ_DIR / f"{target}.txt").write_text("".join(lines), encoding="utf-8", newline="\n")
        print(f"requirements/{target}.txt: {len(packages)} paquete{'' if len(packages) == 1 else 's'}")
    regenerate_docs()


def regenerate_docs() -> None:
    """La referencia de las dependencias (docs/referencia/dependencias.md) dice las versiones: se rehace."""
    subprocess.run([sys.executable, str(ROOT / "tools" / "gen_docs.py")], check=False)


def vias(target: str) -> dict[str, list[str]]:
    """``{paquete: [quién lo pide]}`` de las líneas «# via …» de requirements/<target>.txt."""
    out, current = {}, None
    for line in (REQ_DIR / f"{target}.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith((" ", "#")):
            current = canonicalize_name(Requirement(line.split(" \\")[0].strip()).name)
        elif line.strip().startswith("# via ") and current:
            out[current] = [w.strip() for w in line.strip()[len("# via "):].split(",") if w.strip()]
    return out


def read(target: str) -> dict[str, tuple[str, str, int]]:
    """``{paquete: (versión, marcador, número de hashes)}`` de requirements/<target>.txt."""
    text = (REQ_DIR / f"{target}.txt").read_text(encoding="utf-8").replace("\\\n", " ")
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        spec, _, rest = line.partition("--hash=")
        hashes = line.count("--hash=sha256:")
        req = Requirement(spec.strip())
        version = next(iter(req.specifier)).version
        out[canonicalize_name(req.name)] = (version, str(req.marker) if req.marker else "", hashes)
    return out


# --------------------------------------------------------------------------- órdenes

def cmd_check(_args) -> int:
    """Sin red: cada requisito de pyproject.toml está fijado (con su versión dentro del rango) en su archivo, y
    todo lleva hash."""
    proj = project()
    problems = []
    for target, reqs in targets(proj).items():
        path = REQ_DIR / f"{target}.txt"
        if not path.is_file():
            problems.append(f"falta requirements/{target}.txt")
            continue
        pinned = read(target)
        for raw in reqs:
            req = Requirement(raw)
            name = canonicalize_name(req.name)
            if name not in pinned:
                problems.append(f"{target}.txt: falta {req.name}")
            elif not req.specifier.contains(pinned[name][0], prereleases=True):
                problems.append(f"{target}.txt: {req.name}=={pinned[name][0]} fuera del rango «{req.specifier}»")
        problems += [f"{target}.txt: {n} sin hash" for n, (_v, _m, h) in pinned.items() if not h]
    # Toda dependencia directa dice para qué es (la referencia de la documentación)
    for raw in targets(proj)["dev"]:
        name = canonicalize_name(Requirement(raw).name)
        if name not in PURPOSE:
            problems.append(f"{name}: falta su línea en PURPOSE (tools/deps.py): ¿para qué la usa StorageWeb?")
    for p in problems:
        print("ERROR:", p)
    if not problems:
        print("Dependencias fijadas: correctas.")
    return 1 if problems else 0


def installed() -> dict[str, str]:
    out = subprocess.run([sys.executable, "-m", "pip", "list", "--format=json", "--disable-pip-version-check"],
                         capture_output=True, text=True, check=True).stdout
    return {canonicalize_name(p["name"]): p["version"] for p in json.loads(out)}


def cmd_sync(args) -> int:
    """Deja este entorno como requirements/<target>.txt: instala con hashes y quita lo que no está."""
    target = args.target
    path = REQ_DIR / f"{target}.txt"
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
    print(f"Instalando requirements/{target}.txt (versiones y hashes fijos)…", flush=True)
    # Solo wheels: construir un paquete desde su código fuente descargaría sus herramientas sin fijar
    subprocess.run(pip + ["install", "--require-hashes", "--only-binary=:all:", "-r", str(path)], check=True)
    if target == "dev":                    # la propia aplicación, editable, sin tocar sus dependencias
        subprocess.run(pip + ["install", "--no-deps", "--no-build-isolation", "-e", str(ROOT)], check=True)
    env = {**default_environment()}
    wanted = {n for n, (_v, m, _h) in read(target).items() if not m or Marker(m).evaluate(env)}
    extra = sorted(n for n in installed() if n not in wanted and n not in NEVER_REMOVED)
    if extra:
        print("Quitando lo que no está fijado:", ", ".join(extra), flush=True)
        subprocess.run(pip + ["uninstall", "-y", *extra], check=True)
    subprocess.run(pip + ["check"], check=True)
    print("Entorno al día con", path.relative_to(ROOT).as_posix())
    return 0


def cmd_update(args) -> int:
    """Lo último que permiten los rangos de pyproject.toml (con al menos --min-days días): rehace los .txt y, si no
    se pide lo contrario, deja este entorno igual."""
    before = read("dev") if (REQ_DIR / "dev.txt").is_file() else {}
    found, files = resolve_all(project(), args.min_days)
    write(files, found)
    changes = [(n, before[n][0] if n in before else "—", found[n]["version"])
               for n in sorted(files["dev"]) if n not in before or before[n][0] != found[n]["version"]]
    gone = sorted(set(before) - set(files["dev"]))
    for name, old, new in changes:
        print(f"  {name}: {old} → {new}")
    for name in gone:
        print(f"  {name}: quitado")
    if not changes and not gone:
        print("  Sin cambios: todo estaba en lo último permitido.")
    if args.no_sync:
        return 0
    args.target = "dev"
    return cmd_sync(args)


_REQUIRES: dict[tuple[str, str], list[str]] = {}


def requires_of(name: str, version: str) -> list[str]:
    """Lo que pide esa versión de un paquete (sus Requires-Dist, de PyPI)."""
    if (name, version) not in _REQUIRES:
        _REQUIRES[(name, version)] = list(pypi(f"{name}/{version}")["info"].get("requires_dist") or [])
    return _REQUIRES[(name, version)]


def applies(req: Requirement) -> bool:
    """Si un requisito cuenta en alguno de los entornos (sin extras: los de un extra no pedido no limitan)."""
    return req.marker is None or any(req.marker.evaluate({**env, "extra": ""}) for env in environments())


def limits(proj: dict, pinned: dict[str, str], name: str, version: str) -> list[str]:
    """Quién no deja usar ``version`` de ``name`` con lo fijado: el rango de pyproject.toml o un paquete fijado que
    pide otra cosa («botocore 1.44.10 pide python-dateutil<3.0.0,>=2.1»)."""
    found = []
    for raw in targets(proj)["dev"]:
        req = Requirement(raw)
        if canonicalize_name(req.name) == name and not req.specifier.contains(version, prereleases=True):
            found.append(f"pyproject.toml pide {req.name}{req.specifier}")
    for other, other_version in sorted(pinned.items()):
        if other == name:
            continue
        for raw in requires_of(other, other_version):
            req = Requirement(raw)
            if (canonicalize_name(req.name) == name and applies(req)
                    and not req.specifier.contains(version, prereleases=True)):
                found.append(f"{other} {other_version} pide {req.name}{req.specifier}")
    return list(dict.fromkeys(found))     # el mismo requisito en dos extras (signxml en saml y en dev), una vez


def newer(proj: dict, pinned: dict[str, str]) -> list[tuple[str, str, str, int | None, list[str]]]:
    """Lo que tiene en PyPI una versión más nueva que la fijada: ``(paquete, fijada, más nueva, días, límites)``;
    sin límites = se puede usar con lo demás tal cual."""
    rows = []
    for name, version in sorted(pinned.items()):
        newest = pypi(name)["info"]["version"]
        if Version(newest) <= Version(version):
            continue
        rows.append((name, version, newest, released_days(name, newest), limits(proj, pinned, name, newest)))
    return rows


def released_days(name: str, version: str) -> int | None:
    """Cuántos días lleva publicada esa versión en PyPI."""
    uploads = [f["upload_time_iso_8601"] for f in pypi(f"{name}/{version}")["urls"]]
    if not uploads:
        return None
    first = dt.datetime.fromisoformat(min(uploads).replace("Z", "+00:00"))
    return (dt.datetime.now(dt.timezone.utc) - first).days


def chosen(answer: str, rows: list[dict]) -> list[tuple[int, bool]] | None:
    """Los números elegidos (desde 1) con ``True`` si se pide la última aunque sea reciente («3+»): «r» las
    recomendadas, «t» todas, «n» ninguna o «1,3+,5-7»; ``None`` si no se entiende. Sin «+», cada una en su versión
    recomendada si la tiene (la más nueva que cumple el plazo), si no la última."""
    answer = answer.strip().lower()
    count = len(rows)
    if answer in ("r", "recomendadas"):
        return [(i, False) for i, row in enumerate(rows, 1) if row["recommended"]]
    if answer in ("t", "todas", "todos", "a", "all"):
        return [(i, False) for i in range(1, count + 1)]
    if answer in ("", "n", "ninguna", "ninguno", "none"):
        return []
    picked: dict[int, bool] = {}
    for part in answer.replace(" ", "").split(","):
        if m := re.fullmatch(r"(\d+)(\+?)", part):
            picked[int(m[1])] = picked.get(int(m[1]), False) or bool(m[2])
        elif m := re.fullmatch(r"(\d+)-(\d+)(\+?)", part):
            a, b = int(m[1]), int(m[2])
            for n in range(min(a, b), max(a, b) + 1):
                picked[n] = picked.get(n, False) or bool(m[3])
        else:
            return None
    return sorted(picked.items()) if picked and all(1 <= n <= count for n in picked) else None


def target_of(row: dict, newest: bool) -> str:
    """La versión que se fija para una fila elegida: la recomendada (``mature``) salvo que se pida la última."""
    return row["new"] if newest or not row.get("mature") else row["mature"]


def ask(prompt: str, default: str = "") -> str:
    try:
        return input(prompt)
    except EOFError:
        return default


def python_rows(proj: dict, current: dict[str, str], min_days: int) -> tuple[list[dict], list[str], dict]:
    """Lo de Python que se puede actualizar: la versión más nueva compatible con todo lo demás (``new``, sin plazo) y,
    si lleva menos de ``min_days`` días publicada, la que se recomienda (``mature``: la de lo que se resuelve con ese
    plazo, si es más nueva que la fijada); y lo que tiene una versión aún más nueva que no se puede usar, con el
    motivo; y ``{paquete: versión}`` de cada fila según lo recomendado (la que se fijaría sin «+»)."""
    direct = {canonicalize_name(Requirement(r).name) for r in targets(proj)["dev"]}
    newest, _files = resolve_all(proj, 0)
    rows = []
    for name in sorted(current):
        new = newest.get(name, {}).get("version")
        if new and Version(new) > Version(current[name]):
            days = released_days(name, new)
            rows.append({"kind": "python", "name": name, "current": current[name], "new": new, "days": days,
                         "recommended": days is not None and days >= min_days,
                         "note": "directa" if name in direct else "dependencia de otro paquete"})
    if min_days and rows:
        # Lo recomendado tiene que poder fijarse junto: la versión de cada uno sale de lo que se resuelve con el plazo
        # (todo a la vez), no de sus días por separado. python-dateutil 4.0.0 era antigua, pero solo cabía con una
        # botocore de ayer: recomendarla paraba «r» entero («No se puede fijar eso con lo demás»)
        settled, _files = resolve_all(proj, min_days)
        pins = {n: v["version"] for n, v in settled.items()}
        for row in rows:
            ok = settled.get(row["name"], {}).get("version")
            if ok == row["new"]:
                continue
            if ok and Version(row["current"]) < Version(ok) < Version(row["new"]):
                row.update(mature=ok, mature_days=released_days(row["name"], ok), recommended=True)
            elif row["recommended"]:
                # Lleva sus días, pero con lo demás en lo recomendado no cabe: quién lo impide
                row.update(recommended=False, held="; ".join(limits(proj, pins, row["name"], row["new"]))
                           or "la impide otra versión recomendada")
    proposed = {r["name"]: r["new"] for r in rows}
    blocked = [f"{name} {cur} → {last}: " + ("; ".join(why) or "la impide otra versión fijada")
               for name, cur, last, _days, why in newer(proj, current) if proposed.get(name) != last]
    return rows, blocked, {r["name"]: target_of(r, False) for r in rows}


def js_rows(min_days: int) -> list[dict]:
    """Las bibliotecas JavaScript copiadas (tools/vendor.py) con versión nueva o avisos de seguridad; si la última
    lleva menos de ``min_days`` días, ``mature`` es la más nueva que ya los lleva."""
    import vendor  # tools/vendor.py, junto a este
    rows = []
    for item in vendor.available(min_days=min_days):
        warn = "; ".join(f"aviso de seguridad ({a['severity']}) en la {item['current']}: {a['title']}"
                         for a in item["advisories"])
        if not item["latest"]:
            if warn:
                print(f"  ⚠ {item['name']} {item['current']}: {warn} (sin versión nueva todavía)")
            continue
        days = item["days"]
        row = {"kind": "js", "name": item["name"], "current": item["current"], "new": item["latest"],
               "days": days, "recommended": bool(warn) or (days is not None and days >= min_days),
               "note": warn or "biblioteca JavaScript (static/vendor/)", "item": item}
        if item.get("mature"):
            row.update(mature=item["mature"]["version"], mature_days=item["mature"]["days"], recommended=True)
        rows.append(row)
    return rows


def _age(days: int | None) -> str:
    return "sin fecha" if days is None else ("hoy" if days == 0 else f"hace {days} día" + ("s" if days != 1 else ""))


def cmd_review(args) -> int:
    """Lo que tiene versión nueva, en Python (requirements/*.txt) y en las bibliotecas JavaScript copiadas
    (tools/vendor.py): una lista numerada con los días que lleva publicada cada versión (las de menos de --min-days
    se marcan, pero se pueden elegir) y, aparte, lo que no se puede usar y por qué. Se elige qué actualizar y se
    actualiza solo eso: los .txt con sus hashes y el .venv, o la biblioteca con sus huellas. Lo demás no cambia."""
    proj = project()
    current = {n: v for n, (v, _m, _h) in read("dev").items()}
    print("Buscando versiones nuevas (PyPI y el registro de npm)…", flush=True)
    args.min_days = max(0, args.min_days)
    py_rows, blocked, _targets = python_rows(proj, current, args.min_days)
    rows = py_rows + js_rows(args.min_days)
    if blocked:
        print("\nCon una versión más nueva que no se puede usar (no se puede elegir):")
        for line in blocked:
            print("  " + line)
    if not rows:
        print("\nTodo está en lo último que se puede usar. No se cambia nada.")
        return 0
    width = max(len(r["name"]) for r in rows)
    section = None
    for i, row in enumerate(rows, 1):
        if row["kind"] != section:
            section = row["kind"]
            print("\nPython (requirements/*.txt):" if section == "python"
                  else "\nJavaScript (static/vendor/, tools/vendor.py):")
        recent = row["days"] is None or row["days"] < args.min_days
        if row.get("mature"):
            print(f"  {i:>3}. {row['name']:<{width}}  {row['current']} → {row['mature']}  "
                  f"({_age(row['mature_days'])}; {row['note']})")
            print(f"       {'':<{width}}  la última, {row['new']}, es de {_age(row['days'])}: "
                  f"⚠ reciente (menos de {args.min_days} días; «{i}+» para elegirla)")
        else:
            flag = f"  ⚠ reciente (menos de {args.min_days} días)" if recent and args.min_days else ""
            print(f"  {i:>3}. {row['name']:<{width}}  {row['current']} → {row['new']}  "
                  f"({_age(row['days'])}; {row['note']}){flag}")
            if row.get("held"):
                print(f"       {'':<{width}}  ⚠ no entra en «r»: con lo recomendado no cabe ({row['held']}); "
                      f"«{i}» la fija con lo que pida")
    answer = args.only
    while answer is None:
        raw = ask(f"\n¿Cuáles actualizar? r = las recomendadas (publicadas hace {args.min_days} días o más), "
                  "t = todas, n = ninguna, o números (p. ej. 1,3,5-7; «3+» = la última aunque sea reciente): ", "n")
        if chosen(raw, rows) is None:
            print("No lo entiendo: escribe r, t, n o números de la lista separados por comas.")
            continue
        answer = raw
    picked = chosen(answer, rows)
    if picked is None:
        raise SystemExit(f"--only: no se entiende «{answer}»")
    if not picked:
        print("No se cambia nada.")
        return 0
    py_rows_of = {r["name"]: r for r in rows if r["kind"] == "python"}
    wanted = {n: target_of(r, False) for n, r in py_rows_of.items()}       # lo que se fijaría a cada una
    py_names: set[str] = set()
    js_picks = []
    for i, last in picked:
        row = rows[i - 1]
        if row["kind"] == "python":
            py_names.add(row["name"])
            wanted[row["name"]] = target_of(row, last)
        else:
            js_picks.append((row, last))
    changed_python = False
    if py_names:
        changed_python = update_python(proj, current, wanted, py_names, rows, interactive=args.only is None)
    if js_picks:                     # lo de JavaScript no depende de lo de Python: se hace aunque eso no se pudiera
        import vendor
        print("\nBibliotecas JavaScript:")
        for row, last in js_picks:
            item = row["item"]
            use = item if last or not item.get("mature") else item["mature"]
            version = item["latest"] if use is item else use["version"]
            for line in vendor.update(item["name"], version, use["tarball"], use["integrity"]):
                print("  " + line)
        regenerate_docs()            # la referencia de las dependencias también dice sus versiones
    if changed_python is None and not js_picks:
        return 1
    print("\nRevisa el CHANGELOG de lo actualizado, pasa los tests y haz commit de requirements/, "
          "static/vendor/ y tools/vendor.py.")
    if not changed_python or args.no_sync:
        return 1 if changed_python is None else 0
    args.target = "dev"
    return cmd_sync(args)


def companions(current: dict[str, str], wanted: dict[str, str], names: set[str]) -> set[str]:
    """Lo que hay que actualizar también para fijar ``names`` en su versión elegida (``wanted``, la de cada fila): lo que esas versiones piden y lo
    fijado no cumple, y lo fijado que pide la versión vieja de alguna (p. ej. boto3 exige su botocore); en cadena."""
    extra: set[str] = set()
    frontier = set(names)
    while frontier:
        found: set[str] = set()
        for name in frontier:
            for raw in requires_of(name, wanted[name]):
                req = Requirement(raw)
                dep = canonicalize_name(req.name)
                if (dep in current and dep not in names | extra and applies(req)
                        and not req.specifier.contains(current[dep], prereleases=True)):
                    found.add(dep)
            for other, version in current.items():
                if other in names | extra | found:
                    continue
                for raw in requires_of(other, version):
                    req = Requirement(raw)
                    if (canonicalize_name(req.name) == name and applies(req)
                            and not req.specifier.contains(wanted[name], prereleases=True)):
                        found.add(other)
        found = {n for n in found if n in wanted and wanted[n] != current[n]}
        extra |= found
        frontier = found
    return extra


def update_python(proj: dict, current: dict[str, str], wanted: dict[str, str], names: set[str], rows: list[dict],
                  interactive: bool) -> bool | None:
    """Fija ``names`` en su versión elegida (``wanted``; lo demás, en la que tenía). Si alguna pide cambiar también otras,
    se dice cuáles y (preguntando) se añaden. ``True`` si cambió algo, ``None`` si no se pudo."""
    def attempt(chosen_names: set[str]):
        keep = {n: v for n, v in current.items() if n not in chosen_names}
        keep.update({n: wanted[n] for n in chosen_names})
        return resolve_all(proj, 0, keep)

    try:
        found, files = attempt(names)
    except SystemExit:
        others = companions(current, wanted, names)
        if not others:
            print("\nNo se puede fijar eso con lo demás (no se ha cambiado nada de Python).")
            return None
        numbers = {r["name"]: i for i, r in enumerate(rows, 1)}
        print("\nPara eso hay que actualizar también:")
        for n in sorted(others):
            where = f" (nº {numbers[n]})" if n in numbers else ""
            print(f"  {n}: {current[n]} → {wanted[n]}{where}")
        if not interactive or ask("¿Añadirlos? s/n: ").strip().lower() not in ("s", "si", "sí", "y", "yes"):
            print("No se ha cambiado nada de Python.")
            return None
        try:
            found, files = attempt(names | others)
        except SystemExit as err:
            print("\nNi así se puede (no se ha cambiado nada de Python):\n", err)
            return None
    write(files, found)
    print("\nPython: cambios en las versiones fijadas:")
    for name in sorted(set(current) | set(files["dev"])):
        old, new = current.get(name), found.get(name, {}).get("version") if name in files["dev"] else None
        if old != new:
            print(f"  {name}: {old or '—'} → {new or 'quitado'}")
    return True


def cmd_lock(_args) -> int:
    """Rehace los .txt manteniendo las versiones ya fijadas: solo se resuelve lo nuevo (una dependencia añadida a
    pyproject.toml, otro sistema o versión de Python en PLATFORMS/PYTHONS)."""
    keep = {n: v for n, (v, _m, _h) in read("dev").items()} if (REQ_DIR / "dev.txt").is_file() else {}
    found, files = resolve_all(project(), 0, keep)
    write(files, found)
    return cmd_check(_args)


def cmd_outdated(_args) -> int:
    """Qué tiene versión nueva respecto a requirements/dev.txt, cuántos días lleva publicada y si cabe en el rango
    de pyproject.toml."""
    proj = project()
    pinned = {n: v for n, (v, _m, _h) in read("dev").items()}
    rows = newer(proj, pinned)
    if not rows:
        print("Todo está en su última versión.")
        return 0
    free = [r for r in rows if not r[4]]
    blocked = [r for r in rows if r[4]]
    if free:
        print("Se puede actualizar (con lo demás tal cual; la tarea «revisar y actualizar dependencias» lo hace):")
        for name, version, newest, days, _why in free:
            age = f"hace {days} días" if days is not None else "sin fecha"
            print(f"  {name}: {version} → {newest}, publicada {age}")
    if blocked:
        print("Hay versión más nueva, pero no se puede usar todavía:")
        for name, version, newest, _days, why in blocked:
            print(f"  {name}: {version} → {newest}: " + "; ".join(why))
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):    # la consola de Windows (cp1252) no escribe «→»
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="los .txt cubren pyproject.toml (sin red)").set_defaults(fn=cmd_check)
    sub.add_parser("outdated", help="qué tiene versión nueva").set_defaults(fn=cmd_outdated)
    sub.add_parser("lock", help="rehace los .txt sin cambiar lo fijado").set_defaults(fn=cmd_lock)
    p = sub.add_parser("sync", help="deja este entorno como requirements/<target>.txt")
    p.add_argument("--target", choices=("dev", "app", "build"), default="dev")
    p.set_defaults(fn=cmd_sync)
    p = sub.add_parser("review", help="lista lo nuevo, pregunta cuáles actualizar y fija solo esas")
    p.add_argument("--min-days", type=int, default=7,
                   help="las publicadas hace menos días se marcan y se recomienda la anterior que ya los lleva "
                        "(de serie 7; 0 = sin plazo)")
    p.add_argument("--only", help="sin preguntar: r, t, n o números de la lista (1,3+,5-7)")
    p.add_argument("--no-sync", action="store_true", help="solo rehacer los .txt")
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser("update", help="lo último que permiten los rangos: rehace los .txt y sync")
    p.add_argument("--min-days", type=int, default=7, help="no aceptar versiones más recientes (días; 0 = todas)")
    p.add_argument("--no-sync", action="store_true", help="solo rehacer los .txt")
    p.set_defaults(fn=cmd_update)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
