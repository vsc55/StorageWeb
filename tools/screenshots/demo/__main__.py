"""Instalación de demostración con datos inventados y capturas de pantalla para la documentación.

    python tools/screenshots/demo              # crea la demo, saca las capturas y las deja en docs/img/
    python tools/screenshots/demo --serve      # solo la deja en marcha para verla en el navegador
    python tools/screenshots/demo --only uso/  # solo las capturas cuyo fichero empieza así
    python tools/screenshots/demo --out X --format png --styles   # para comparar un cambio de CSS: capturas
        # sin pérdida y, junto a cada una, el estilo calculado de cada elemento (.styles.json); compare_css.py X Y

Todo es inventado: personas, empresa, direcciones (rangos de documentación 192.0.2.0/24, 198.51.100.0/24 y
203.0.113.0/24) y el tenant de Entra ID. La demo vive en una carpeta temporal y no toca la instalación de
desarrollo. El proceso no puede conectarse fuera del propio equipo: ni siquiera llega a intentar hablar con
Microsoft con el tenant inventado.

Las capturas las hace ``capture.mjs`` (Node 18+, sin dependencias) manejando Microsoft Edge o Chrome sin
ventana por su protocolo de depuración. El navegador se busca en las rutas habituales o en ``STORAGEWEB_BROWSER``,
y Node en el PATH o en ``STORAGEWEB_NODE``.

Este ``__main__`` es la línea de órdenes; lo que contiene la demo está en ``data``, cómo se monta en ``seed`` y qué
se captura en ``plan``.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent                  # tools/screenshots/demo
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE.parent))                     # para importar este paquete (demo.data, demo.seed, demo.plan)
import nodejs  # noqa: E402  (tools/nodejs.py: dónde están Node y el navegador)
from demo.data import AUDIT, PASSWORD, SERVER_ROOT, SIEM_PORT, _fake_disk, _fake_nas, _fake_server  # noqa: E402
from demo.plan import plan  # noqa: E402
from demo.seed import _fake_directory, _fake_oidc, _fake_services, build  # noqa: E402


def _block_outbound() -> None:
    """La demo no sale del equipo: cualquier conexión que no sea local falla al momento."""
    real = socket.create_connection

    def local_only(address, *args, **kwargs):
        host = str(address[0])
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise OSError(f"Conexión bloqueada en la demo: {host}")
        return real(address, *args, **kwargs)

    socket.create_connection = local_only


DEMO_PREFIX = "storageweb-demo-"


def _refused(port: int) -> str:
    """Lo que dice este sistema cuando nadie escucha en un puerto suyo (en Windows, una frase en su idioma)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            return ""
    except OSError as exc:
        return str(exc)


def _alive(pid: int) -> bool:
    """Si el proceso ``pid`` sigue en marcha (en Windows, sin os.kill(pid, 0), que lo terminaría)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return code.value == 259                                              # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _forget_old_demos() -> None:
    """Borra las carpetas de demos anteriores que se quedaron en la carpeta temporal: al cerrar con Ctrl+C se borran
    solas, pero si el proceso se mata no (y sus archivos de ejemplo ocupan de verdad: en Windows no son dispersos).
    Las de una demo que sigue en marcha (su demo.pid vive) no se tocan."""
    for old in Path(tempfile.gettempdir()).glob(DEMO_PREFIX + "*"):
        try:
            pid = int((old / "demo.pid").read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            pid = 0
        if old.is_dir() and not _alive(pid):
            shutil.rmtree(old, ignore_errors=True)



# Seguridad → Bloqueos → Ahora: intentos fallidos repartidos por el día y, hace unas diez horas, una ráfaga desde una
# dirección que acaba bloqueada sola
AUDIT += [(m, "ana.garcia", "login_failed", None, "198.51.100.77", None) for m in (180, 390, 395, 760, 1210, 1330)]
AUDIT += [(m, "luis.martin", "mfa_failed", None, "192.0.2.41", None) for m in (250, 1020)]
AUDIT += [(612 - n, "admin", "login_failed", None, "203.0.113.58", None) for n in range(23)]
AUDIT += [(589, None, "ip_banned", "203.0.113.58", "203.0.113.58", "trigger=auto reason=login_failed count=20")]
AUDIT += [(m, "luis.martin", "login_failed", None, "198.51.100.120", "reason=bad_password via=webdav") for m in (130, 131, 132, 860)]
AUDIT += [(m, None, "link_password_failed", "proyectos:/Briefing", "192.0.2.200", "link=demo") for m in (330, 333, 1100)]
AUDIT += [(m, None, "csrf_rejected", "/login", "198.51.100.33", "http_method=POST") for m in (470, 1260)]
AUDIT += [(m, "root", "login_failed", None, "203.0.113.90", None) for m in (60, 61, 62, 63, 700)]
# Seguridad → Aplicaciones y API → Ahora: un mes de lo que hacen los programas (la unidad de red, VS Code y un script)
AUDIT += [(d * 1440 + 120 + n * 7, "elena.navarro", "download", f"marketing:/Fotos/IMG_{d:02d}{n}.jpg", "203.0.113.44",
           'via=webdav token="Unidad de red casa"') for d in range(30) for n in range((d * 7) % 9 + 2)]
AUDIT += [(d * 1440 + 300 + n * 11, "ana.garcia", "upload", f"home:/Proyectos/web/src/app{n}.js", "192.0.2.15",
           f'size={(n + 3) * 48_000} via=vscode token="Visual Studio Code (PORTATIL-ANA)"') for d in range(0, 30, 2) for n in range((d * 5) % 7 + 1)]
AUDIT += [(d * 1440 + 180, "luis.martin", "upload", f"proyectos:/Copias/noche-{d:02d}.zip", "198.51.100.120",
           f'size={(260 + d * 7 % 40) * 1024 ** 2} via=api token="Copias nocturnas"') for d in range(30)]


# --------------------------------------------------------------------------- capturas


def _browser(node: str) -> str:
    browser = nodejs.find_browser(node)
    if not browser:
        raise SystemExit("No encuentro Edge ni Chrome: indica la ruta en STORAGEWEB_BROWSER.")
    return browser


def _node() -> str:
    """El primer Node 18 o posterior (trae fetch y WebSocket; los viejos ni siquiera cargan el .mjs)."""
    node = nodejs.find_node(18)
    if not node:
        raise SystemExit("No encuentro Node 18 o posterior: indica la ruta en STORAGEWEB_NODE.")
    return node


def _demo_rounds(app) -> None:
    """La última hora de vueltas del programador (En segundo plano), como si llevara rato en marcha: una por minuto,
    con las tareas que tocan cada pocos minutos y, a la media hora, las de cada hora."""
    import time
    from storageweb.core import maintenance
    from storageweb.db import connect
    conn = connect(app.config["SW"]["database"])
    try:
        cfg = app.extensions["storageweb.runtime"].current(conn)
    finally:
        conn.close()
    every = {t.name: t.interval(cfg) for t in maintenance.tasks() if t.configurable and t.interval(cfg)}
    now = time.time()
    rounds = app.extensions["storageweb.maintenance"]["rounds"]
    for ago in range(60, 0, -1):
        minute = 60 - ago
        ran = tuple(name for name, minutes in every.items() if minutes <= 60 and minute % minutes == 0)
        rounds.append((now - ago * 60, ran))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--serve", action="store_true", help="solo dejar la demo en marcha (Ctrl+C para salir)")
    ap.add_argument("--port", type=int, default=0, help="puerto (por defecto, uno libre)")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "img", help="carpeta de las capturas")
    ap.add_argument("--only", default="", help="solo las capturas cuyo fichero empieza por esto (varios, con comas)")
    ap.add_argument("--format", choices=("webp", "png"), default="webp",
                    help="png: sin pérdida, para comparar dos tandas píxel a píxel")
    ap.add_argument("--styles", action="store_true",
                    help="guardar también el estilo calculado de cada elemento (para comparar un cambio de CSS)")
    args = ap.parse_args()

    _block_outbound()
    from waitress.server import create_server

    _forget_old_demos()
    base = Path(tempfile.mkdtemp(prefix=DEMO_PREFIX))
    (base / "demo.pid").write_text(str(os.getpid()), encoding="ascii")
    _fake_disk(base)
    _fake_server()
    _fake_nas()
    _fake_services()
    app = None
    try:
        sock = socket.socket()
        sock.bind(("127.0.0.1", args.port))
        port = sock.getsockname()[1]
        sock.close()
        # PAM, como en el servidor Linux de la documentación: la simulación del panel de desarrollo (sus cuentas de
        # ejemplo) también aquí, que puede ser Windows (antes de build: config.json lo enciende)
        from storageweb.providers import pam
        pam.simulate(True)
        config = build(base, port)

        from storageweb import create_app
        from storageweb.db import connect
        _fake_directory()
        _fake_oidc()
        app = create_app(str(config))
        from storageweb.web import background
        if args.styles:                         # para comparar: en marcha, pero sin hacer nada que cambie los avisos
            background.maintenance.run_due = lambda conn, cfg: []
            background.delivery.deliver = lambda *_args, **_kwargs: {"waiting": 0, "retry": 0}
        background.start_scheduler(app)         # como «serve»: En segundo plano lo enseña en marcha
        _demo_rounds(app)
        from storageweb.cli.server import waitress_options
        server = create_server(app, host="127.0.0.1", port=port, **waitress_options(app.config["SW"]["server"]))
        threading.Thread(target=server.run, daemon=True).start()
        url = f"http://127.0.0.1:{port}"

        if args.serve:
            print(f"Demo en {url} · usuario ana.garcia, contraseña {PASSWORD} · Ctrl+C para salir")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                return 0

        conn = connect(str(base / "data" / "storageweb.db"))
        uids = {r["username"]: r["uid"] for r in conn.execute("SELECT username, uid FROM users")}
        conn.close()
        shots = [s for s in plan(uids) if s["file"].startswith(tuple(args.only.split(",")))]
        plan_file = base / "plan.json"
        # Las rutas de la carpeta temporal (llevan el usuario de este equipo) se ven como las de un servidor
        replace = [[sys.executable, "/opt/storageweb/.venv/bin/python"]]
        for real_path, shown_path in ((base / "data", "/var/lib/storageweb"), (base, SERVER_ROOT)):
            for form in (str(real_path), real_path.as_posix()):
                replace.append([form, shown_path])
        # /srv/storageweb, que en Windows lleva delante la unidad de la carpeta temporal («C:\srv\storageweb»)
        if base.drive:
            for form in (base.drive + SERVER_ROOT.replace("/", "\\"), base.drive + SERVER_ROOT):
                replace.append([form, SERVER_ROOT])
        replace.append([f"127.0.0.1:{port}", "127.0.0.1:8080"])   # el puerto libre que tocó, como el de serie
        # Auditoría → SIEM dice por qué no llega al colector (no hay ninguno en ese puerto): como lo diría un Linux
        if refused := _refused(SIEM_PORT):
            replace.append([refused, "[Errno 111] Connection refused"])
        if args.format == "png":
            for shot in shots:
                shot["file"] = shot["file"].rsplit(".", 1)[0] + ".png"
        plan_file.write_text(json.dumps({"base": url, "password": PASSWORD, "out": str(args.out), "shots": shots,
                                         "replace": replace, "format": args.format, "styles": args.styles},
                                        ensure_ascii=False), encoding="utf-8")
        node = _node()
        result = subprocess.run([node, str(HERE.parent / "capture.mjs"), str(plan_file), _browser(node)],
                                check=False)
        server.close()
        return result.returncode
    finally:
        if app is not None:
            from storageweb.web.background import stop_scheduler
            stop_scheduler(app)                 # antes de borrar su base de datos (si no, su vuelta falla)
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
