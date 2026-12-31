"""Prueba de carga de StorageWeb: cuánto tarda y cuánto gasta cada operación con muchos clientes a la vez.

    python tools/load.py                                      # un servidor suyo, con datos de prueba: todo
    python tools/load.py --scenarios propfind,put --clients 10,50 --seconds 5
    python tools/load.py --scenarios folder --entries 50000 --clients 1,8,32
    python tools/load.py --scenarios office --clients 50 --seconds 3600 --processes 4      # aguante: una hora
    LOAD_TOKEN=… python tools/load.py --url https://files.example.com --user ana   # uno ya instalado

Sin ``--url`` arranca un servidor aparte en una carpeta temporal, que se borra al acabar. Con ``--url`` trabaja en la
carpeta ``load-test`` de la carpeta personal de esa persona, que crea y borra: con proxy, HTTPS, en otro equipo o con
otro almacenamiento, lo que haya. El token va en el entorno, nunca en la línea de comandos.

``office`` es un día de trabajo: de cada 50, 20 bajan algo grande sin prisa, 10 suben, 18 navegan y 2 sincronizan, con
tareas de mantenimiento en marcha. Desde un minuto se dice además cómo va cambiando lo que gasta el servidor.

De cada escenario y número de clientes: operaciones por segundo, latencia (p50, p95, p99), tiempo hasta el primer byte,
errores y tiempos agotados; y, si el servidor es suyo, la CPU, la memoria y el disco temporal que llega a gastar. Cada
cliente es una conexión que pide sin parar: los clientes son las conexiones abiertas, no las operaciones que el
servidor atiende a la vez. Los clientes corren en el mismo equipo, en varios procesos, y también gastan CPU: las cifras
sirven para comparar entre sí. Solo la biblioteca estándar.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import dataclasses
import json
import multiprocessing
import os
import platform
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "load-test"
PASSWORD = "Prueba-9-" + secrets.token_urlsafe(12)
MB = 1 << 20
BLOCK = 256 * 1024
SMALL = 1024
CLIENT_PROCESSES = max(min((os.cpu_count() or 2) // 3, 8), 1)
SLOW_BYTES_PER_SECOND = 64 * 1024
CALM_BYTES_PER_SECOND = MB                      # el que baja algo grande en ``office``
UPKEEP_TASKS = ["integrity_check", "finder_index", "trash_measure", "storage_usage"]
UPKEEP_SECONDS = 60                             # cada cuánto se piden otra vez, en ``office``
# Lo que hace cada escenario: un paso o varios, que cada cliente repite por turno
SCENARIOS = {
    "login": ["login"], "explorer": ["explorer"], "api": ["api"],
    "propfind": ["propfind"], "folder": ["folder"], "head": ["head"],
    "get": ["get"], "get-large": ["get-large"], "put": ["put"], "put-large": ["put-large"],
    "copy": ["copy"], "move": ["move"],
    "mixed": ["propfind", "get", "explorer", "put", "api", "get-large", "propfind", "head", "put-large", "login"],
    "slow": ["login", "propfind", "api"],          # con descargas lentas de fondo (--slow)
    "office": ["get-calm", "put-large", "put", "explorer", "propfind", "api", "get", "tree", "head"],      # OFFICE
}
# Quién hay en ``office``: cuántos de cada 50, qué hace cada uno por turno y los segundos que piensa entre dos cosas
OFFICE = [(20, ["get-calm"], 1), (10, ["put-large", "put"], .5), (2, ["tree", "get", "put", "head"], 0),
          (18, ["explorer", "propfind", "explorer", "api", "get"], 1)]
DEFAULT_SCENARIOS = "login,explorer,api,propfind,head,get,put,copy,move,get-large,put-large,mixed,slow"


@dataclasses.dataclass
class Target:
    """A qué servidor se pregunta y con qué datos."""
    url: str
    user: str
    token: str
    cookie: str
    large_mb: int
    timeout: float
    admin_token: str = ""

    def headers(self, step: str) -> dict[str, str]:
        if step == "login":
            return {}
        if step == "explorer":
            return {"Cookie": self.cookie}
        if step == "api":
            return {"Authorization": f"Bearer {self.token}"}
        pair = base64.b64encode(f"{self.user}:{self.token}".encode()).decode()
        return {"Authorization": f"Basic {pair}"}


@dataclasses.dataclass
class Client:
    """Lo que hace un cliente: sus pasos por turno y los segundos que espera entre dos."""
    name: str
    steps: list[str]
    pause: float = 0


def clients_of(scenario: str, count: int, steps: list[str]) -> list[Client]:
    names = [f"c-{i}" for i in range(count)]
    if scenario != "office":
        return [Client(name, steps) for name in names]
    kinds = [kind for kind in OFFICE for _n in range(max(round(kind[0] * count / 50), 1))]
    kinds += [OFFICE[-1]] * (count - len(kinds))
    return [Client(name, [step for step in own if step in steps], pause)
            for name, (_share, own, pause) in zip(names, kinds, strict=False)]


class Connection:
    """Una conexión HTTP/1.1 que se reutiliza, con lo justo para medir."""

    def __init__(self, target: Target):
        parts = urlsplit(target.url)
        self.host, self.tls = parts.hostname or "", parts.scheme == "https"
        self.port = parts.port or (443 if self.tls else 80)
        self.prefix = parts.path.rstrip("/")
        self.reader = self.writer = None

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
        self.reader = self.writer = None

    async def ask(self, method: str, path: str, headers: dict[str, str], size: int = 0,
                  slow: asyncio.Event | None = None, speed: int = SLOW_BYTES_PER_SECOND,
                  ) -> tuple[int, float, int, dict[str, str]]:
        """``(estado, segundos hasta el primer byte, bytes recibidos, cabeceras)``. ``size``: cuánto cuerpo se manda.
        ``slow``: se recibe a ``speed`` bytes por segundo, hasta que se cumpla."""
        if self.writer is None:
            self.reader, self.writer = await asyncio.open_connection(
                self.host, self.port, ssl=ssl.create_default_context() if self.tls else None, limit=BLOCK)
        started = time.perf_counter()
        lines = [f"{method} {self.prefix}{path} HTTP/1.1", f"Host: {self.host}:{self.port}",
                 *(f"{k}: {v}" for k, v in headers.items())]
        if size or method == "PUT":
            lines.append(f"Content-Length: {size}")
        self.writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())
        block = bytes(BLOCK)
        while size > 0:
            self.writer.write(block[:size])
            size -= BLOCK
            await self.writer.drain()
        await self.writer.drain()
        head = (await self.reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
        first = time.perf_counter() - started
        status = int(head[0].split()[1])
        got = {k.lower(): v.strip() for k, _s, v in (line.partition(":") for line in head[1:] if line)}
        received = 0
        if method != "HEAD" and status not in (204, 304):
            if got.get("transfer-encoding", "").lower() == "chunked":
                while count := int((await self.reader.readline()).split(b";")[0], 16):
                    await self.reader.readexactly(count + 2)
                    received += count
                await self.reader.readline()
            else:
                left = int(got.get("content-length") or 0)
                while left > 0:
                    data = await self.reader.read(min(left, BLOCK if slow is None else speed // 4))
                    if not data:
                        raise ConnectionError("cortada")
                    left -= len(data)
                    received += len(data)
                    if slow is not None:
                        if slow.is_set():
                            break
                        await asyncio.sleep(.25)
        if got.get("connection", "").lower() == "close" or slow is not None:
            await self.close()
        return status, first, received, got


def request_of(step: str, target: Target, client: str, turn: int) -> tuple[str, str, dict[str, str], int]:
    """``(método, ruta, cabeceras, bytes que se mandan)`` de un paso. Lo que escribe, cada cliente en su archivo."""
    base = f"/dav/home/{FOLDER}"
    headers = target.headers(step)
    if step == "login":
        return "GET", "/login", headers, 0
    if step == "explorer":
        return "GET", f"/f/home/{FOLDER}/hundred/", headers, 0
    if step == "api":
        return "GET", f"/api/v1/files/home/{FOLDER}/hundred", headers, 0
    if step in ("propfind", "folder"):
        return "PROPFIND", f"{base}/{'hundred' if step == 'propfind' else 'many'}/", {**headers, "Depth": "1"}, 0
    if step in ("head", "get"):
        return step.upper(), f"{base}/small.bin", headers, 0
    if step == "tree":                      # la carpeta entera de una vez, como la extensión de VS Code
        return "PROPFIND", f"{base}/hundred/", {**headers, "Depth": "infinity"}, 0
    if step in ("get-large", "get-calm"):
        return "GET", f"{base}/large.bin", headers, 0
    if step == "put":
        return "PUT", f"{base}/written/{client}.bin", headers, SMALL
    if step == "put-large":
        return "PUT", f"{base}/written/{client}-large.bin", headers, target.large_mb * MB
    if step == "copy":
        goal = f"{target.url}{base}/written/{client}-copy.bin"
        return "COPY", f"{base}/small.bin", {**headers, "Destination": goal, "Overwrite": "T"}, 0
    if step == "move":                      # va y viene entre dos nombres
        names = [f"{base}/moved/{client}-{side}.bin" for side in "ab"]
        goal = target.url + names[1 - turn % 2]
        return "MOVE", names[turn % 2], {**headers, "Destination": goal, "Overwrite": "T"}, 0
    raise ValueError(step)


async def _client(client: Client, target: Target, seconds: float, out: list) -> None:
    connection, turn, name, steps = Connection(target), 0, client.name, client.steps
    offset = int(name.split("-")[-1])
    deadline = time.perf_counter() + seconds
    while time.perf_counter() < deadline:
        step = steps[(turn + offset) % len(steps)] if len(steps) > 1 else steps[0]
        method, path, headers, size = request_of(step, target, name, turn)
        turn += 1
        started = time.perf_counter()
        calm = step == "get-calm"
        try:
            status, first, received, _headers = await asyncio.wait_for(
                connection.ask(method, path, headers, size, asyncio.Event() if calm else None, CALM_BYTES_PER_SECOND),
                target.timeout + (3 * target.large_mb if calm else 0))
            out.append((step, time.perf_counter() - started, first, received + size,
                        "" if status < 400 else str(status)))
        except (TimeoutError, OSError, asyncio.IncompleteReadError, ValueError, IndexError) as exc:
            out.append((step, time.perf_counter() - started, 0.0, 0,
                        "timeout" if isinstance(exc, TimeoutError) else type(exc).__name__))
            await connection.close()
        if client.pause:
            await asyncio.sleep(client.pause)


def _client_process(clients: list[Client], target: Target, seconds: float, gate, queue) -> None:
    async def run():
        out: list = []
        await asyncio.gather(*(_client(client, target, seconds, out) for client in clients))
        return out
    gate.wait()
    queue.put(asyncio.run(run()))


def run_clients(clients: list[Client], target: Target, seconds: float) -> list:
    """Lo que ha hecho cada cliente, repartidos en varios procesos: ``(paso, segundos, primer byte, bytes, error)``."""
    context = multiprocessing.get_context("spawn")
    groups = [clients[k::CLIENT_PROCESSES] for k in range(CLIENT_PROCESSES)]
    groups = [g for g in groups if g]
    gate, queue = context.Barrier(len(groups)), context.Queue()
    workers = [context.Process(target=_client_process, args=(g, target, seconds, gate, queue)) for g in groups]
    for worker in workers:
        worker.start()
    found = [row for _w in workers for row in queue.get(timeout=seconds + target.timeout + 90 + 3 * target.large_mb)]
    for worker in workers:
        worker.join()
    return found


# --------------------------------------------------------------------------- lo que gasta el servidor

def process_usage(pid: int) -> tuple[int, float] | None:
    """``(memoria residente en bytes, segundos de CPU)`` de otro proceso, o ``None`` si el sistema no lo dice."""
    if sys.platform.startswith("linux"):
        try:
            pages = int(Path(f"/proc/{pid}/statm").read_text(encoding="ascii").split()[1])
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rpartition(")")[2].split()
        except OSError:
            return None
        return pages * os.sysconf("SC_PAGE_SIZE"), (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Memory(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                    *((name, ctypes.c_size_t) for name in ("peak", "now", "a", "b", "c", "d", "e", "f"))]
    kernel, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1010, False, pid)          # leer su información y su memoria
    if not handle:
        return None
    try:
        memory, times = Memory(), [wintypes.FILETIME() for _ in range(4)]
        memory.cb = ctypes.sizeof(memory)
        psapi.GetProcessMemoryInfo(wintypes.HANDLE(handle), ctypes.byref(memory), memory.cb)
        kernel.GetProcessTimes(wintypes.HANDLE(handle), *(ctypes.byref(t) for t in times))
        used = sum((t.dwHighDateTime << 32) + t.dwLowDateTime for t in times[2:])
        return int(memory.now), used / 1e7
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def open_files(pid: int) -> int:
    """Lo que tiene abierto un proceso: archivos y conexiones (en Windows, también lo demás que da el sistema)."""
    if sys.platform.startswith("linux"):
        with contextlib.suppress(OSError):
            return len(os.listdir(f"/proc/{pid}/fd"))
        return 0
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes
    kernel, count = ctypes.WinDLL("kernel32"), wintypes.DWORD()
    kernel.OpenProcess.restype = wintypes.HANDLE
    if handle := kernel.OpenProcess(0x1000, False, pid):
        kernel.GetProcessHandleCount(wintypes.HANDLE(handle), ctypes.byref(count))
        kernel.CloseHandle(wintypes.HANDLE(handle))
    return count.value


def temp_usage(folder: Path, pids: list[int]) -> int:
    """Los bytes que hay en la carpeta temporal del servidor. En Linux los suyos no tienen nombre: se miran por sus
    descriptores."""
    if sys.platform.startswith("linux"):
        total = 0
        for item in (each for pid in pids for each in Path(f"/proc/{pid}/fd").iterdir()):
            try:
                if "(deleted)" in os.readlink(item):
                    total += item.stat().st_size
            except OSError:
                continue
        return total
    total = 0
    for item in folder.rglob("*"):
        try:
            total += item.stat().st_size
        except OSError:
            continue
    return total


class Sampler:
    """Mira cada poco lo que gasta el servidor mientras dura un escenario."""

    def __init__(self, server: Server | None):
        self.server, self.stop = server, threading.Event()
        self.memory_before = self.memory_peak = self.temp_peak = 0
        self.cpu = 0.0
        self.history: list[dict] = []           # cada minuto: por dónde va y lo que gasta

    def __enter__(self):
        self.started = time.perf_counter()
        if self.server is not None:
            now = self._usage()
            self.memory_before, self.cpu_before = now if now else (0, 0.0)
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()
        return self

    def _usage(self) -> tuple[int, float] | None:
        """Lo de todos los procesos del servidor juntos."""
        found = [used for pid in self.server.pids if (used := process_usage(pid))]
        return (sum(memory for memory, _cpu in found), sum(cpu for _memory, cpu in found)) if found else None

    def _loop(self):
        while not self.stop.wait(.05):
            now = self._usage()
            if now:
                self.memory_peak = max(self.memory_peak, now[0])
                self.cpu = now[1] - self.cpu_before
            temp = temp_usage(self.server.temp, self.server.pids)
            self.temp_peak = max(self.temp_peak, temp)
            minute = int((time.perf_counter() - self.started) / 60)
            if now and minute > len(self.history):
                self.history.append({"minute": minute, "memory_mb": round(now[0] / MB),
                                     "threads": self.server.threads(),
                                     "open_files": sum(open_files(pid) for pid in self.server.pids),
                                     "temp_mb": round(temp / MB)})

    def __exit__(self, *_exc):
        self.seconds = time.perf_counter() - self.started
        self.stop.set()
        if self.server is not None:
            self.thread.join()


# --------------------------------------------------------------------------- el servidor de prueba y los datos

class Server:
    """Un StorageWeb aparte, con su carpeta temporal y una persona (``load``) que administra. ``settings``: lo que
    cambia de su ``config.json`` (también lo usa ``tools/linux/check.py``)."""

    def __init__(self, args, settings: dict | None = None):
        self.base = Path(tempfile.mkdtemp(prefix="storageweb-load-"))
        self.temp = self.base / "temp"
        self.home = self.base / "homes" / "load"
        self.temp.mkdir()
        (self.home / FOLDER).mkdir(parents=True)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        config = self.base / "config.json"
        own = {"server": {"host": "127.0.0.1", "port": port, "behind_proxy": False, "threads": args.threads,
                          "processes": args.processes},
               "data_dir": str(self.base / "data"), "session": {"cookie_secure": False},
               "security": {"admin_tokens_enabled": True}, "metrics": {"enabled": True},
               "storage": {"home_template": (self.base / "homes").as_posix() + "/{username}"}}
        for key, value in (settings or {}).items():
            own[key] = {**own.get(key, {}), **value} if isinstance(value, dict) else value
        config.write_text(json.dumps(own), encoding="utf-8")
        source = Path(args.source).resolve() / "src"
        env = {**os.environ, "PYTHONPATH": str(source), "TMP": str(self.temp), "TEMP": str(self.temp),
               "TMPDIR": str(self.temp)}
        prepare = ("import sys; from storageweb import create_app; from storageweb.core import tokens, people\n"
                   "from storageweb.cli import main; from storageweb.db import connect\n"
                   "cfg = sys.argv[1]\n"
                   "main(['--config', cfg, 'user-create', 'load', '--role', 'admin', '--password-stdin'])\n"
                   "app = create_app(cfg)\n"
                   "with app.app_context():\n"
                   "    conn = connect(app.config['SW']['database'])\n"
                   "    user = people.get_by_username(conn, 'load')\n"
                   "    print('TOKEN', *(tokens.create(conn, user, label=scope, scope=scope, days=30)[0]\n"
                   "                     for scope in ('write', 'admin')))\n"
                   "    conn.close()\n")
        made = subprocess.run([sys.executable, "-c", prepare, str(config)], input=PASSWORD + "\n", text=True,
                              capture_output=True, env=env, encoding="utf-8")
        found = re.search(r"^TOKEN (\S+) (\S+)", made.stdout, re.M)
        if not found:
            shutil.rmtree(self.base, ignore_errors=True)
            raise SystemExit("No se pudo preparar el servidor de prueba:\n" + made.stderr[-2000:])
        self.token, self.admin_token = found.groups()
        # El propio servidor dice su número de proceso: el Python de un entorno de Windows arranca otro
        run = ("import os, sys; from pathlib import Path; Path(sys.argv[2]).write_text(str(os.getpid()))\n"
               "from storageweb.cli import main; sys.exit(main(['--config', sys.argv[1], 'serve']))")
        self.log = open(self.base / "server.log", "w", encoding="utf-8")
        self.process = subprocess.Popen([sys.executable, "-c", run, str(config), str(self.base / "pid")],
                                        stdout=self.log, stderr=self.log, env=env)
        for _i in range(300):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(.1)
        self.pids = [int((self.base / "pid").read_text(encoding="ascii"))]
        if args.processes > 1:
            self._wait_for_all(args.processes)

    def _wait_for_all(self, count: int) -> None:
        """Con varios procesos, espera a que atiendan todos y apunta cuáles son."""
        import sqlite3
        own = []
        for _i in range(600):
            try:
                with contextlib.closing(sqlite3.connect(self.base / "data" / "storageweb-shared.db")) as conn:
                    own = [pid for (pid,) in conn.execute("SELECT os_pid FROM processes")]
            except sqlite3.Error:
                pass
            if len(own) == count:
                self.pids += own
                return
            time.sleep(.1)
        raise SystemExit(f"Solo han arrancado {len(own)} de {count} procesos.")

    def threads(self) -> int:
        """Los hilos que tienen entre todos sus procesos."""
        import urllib.request
        request = urllib.request.Request(self.url + "/metrics", headers={"Authorization": f"Bearer {self.admin_token}"})
        with contextlib.suppress(OSError), urllib.request.urlopen(request, timeout=30) as answer:
            return sum(int(float(value)) for value in
                       re.findall(r"^storageweb_threads(?:\{.*\})? (\S+)", answer.read().decode(), re.M))
        return 0

    def close(self) -> None:
        self.process.terminate()
        self.process.wait(20)
        for _i in range(200):                    # en Windows los demás se dan cuenta después
            if not any(process_usage(pid) for pid in self.pids[1:]):
                break
            time.sleep(.1)
        self.log.close()
        errors = (self.base / "server.log").read_text(encoding="utf-8", errors="replace").count("Traceback")
        if errors:
            print(f"\nEl servidor dejó {errors} errores en su registro.")
        shutil.rmtree(self.base, ignore_errors=True)


def session_cookie(url: str, user: str, password: str) -> str:
    """La cookie de una sesión abierta con el formulario, para pedir páginas como un navegador."""
    import urllib.request
    from http.cookiejar import CookieJar
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    page = opener.open(url + "/login", timeout=30).read().decode("utf-8")
    fields = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', page))
    form = urlencode({**fields, "username": user, "password": password}).encode()
    opener.open(url + "/login", form, timeout=30).read()
    return "; ".join(f"{cookie.name}={cookie.value}" for cookie in jar)


def prepare_data(target: Target, server: Server | None, entries: int, clients: int) -> None:
    """Los archivos que piden los escenarios: en el disco si el servidor es de aquí; si no, por WebDAV."""
    names = [("hundred", 100), ("many", entries)]
    moved = [f"moved/c-{i}-a.bin" for i in range(clients)]
    if server is not None:
        base = server.home / FOLDER
        for folder in ("hundred", "many", "written", "moved"):
            (base / folder).mkdir()
        for folder, count in names:
            for i in range(count):
                (base / folder / f"file {i}.txt").write_bytes(b"x")
        for name in ["small.bin", *moved]:
            (base / name).write_bytes(bytes(SMALL))
        with open(base / "large.bin", "wb") as fh:
            fh.truncate(target.large_mb * MB)
        return

    async def send():
        connection, headers = Connection(target), target.headers("put")
        root = f"/dav/home/{FOLDER}"
        for folder in ("", "/hundred", "/many", "/written", "/moved"):
            status, *_rest = await connection.ask("MKCOL", root + folder + "/", headers)
            if status != 201:
                raise SystemExit(f"No se pudo crear {root}{folder} (HTTP {status}): tiene que no existir.")
        files = [(f"{folder}/file {i}.txt", 1) for folder, count in names for i in range(count)]
        files += [(name, SMALL) for name in ["small.bin", *moved]] + [("large.bin", target.large_mb * MB)]
        for name, size in files:
            status, *_rest = await connection.ask("PUT", f"{root}/{quote(name)}", headers, size)
            if status not in (201, 204):
                raise SystemExit(f"No se pudo subir {name} (HTTP {status}).")
        await connection.close()
    asyncio.run(send())


def remove_data(target: Target) -> None:
    async def send():
        connection = Connection(target)
        await connection.ask("DELETE", f"/dav/home/{FOLDER}/", target.headers("put"))
        await connection.close()
    asyncio.run(send())


class Upkeep:
    """Las tareas de mantenimiento de ``office``, pedidas una y otra vez mientras dura."""

    def __init__(self, target: Target):
        self.target, self.stop, self.asked = target, threading.Event(), 0
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        import urllib.request
        body = json.dumps({"tasks": UPKEEP_TASKS}).encode()
        while True:
            request = urllib.request.Request(self.target.url + "/api/v1/admin/maintenance/runs", body, headers={
                "Authorization": f"Bearer {self.target.admin_token}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=self.target.timeout):
                    self.asked += 1
            except OSError as exc:                  # aún no ha acabado la vez de antes, o no hay sitio: a la siguiente
                print(f"El mantenimiento no ha empezado: {exc}", file=sys.stderr)
            if self.stop.wait(UPKEEP_SECONDS):
                return

    def __enter__(self):
        if self.target.admin_token:
            self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.stop.set()
        if self.target.admin_token:
            self.thread.join()


class SlowDownloads:
    """Descargas de un archivo grande que leen muy despacio, de fondo."""

    def __init__(self, target: Target, count: int):
        self.target, self.count = target, count
        self.ready = threading.Event()
        self.thread = threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True)

    async def _run(self):
        self.loop, self.stop = asyncio.get_running_loop(), asyncio.Event()

        async def one():
            try:
                await Connection(self.target).ask("GET", f"/dav/home/{FOLDER}/large.bin", self.target.headers("get"),
                                                  slow=self.stop)
            except (OSError, asyncio.IncompleteReadError):
                pass
        tasks = [asyncio.create_task(one()) for _ in range(self.count)]
        self.ready.set()
        await self.stop.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def __enter__(self):
        self.thread.start()
        self.ready.wait()
        time.sleep(2)
        return self

    def __exit__(self, *_exc):
        self.loop.call_soon_threadsafe(self.stop.set)
        self.thread.join(15)


# --------------------------------------------------------------------------- el resultado

def percentile(values: list[float], share: float) -> float:
    return values[min(int(len(values) * share), len(values) - 1)] if values else 0.0


def summary(scenario: str, clients: int, rows: list, sampler: Sampler, seconds: float) -> dict:
    """Las cifras de un escenario, con las latencias en milisegundos (solo de lo que salió bien)."""
    good = [row for row in rows if not row[4]]
    times, first = sorted(row[1] * 1000 for row in good), sorted(row[2] * 1000 for row in good)
    errors: dict[str, int] = {}
    for row in rows:
        if row[4]:
            errors[row[4]] = errors.get(row[4], 0) + 1
    # Lo que acaba después del plazo también cuenta: el tiempo de verdad es hasta la última respuesta
    spent = max(seconds, max((row[1] for row in rows), default=0))
    return {"scenario": scenario, "clients": clients, "operations": len(good),
            "per_second": round(len(good) / spent, 1),
            "p50_ms": round(percentile(times, .5)), "p95_ms": round(percentile(times, .95)),
            "p99_ms": round(percentile(times, .99)), "first_byte_p95_ms": round(percentile(first, .95)),
            "mb_per_second": round(sum(row[3] for row in good) / MB / spent, 1), "errors": errors,
            "timeouts": errors.pop("timeout", 0), "cpu_percent": round(sampler.cpu / sampler.seconds * 100),
            "memory_before_mb": round(sampler.memory_before / MB), "memory_peak_mb": round(sampler.memory_peak / MB),
            "temp_peak_mb": round(sampler.temp_peak / MB)}


HEADER = ("| Escenario | Clientes | Op/s | p50 | p95 | p99 | Primer byte p95 | MB/s | Errores | Agotados | CPU | "
          "Memoria | Temporal |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def table_row(row: dict, own: bool) -> str:
    errors = ", ".join(f"{count} × {what}" for what, count in row["errors"].items()) or "0"
    spent = (f"{row['cpu_percent']} % | {row['memory_before_mb']} → {row['memory_peak_mb']} MB | "
             f"{row['temp_peak_mb']} MB" if own else "— | — | —")
    return (f"| {row['scenario']} | {row['clients']} | {row['per_second']} | {row['p50_ms']} ms | {row['p95_ms']} ms | "
            f"{row['p99_ms']} ms | {row['first_byte_p95_ms']} ms | {row['mb_per_second']} | {errors} | "
            f"{row['timeouts']} | {spent} |")


def history_table(history: list[dict]) -> str:
    """Cómo ha ido cambiando lo que gasta el servidor: unas diez filas, con la primera y la última."""
    shown = history[::max(len(history) // 10, 1)]
    rows = shown if history[-1] in shown else [*shown, history[-1]]
    return "\n".join(["\n| Minuto | Memoria | Hilos | Abiertos | Temporal |\n|---|---|---|---|---|",
                      *(f"| {row['minute']} | {row['memory_mb']} MB | {row['threads']} | {row['open_files']} | "
                        f"{row['temp_mb']} MB |" for row in rows)])


def environment(args) -> dict:
    """En qué se ha medido: sin esto, dos tablas no se pueden comparar."""
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=args.source, capture_output=True, text=True)
    return {"system": platform.platform(), "processor": platform.processor(), "cores": os.cpu_count(),
            "python": platform.python_version(), "commit": commit.stdout.strip() if not args.url else "",
            "server": "propio" if not args.url else "ya instalado", "threads": args.threads if not args.url else None,
            "processes": args.processes if not args.url else None,
            "entries": args.entries, "large_mb": args.large_mb, "seconds": args.seconds, "slow": args.slow}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenarios", default=DEFAULT_SCENARIOS, help=f"separados por comas: {', '.join(SCENARIOS)}")
    parser.add_argument("--clients", default="10,50", help="cuántos a la vez, separados por comas (10,50,100,250…)")
    parser.add_argument("--seconds", type=float, default=5, help="cuánto dura cada medida")
    parser.add_argument("--entries", type=int, default=1000, help="archivos de la carpeta grande (escenario folder)")
    parser.add_argument("--large-mb", type=int, default=50, help="tamaño del archivo grande")
    parser.add_argument("--slow", type=int, default=20, help="descargas lentas de fondo (escenario slow)")
    parser.add_argument("--timeout", type=float, default=30, help="segundos que espera cada cliente")
    parser.add_argument("--threads", type=int, default=8, help="hilos del servidor propio (server.threads)")
    parser.add_argument("--processes", type=int, default=1, help="procesos del servidor propio (server.processes)")
    parser.add_argument("--source", default=str(ROOT), help="árbol del que se arranca el servidor propio")
    parser.add_argument("--url", help="un servidor ya instalado, en vez de uno propio")
    parser.add_argument("--user", help="con --url, la persona (su token, en LOAD_TOKEN)")
    parser.add_argument("--json", help="guardar también las cifras en este archivo")
    args = parser.parse_args(argv)
    wanted, counts = args.scenarios.split(","), [int(n) for n in args.clients.split(",")]
    if unknown := set(wanted) - set(SCENARIOS):
        parser.error(f"No hay escenario {', '.join(sorted(unknown))}")
    server = None
    if args.url:
        token = os.environ.get("LOAD_TOKEN", "")
        if not token or not args.user:
            parser.error("Con --url hacen falta --user y la variable LOAD_TOKEN")
        target = Target(args.url.rstrip("/"), args.user, token, "", args.large_mb, args.timeout)
        password = os.environ.get("STORAGEWEB_LOAD_PASSWORD", "")
        if password:
            target.cookie = session_cookie(target.url, args.user, password)
    else:
        server = Server(args)
        target = Target(server.url, "load", server.token, "", args.large_mb, args.timeout, server.admin_token)
    results = []
    ready = False
    try:
        if server is not None:
            target.cookie = session_cookie(server.url, "load", PASSWORD)
        prepare_data(target, server, args.entries if "folder" in wanted else 0, max(counts))
        ready = True
        where = environment(args)
        print(", ".join(f"{k}: {v}" for k, v in where.items() if v not in (None, "")) + f"\n\n{HEADER}", flush=True)
        for scenario in wanted:
            steps = [s for s in SCENARIOS[scenario] if target.cookie or s != "explorer"]
            if not steps:
                continue               # sin contraseña no hay sesión: las páginas no se miden
            for count in counts:
                # «move» va y viene: cada cliente empieza con su archivo en el primer nombre
                if scenario == "move" and count != counts[0] and server is not None:
                    for i in range(max(counts)):
                        (server.home / FOLDER / f"moved/c-{i}-b.bin").unlink(missing_ok=True)
                        (server.home / FOLDER / f"moved/c-{i}-a.bin").write_bytes(bytes(SMALL))
                clients = clients_of(scenario, count, steps)
                quick = [step for step in steps if step != "get-calm"]
                run_clients(clients_of("", 1, quick), target, .5)       # lo primero es siempre más lento: no cuenta
                if scenario == "move" and server is not None:
                    (server.home / FOLDER / "moved/c-0-b.bin").unlink(missing_ok=True)
                    (server.home / FOLDER / "moved/c-0-a.bin").write_bytes(bytes(SMALL))
                if scenario == "slow":
                    with SlowDownloads(target, args.slow), Sampler(server) as sampler:
                        rows = run_clients(clients, target, args.seconds)
                elif scenario == "office":
                    with Upkeep(target), Sampler(server) as sampler:
                        rows = run_clients(clients, target, args.seconds)
                else:
                    with Sampler(server) as sampler:
                        rows = run_clients(clients, target, args.seconds)
                measured = [(scenario, rows)]
                if scenario == "office":                 # cada cosa por su lado: juntas no dicen nada
                    measured = [(f"office: {step}", [row for row in rows if row[0] == step]) for step in steps]
                for name, own in measured:
                    results.append(summary(name, count, own, sampler, args.seconds))
                    print(table_row(results[-1], server is not None), flush=True)
                if sampler.history:
                    results[-1]["history"] = sampler.history
                    print(history_table(sampler.history), flush=True)
    finally:
        if server is not None:
            server.close()
        elif ready:
            remove_data(target)
    if args.json:
        Path(args.json).write_text(json.dumps({"environment": where, "results": results}, indent=2, ensure_ascii=False),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
