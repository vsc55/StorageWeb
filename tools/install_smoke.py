"""Comprobación de humo tras instalar un paquete (lo usa el trabajo «Probar instalación» de release.yml): espera a que el
servidor conteste en ``/login`` y que la página sea la de iniciar sesión en castellano, y que ``/healthz`` (lo que piden
el HEALTHCHECK de Docker y los balanceadores) diga ``{"status": "ok"}``. Solo la biblioteca estándar: corre con el
Python del sistema recién instalado (rpm, deb), el de macOS o el de Windows.

    python3 tools/install_smoke.py [URL] [--timeout SEGUNDOS]

Sale con 0 si todo va bien; con 1 (y el último error) si no contesta a tiempo o la página no es la esperada.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

EXPECTED = "Iniciar sesión"


def check(url: str, timeout: float) -> str | None:
    """``None`` si la página de inicio de sesión contesta bien; si no, por qué."""
    request = urllib.request.Request(url.rstrip("/") + "/login", headers={"Accept-Language": "es"})
    deadline, last = time.monotonic() + timeout, "sin respuesta"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(request, timeout=5) as resp:  # noqa: S310 (una URL local que da quien lo llama)
                body = resp.read().decode("utf-8", "replace")
                if resp.status == 200 and EXPECTED in body:
                    return None
                last = f"HTTP {resp.status}, sin «{EXPECTED}» en la página"
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
        except (urllib.error.URLError, OSError) as exc:
            last = str(getattr(exc, "reason", exc))
        time.sleep(1)
    return last


def health(url: str) -> str | None:
    """``None`` si ``/healthz`` contesta 200 con ``{"status": "ok"}``; si no, por qué (se pide cuando /login ya
    contesta: no hace falta esperar)."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/healthz", timeout=5) as resp:  # noqa: S310
            body = json.loads(resp.read().decode("utf-8", "replace") or "{}")
            return None if resp.status == 200 and body.get("status") == "ok" else f"HTTP {resp.status}: {body}"
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return str(getattr(exc, "reason", exc))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:8080")
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    problem = check(args.url, args.timeout)
    if problem:
        print(f"StorageWeb no contesta bien en {args.url}: {problem}", file=sys.stderr)
        return 1
    problem = health(args.url)
    if problem:
        print(f"/healthz no dice que esté bien en {args.url}: {problem}", file=sys.stderr)
        return 1
    print(f"StorageWeb contesta en {args.url}/login y /healthz está bien")
    return 0


if __name__ == "__main__":
    sys.exit(main())
