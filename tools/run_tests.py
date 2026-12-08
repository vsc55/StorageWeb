"""Ejecuta pytest y deja su salida, a la vez, en la consola y en ``.dev/logs/pytest.log``, para seguirla en vivo desde
otra terminal (la tarea de VS Code «StorageWeb: seguir los tests»). Solo la biblioteca estándar.

    python tools/run_tests.py [argumentos de pytest]     # p. ej. -q, o tests/unit -x
    python tools/run_tests.py --follow                   # seguir el registro (como tail -f); Ctrl+C para salir

El registro se escribe sin búfer (los puntos de progreso salen al momento) y empieza y acaba con una línea que dice
qué se ejecutó, cuándo y cuánto tardó. ``--follow`` espera a que exista y, si empieza otra ejecución (el archivo se
vacía), vuelve a empezar con ella.
"""
from __future__ import annotations

import codecs
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / ".dev" / "logs" / "pytest.log"
TAIL_LINES = 40


def run(args: list[str]) -> int:
    """pytest con ``args``; su salida, a la consola y al registro. Devuelve su código de salida."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    start = time.monotonic()
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    with LOG.open("w", encoding="utf-8", newline="") as log:
        head = f"=== pytest {' '.join(args)} · {datetime.now():%Y-%m-%d %H:%M:%S} ===\n"
        log.write(head)
        log.flush()
        sys.stdout.write(head)
        proc = subprocess.Popen([sys.executable, "-m", "pytest", *args], cwd=ROOT, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            while chunk := proc.stdout.read1(4096):
                text = decoder.decode(chunk)
                log.write(text)
                log.flush()
                sys.stdout.write(text)
                sys.stdout.flush()
        except KeyboardInterrupt:
            proc.terminate()
        code = proc.wait()
        minutes, seconds = divmod(int(time.monotonic() - start), 60)
        tail = f"\n=== fin: código {code} · {minutes} min {seconds} s ===\n"
        log.write(decoder.decode(b"", final=True) + tail)
        sys.stdout.write(tail)
    return code


def follow() -> int:
    """Lo último del registro y lo que va llegando; si empieza otra ejecución (el archivo encoge), vuelve a empezar."""
    print(f"Siguiendo {LOG} (Ctrl+C para salir)")
    while not LOG.exists():
        time.sleep(1)
    try:
        while True:
            with LOG.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                lines = fh.readlines()
                sys.stdout.write("".join(lines[-TAIL_LINES:]))
                sys.stdout.flush()
                while True:
                    text = fh.read()
                    if text:
                        sys.stdout.write(text)
                        sys.stdout.flush()
                        continue
                    time.sleep(0.5)
                    try:
                        if LOG.stat().st_size < fh.tell():      # otra ejecución ha vaciado el registro
                            print("\n--- empieza otra ejecución ---")
                            break
                    except FileNotFoundError:
                        time.sleep(1)
                        break
    except KeyboardInterrupt:
        return 0


def main() -> int:
    # Una consola que no sabe escribir un carácter de la salida (cp1252 en Windows, o la salida a un fichero): lo
    # cambia por «→» en vez de cortar la tanda a medias (el registro .dev/logs/pytest.log siempre va en UTF-8)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    if sys.argv[1:2] == ["--follow"]:
        return follow()
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
