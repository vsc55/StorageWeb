"""Compara dos tandas de capturas de la demo (tools/screenshots/demo --out X --format png --styles): para cada página, si la
captura es la misma píxel a píxel y qué elementos tienen otro estilo calculado (y qué propiedades). Para comprobar que
un cambio de CSS que no debería verse (mover reglas de sitio, partir un fichero) no cambia nada.

    python tools/screenshots/compare_css.py antes/ despues/

Sale con 0 si todo es igual; si no hay capturas o cambia algo, con 1, y lista las diferencias (como mucho ``--show`` elementos por página).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _pixels_equal(a: Path, b: Path) -> bool | None:
    try:
        from PIL import Image, ImageChops   # dependencia de desarrollo
    except ImportError:
        return a.read_bytes() == b.read_bytes()
    with Image.open(a) as ia, Image.open(b) as ib:
        if ia.size != ib.size:
            return False
        return ImageChops.difference(ia.convert("RGB"), ib.convert("RGB")).getbbox() is None


def _props(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in text.split(";") if "=" in part)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before", type=Path)
    ap.add_argument("after", type=Path)
    ap.add_argument("--show", type=int, default=8, help="cuántos elementos distintos enseñar por página")
    args = ap.parse_args()
    same = True
    shots = sorted(p.relative_to(args.before) for p in args.before.rglob("*.png"))
    if not shots:
        raise SystemExit(f"No hay capturas que comparar en {args.before}")
    for rel in shots:
        other = args.after / rel
        if not other.exists():
            print(f"{rel}: falta en {args.after}")
            same = False
            continue
        pixels = _pixels_equal(args.before / rel, other)
        notes = [] if pixels else ["la captura cambia"]
        styles_a, styles_b = args.before / (str(rel) + ".styles.json"), args.after / (str(rel) + ".styles.json")
        diffs = []
        if styles_a.exists() and styles_b.exists():
            a = json.loads(styles_a.read_text(encoding="utf-8"))
            b = json.loads(styles_b.read_text(encoding="utf-8"))
            for key in sorted(set(a) | set(b)):
                if key not in a or key not in b:
                    diffs.append(f"    {key}: {'solo antes' if key in a else 'solo después'}")
                    continue
                pa, pb = _props(a[key]), _props(b[key])
                if pa == pb:                     # las mismas, en otro orden (las variables, p. ej.)
                    continue
                cut = lambda v: v if v is None or len(v) <= 80 else v[:77] + "…"      # noqa: E731
                changed = [f"{p}: {cut(pa.get(p))!r} → {cut(pb.get(p))!r}" for p in sorted(set(pa) | set(pb))
                           if pa.get(p) != pb.get(p)]
                diffs.append(f"    {key}\n      " + "\n      ".join(changed[:6]))
        if diffs:
            notes.append(f"{len(diffs)} elementos con otro estilo")
        if notes:
            same = False
            print(f"{rel}: " + "; ".join(notes))
            for line in diffs[:args.show]:
                print(line)
        else:
            print(f"{rel}: igual")
    print("TODO IGUAL" if same else "HAY DIFERENCIAS")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
