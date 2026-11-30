#!/usr/bin/env python3
"""Empaqueta la extensión de VS Code (clients/vscode) en un .vsix sin npm ni vsce.

    python tools/build_vsix.py                    -> clients/vscode/dist/storageweb-sync-<versión>.vsix
    python tools/build_vsix.py --out dist                    (la release: con la versión de package.json)
    python tools/build_vsix.py --version 1.2.0               (otra versión, solo para pruebas)
    python tools/build_vsix.py --install          -> además lo instala en VS Code (``code --install-extension``)

El paquete lo hace ``storageweb.vsix`` (el mismo código que usa el servidor para ofrecerlo en el Inicio). Se instala
en VS Code con *Extensiones → ⋯ → Instalar desde VSIX…* o ``code --install-extension <fichero>.vsix``.
"""
from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Solo ese módulo (biblioteca estándar): sin importar el paquete, que necesitaría sus dependencias instaladas
_spec = importlib.util.spec_from_file_location("storageweb_vsix", ROOT / "src" / "storageweb" / "vsix.py")
vsix = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vsix)

EXTENSION = vsix.SOURCE


def install(target: Path, code: str | None = None) -> int:
    """Instala el .vsix con la línea de comandos de VS Code (``code``, o la que se indique)."""
    cli = code or shutil.which("code") or shutil.which("code-insiders")
    if not cli:
        print("No encuentro la orden «code» de VS Code en el PATH. Instálalo a mano:\n"
              f"  code --install-extension \"{target}\"\n"
              "o en VS Code: Extensiones → ⋯ → Instalar desde VSIX…", file=sys.stderr)
        return 1
    try:
        result = subprocess.run([cli, "--install-extension", str(target), "--force"], check=False)
    except OSError as exc:
        print(f"No se puede ejecutar «{cli}»: {exc}", file=sys.stderr)
        return 1
    if result.returncode != 0:
        print(f"«{cli} --install-extension» falló (código {result.returncode}).", file=sys.stderr)
        return result.returncode
    print("Instalada. Si VS Code ya estaba abierto, recarga la ventana para usarla: "
          "Ctrl+Shift+P → Developer: Reload Window (Desarrollador: Recargar ventana).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=EXTENSION / "dist", help="carpeta de salida")
    parser.add_argument("--version", help="versión del paquete (por defecto, la de package.json)")
    parser.add_argument("--install", action=argparse.BooleanOptionalAction, default=False,
                        help="instalarlo en VS Code al terminar (con «code --install-extension»)")
    parser.add_argument("--code", help="la orden de VS Code para instalar (por defecto, «code» del PATH)")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # consolas que no son UTF-8: «→» no rompe la salida
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        target = vsix.build(args.out, args.version)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(f"{target} ({target.stat().st_size // 1024} KB, {len(vsix.files())} archivos)")
    return install(target, args.code) if args.install else 0


if __name__ == "__main__":
    sys.exit(main())
