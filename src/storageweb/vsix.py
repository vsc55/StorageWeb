"""El paquete de la extensión de VS Code (.vsix) sin npm ni vsce, y dónde lo encuentra el servidor.

Un .vsix es un zip (formato OPC) con ``extension.vsixmanifest``, ``[Content_Types].xml`` y la extensión dentro de
``extension/``. Lo construyen ``tools/build_vsix.py`` (la CI y las versiones) y, desde una copia del repositorio, el
propio servidor la primera vez que alguien lo pide en su Inicio (:func:`available`). En un paquete instalado (wheel,
.deb/.rpm, Docker) va ya hecho en ``web/static/downloads/``.
"""
from __future__ import annotations

import json
import re
import threading
import zipfile
from pathlib import Path, PurePosixPath
from xml.sax.saxutils import escape

PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parents[1]                          # src/storageweb → la raíz, en una copia del repositorio
SOURCE = REPO / "clients" / "vscode"
BUNDLED = PACKAGE / "web" / "static" / "downloads"  # donde lo deja el empaquetado
NAME = "storageweb-sync"
EXTENSION_ID = "storageweb.storageweb-sync"         # publisher.name (package.json): el de los enlaces vscode://
RELEASES = "https://github.com/vsc55/StorageWeb/releases/latest"   # sin .vsix en este servidor: el de la versión
# Lo que va en el paquete (los tests y la carpeta dist, no)
INCLUDE = ("package.json", "package.nls.json", "package.nls.*.json", "README.md", "CHANGELOG.md", "src/*.js",
           "l10n/*.json", "media/*.svg", "media/*.png",
           # (los títulos de los ajustes: los lee StorageWeb de aquí en una instalación, extension_file) y las plantillas
           # de directivas (Seguridad → VS Code → Conexión las ofrece: extension_files)
           "policies/policies.nls*.json", "policies/*.admx", "policies/*/*.adml", "policies/*.example.json")
CONTENT_TYPES = {".json": "application/json", ".js": "application/javascript", ".md": "text/markdown", ".admx": "text/xml", ".adml": "text/xml",
                 ".svg": "image/svg+xml", ".png": "image/png", ".vsixmanifest": "text/xml", ".txt": "text/plain"}
_lock = threading.Lock()


def files(source: Path = SOURCE) -> list[Path]:
    found: list[Path] = []
    for pattern in INCLUDE:
        found += sorted(source.glob(pattern))
    return found


def manifest(pkg: dict, nls: dict, source: Path = SOURCE) -> str:
    """El ``extension.vsixmanifest`` de la extensión. ``pkg`` y ``nls`` son su ``package.json`` y su
    ``package.nls.json`` (de ahí salen los textos en inglés); los idiomas se sacan de los ``package.nls.*.json`` de
    ``source``."""
    def text(value: str) -> str:  # «%clave%» → el texto en inglés de package.nls.json
        return nls.get(value[1:-1], value) if value.startswith("%") and value.endswith("%") else value
    langs = sorted(p.stem.split(".")[-1] for p in source.glob("package.nls.*.json"))
    props = {
        "Microsoft.VisualStudio.Code.Engine": pkg["engines"]["vscode"],
        "Microsoft.VisualStudio.Code.ExtensionDependencies": "",
        "Microsoft.VisualStudio.Code.ExtensionPack": "",
        "Microsoft.VisualStudio.Code.ExtensionKind": "workspace",
        "Microsoft.VisualStudio.Code.LocalizedLanguages": ",".join(langs),
        "Microsoft.VisualStudio.Services.GitHubFlavoredMarkdown": "true",
    }
    properties = "\n".join(f'      <Property Id="{k}" Value="{escape(v)}" />' for k, v in props.items())
    return f'''<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{escape(pkg["name"])}" Version="{escape(pkg["version"])}" Publisher="{escape(pkg["publisher"])}" />
    <DisplayName>{escape(text(pkg["displayName"]))}</DisplayName>
    <Description xml:space="preserve">{escape(text(pkg["description"]))}</Description>
    <Tags>{escape(",".join(pkg.get("keywords", [])))}</Tags>
    <Categories>{escape(",".join(pkg.get("categories", [])))}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Icon>extension/{escape(pkg["icon"])}</Icon>
    <Properties>
{properties}
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/{escape(pkg["icon"])}" Addressable="true" />
  </Assets>
</PackageManifest>
'''


def content_types() -> str:
    defaults = "".join(f'<Default Extension="{ext}" ContentType="{ctype}" />' for ext, ctype in CONTENT_TYPES.items())
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">{defaults}</Types>\n')


def source_version(source: Path = SOURCE) -> str | None:
    """La versión de la extensión de la copia del repositorio (``None`` si no está)."""
    try:
        return json.loads((source / "package.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None


def build(out_dir: Path, version: str | None = None, source: Path = SOURCE, license_file: Path | None = None) -> Path:
    """Construye ``<out_dir>/storageweb-sync-<versión>.vsix`` desde ``source`` (clients/vscode)."""
    pkg = json.loads((source / "package.json").read_text(encoding="utf-8"))
    nls = json.loads((source / "package.nls.json").read_text(encoding="utf-8"))
    if version:
        if not re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?", version):
            raise ValueError(f"Versión no válida: {version!r} (X.Y.Z o X.Y.Z-sufijo)")
        pkg["version"] = version
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{pkg['name']}-{pkg['version']}.vsix"
    tmp = target.with_suffix(".vsix.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types())
        zf.writestr("extension.vsixmanifest", manifest(pkg, nls, source))
        # La licencia es la del proyecto (LICENSE en la raíz del repositorio)
        zf.writestr("extension/LICENSE.txt", (license_file or source.parents[1] / "LICENSE").read_text(encoding="utf-8"))
        for path in files(source):
            if path.suffix not in CONTENT_TYPES:
                raise ValueError(f"Tipo de archivo sin Content-Type en el paquete: {path}")
            name = "extension/" + path.relative_to(source).as_posix()
            if name == "extension/package.json":  # con la versión elegida
                zf.writestr(name, json.dumps(pkg, ensure_ascii=False, indent=2) + "\n")
            else:
                zf.write(path, name)
    tmp.replace(target)
    return target


_read: dict[str, tuple[tuple, str | None]] = {}


def extension_files(pattern: str) -> list[str]:
    """Los archivos de la extensión (rutas relativas, POSIX) que casan con ``pattern`` (glob, p. ej.
    ``policies/*/*.adml``): de la copia del repositorio o, en un paquete instalado, del .vsix que trae; leídos con
    :func:`extension_file`."""
    if SOURCE.is_dir():
        return sorted(p.relative_to(SOURCE).as_posix() for p in SOURCE.glob(pattern) if p.is_file())
    bundled = sorted(BUNDLED.glob(f"{NAME}-*.vsix")) if BUNDLED.is_dir() else []
    if not bundled:
        return []
    try:
        with zipfile.ZipFile(bundled[-1]) as zf:
            names = [n[len("extension/"):] for n in zf.namelist() if n.startswith("extension/")]
    except (OSError, zipfile.BadZipFile):
        return []
    return sorted(n for n in names if PurePosixPath(n).match(pattern) and n.count("/") == pattern.count("/"))


def extension_file(rel: str) -> str | None:
    """El texto de un archivo de la extensión (``package.json``, sus textos…), la única fuente de lo que es la extensión:
    de la copia del repositorio (``clients/vscode``) o, en un paquete instalado, del .vsix que trae. ``None`` si no hay
    ninguno. Se vuelve a leer solo si cambió."""
    src = SOURCE / rel
    if src.is_file():
        where, stamp = src, ("src", str(src), src.stat().st_mtime_ns)
    else:
        bundled = sorted(BUNDLED.glob(f"{NAME}-*.vsix")) if BUNDLED.is_dir() else []
        if not bundled:
            return None
        where, stamp = bundled[-1], ("vsix", str(bundled[-1]), bundled[-1].stat().st_mtime_ns)
    cached = _read.get(rel)
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        if stamp[0] == "src":
            text = where.read_text(encoding="utf-8")
        else:
            with zipfile.ZipFile(where) as zf:
                text = zf.read(f"extension/{rel}").decode("utf-8")
    except (OSError, KeyError, UnicodeDecodeError, zipfile.BadZipFile):
        text = None
    _read[rel] = (stamp, text)
    return text


def available(cache_dir: Path) -> Path | None:
    """El .vsix que puede ofrecer este servidor: el que trae el paquete instalado o, desde una copia del repositorio,
    uno construido en ``cache_dir`` (una vez por versión). ``None`` si no hay ninguno (entonces, GitHub)."""
    bundled = sorted(BUNDLED.glob(f"{NAME}-*.vsix")) if BUNDLED.is_dir() else []
    if bundled:
        return bundled[-1]
    version = source_version()
    if not version:
        return None
    target = cache_dir / f"{NAME}-{version}.vsix"
    with _lock:
        if not target.is_file():
            try:
                build(cache_dir)
            except (OSError, ValueError):
                return None
    return target
