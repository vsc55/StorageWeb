"""Las pruebas que necesitan Linux, con los programas de verdad: litmus, nginx, Caddy, un S3 y discos de red.

    sudo /opt/storageweb-tests/venv/bin/python tools/linux/check.py                  # todo
    sudo /opt/storageweb-tests/venv/bin/python tools/linux/check.py litmus proxy     # solo eso

Antes, ``tools/linux/prepare.sh``. Cada grupo arranca lo suyo en 127.0.0.1, en una carpeta temporal, y lo para al
acabar. Como root solo se montan los discos de red y se prueban systemd y Docker: lo demás va con un usuario sin permisos. Lo que ha escrito cada
programa queda en ``/opt/storageweb-tests/results``. Acaba con 1 si algo falla.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import load  # noqa: E402  (el servidor de prueba es el de la prueba de carga)

BASE = Path(os.environ.get("BASE", "/opt/storageweb-tests"))
TEST_USER = os.environ.get("TEST_USER", "storageweb-test")
WORK, RESULTS, MOUNTS = BASE / "work", BASE / "results", BASE / "mounts"
MB = 1 << 20
FAILED: list[str] = []


def check(what: str, good: bool, detail: object = "") -> None:
    print(f"  {'bien' if good else 'MAL '}  {what}" + (f": {detail}" if detail and not good else ""), flush=True)
    if not good:
        FAILED.append(what)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def until(ready, seconds: float = 30) -> bool:
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        with contextlib.suppress(OSError, http.client.HTTPException):
            if ready():
                return True
        time.sleep(.2)
    return False


def listening(port: int) -> bool:
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 1):
        return True
    return False


@contextlib.contextmanager
def running(name: str, *command: str, port: int, stop: int = signal.SIGTERM, **options):
    """Un programa en marcha mientras dura el ``with``, con lo que escribe en ``results/<name>.log``."""
    with open(RESULTS / f"{name}.log", "w", encoding="utf-8") as log:
        process = subprocess.Popen(command, stdout=log, stderr=log, **options)
        try:
            if not until(lambda: listening(port)):
                raise RuntimeError(f"{name} no ha arrancado: mira {log.name}")
            yield process
        finally:
            process.send_signal(signal.SIGCONT)
            process.send_signal(stop)
            process.wait(30)


@contextlib.contextmanager
def storageweb(**settings):
    """Un StorageWeb aparte (``load.Server``) con esos ajustes. Al acabar, tiene que parar bien con SIGTERM."""
    server = load.Server(types.SimpleNamespace(threads=8, processes=1, source=str(ROOT)), settings)
    shutil.rmtree(server.home / load.FOLDER, ignore_errors=True)       # la crea quien mida, desde fuera
    try:
        yield server
    finally:
        started = time.monotonic()
        server.process.terminate()
        try:
            code = server.process.wait(20)
        except subprocess.TimeoutExpired:
            code = "no ha parado"
        check("el servidor para bien con SIGTERM", code == 0, f"{code} a los {time.monotonic() - started:.1f} s")
        text = (server.base / "server.log").read_text(encoding="utf-8", errors="replace")
        check("no ha dejado errores en su registro", "Traceback" not in text, text[-1500:])
        server.close()


class Client:
    """Habla con la unidad de red como lo haría un programa: ``url`` es la de fuera, con el proxy que haya."""

    def __init__(self, url: str, token: str, folder: str, certificate: Path | None = None):
        self.url, self.folder = url, folder
        self.parts = urlsplit(url)
        self.context = ssl.create_default_context(cafile=str(certificate)) if certificate else None
        self.auth = "Basic " + base64.b64encode(f"load:{token}".encode()).decode()

    def ask(self, method: str, path: str, body=None, /, **headers) -> tuple[int, dict, bytes]:
        kind = http.client.HTTPSConnection if self.context else http.client.HTTPConnection
        options = {"context": self.context} if self.context else {}
        conn = kind(self.parts.hostname, self.parts.port, timeout=60, **options)
        try:
            conn.request(method, quote(path, safe="/?="), body,
                         {"Authorization": self.auth, **{k.replace("_", "-"): v for k, v in headers.items()}})
            answer = conn.getresponse()
            return answer.status, {k.lower(): v for k, v in answer.getheaders()}, answer.read()
        finally:
            conn.close()

    def dav(self, method: str, name: str, body=None, /, to: str | None = None, **headers):
        if to is not None:
            headers["Destination"] = self.url + quote(f"/dav/{self.folder}/{to}")
        return self.ask(method, f"/dav/{self.folder}/{name}", body, **headers)


def files_work(client: Client, large_mb: int = 100) -> None:
    """Lo que hace una persona con sus archivos, comprobando que lo que vuelve es lo que se guardó."""
    def status(what: str, wanted: tuple[int, ...], answer) -> bytes:
        check(what, answer[0] in wanted, f"{answer[0]} {answer[2][:300]!r}")
        return answer[2]

    top = "prueba ñ " + secrets.token_hex(3)
    text = "Año, café y 東京".encode()
    status("crear una carpeta", (201,), client.dav("MKCOL", f"{top}/"))
    status("subir", (201,), client.dav("PUT", f"{top}/uno #1.txt", text))
    check("bajar lo mismo", client.dav("GET", f"{top}/uno #1.txt")[2] == text)
    code, _headers, part = client.dav("GET", f"{top}/uno #1.txt", Range="bytes=2-5")
    check("bajar un trozo", (code, part) == (206, text[2:6]), (code, part))
    status("no pisar lo que ya está", (412,), client.dav("PUT", f"{top}/uno #1.txt", b"otro", If_None_Match="*"))
    status("sustituir", (204,), client.dav("PUT", f"{top}/uno #1.txt", b"dos"))
    check("se ve lo nuevo", client.dav("GET", f"{top}/uno #1.txt")[2] == b"dos")
    status("copiar", (201,), client.dav("COPY", f"{top}/uno #1.txt", to=f"{top}/copia.txt"))
    status("renombrar", (201,), client.dav("MOVE", f"{top}/copia.txt", to=f"{top}/otra.txt"))
    status("crear otra dentro", (201,), client.dav("MKCOL", f"{top}/dentro/"))
    status("mover adentro", (201,), client.dav("MOVE", f"{top}/otra.txt", to=f"{top}/dentro/otra.txt"))
    status("mover la carpeta", (201,), client.dav("MOVE", f"{top}/dentro/", to=f"{top}/fuera/"))
    check("lo de dentro va con ella", client.dav("GET", f"{top}/fuera/otra.txt")[2] == b"dos")
    listed = client.dav("PROPFIND", f"{top}/", Depth="1")[2].decode()
    found = sorted(re.findall(r"<\w+:href>([^<]+)</", listed))
    check("salen en la lista", len(found) == 3, found)
    large = os.urandom(MB) * large_mb
    status(f"subir {large_mb} MB", (201,), client.dav("PUT", f"{top}/grande.bin", large))
    check(f"bajar los {large_mb} MB",
          hashlib.sha256(client.dav("GET", f"{top}/grande.bin")[2]).digest() == hashlib.sha256(large).digest())
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda n: client.dav("PUT", f"{top}/a la vez.txt", b"x" * n, If_None_Match="*")[0],
                              range(1, 9)))
    # A una ubicación remota no van los ocho a la vez: a los que no caben se les dice que vuelvan luego (503)
    check("de ocho que lo crean a la vez, uno", codes.count(201) == 1 and set(codes) <= {201, 412, 503}, codes)
    status("eliminar", (204,), client.dav("DELETE", f"{top}/"))
    status("ya no está", (404,), client.dav("PROPFIND", f"{top}/", Depth="0"))


# --------------------------------------------------------------------------- los grupos

def tests() -> None:
    """La batería de pruebas, un archivo por proceso, sin las de navegador."""
    names = sorted(path for path in (ROOT / "tests").rglob("test_*.py") if path.name != "test_browser.py")
    totals: dict[str, int] = {}

    def one(path: Path) -> None:
        name = path.relative_to(ROOT).as_posix()
        text = pytest(name)
        last = text.strip().splitlines()[-1] if text.strip() else ""
        for count, what in re.findall(r"(\d+) (passed|failed|skipped|error)", last):
            totals[what] = totals.get(what, 0) + int(count)
        if "failed" in last or "error" in last or "passed" not in last and "skipped" not in last:
            check(name, False, last)
    with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        list(pool.map(one, names))
    check(f"la batería de pruebas ({', '.join(f'{count} {what}' for what, count in sorted(totals.items()))})",
          not totals.get("failed") and not totals.get("error") and totals.get("passed", 0) > 0)


def pytest(name: str, *more: str, seconds: int = 1200, **env: str) -> str:
    label = name.replace("/", "-").removesuffix(".py")
    with open(RESULTS / f"{label}.log", "w", encoding="utf-8") as log:
        with contextlib.suppress(subprocess.TimeoutExpired):
            subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider",
                            f"--basetemp={WORK / label}", *more, name], cwd=ROOT, stdout=log, stderr=log,
                           timeout=seconds, env={**os.environ, **env})
    shutil.rmtree(WORK / label, ignore_errors=True)
    return Path(log.name).read_text(encoding="utf-8", errors="replace")


def browser() -> None:
    """Las pruebas con un navegador de verdad (Chromium)."""
    # El Node 20 de Debian 13 trae WebSocket apagado; en los más nuevos la opción no hace nada
    last = pytest("tests/integration/web/test_browser.py", STORAGEWEB_REQUIRE_BROWSER="1",
                  NODE_OPTIONS="--experimental-websocket").strip().splitlines()[-1]
    check("las pruebas de navegador", "passed" in last and "failed" not in last and "skipped" not in last, last)


def litmus() -> None:
    """La prueba de WebDAV de los autores de neon, entera."""
    with storageweb() as server:
        done = subprocess.run(["litmus", "-k", f"{server.url}/dav/home/", "load", server.token], cwd=WORK,
                              capture_output=True, text=True, errors="replace",
                              env={**os.environ, "TESTS": "basic copymove props locks http"})
    (RESULTS / "litmus.log").write_text(done.stdout + done.stderr, encoding="utf-8")
    found = re.findall(r"summary for `(\w+)': of (\d+) tests run: (\d+) passed, (\d+) failed", done.stdout)
    check("se han pasado los cinco grupos", len(found) == 5, done.stdout[-800:])
    for group, run, passed, failed in found:
        check(f"litmus {group}: {passed} de {run}", failed == "0")
    for line in re.findall(r"^.*(?:FAIL|WARNING).*$", done.stdout, re.M):
        print(f"        {line.strip()}")


@contextlib.contextmanager
def nginx(upstream: int, certificate: Path, key: Path):
    """nginx con el archivo que se reparte (``packaging/nginx``): solo cambian los puertos, el nombre y las rutas."""
    folder, plain, port = WORK / "nginx", free_port(), free_port()
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    site = (ROOT / "packaging/nginx/storageweb.conf").read_text(encoding="utf-8")
    for old, new in (("listen 80;", f"listen 127.0.0.1:{plain};"), ("listen 443 ", f"listen 127.0.0.1:{port} "),
                     ("files.midominio.com;", "localhost;"), ("127.0.0.1:8080;", f"127.0.0.1:{upstream};"),
                     ("/var/log/nginx/", f"{folder}/"),
                     ("/etc/letsencrypt/live/files.midominio.com/fullchain.pem", str(certificate)),
                     ("/etc/letsencrypt/live/files.midominio.com/privkey.pem", str(key))):
        if old not in site:
            raise RuntimeError(f"packaging/nginx/storageweb.conf ya no lleva «{old}»")
        site = site.replace(old, new)
    (folder / "site.conf").write_text(site, encoding="utf-8")
    temps = "".join(f"{kind}_temp_path {folder}/{kind};\n"
                    for kind in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi"))
    (folder / "nginx.conf").write_text(
        f"daemon off;\npid {folder}/pid;\nerror_log {folder}/error.log;\nevents {{ worker_connections 1024; }}\n"
        f"http {{\naccess_log off;\n{temps}include {folder}/site.conf;\n}}\n", encoding="utf-8")
    with running("nginx", "nginx", "-c", str(folder / "nginx.conf"), "-e", str(folder / "error.log"), port=port,
                 stop=signal.SIGQUIT):
        yield f"https://localhost:{port}", plain


@contextlib.contextmanager
def caddy(upstream: int, certificate: Path, key: Path):
    """Caddy con el archivo que se reparte (``packaging/caddy``), igual."""
    folder, port = WORK / "caddy", free_port()
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    site = (ROOT / "packaging/caddy/Caddyfile").read_text(encoding="utf-8")
    for old, new in (("\nfiles.midominio.com {\n", f"\nhttps://localhost:{port} {{\n\ttls {certificate} {key}\n"),
                     ("127.0.0.1:8080", f"127.0.0.1:{upstream}")):
        if old not in site:
            raise RuntimeError(f"packaging/caddy/Caddyfile ya no lleva «{old.strip()}»")
        site = site.replace(old, new)
    (folder / "Caddyfile").write_text("{\n\tadmin off\n\tauto_https disable_redirects\n}\n" + site, encoding="utf-8")
    with running("caddy", "caddy", "run", "--config", str(folder / "Caddyfile"), "--adapter", "caddyfile", port=port,
                 env={**os.environ, "XDG_DATA_HOME": str(folder), "XDG_CONFIG_HOME": str(folder)}):
        yield f"https://localhost:{port}", None


def proxy() -> None:
    """HTTPS con nginx y con Caddy delante, con los archivos de configuración que se reparten."""
    certificate, key = WORK / "cert.pem", WORK / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(certificate)],
                   check=True, capture_output=True)
    for front in (nginx, caddy):
        print(f" {front.__name__}")
        with storageweb(server={"behind_proxy": True}, session={"cookie_secure": True}) as server:
            with front(urlsplit(server.url).port, certificate, key) as (url, plain):
                client = Client(url, server.token, "home", certificate)
                code, headers, _body = client.ask("GET", "/login")
                check("la página de entrada, con la cookie solo para HTTPS",
                      code == 200 and "secure" in headers.get("set-cookie", "").lower(), (code, headers))
                if plain:
                    conn = http.client.HTTPConnection("127.0.0.1", plain, timeout=10)
                    conn.request("GET", "/login", headers={"Host": "localhost"})
                    answer = conn.getresponse()
                    check("HTTP lleva a HTTPS", answer.status == 301
                          and answer.getheader("Location", "").startswith("https://localhost/login"), answer.status)
                    conn.close()
                files_work(client)
                client.auth = "Basic " + base64.b64encode(b"load:sw_no-vale").decode()
                client.ask("PROPFIND", "/dav/", Depth="0", X_Forwarded_For="203.0.113.9")
                noted = subprocess.run([sys.executable, "-m", "storageweb", "--config",
                                        str(server.base / "config.json"), "audit-list"], capture_output=True, text=True,
                                       env={**os.environ, "PYTHONPATH": str(ROOT / "src")}).stdout
                check("la dirección no se puede falsear", "203.0.113.9" not in noted
                      and ("127.0.0.1" in noted or "::1" in noted), noted[-600:])
                measure(front.__name__, "--url", url, "--user", "load", "--scenarios", "propfind,get,put,slow",
                        "--clients", "10,50", LOAD_TOKEN=server.token, SSL_CERT_FILE=str(certificate))


def s3() -> None:
    """Una ubicación S3 en SeaweedFS, y qué pasa si deja de contestar y si se cae."""
    folder, port, master, filer, volume = WORK / "s3", *(free_port() for _ in range(4))
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    access, secret = secrets.token_hex(8), secrets.token_hex(16)
    (folder / "s3.json").write_text(json.dumps({"identities": [{
        "name": "pruebas", "credentials": [{"accessKey": access, "secretKey": secret}],
        "actions": ["Admin", "Read", "Write", "List", "Tagging"]}]}), encoding="utf-8")
    location = {"uid": "00000000-0000-4000-8000-0000000000a1", "label": "S3", "type": "s3", "bucket": "datos",
                "endpoint_url": f"http://127.0.0.1:{port}", "region": "us-east-1", "access_key": access,
                "secret_key": secret, "path_style": True, "connect_seconds": 2, "query_seconds": 3, "read_seconds": 3}
    share = {"uid": "00000000-0000-4000-8000-0000000000b1", "address": "nube", "label": "Nube",
             "location_uid": location["uid"], "path": "", "users": ["*"]}
    command = [str(BASE / "bin/weed"), "server", f"-dir={folder}", "-ip=127.0.0.1", "-ip.bind=127.0.0.1", "-s3",
               f"-s3.port={port}", f"-s3.config={folder / 's3.json'}", f"-master.port={master}", f"-filer.port={filer}",
               f"-volume.port={volume}", "-volume.max=20", "-master.volumeSizeLimitMB=200"]
    for name in ("master", "filer", "volume", "s3"):
        command.append(f"-{name}.port.grpc={free_port()}")

    def bucket_is_there() -> bool:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
        client = boto3.client("s3", endpoint_url=location["endpoint_url"], region_name="us-east-1",
                              aws_access_key_id=access, aws_secret_access_key=secret)
        try:
            if "datos" not in [each["Name"] for each in client.list_buckets()["Buckets"]]:
                client.create_bucket(Bucket="datos")
            client.put_object(Bucket="datos", Key="arranque.txt", Body=b"x")
            return True
        except (BotoCoreError, ClientError):
            return False

    with storageweb(storage={"locations": [location], "shares": [share]}) as server:
        client = Client(server.url, server.token, "nube")

        def listing() -> tuple[int, float]:
            started = time.monotonic()
            return client.dav("PROPFIND", "", Depth="1")[0], time.monotonic() - started
        with running("seaweedfs", *command, port=port) as weed:
            check("SeaweedFS contesta", until(bucket_is_there, 60))
            files_work(client)
            weed.send_signal(signal.SIGSTOP)
            code, seconds = listing()
            check("si se queda colgado: 503 y sin esperar un minuto", code == 503 and seconds < 20,
                  (code, round(seconds)))
            codes = [client.ask("PROPFIND", "/dav/home/", Depth="1")[0] for _ in range(5)]
            check("lo demás sigue contestando", codes == [207] * 5, codes)
            weed.send_signal(signal.SIGCONT)
            check("al volver, vuelve", until(lambda: listing()[0] == 207, 90))
        code, seconds = listing()
        check("si se cae: 503 enseguida", code == 503 and seconds < 20, (code, round(seconds)))
        with running("seaweedfs-again", *command, port=port):
            check("al arrancarlo otra vez, vuelve", until(lambda: listing()[0] == 207, 120))


def network_disk() -> None:
    """Los archivos en un disco NFS y en otro SMB. Y si lo que está ahí es la base de datos: en NFS arranca y avisa; en
    SMB, SQLite no puede bloquearla, y se dice al arrancar."""
    for kind, expected in (("nfs", "nfs4"), ("smb", "cifs")):
        print(f" {kind}")
        disk = MOUNTS / kind
        homes = disk / f"homes-{secrets.token_hex(3)}"
        (homes / "load").mkdir(parents=True)
        with storageweb(storage={"home_template": f"{homes}/{{username}}"}) as server:
            files_work(Client(server.url, server.token, "home"))
        data = disk / f"data-{secrets.token_hex(3)}"
        code = ("import sys; from storageweb.core.diagnostics import network_disk; print(network_disk(sys.argv[1]))")
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        data.mkdir()
        said = subprocess.run([sys.executable, "-c", code, str(data / "storageweb.db")], capture_output=True, text=True,
                              env=env).stdout.strip()
        check(f"se reconoce como disco de red ({expected})", said == expected, said)
        if kind == "nfs":
            with storageweb(data_dir=str(data)) as server:
                client = Client(server.url, "", "home")
                cookie = load.session_cookie(server.url, "load", load.PASSWORD)
                page = client.ask("GET", "/admin/?view=pending", Cookie=cookie, Accept_Language="en")[2].decode()
                check("el Resumen avisa de que la base de datos está ahí", "The database is on a network disk" in page)
        else:
            config = WORK / "config-smb.json"
            config.write_text(json.dumps({"data_dir": str(data)}), encoding="utf-8")
            said = subprocess.run([sys.executable, "-m", "storageweb", "--config", str(config), "serve"], timeout=60,
                                  capture_output=True, text=True, env={**env, "LANG": "en"})
            check("no arranca, y dice por qué", said.returncode == 2 and "If it is on a network disk" in said.stderr
                  and "Traceback" not in said.stderr, said.stderr[-500:])
        shutil.rmtree(homes, ignore_errors=True)
        shutil.rmtree(data, ignore_errors=True)


def measure(name: str, *arguments: str, **env: str) -> None:
    """``tools/load.py``: sale la tabla, y falla si alguna petición falló. Las cifras se miran a mano."""
    done = subprocess.run([sys.executable, str(ROOT / "tools/load.py"), "--seconds", "5", *arguments],
                          capture_output=True, text=True, env={**os.environ, **env})
    (RESULTS / f"load-{name}.md").write_text(done.stdout + done.stderr, encoding="utf-8")
    rows = [line.split("|") for line in done.stdout.splitlines() if re.match(r"\| [a-z-]+ \| \d", line)]
    print("\n".join("        " + "|".join(row) for row in rows))
    bad = [(row[1].strip(), row[2].strip(), row[9].strip()) for row in rows
           if row[9].strip() != "0" or row[10].strip() != "0"]
    check(f"la prueba de carga ({name}), sin errores", done.returncode == 0 and rows and not bad,
          bad or done.stderr[-600:])


def load_all() -> None:
    """La prueba de carga entera, con el servidor aquí mismo. Tarda un cuarto de hora."""
    measure("direct", "--clients", "10,50,100,250")


GROUPS = {"litmus": litmus, "proxy": proxy, "s3": s3, "network-disk": network_disk, "tests": tests, "browser": browser,
          "load": load_all}


# --------------------------------------------------------------------------- como root: systemd y Docker

PROCESSES = 3
AS_SERVICE = {"STORAGEWEB_SERVER__PROCESSES": str(PROCESSES), "STORAGEWEB_COOKIE_SECURE": "false",
              "STORAGEWEB_BEHIND_PROXY": "false", "STORAGEWEB_SECURITY__WEBDAV_PASSWORDS_ENABLED": "true"}


def serving(main_pid: int) -> set[int]:
    """Los procesos que atienden: los que ha arrancado ``main_pid``."""
    found = set()
    for each in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            parent = int(re.search(r"^PPid:\s+(\d+)", (each / "status").read_text(), re.M)[1])
            if parent == main_pid and b"spawn_main" in (each / "cmdline").read_bytes():
                found.add(int(each.name))
    return found


def upload_while(client: Client, action) -> int:
    """Sube un archivo que tarda tres segundos en llegar, y a mitad hace ``action``. Lo que se contesta."""
    def slowly():
        for n in range(30):
            if n == 10:
                threading.Thread(target=action).start()
            time.sleep(.1)
            yield b"x" * 1000
    return client.dav("PUT", "a medias.bin", slowly(), Content_Length="30000")[0]


def lives_and_stops(port: int, main_pid: int, stop) -> None:
    """Con varios procesos: si uno muere entra otro, y al parar acaba lo que está llegando y no queda ninguno."""
    client = Client(f"http://127.0.0.1:{port}", "", "home")
    client.auth = "Basic " + base64.b64encode(f"load:{load.PASSWORD}".encode()).decode()
    check(f"arrancan {PROCESSES}", until(lambda: len(serving(main_pid)) == PROCESSES), serving(main_pid))
    files_work(client, large_mb=20)
    before = serving(main_pid)
    os.kill(min(before), signal.SIGKILL)
    check("si uno muere, entra otro", until(lambda: len(serving(main_pid) - before) == 1
                                            and len(serving(main_pid)) == PROCESSES), (before, serving(main_pid)))
    check("y se sigue contestando", {client.dav("PROPFIND", "", Depth="0")[0] for _n in range(20)} == {207})
    everyone = serving(main_pid)
    took: list[float] = []

    def stop_it() -> None:
        started = time.monotonic()
        stop()
        took.append(time.monotonic() - started)
    code = upload_while(client, stop_it)
    check("al parar, acaba lo que estaba llegando", code == 201, code)
    check("para en menos de 10 segundos", until(lambda: bool(took)) and took[0] < 10, took)
    check("no queda ninguno", not any(Path(f"/proc/{pid}").exists() for pid in {main_pid, *everyone}))


def systemd() -> None:
    """El servicio de los paquetes ``.deb`` y ``.rpm`` (``packaging/systemd``), con este código."""
    base, name, port = BASE / "service", "storageweb-check.service", free_port()
    shutil.rmtree(base, ignore_errors=True)
    for each in (base, base / "data", base / "files"):
        each.mkdir()
        shutil.chown(each, TEST_USER, TEST_USER)
    (base / "config.json").write_text(json.dumps({
        "server": {"host": "127.0.0.1", "port": port}, "data_dir": str(base / "data"),
        "storage": {"home_template": f"{base}/files/{{username}}"}}), encoding="utf-8")
    program = base / "storageweb"
    program.write_text(f'#!/bin/sh\nPYTHONPATH={ROOT / "src"} exec {sys.executable} -m storageweb "$@"\n', encoding="utf-8")
    program.chmod(0o755)
    text = (ROOT / "packaging" / "systemd" / "storageweb.service").read_text(encoding="utf-8")
    for key, value in {"APP_USER": TEST_USER, "APP_GROUP": TEST_USER, "CONF_DIR": base, "DATA_DIR": base / "data",
                       "STORAGE_DIR": base / "files", "STORAGEWEB_BIN": program}.items():
        text = text.replace(f"@{key}@", str(value))
    text = text.replace("[Service]\n", "[Service]\n" + "".join(f"Environment={k}={v}\n" for k, v in AS_SERVICE.items()))
    unit = Path("/run/systemd/system") / name             # ahí no queda nada al reiniciar
    started = time.time()

    def shown(what: str) -> str:
        return subprocess.run(["systemctl", "show", "-P", what, name], capture_output=True, text=True,
                              check=True).stdout.strip()
    unit.write_text(text, encoding="utf-8")
    try:
        subprocess.run(["runuser", "-u", TEST_USER, "--", str(program), "--config", str(base / "config.json"),
                        "user-create", "load", "--role", "admin", "--password-stdin"], input=f"{load.PASSWORD}\n", text=True,
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run(["systemctl", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "start", name], check=True)
        check("arranca", until(lambda: listening(port)))
        lives_and_stops(port, int(shown("MainPID")), lambda: subprocess.run(["systemctl", "stop", name], check=True))
        check("systemd lo da por bien parado", shown("Result") == "success" and shown("ActiveState") == "inactive",
              (shown("Result"), shown("ActiveState"), shown("ExecMainStatus")))
    finally:
        subprocess.run(["systemctl", "stop", name], check=False)
        # --merge: también si el equipo no tiene su número (/etc/machine-id vacío, en una plantilla)
        log = subprocess.run(["journalctl", "--merge", "-u", name, "--no-pager", "-o", "cat", "-S", f"@{started:.0f}"],
                             capture_output=True, text=True, check=False).stdout
        (RESULTS / "systemd.log").write_text(log, encoding="utf-8")
        unit.unlink(missing_ok=True)
        subprocess.run(["systemctl", "daemon-reload"], check=False)
        shutil.rmtree(base, ignore_errors=True)
    check("su registro se puede leer", "StorageWeb" in log, log[-500:] or "vacío")
    check("no ha dejado errores en su registro", "Traceback" not in log, log[-1500:])


def docker() -> None:
    """La imagen (``Dockerfile``), construida con este código. Si Docker estaba parado, se queda parado."""
    def run(*command: str, **options) -> str:
        return subprocess.run(["docker", *command], check=True, capture_output=True, text=True, **options).stdout.strip()
    was_on = subprocess.run(["systemctl", "is-active", "-q", "docker"], check=False).returncode == 0
    subprocess.run(["systemctl", "start", "docker"], check=True)
    name, port = "storageweb-check", free_port()
    try:
        with open(RESULTS / "docker-build.log", "w", encoding="utf-8") as log:
            built = subprocess.run(["docker", "build", "-t", name, str(ROOT)], stdout=log, stderr=log, check=False)
        check("se construye la imagen", built.returncode == 0, f"mira {log.name}")
        settings = {**AS_SERVICE, "STORAGEWEB_ADMIN_USER": "load", "STORAGEWEB_ADMIN_PASSWORD": load.PASSWORD}
        run("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:8080",
            *(word for key, value in settings.items() for word in ("-e", f"{key}={value}")), name)
        check("arranca", until(lambda: Client(f"http://127.0.0.1:{port}", "", "").ask("GET", "/healthz")[0] == 200, 60))
        lives_and_stops(port, int(run("inspect", "-f", "{{.State.Pid}}", name)), lambda: run("stop", name))
        code = run("inspect", "-f", "{{.State.ExitCode}}", name)
        check("el contenedor acaba bien", code == "0", code)
    finally:
        done = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=False)
        (RESULTS / "docker.log").write_text(done.stdout + done.stderr, encoding="utf-8")
        subprocess.run(["docker", "rm", "-f", "-v", name], check=False, capture_output=True)
        if not was_on:
            subprocess.run(["systemctl", "stop", "docker.socket", "docker", "containerd"], check=False)
    check("no ha dejado errores en su registro", "Traceback" not in done.stdout + done.stderr, done.stderr[-1500:])


ROOT_GROUPS = {"systemd": systemd, "docker": docker}


# --------------------------------------------------------------------------- como root: los discos y el usuario

@contextlib.contextmanager
def disks():
    """Una carpeta de este equipo, montada por NFS y por SMB en ``mounts``. Solo se ve desde aquí."""
    def run(*command: str, **options) -> None:
        subprocess.run(command, check=True, **options)
    source, password = BASE / "disk", secrets.token_hex(12)
    uid, gid = (subprocess.run(["id", flag, TEST_USER], capture_output=True, text=True, check=True).stdout.strip()
                for flag in ("-u", "-g"))
    for each in (source, source / "nfs", source / "smb", MOUNTS, MOUNTS / "nfs", MOUNTS / "smb"):
        each.mkdir(exist_ok=True)
        shutil.chown(each, TEST_USER, TEST_USER)
    samba, port = WORK / "samba", free_port()
    shutil.rmtree(samba, ignore_errors=True)
    samba.mkdir()
    config = samba / "smb.conf"
    config.write_text(f"[global]\ninterfaces = lo\nbind interfaces only = yes\nsmb ports = {port}\n"
                      f"security = user\nserver role = standalone server\ndisable netbios = yes\n"
                      f"private dir = {samba}\nlock directory = {samba}\nstate directory = {samba}\n"
                      f"cache directory = {samba}\npid directory = {samba}\nncalrpc dir = {samba}\n"
                      f"log file = {samba}/log\n"
                      f"passdb backend = tdbsam:{samba}/passdb.tdb\n"
                      f"[disk]\npath = {source}/smb\nread only = no\nvalid users = {TEST_USER}\n", encoding="utf-8")
    # nfsdcld arranca con el servidor NFS, no se para con él y, sin él, gasta un procesador entero
    were_off = [name for name in ("nfs-server", "nfsdcld")
                if subprocess.run(["systemctl", "is-active", "-q", name], check=False).returncode]
    mounted = []
    server = None
    try:
        run("systemctl", "start", "nfs-server")
        run("exportfs", "-o", f"rw,sync,no_subtree_check,all_squash,insecure,anonuid={uid},anongid={gid},fsid=77",
            f"127.0.0.1:{source}/nfs")
        run("mount", "-t", "nfs4", f"127.0.0.1:{source}/nfs", str(MOUNTS / "nfs"))
        mounted.append(MOUNTS / "nfs")
        run("smbpasswd", "-c", str(config), "-a", "-s", TEST_USER, input=f"{password}\n{password}\n", text=True,
            stdout=subprocess.DEVNULL)
        # smbd se para si se cierra su entrada y, al parar, manda SIGTERM a todo su grupo: que no sea el de este
        # programa
        server = subprocess.Popen(["smbd", "-F", "--no-process-group", "-s", str(config)], stdin=subprocess.DEVNULL,
                                  start_new_session=True)
        if not until(lambda: listening(port)):
            raise RuntimeError("Samba no ha arrancado")
        run("mount", "-t", "cifs", "//127.0.0.1/disk", str(MOUNTS / "smb"), "-o",
            f"port={port},username={TEST_USER},uid={uid},gid={gid}", env={**os.environ, "PASSWD": password})
        mounted.append(MOUNTS / "smb")
        yield
    finally:
        for each in reversed(mounted):
            if subprocess.run(["umount", str(each)], check=False).returncode:       # algo lo usa todavía
                run("umount", "-l", str(each))
        if server is not None:
            server.terminate()
            server.wait(20)
        subprocess.run(["exportfs", "-u", f"127.0.0.1:{source}/nfs"], check=False)
        if were_off:
            run("systemctl", "stop", *were_off)
        shutil.rmtree(source, ignore_errors=True)
        shutil.rmtree(MOUNTS, ignore_errors=True)


def as_root(names: list[str]) -> int:
    signal.signal(signal.SIGTERM, lambda *_args: sys.exit(143))     # si lo paran, también se desmonta
    for each in (WORK, RESULTS):
        shutil.rmtree(each, ignore_errors=True)
        each.mkdir()
        shutil.chown(each, TEST_USER, TEST_USER)
    failed = run_groups([name for name in names if name in ROOT_GROUPS], ROOT_GROUPS)
    names = [name for name in names if name in GROUPS]
    if not names:
        return failed
    with disks() if "network-disk" in names else contextlib.nullcontext():
        return subprocess.run(["runuser", "-u", TEST_USER, "--", "env", f"HOME={BASE / 'home'}", f"TMPDIR={WORK}",
                               f"BASE={BASE}", "PYTHONDONTWRITEBYTECODE=1", sys.executable, __file__, *names],
                              cwd=WORK, check=False).returncode or failed


def main() -> int:
    root = os.geteuid() == 0
    known = {**ROOT_GROUPS, **GROUPS} if root else GROUPS
    names = sys.argv[1:] or list(known)
    if unknown := set(names) - set(known):
        print(f"No hay grupo {', '.join(sorted(unknown))}: {', '.join(known)}", file=sys.stderr)
        return 2
    return as_root(names) if root else run_groups(names, GROUPS)


def run_groups(names: list[str], groups: dict) -> int:
    """Pasa esos grupos y dice los fallos: 1 si hay alguno."""
    if not names:
        return 0
    for name in names:
        started = time.monotonic()
        print(f"== {name}", flush=True)
        try:
            groups[name]()
        except (Exception, SystemExit) as exc:  # noqa: BLE001 (un grupo que no arranca no quita los demás)
            check(name, False, f"{type(exc).__name__}: {exc}")
        print(f"   {time.monotonic() - started:.0f} s", flush=True)
    print(f"\n{len(FAILED)} fallos" + "".join(f"\n  {each}" for each in FAILED) if FAILED else "\nTodo bien",
          flush=True)
    return int(bool(FAILED))


if __name__ == "__main__":
    sys.exit(main())
