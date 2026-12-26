"""Notas de una versión: su sección del CHANGELOG.md, para la release de GitHub.

    python tools/release_notes.py 0.2.0            -> la sección «## [0.2.0] - …» por la salida estándar
    python tools/release_notes.py 0.2.0 --check    -> solo comprueba que existe y no está vacía

Termina con error si la versión no tiene sección: así un tag sin su entrada en el CHANGELOG
no llega a publicarse. Si no cabe en una release de GitHub (:data:`MAX_BODY`), acaba en la última entrada que
cabe, con un enlace al resto.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
MAX_BODY = 120_000      # caracteres: con más de 125 000, GitHub no crea la release («body is too long»)
FULL_TEXT = "https://github.com/vsc55/StorageWeb/blob/v{version}/CHANGELOG.md"


def notes(version: str, text: str) -> str | None:
    """El cuerpo de la sección ``## [version]`` (hasta la siguiente ``## [``), sin el título."""
    found = re.search(rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.MULTILINE | re.DOTALL)
    if found is None:
        return None
    body = found.group(1).strip()
    return body or None


def fit(body: str, version: str, limit: int = MAX_BODY) -> str:
    """``body`` si cabe en ``limit``; si no, hasta la última entrada entera que cabe y el enlace al texto completo."""
    if len(body) <= limit:
        return body
    more = f"\n\n**Esta lista está cortada: el resto, en el [registro de cambios completo]({FULL_TEXT.format(version=version)}).**"
    end = body.rfind("\n- ", 0, limit - len(more) + 1)
    return re.sub(r"\n+#[^\n]*\s*\Z", "", body[:max(end, 0)].rstrip()) + more      # sin un título que se quede sin entradas


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version", help="versión sin la «v» (0.2.0, 1.3.0-rc1)")
    ap.add_argument("--check", action="store_true", help="solo comprobar que la sección existe")
    ap.add_argument("--changelog", type=Path, default=CHANGELOG)
    args = ap.parse_args(argv)
    body = notes(args.version, args.changelog.read_text(encoding="utf-8"))
    if body is None:
        print(f"CHANGELOG.md no tiene una sección «## [{args.version}]» con contenido: añádela antes de publicar.",
              file=sys.stderr)
        return 1
    if not args.check:
        sys.stdout.reconfigure(encoding="utf-8")
        print(fit(body, args.version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
