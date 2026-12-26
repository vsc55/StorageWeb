"""Bibliotecas de JavaScript del navegador copiadas en el paquete (``src/storageweb/web/static/vendor/``).

Sin npm ni pnpm: descarga del registro de npm el paquete de una **versión fija**, comprueba su huella SHA-512
(la del registro, fijada aquí) y extrae solo los ficheros que se usan. No ejecuta nada del paquete. Los
ficheros extraídos se guardan en el repositorio, y su SHA-256 también está aquí: ``--check`` los comprueba sin
red (lo hacen los tests y la CI), así que un cambio a mano en ``static/vendor/`` no pasa desapercibido.

    python tools/vendor.py              # descarga y extrae lo que falte o no coincida
    python tools/vendor.py --check      # solo comprueba (sin red)
    python tools/vendor.py --outdated   # ¿versión nueva o avisos de seguridad? (registro de npm; sale con 3 si hay)
    python tools/vendor.py --outdated --min-days 14   # otro plazo (0 = cualquiera)

``--outdated`` lo ejecuta cada semana la CI (``.github/workflows/vendor.yml``), que abre o actualiza un aviso en
GitHub: la versión estable más nueva que ya lleva al menos ``--min-days`` días publicada (:data:`MIN_AGE_DAYS`, 7, el
mismo plazo que ``tools/deps.py`` y la página Vulnerabilidades: una versión maliciosa suele descubrirse y retirarse en
sus primeros días). Si la última es más reciente, se propone la anterior que ya cumple el plazo (y se menciona la
última) y, si ninguna lo cumple, se espera. También los avisos de seguridad que afectan a la versión fijada (de la API
de avisos del registro de npm), que se señalan aunque no haya versión nueva. Imprime lo que hay que poner para
actualizar.

Para actualizar una biblioteca: cambia ``version``, ``tarball`` e ``integrity`` (``https://registry.npmjs.org/
<paquete>/<versión>`` → ``dist``), vacía ``sha256``, ejecútalo, copia las huellas que imprime y revisa el
CHANGELOG de la biblioteca. Mejor una versión con al menos una semana publicada.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "src" / "storageweb" / "web" / "static" / "vendor"
# Qué hay copiado, para el propio StorageWeb (Sistema → Información, core/diagnostics.vendored): nombre, versión, el
# ajuste que lo usa y la huella de cada fichero. Lo escribe este programa y --check lo compara
MANIFEST = VENDOR / "vendor.json"
REGISTRY = "https://registry.npmjs.org"
MIN_AGE_DAYS = 7    # días que debe llevar publicada una versión para proponerla (el mismo plazo que deps.py)
EXIT_OUTDATED = 3       # código de salida de --outdated cuando hay algo que mirar

PACKAGES = {
    # Diagramas de los .md en el visor; se ejecuta solo dentro de un marco aislado (web/views/files.py, diagram)
    "mermaid": {
        "field": "preview.diagrams",
        # Para la referencia de las dependencias (docs/referencia/dependencias.md, tools/gen_docs.py)
        "purpose": "Dibuja los diagramas de los Markdown (bloques de código «mermaid») en el visor, dentro de un marco aislado.",
        "license": "MIT",
        "version": "12.4.1",
        "tarball": "https://registry.npmjs.org/mermaid/-/mermaid-12.4.1.tgz",
        "integrity": "sha512-8uCLCSeow+N6CrNzAB54lbNFipC1DOPXZeOTeSlfvJaNUohg0A9eebmJNxs4Ik/OyEDqmF2thvyCzkwkmNnTtg==",
        "files": {"package/dist/mermaid.min.js": "mermaid/mermaid.min.js", "package/LICENSE": "mermaid/LICENSE"},
        "sha256": {"mermaid/mermaid.min.js": "9b5293fd4b93ee841010d1089147c585d2a29a7f9605070d2a0d8d3c32f90820",
                   "mermaid/LICENSE": "ec9fb67dcb25eccc416ed56e1aab819222c805a2a4bfe4cb19e7556bf2ffde80"},
    },
    # El explorador de la API (/api/v1/docs, web/views/api_docs.py): la referencia de openapi.yaml con ejemplos y
    # «probar». Solo el fichero para el navegador (todo en uno); su licencia (MIT) va en package.json
    "scalar": {
        "registry": "@scalar/api-reference",
        "field": "security.api_explorer_enabled",
        "purpose": "El explorador de la API (/api/v1/docs): la referencia de openapi.yaml con ejemplos y «probar».",
        "license": "MIT",
        "version": "1.89.0",
        "tarball": "https://registry.npmjs.org/@scalar/api-reference/-/api-reference-1.89.0.tgz",
        "integrity": "sha512-XhE2ze3fQqcJpnBb9BHLjePo5B8lqVRuFuS9Z6/bKBOK4toMwD8ifqPw+yfIK8P5htlOoG23rBTPYNl5SHL3rA==",
        "files": {"package/dist/browser/standalone.js": "scalar/standalone.js",
                  "package/package.json": "scalar/package.json"},
        "sha256": {"scalar/standalone.js": "022dce79c4b43771ac3cc1e2e258c6c6267eab683aaa00369e9a358aa7ba1ecd",
                   "scalar/package.json": "e6bc4c53368691ff17b0811e3580aeef3681486f82966c1f80debcdac706cc5b"},
    },
    # Colores del código en el visor (viewer.js): el paquete preparado para el navegador, con los lenguajes comunes
    # y unos pocos más que suelen estar en un servidor de archivos
    "highlight.js": {
        "registry": "@highlightjs/cdn-assets",
        # Los avisos de seguridad (OSV, npm) se publican para «highlight.js», el mismo código
        "advisories": "highlight.js",
        "field": "preview.highlight",
        "purpose": "Los colores del código en el visor y en el editor de texto.",
        "license": "BSD-3-Clause",
        "version": "11.13.0",
        "tarball": "https://registry.npmjs.org/@highlightjs/cdn-assets/-/cdn-assets-11.13.0.tgz",
        "integrity": "sha512-MLjGCvvXhQmBPuCFA0UWl7FGwL8mAsHASG6XJ2PdEq2ZGy/bVwEZRejnUIWzvfbtxUFR0ULNYU0jaw6pHjYJPg==",
        "files": {"package/highlight.min.js": "highlight/highlight.min.js", "package/LICENSE": "highlight/LICENSE",
                  **{f"package/languages/{lang}.min.js": f"highlight/languages/{lang}.min.js"
                     for lang in ("apache", "dockerfile", "dos", "nginx", "powershell", "vbscript")}},
        "sha256": {
            "highlight/highlight.min.js": "06304a5de1d3fa5b5d4029e6036b083d061e9f023f27e1ee9cc03a504fa92aba",
            "highlight/LICENSE": "6c081431591d9df696c82dc598fe1423765b8a299b200ed00b281afd0f64c490",
            "highlight/languages/apache.min.js": "e20a27584af2a38a80a940fa0519c1d4106d2fdcf2d529146f51189cc259fced",
            "highlight/languages/dockerfile.min.js": "e2af44319295bb963bc07d5a13fbdf1d1f7601a53a60fa052bac660072434d50",
            "highlight/languages/dos.min.js": "d0bc09becffd5af69305dde85a802b542a54792f8da926b7a173d919f18ff863",
            "highlight/languages/nginx.min.js": "87df3032ae5175cee99a5117cd09a91df248654cde4f37d0efe638204340b859",
            "highlight/languages/powershell.min.js": "9cbc247af8062287355b03bb73add0d09079d5f639d0e074bbc0eecdf1445b7b",
            "highlight/languages/vbscript.min.js": "91215e538a37eba2179a9e8d5a4cf7745eca1d56c7c8e029ce20e24c6d0ca2fe",
        },
    },
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest() -> str:
    """El contenido de vendor.json para lo fijado aquí (estable: claves en orden y salto de línea final)."""
    data = {name: {"package": pkg.get("registry", name), "advisories": pkg.get("advisories", pkg.get("registry", name)),
                   "version": pkg["version"], "field": pkg.get("field", ""),
                   "files": dict(sorted(pkg["sha256"].items()))}
            for name, pkg in sorted(PACKAGES.items())}
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def check() -> list[str]:
    """Ficheros que faltan o no coinciden con su huella, y vendor.json si no dice lo fijado aquí."""
    problems = []
    if not MANIFEST.is_file() or MANIFEST.read_text(encoding="utf-8") != manifest():
        problems.append("vendor.json no coincide con lo fijado en tools/vendor.py")
    for name, pkg in PACKAGES.items():
        for out in pkg["files"].values():
            path = VENDOR / out
            expected = pkg["sha256"].get(out)
            if not path.is_file():
                problems.append(f"{name}: falta {out}")
            elif not expected or _sha256(path) != expected:
                problems.append(f"{name}: {out} no coincide con su huella")
    return problems


def fetch(name: str, pkg: dict) -> None:
    request = urllib.request.Request(pkg["tarball"], headers={"User-Agent": "storageweb-vendor"})
    with urllib.request.urlopen(request, timeout=120) as resp:  # registro de npm
        data = resp.read()
    algorithm, _, wanted = pkg["integrity"].partition("-")
    got = base64.b64encode(hashlib.new(algorithm, data).digest()).decode()
    if got != wanted:
        raise SystemExit(f"{name} {pkg['version']}: la huella del paquete no coincide; no se usa")
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for member, out in pkg["files"].items():
            source = tf.extractfile(member)
            if source is None:
                raise SystemExit(f"{name}: el paquete no trae {member}")
            target = VENDOR / out
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read())
            print(f"{name} {pkg['version']}: {out}  sha256 {_sha256(target)}")


def _http_json(url: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"User-Agent": "storageweb-vendor",
                                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as resp:
        return json.loads(resp.read())


def _version_key(version: str) -> tuple:
    return tuple(int(part) if part.isdigit() else 0 for part in version.split("-")[0].split("."))


def _when(published: str) -> datetime | None:
    try:
        return datetime.fromisoformat(published.replace("Z", "+00:00")) if published else None
    except ValueError:
        return None


def _advisories(get_json: Callable, package: str, version: str) -> list[dict]:
    report = get_json(f"{REGISTRY}/-/npm/v1/security/advisories/bulk", {package: [version]}) or {}
    return [{"title": a.get("title", ""), "severity": a.get("severity", ""), "url": a.get("url", ""),
             "vulnerable": a.get("vulnerable_versions", "")} for a in report.get(package, [])]


def versions_of(doc: dict, current: str, now: datetime) -> tuple[dict, list[dict]]:
    """Del documento del registro: la última (``dist-tags.latest``) y las estables más nuevas que ``current`` hasta
    ella (sin previas ni desaconsejadas), de la más nueva a la más vieja; cada una ``{version, published, days,
    tarball, integrity}``."""
    every = doc.get("versions") or {}
    times = doc.get("time") or {}
    latest = (doc.get("dist-tags") or {}).get("latest", current)

    def info(version: str) -> dict:
        when = _when(str(times.get(version) or ""))
        dist = (every.get(version) or {}).get("dist") or {}
        return {"version": version, "published": str(times.get(version) or ""),
                "days": (now - when).days if when else None,
                "tarball": dist.get("tarball", ""), "integrity": dist.get("integrity", "")}

    top, base = _version_key(latest), _version_key(current)
    found = [info(v) for v, manifest in every.items()
             if "-" not in v and base < _version_key(v) <= top
             and not (isinstance(manifest, dict) and manifest.get("deprecated"))]
    if _version_key(latest) > base and all(f["version"] != latest for f in found):
        found.append(info(latest))
    found.sort(key=lambda f: _version_key(f["version"]), reverse=True)
    return info(latest), found


def _settled(found: list[dict], min_days: int) -> dict | None:
    """La más nueva de ``found`` que ya lleva ``min_days`` días publicada (sin fecha no cuenta, salvo con 0)."""
    return next((f for f in found if not min_days or (f["days"] is not None and f["days"] >= min_days)), None)


def outdated(get_json: Callable = _http_json, now: datetime | None = None,
             min_days: int = MIN_AGE_DAYS) -> list[dict]:
    """Lo que hay que mirar de cada biblioteca: ``{name, current, latest, published, tarball, integrity, newest,
    newest_published, advisories}``. ``latest`` = la versión estable más nueva que la fijada con al menos ``min_days``
    días publicada (vacía si no hay); ``newest`` = la última, si es otra (más reciente: aún espera). Solo las que
    tienen una versión que proponer o avisos de seguridad que afectan a la fijada."""
    now = now or datetime.now(timezone.utc)
    found = []
    for name, pkg in PACKAGES.items():
        package = pkg.get("registry", name)       # el nombre en el registro (con ámbito: @x/y)
        last, candidates = versions_of(get_json(f"{REGISTRY}/{package.replace('/', '%2F')}"), pkg["version"], now)
        pick = _settled(candidates, min_days)
        advisories = _advisories(get_json, package, pkg["version"])
        if pick or advisories:
            pick = pick or {}
            later = candidates and candidates[0]["version"] != pick.get("version")
            found.append({"name": name, "current": pkg["version"], "latest": pick.get("version", ""),
                          "published": pick.get("published", ""), "tarball": pick.get("tarball", ""),
                          "integrity": pick.get("integrity", ""), "advisories": advisories,
                          "newest": last["version"] if later else "",
                          "newest_published": last["published"] if later else ""})
    return found


def available(get_json: Callable = _http_json, now: datetime | None = None, min_days: int = MIN_AGE_DAYS) -> list[dict]:
    """Cada biblioteca con su última versión estable, aunque sea reciente (lo decide quien actualiza):
    ``{name, current, latest, days, tarball, integrity, advisories, mature}``; ``latest`` vacío si no hay una más
    nueva. Si la última lleva menos de ``min_days`` días, ``mature`` es la más nueva que ya los lleva (``{version,
    days, tarball, integrity}``, o ``None`` si ninguna)."""
    now = now or datetime.now(timezone.utc)
    found = []
    for name, pkg in PACKAGES.items():
        package = pkg.get("registry", name)
        last, candidates = versions_of(get_json(f"{REGISTRY}/{package.replace('/', '%2F')}"), pkg["version"], now)
        newest = candidates[0] if candidates else {}
        settled = _settled(candidates, min_days)
        mature = settled if newest and settled and settled["version"] != newest["version"] else None
        found.append({"name": name, "current": pkg["version"], "latest": newest.get("version", ""),
                      "days": newest.get("days", last["days"]), "tarball": newest.get("tarball", ""),
                      "integrity": newest.get("integrity", ""), "mature": mature,
                      "advisories": _advisories(get_json, package, pkg["version"])})
    return found


EXPLORER = ROOT / "docs" / "referencia" / "explorador.html"   # Scalar desde jsDelivr, con su versión y su SRI


def update(name: str, version: str, tarball: str, integrity: str) -> list[str]:
    """Pasa ``name`` a ``version``: descarga el paquete, comprueba su huella y que trae los mismos ficheros, y solo
    entonces los copia a static/vendor/ y reescribe sus huellas en este fichero, vendor.json y (Scalar) la página
    del explorador de la documentación. Devuelve lo que cambió. Si algo falla, no cambia nada (SystemExit)."""
    pkg = PACKAGES[name]
    request = urllib.request.Request(tarball, headers={"User-Agent": "storageweb-vendor"})
    with urllib.request.urlopen(request, timeout=120) as resp:
        data = resp.read()
    algorithm, _, wanted = integrity.partition("-")
    if base64.b64encode(hashlib.new(algorithm, data).digest()).decode() != wanted:
        raise SystemExit(f"{name} {version}: la huella del paquete no coincide con la del registro; no se usa")
    contents: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for member, out in pkg["files"].items():
            try:
                source = tf.extractfile(member)
            except KeyError:
                source = None
            if source is None:
                raise SystemExit(f"{name} {version}: el paquete ya no trae {member}; hay que revisarlo a mano")
            contents[out] = source.read()
    # Todo comprobado: ahora sí, los ficheros y las huellas
    source_path = Path(__file__)
    text = source_path.read_text(encoding="utf-8")
    start = text.index(f'    "{name}": {{')
    end = text.index("\n    },\n", start)
    block = text[start:end]
    new_block = (block.replace(f'"version": "{pkg["version"]}"', f'"version": "{version}"')
                 .replace(f'"{pkg["tarball"]}"', f'"{tarball}"')
                 .replace(f'"{pkg["integrity"]}"', f'"{integrity}"'))
    hashes = {out: hashlib.sha256(body).hexdigest() for out, body in contents.items()}
    for out, digest in hashes.items():
        new_block = new_block.replace(f'"{out}": "{pkg["sha256"][out]}"', f'"{out}": "{digest}"')
    changed = [f"{name}: {pkg['version']} → {version}"]
    for out, body in contents.items():
        target = VENDOR / out
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    source_path.write_text(text[:start] + new_block + text[end:], encoding="utf-8", newline="\n")
    pkg.update(version=version, tarball=tarball, integrity=integrity, sha256={**pkg["sha256"], **hashes})
    MANIFEST.write_text(manifest(), encoding="utf-8", newline="\n")
    if name == "scalar" and EXPLORER.is_file():
        page = EXPLORER.read_text(encoding="utf-8")
        js = contents["scalar/standalone.js"]
        sri = "sha384-" + base64.b64encode(hashlib.sha384(js).digest()).decode()
        page = re.sub(r"@scalar/api-reference@[^/]+/", f"@scalar/api-reference@{version}/", page)
        page = re.sub(r'integrity="[^"]+"', f'integrity="{sri}"', page, count=1)
        EXPLORER.write_text(page, encoding="utf-8", newline="\n")
        changed.append("docs/referencia/explorador.html: versión y SRI de Scalar")
    problems = check()
    if problems:
        raise SystemExit(f"{name}: tras actualizar, no cuadra: {'; '.join(problems)}")
    return changed


def report(found: list[dict]) -> str:
    """El resultado en Markdown (el cuerpo del aviso de GitHub)."""
    if not found:
        return "Las bibliotecas de `static/vendor/` están al día y sin avisos de seguridad."
    lines = []
    for item in found:
        lines.append(f"## {item['name']} {item['current']}")
        for adv in item["advisories"]:
            lines.append(f"- **Aviso de seguridad ({adv['severity']})**: [{adv['title']}]({adv['url']}) "
                         f"— afecta a `{adv['vulnerable']}`")
        if item.get("newest"):
            lines.append(f"- La última, **{item['newest']}** (publicada {item['newest_published'][:10]}), es aún "
                         "demasiado reciente: se espera a que lleve unos días publicada.")
        if item["latest"]:
            lines.append(f"- Versión nueva: **{item['latest']}** (publicada {item['published'][:10]}). En "
                         "`tools/vendor.py`, pon:")
            lines += ["  ```python",
                      f'  "version": "{item["latest"]}",',
                      f'  "tarball": "{item["tarball"]}",',
                      f'  "integrity": "{item["integrity"]}",',
                      "  ```",
                      "  vacía `sha256`, ejecuta `python tools/vendor.py`, copia las huellas que imprime y revisa "
                      "el CHANGELOG de la biblioteca."]
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="solo comprobar las huellas, sin red")
    parser.add_argument("--outdated", action="store_true",
                        help="buscar versiones nuevas y avisos de seguridad en el registro de npm")
    parser.add_argument("--min-days", type=int, default=MIN_AGE_DAYS,
                        help=f"con --outdated: proponer solo versiones publicadas hace al menos estos días "
                             f"(de serie {MIN_AGE_DAYS}; 0 = cualquiera)")
    args = parser.parse_args()
    if args.outdated:
        found = outdated(min_days=max(0, args.min_days))
        print(report(found))
        return EXIT_OUTDATED if found else 0
    if not args.check:
        for name, pkg in PACKAGES.items():
            if any(p.startswith(f"{name}:") for p in check()):
                fetch(name, pkg)
        MANIFEST.write_text(manifest(), encoding="utf-8", newline="\n")
    problems = check()
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print("Bibliotecas de static/vendor/ correctas.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
