"""Instalación de demostración con datos inventados y capturas de pantalla para la documentación.

    python tools/screenshots/demo.py              # crea la demo, saca las capturas y las deja en docs/img/
    python tools/screenshots/demo.py --serve      # solo la deja en marcha para verla en el navegador
    python tools/screenshots/demo.py --only uso/  # solo las capturas cuyo fichero empieza así
    python tools/screenshots/demo.py --out X --format png --styles   # para comparar un cambio de CSS: capturas
        # sin pérdida y, junto a cada una, el estilo calculado de cada elemento (.styles.json); compare_css.py X Y

Todo es inventado: personas, empresa, direcciones (rangos de documentación 192.0.2.0/24, 198.51.100.0/24 y
203.0.113.0/24) y el tenant de Entra ID. La demo vive en una carpeta temporal y no toca la instalación de
desarrollo. El proceso no puede conectarse fuera del propio equipo: ni siquiera llega a intentar hablar con
Microsoft con el tenant inventado.

Las capturas las hace ``capture.mjs`` (Node 18+, sin dependencias) manejando Microsoft Edge o Chrome sin
ventana por su protocolo de depuración. El navegador se busca en las rutas habituales o en ``STORAGEWEB_BROWSER``,
y Node en el PATH o en ``STORAGEWEB_NODE``.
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
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
import nodejs  # noqa: E402  (tools/nodejs.py: dónde están Node y el navegador)

PASSWORD = "demo-1234"
NOW = datetime.now(timezone.utc).replace(microsecond=0)
TENANT = "8f2a6c1e-4b7d-4e19-9a3c-5d0e7f1b2c48"   # inventados
CLIENT = "3c9e1f7a-2d4b-4a8e-b6f0-91c2d5e8a7b3"
# Los uid de los proveedores de inicio de sesión de la demo (fijos: las cuentas y los grupos los nombran por su clave,
# oidc-<uid> o saml-<uid>)
ENTRA_UID = "3f6a1c2e-8b4d-4e7a-9c1f-5d2b8e6a0c41"
KEYCLOAK_UID = "7b2e9d4a-1c6f-4a3b-8e5d-0f9c2a7b6e13"
GOOGLE_UID = "c4d8a2f1-6e3b-4f9a-b7c2-1e5d8a3f0b62"
FABRIKAM_UID = "e9a1b5c3-2d7f-4c8e-a6b4-3f1d9e5c7a28"
ADFS_UID = "5a3c7e1b-9d2f-4b6a-8c4e-2f7a1d9b3e56"
ENTRA_SAML_UID = "1d8f4b2a-7c3e-4a9d-b5f1-6e2c8a4d0b97"
LDAP_UID = "6e4e836f-340e-4c66-b29f-c55f007bcc41"


# El uid de la ubicación de la demo (las ubicaciones se identifican por un UUID): fijo, para que las capturas salgan
# iguales cada vez
NAS_UID = "5b1e7c2a-9d34-4f8e-a6b0-3c7d2e9f1a48"

def _block_outbound() -> None:
    """La demo no sale del equipo: cualquier conexión que no sea local falla al momento."""
    real = socket.create_connection

    def local_only(address, *args, **kwargs):
        host = str(address[0])
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise OSError(f"Conexión bloqueada en la demo: {host}")
        return real(address, *args, **kwargs)

    socket.create_connection = local_only


SERVER_ROOT = "/srv/storageweb"   # cómo se ven las carpetas en las pantallas (las de un servidor Linux)


def _fake_disk(base: Path) -> None:
    """Lo que se ve del disco es inventado: las carpetas aparecen bajo /srv/storageweb (de verdad están en la
    carpeta temporal de la demo) y el espacio libre es el de un disco de 2 TB, no el de este equipo."""
    from storageweb.core import backends, locations
    from storageweb.core.backends.local import LocalBackend

    def real(path) -> str:
        text = str(path).replace("\\", "/")
        if len(text) > 2 and text[1] == ":":   # en Windows la configuración la vuelve absoluta: «D:/srv/…»
            text = text[2:]
        return str(base / text[len(SERVER_ROOT):].lstrip("/")) if text.startswith(SERVER_ROOT) else str(path)

    # En Windows «/srv/…» no es absoluta (le falta la unidad) y la configuración la uniría a su carpeta
    from pathlib import PurePosixPath

    from storageweb.settings import loader
    resolve = loader._resolve  # noqa: SLF001
    loader._resolve = lambda base_dir, value: (PurePosixPath(value) if str(value).startswith(SERVER_ROOT)  # noqa: SLF001
                                               else resolve(base_dir, value))

    # Las carpetas permitidas (storage.allowed_folders) comparan la ruta real: las de /srv/storageweb, tal cual (en
    # Windows se les pegaría la unidad de cada sitio y no coincidirían)
    import posixpath

    from storageweb.settings import server_paths
    real_of = server_paths.real

    def shown_real(path) -> str:
        text = str(path).replace("\\", "/")
        if len(text) > 2 and text[1] == ":":
            text = text[2:]
        if not text.startswith(SERVER_ROOT):
            return real_of(path)
        return os.path.normcase(os.path.normpath(posixpath.normpath(text)))   # con el separador de este sistema
    server_paths.real = shown_real

    # Sistema → Carpetas del servidor comprueba cada carpeta en el disco: las de /srv/storageweb, en el disco de mentira
    # (y enseñadas tal cual, con el espacio de mentira de las demás capturas)
    from storageweb.core import server_folders
    check_of = server_folders.check

    def demo_check(path) -> dict:
        text = str(path).replace("\\", "/")
        if len(text) > 2 and text[1] == ":":
            text = text[2:]
        if not text.startswith(SERVER_ROOT):
            return check_of(path)
        out = {**check_of(real(path)), "shown": text, "written": ""}
        if out["exists"]:
            out.update(total=2 * 1024 ** 4, free=int(1.22 * 1024 ** 4))
        return out
    server_folders.check = demo_check

    backend_for, local_exists = backends.backend_for, locations.local_exists
    backends.backend_for = lambda location, path, staging: backend_for(location, real(path), staging)
    locations.local_exists = lambda location, path: local_exists(location, real(path))
    LocalBackend.space = lambda self, dir_rel="": {"total": 2 * 1024 ** 4, "free": int(1.22 * 1024 ** 4)}


def _ago(**delta) -> str:
    return (NOW - timedelta(**delta)).isoformat(timespec="seconds")


def _mockup_png(width: int = 1200, height: int = 760) -> bytes:
    """Una maqueta de página web (cabecera, portada, tres tarjetas y pie) como PNG, sin dependencias: lo que se ve
    en el visor de imágenes."""
    import struct
    import zlib

    rows = [bytearray(b"\xf4\xf6\xfb" * width) for _ in range(height)]

    def box(x, y, w, h, rgb):
        for row in rows[y:y + h]:
            row[x * 3:(x + w) * 3] = bytes(rgb) * w

    box(0, 0, width, 72, (31, 58, 95))                     # cabecera
    box(40, 22, 150, 28, (96, 165, 250))                   # logo
    for i in range(4):                                     # menú
        box(width - 520 + i * 120, 30, 90, 12, (203, 213, 225))
    box(0, 72, width, 300, (79, 124, 255))                 # portada
    box(80, 150, 560, 34, (255, 255, 255))
    box(80, 204, 420, 16, (219, 234, 254))
    box(80, 232, 380, 16, (219, 234, 254))
    box(80, 280, 170, 46, (255, 255, 255))                 # botón
    box(720, 120, 400, 210, (147, 197, 253))               # imagen de la portada
    for i in range(3):                                     # tarjetas
        x = 80 + i * 360
        box(x, 410, 320, 250, (255, 255, 255))
        box(x, 410, 320, 120, (226, 232, 240))
        box(x + 24, 554, 200, 16, (51, 65, 85))
        box(x + 24, 586, 260, 10, (148, 163, 184))
        box(x + 24, 606, 230, 10, (148, 163, 184))
    box(0, height - 60, width, 60, (30, 41, 59))           # pie
    raw = b"".join(b"\x00" + bytes(row) for row in rows)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _photo(name: str) -> bytes:
    """Una «foto» inventada (degradado con un sol y unas montañas) en JPEG, con Pillow si está; si no, ``b""``."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return b""
    import hashlib
    import io
    seed = hashlib.sha256(name.encode()).digest()
    width, height = 1200, 800
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    top, bottom = (40 + seed[0] % 60, 90 + seed[1] % 80, 160 + seed[2] % 80), (240, 190 + seed[3] % 40, 150)
    for y in range(height):
        k = y / height
        draw.line([(0, y), (width, y)], fill=tuple(int(a + (b - a) * k) for a, b in zip(top, bottom)))
    sun = 200 + seed[4] % 700
    draw.ellipse([sun, 140, sun + 140, 280], fill=(255, 236, 180))
    for i, shade in enumerate(((60, 80, 90), (40, 60, 70))):
        base = 520 + i * 90
        points = [(0, height)] + [(x, base - (seed[(x // 150 + i) % 32] % 160)) for x in range(0, width + 150, 150)]
        draw.polygon(points + [(width, height)], fill=shade)
    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=82)
    return buffer.getvalue()


DEMO_PREFIX = "storageweb-demo-"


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


def _file(path: Path, size: int, days: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        if path.name in TEXTS:            # lo que se abre en el visor necesita contenido de verdad
            fh.write(TEXTS[path.name].encode("utf-8"))
        elif path.suffix == ".png":       # el visor de imágenes, también
            fh.write(_mockup_png())
        elif path.suffix == ".jpg" and _photo(path.name):   # fotos de verdad: el explorador enseña su miniatura
            fh.write(_photo(path.name))
        else:
            fh.truncate(size)
    stamp = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (stamp, stamp))


def _folder(path: Path, days: float) -> None:
    path.mkdir(parents=True, exist_ok=True)
    stamp = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (stamp, stamp))


KB, MB = 1024, 1024 * 1024

# Carpetas y archivos: (ruta relativa, tamaño en bytes o None para carpeta, hace cuántos días)
HOME_ANA = [
    ("Documentos", None, 2), ("Documentos/Contratos", None, 9), ("Documentos/Informes", None, 3),
    ("Documentos/Contratos/Contrato mantenimiento 2026.pdf", 1_240 * KB, 9),
    ("Documentos/Contratos/Anexo condiciones.pdf", 380 * KB, 9),
    ("Documentos/Informes/Informe ventas octubre.pdf", 2_100 * KB, 3),
    ("Documentos/Informes/Informe ventas septiembre.pdf", 1_950 * KB, 33),
    ("Fotos", None, 12), ("Fotos/Evento aniversario", None, 12),
    ("Fotos/Evento aniversario/IMG_2041.jpg", 4_300 * KB, 12), ("Fotos/Evento aniversario/IMG_2042.jpg", 3_900 * KB, 12),
    ("Presentaciones", None, 5),
    ("Presentaciones/Presentación clientes.pptx", 18 * MB, 5),
    ("Informe trimestral T3.pdf", 2_450 * KB, 1),
    ("Presupuesto 2026.xlsx", 86 * KB, 0.2),
    ("Notas reunión dirección.docx", 45 * KB, 0.8),
    ("Logo empresa.svg", 12 * KB, 40),
    ("Fotos evento.zip", 96 * MB, 12),
    ("Plan de proyecto.md", 6 * KB, 2),
    ("Registro de copias.log", 18 * KB, 0.4),
]

# Contenido de los archivos que se ven en el visor (el resto son ceros del tamaño indicado)
TEXTS = {
    "publicar.py": '''"""Publica la web corporativa: genera las páginas y las sube al servidor."""
from pathlib import Path
import subprocess

DESTINO = "web01.ejemplo.local:/srv/www"   # servidor de producción
PAGINAS = Path("salida")


def construir(borradores: bool = False) -> int:
    """Genera las páginas en «salida/» y devuelve cuántas hay."""
    args = ["hugo", "--minify"]
    if borradores:
        args.append("--buildDrafts")
    subprocess.run(args, check=True)
    return sum(1 for _ in PAGINAS.rglob("*.html"))


def publicar() -> None:
    total = construir()
    print(f"Subiendo {total} páginas a {DESTINO}…")
    subprocess.run(["rsync", "-az", "--delete", f"{PAGINAS}/", DESTINO], check=True)


if __name__ == "__main__":
    publicar()
''',
    "Plan de proyecto.md": """# Plan de proyecto: web corporativa

Renovación de la web de la empresa para el primer trimestre de 2027. Responsable: **Ana García**;
seguimiento cada lunes con dirección.

## Objetivos

- Una web más rápida y pensada para el móvil.
- El catálogo con los productos de 2026.
- El formulario de contacto conectado con el CRM.

## Cómo se publica

```mermaid
flowchart LR
    M[Maquetas] --> D[Desarrollo]
    D --> P{¿Pruebas bien?}
    P -- Sí --> L[Lanzamiento]
    P -- No --> D
```

## Calendario

| Fase | Fechas | Estado |
|------|--------|--------|
| Maquetas | 3 al 21 de noviembre | Hecho |
| Desarrollo | 24 de noviembre al 30 de enero | En curso |
| Pruebas y lanzamiento | Febrero | Pendiente |

## Tareas de esta semana

- [x] Revisar las maquetas con dirección
- [x] Elegir el alojamiento
- [ ] Preparar los textos del catálogo
- [ ] Probar el formulario con el CRM

## Publicar en pruebas

Desde el servidor de desarrollo:

```bash
./publicar.sh --entorno pruebas --avisar equipo-web
```

> **Antes de publicar**, revisa que el informe de ventas de octubre
> ([Documentos/Informes](Documentos/Informes/Informe%20ventas%20octubre.pdf)) tenga las cifras cerradas.

## Riesgos

1. Que el catálogo no esté a tiempo: se publica primero sin él.
2. Que el CRM cambie su API en enero: el proveedor lo confirma el día 15.
""",
    "Registro de copias.log": "\n".join([
        "2026-11-20 02:00:01 INFO  Copia diaria iniciada (destino: NAS de la oficina)",
        "2026-11-20 02:00:01 INFO  Base de datos: 4,2 MB copiados",
        "2026-11-20 02:00:03 INFO  Carpetas personales: 18 usuarios, 1.284 archivos nuevos o cambiados",
        "2026-11-20 02:03:47 WARN  «Fotos evento.zip» cambió mientras se copiaba; se copiará en la próxima",
        "2026-11-20 02:03:48 INFO  Carpetas compartidas: proyectos, contabilidad, plantillas",
        "2026-11-20 02:05:12 ERROR No se pudo leer «Catálogo 2026.indd»: el archivo está bloqueado por otro programa",
        "2026-11-20 02:05:12 INFO  Se reintentará a las 03:00",
        "2026-11-20 02:05:13 INFO  Copia diaria terminada: 2,1 GB en 5 min 12 s, 1 aviso, 1 error",
        "2026-11-20 03:00:02 INFO  Reintento: «Catálogo 2026.indd» copiado (48 MB)",
        "2026-11-20 03:00:02 INFO  Copias guardadas: 14 diarias, 8 semanales, 12 mensuales",
    ]) + "\n",
}
SHARES = {
    "proyectos": [
        ("Web corporativa", None, 1), ("Web corporativa/Maquetas", None, 1),
        ("Web corporativa/Maquetas/Inicio v3.png", 1_800 * KB, 1),
        ("Web corporativa/Briefing web.pdf", 640 * KB, 20),
        ("Web corporativa/publicar.py", 2 * KB, 1),
        ("Campaña primavera", None, 4), ("Campaña primavera/Carteles.psd", 210 * MB, 4),
        ("Catálogo 2026", None, 15), ("Catálogo 2026/Catálogo 2026.indd", 48 * MB, 15),
        ("Calendario de entregas.xlsx", 64 * KB, 0.5),
        ("Briefing cliente Norte.pdf", 820 * KB, 6),
        # Copias de lo que Ana tiene en su carpeta (el mismo contenido): Buscar → Duplicados
        ("Documentación", None, 8), ("Documentación/Contrato mantenimiento 2026.pdf", 1_240 * KB, 8),
        ("Documentación/Presentación clientes (copia).pptx", 18 * MB, 4),
        ("Presentación clientes.pptx", 18 * MB, 3), ("Web corporativa/Maquetas/IMG_2041.jpg", 4_300 * KB, 11),
    ],
    "contabilidad": [
        ("Facturas 2026", None, 2), ("Facturas 2026/F-2026-0412.pdf", 120 * KB, 2),
        ("Facturas 2026/F-2026-0413.pdf", 118 * KB, 1),
        ("Cierre trimestral T3.xlsx", 340 * KB, 10), ("Presupuesto 2026 (aprobado).xlsx", 92 * KB, 25),
    ],
    "plantillas": [
        ("Carta corporativa.docx", 54 * KB, 60), ("Presentación corporativa.potx", 2_300 * KB, 60),
        ("Hoja de gastos.xlsx", 38 * KB, 90), ("Manual de marca.pdf", 6_400 * KB, 120),
    ],
    "marketing": [
        ("Redes sociales", None, 3), ("Redes sociales/Publicaciones noviembre.xlsx", 72 * KB, 3),
        ("Fotos producto", None, 8), ("Fotos producto/Producto A.jpg", 3_100 * KB, 8),
        ("Plan de marketing 2026.pdf", 1_600 * KB, 14),
    ],
}

# (usuario, nombre, email, origen, rol, grupos de Entra o locales, opciones)
USERS = [
    ("ana.garcia", "Ana García", "ana.garcia@ejemplo.com", "local", "admin", {"quota_mb": 2048}),
    ("luis.martin", "Luis Martín", "luis.martin@ejemplo.com", "local", "user", {}),
    ("marta.lopez@ejemplo.com", "Marta López", "marta.lopez@ejemplo.com", f"oidc-{ENTRA_UID}", "user",
     {"external_id": "a41f7c02-9d3e-4b8a-8c51-2e6f0b9d7a14"}),
    ("javier.moreno@ejemplo.com", "Javier Moreno", "javier.moreno@ejemplo.com", f"oidc-{ENTRA_UID}", "admin",
     {"external_id": "c7d2e9a1-5b4f-4c3e-9f08-7a1b6d2e4c95"}),
    ("pedro.sanz", "Pedro Sanz", None, "pam", "user", {}),
    ("elena.navarro", "Elena Navarro", "elena.navarro@ejemplo.com", "local", "user", {"quota_mb": 1024}),
    ("carlos.diaz", "Carlos Díaz", "carlos.diaz@ejemplo.com", "local", "user", {}),
    ("sofia.ruiz", "Sofía Ruiz", "sofia.ruiz@ejemplo.com", "local", "user", {"enabled": False}),
    ("raul.gil", "Raúl Gil", "raul.gil@ejemplo.com", f"oidc-{KEYCLOAK_UID}", "user",
     {"external_id": "f3a28c41-6d0e-4b7a-9e15-2c8d4a7b0f63"}),
    ("irene.vidal", "Irene Vidal", "irene.vidal@ejemplo.com", f"saml-{ADFS_UID}", "user",
     {"external_id": r"FABRICA\irene.vidal"}),
    ("tomas.vega", "Tomás Vega", "tomas.vega@ejemplo.com", f"ldap-{LDAP_UID}", "user",
     {"external_id": "2b7d4f1a-8c3e-4d6b-9a05-6e1f3c8b2d47"}),
]
GROUPS = [
    # (identificador, nombre, descripción, origen, id externo, miembros)
    ("diseno", "Diseño", "Equipo de diseño gráfico y web", "local", None, ["luis.martin", "elena.navarro"]),
    ("comerciales", "Comerciales", "Equipo comercial", "local", None, ["carlos.diaz", "elena.navarro", "sofia.ruiz"]),
    ("contabilidad", "Contabilidad", "Administración y contabilidad", f"oidc-{ENTRA_UID}", "5e8b1d3c-7a2f-4c6e-b9d0-3f1a8e2c6b47",
     ["marta.lopez@ejemplo.com"]),
    ("direccion", "Dirección", "Comité de dirección", f"oidc-{ENTRA_UID}", "9b4c2e7f-1d8a-4f3b-a6e5-0c7d9f2b1e83",
     ["javier.moreno@ejemplo.com"]),
]
AUDIT = [
    # (hace cuántos minutos, usuario, acción, objetivo, ip, detalle)
    (2, "ana.garcia", "download", "home:/Plan de proyecto.md", "192.0.2.15", "view"),
    (7, "ana.garcia", "download", "home:/Registro de copias.log", "192.0.2.15", "view"),
    (26, "ana.garcia", "download", "home:/Documentos/Informes/Informe ventas octubre.pdf", "192.0.2.15", None),
    (70, "ana.garcia", "download", "proyectos:/Web corporativa/Briefing web.pdf", "192.0.2.15", None),
    (4, "ana.garcia", "upload", "home:/Presupuesto 2026.xlsx", "192.0.2.15", None),
    (11, "marta.lopez@ejemplo.com", "login", None, "198.51.100.23", f"oidc-{ENTRA_UID}+mfa"),
    (12, "marta.lopez@ejemplo.com", "download", "contabilidad:/Cierre trimestral T3.xlsx", "198.51.100.23", None),
    (35, "luis.martin", "upload", "proyectos:/Web corporativa/Maquetas/Inicio v3.png", "192.0.2.41", None),
    (58, "ana.garcia", "share_updated", "proyectos", "192.0.2.15", None),
    (95, "carlos.diaz", "login_failed", None, "203.0.113.50", None),
    (96, "carlos.diaz", "login", None, "192.0.2.77", "local"),
    (140, "ana.garcia", "api_token_created", "Visual Studio Code (PORTATIL-ANA)", "192.0.2.15", "connect"),
    (2000, "javier.moreno@ejemplo.com", "api_token_created", "Visual Studio Code (MAC-JAVIER)", "198.51.100.40",
     "connect-desktop"),
    (300, "javier.moreno@ejemplo.com", "login", None, "198.51.100.40", f"oidc-{ENTRA_UID}"),
    (180, "raul.gil", "login", None, "192.0.2.60", f"oidc-{KEYCLOAK_UID}+mfa"),
    (95, "irene.vidal", "login", None, "192.0.2.75", f"saml-{ADFS_UID}+mfa"),
    (420, "ana.garcia", "user_created", "elena.navarro", "192.0.2.15", None),
    (600, "elena.navarro", "mkdir", "marketing:/Redes sociales", "192.0.2.88", None),
    (1500, None, "ip_banned", "203.0.113.50", None, "automatic"),
    (2900, "ana.garcia", "backup_created", "storageweb-backup.tar.gz", "192.0.2.15", None),
    (4300, "ana.garcia", "settings_updated", "general", "192.0.2.15", None),
]
# Seguridad → Bloqueos → Ahora: intentos fallidos repartidos por el día y, hace unas diez horas, una ráfaga desde una
# dirección que acaba bloqueada sola
AUDIT += [(m, "ana.garcia", "login_failed", None, "198.51.100.77", None) for m in (180, 390, 395, 760, 1210, 1330)]
AUDIT += [(m, "luis.martin", "mfa_failed", None, "192.0.2.41", None) for m in (250, 1020)]
AUDIT += [(612 - n, "admin", "login_failed", None, "203.0.113.58", None) for n in range(23)]
AUDIT += [(589, None, "ip_banned", "203.0.113.58", "203.0.113.58", "auto:login_failed:20")]
AUDIT += [(m, "luis.martin", "login_failed", None, "198.51.100.120", "webdav:bad_password") for m in (130, 131, 132, 860)]
AUDIT += [(m, None, "link_password_failed", "proyectos:/Briefing", "192.0.2.200", "link=demo") for m in (330, 333, 1100)]
AUDIT += [(m, None, "csrf_rejected", None, "198.51.100.33", None) for m in (470, 1260)]
AUDIT += [(m, "root", "login_failed", None, "203.0.113.90", None) for m in (60, 61, 62, 63, 700)]
# Seguridad → Aplicaciones y API → Ahora: un mes de lo que hacen los programas (la unidad de red, VS Code y un script)
AUDIT += [(d * 1440 + 120 + n * 7, "elena.navarro", "download", f"marketing:/Fotos/IMG_{d:02d}{n}.jpg", "203.0.113.44",
           "webdav token=Unidad de red casa") for d in range(30) for n in range((d * 7) % 9 + 2)]
AUDIT += [(d * 1440 + 300 + n * 11, "ana.garcia", "upload", f"home:/Proyectos/web/src/app{n}.js", "192.0.2.15",
           "webdav token=Visual Studio Code (PORTATIL-ANA)") for d in range(0, 30, 2) for n in range((d * 5) % 7 + 1)]
AUDIT += [(d * 1440 + 180, "luis.martin", "upload", f"proyectos:/Copias/noche-{d:02d}.zip", "198.51.100.120",
           "token=Copias nocturnas") for d in range(30)]


def build(base: Path, port: int) -> Path:
    """Crea la configuración, los ajustes, las cuentas, los archivos y el historial. Devuelve el config.json."""
    from storageweb import create_app
    from storageweb.core import groups as group_core
    from storageweb.core import ipban, tokens
    from storageweb.db.repositories import audit, sessions, users
    from storageweb.settings import store
    from storageweb.web.context import get_db
    from werkzeug.security import generate_password_hash

    data, homes, shares = base / "data", base / "homes", base / "shares"
    shown = SERVER_ROOT  # las rutas que se guardan y se ven; _fake_disk las lleva a la carpeta temporal
    config = base / "config.json"
    config.write_text(json.dumps({
        # Como detrás de un proxy HTTPS: capture.mjs manda X-Forwarded-Proto y la IP del cliente
        "server": {"host": "127.0.0.1", "port": port, "behind_proxy": True},
        "data_dir": str(data), "secret_key": "demo-" + "x" * 40,
        "session": {"lifetime_hours": 24, "cookie_secure": True},
    }), encoding="utf-8")

    trees = [(homes / "ana.garcia", HOME_ANA)] + [(shares / name, items) for name, items in SHARES.items()]
    for top, items in trees:
        for rel, size, days in items:
            if size is not None:
                _file(top / rel, size, days)
        # Las carpetas, al final y de dentro afuera: crear archivos dentro les cambiaría la fecha
        for rel, size, days in sorted(items, key=lambda i: -i[0].count("/")):
            if size is None:
                _folder(top / rel, days)
    for user in ("luis.martin", "elena.navarro", "carlos.diaz"):
        _file(homes / user / "Notas.txt", 3 * KB, 7)

    # Sin «users» una carpeta está abierta a todos (como en config.json): las de grupos llevan users=[]. Los grupos se
    # escriben aquí por su clave de GROUPS y se cambian por su uid al crearlos
    share = lambda name, label, **kw: {"name": name, "label": label, "path": f"{shown}/shares/{name}", **kw}  # noqa: E731
    doc = {
        "app_name": "StorageWeb", "default_locale": "es",
        "network": {"public_url": "https://archivos.ejemplo.com"},
        "auth": {"pam": {"enabled": True, "allowed_groups": ["users"], "role_mappings": {"wheel": "admin", "developers": "user"}},
            # Los proveedores OAuth2 / OIDC: el Entra ID de la empresa (con sus App Roles de serie y el grupo de
            # Dirección como administradores), el Keycloak de la empresa (encendido, con su descubrimiento ya probado:
            # _fake_oidc), Google (recién añadido y apagado) y otro Entra ID, el de una empresa del grupo
            "oidc": {"providers": [
                {"uid": ENTRA_UID, "label": "Entra ID", "preset": "entraid", "enabled": True, "tenant_id": TENANT,
                 "client_id": CLIENT, "client_secret": "demo-secreto",
                 "secret_expires": (NOW + timedelta(days=210)).isoformat(timespec="seconds"),
                 "role_mappings": {"StorageWeb.Admin": "admin", "StorageWeb.User": "user", "StorageWeb.None": "none",
                                   "9b4c2e7f-1d8a-4f3b-a6e5-0c7d9f2b1e83": "admin"}},
                {"uid": KEYCLOAK_UID, "label": "Keycloak", "preset": "keycloak", "enabled": True, "issuer": OIDC_ISSUER,
                 "client_id": "storageweb", "client_secret": "demo-secreto", "groups_claim": "groups",
                 "allowed_groups": ["/empleados"], "role_mappings": {"/empleados": "user", "/sistemas": "admin"}},
                {"uid": GOOGLE_UID, "label": "Google", "preset": "google", "issuer": "https://accounts.google.com",
                 "username_claim": "email", "groups_claim": "",
                 "client_id": "123456789012-demo.apps.googleusercontent.com"},
                {"uid": FABRIKAM_UID, "label": "Fabrikam", "preset": "entraid", "enabled": True,
                 "tenant_id": "4c2f8e1a-9b3d-4e7f-a1c5-6d8b2e0f9a37", "client_id": "8e1b5d2c-3f4a-4b6e-9c7d-1a2b3c4d5e6f",
                 "client_secret": "demo-secreto",
                 "secret_expires": (NOW + timedelta(days=400)).isoformat(timespec="seconds")}]},
            # Y por SAML 2.0, el AD FS de la fábrica (sus metadatos y certificados, hechos al montar la demo)
            # y un Entra ID por SAML recién dado de alta, sin su aplicación todavía (su asistente la registra)
            "saml": {"providers": [_demo_saml(), {
                "uid": ENTRA_SAML_UID, "label": "Entra ID (SAML)", "preset": "entraid",
                "email_attribute": SAML_EMAIL, "groups_attribute": f"{SAML_ROLE_BASE}/groups",
                "name_attribute": "http://schemas.microsoft.com/identity/claims/displayname",
                "roles_attribute": f"{SAML_ROLE_BASE}/role"}]},
            # Y el Active Directory de la oficina, por LDAP (usuario y contraseña; abrir su pestaña no conecta)
            "ldap": {"providers": [{
                "uid": LDAP_UID, "label": "Active Directory de la oficina", "preset": "ad", "enabled": True,
                "server": "dc1.oficina.local dc2.oficina.local", "security": "ldaps", "base_dn": "DC=oficina,DC=local",
                "bind_dn": "CN=storageweb,OU=Servicios,DC=oficina,DC=local", "bind_password": "demo-secreto",
                "allowed_groups": ["storageweb"], "role_mappings": {"storageweb": "user", "domain admins": "admin"}}]}},
        "storage": {
            "home_template": f"{shown}/homes/{{username}}", "home_quota_mb": 5120,
            "hidden": ["Thumbs.db", "*.tmp"],
            # El índice de búsqueda (con sus huellas): Buscar → Duplicados y Sistema → Buscador con sus cifras
            "search_engine": "index",
            "shares": [
                share("proyectos", "Proyectos", users=["ana.garcia"], groups=["diseno", "comerciales"], quota_mb=20480),
                share("contabilidad", "Contabilidad", users=[], groups=["contabilidad", "direccion"],
                      read_only_groups=["direccion"]),
                share("plantillas", "Plantillas", users=["*"], read_only_users=["*"]),
                share("marketing", "Marketing", users=[], groups=["comerciales", "diseno"]),
            ],
            "locations": [
                {"uid": NAS_UID, "type": "smb", "label": "NAS de la oficina", "server": "nas.ejemplo.local",
                 "share": "datos", "username": "storageweb", "password": "demo-secreto",
                 "search": "off"},       # (no existe: el índice no intenta listarlo)
            ],
            "group_quotas": {"diseno": 10240},
            "allowed_folders": [shown],
        },
        "security": {"password_blocklist": ["ejemplo"]},
        # Correo, Teams y Telegram encendidos (la demo no sale del equipo: lo enviado es un historial inventado)
        "notifications": {
            "email": {"enabled": True, "method": "graph", "graph_auth": "app", "graph_tenant": TENANT,
                      "graph_client_id": "5d1c7e2a-9b3f-4c8d-a6e1-2f4b8c0d9e17", "graph_client_secret": "demo-secreto",
                      "graph_secret_expires": (NOW + timedelta(days=540)).isoformat(timespec="seconds"),
                      "sender": "avisos@ejemplo.com", "to": ["sistemas@ejemplo.com"]},
            "teams": {"enabled": True, "url": "https://ejemplo.webhook.office.com/workflows/demo"},
            "telegram": {"enabled": True, "token": "7000000001:AAH-demo-token-inventado-0123456789", "chats": ["-1001234567890"]},
            "events": {"user_created": ["teams"], "admin_sign_in": ["email"]},
        },
        # El SIEM: a un colector que no hay (en este equipo, nada escucha en ese puerto): Auditoría → SIEM enseña
        # cómo va el envío y por qué no llega, sin salir del equipo
        "audit": {"syslog": "tls://127.0.0.1:6514", "syslog_format": "cef", "forward_min_level": "info",
                  # se guarda desde Información: Ajustes → Niveles enseña tachada la Depuración en lo que ve cada persona
                  "min_level": "info", "own_activity_level": "info"},
        "maintenance": {"audit_retention_days": 365, "backup_keep": 7,
                        # el tenant es inventado: no se revisan las cuentas; la copia, cada día a las 03:00
                        "schedule": {"directory_sync": 0, "backup": 1440}, "schedule_at": {"backup": "03:00"}},
    }

    app = create_app(str(config))
    with app.app_context():
        conn = get_db()
        # Carpetas, ubicaciones y cuotas van a sus tablas, al final (las cuotas de grupo necesitan los grupos)
        entities = {k: doc["storage"].pop(k) for k in ("shares", "locations", "group_quotas")}
        store.put_doc(conn, "default", doc, "demo")
        # Los proveedores de la lista (Entra ID…) son formas de entrar desde que se leen los ajustes: sus grupos, abajo,
        # necesitan que existan (la web lo hace antes de cada petición)
        from storageweb import providers
        from storageweb.web.context import invalidate_settings, settings
        invalidate_settings()
        providers.sync(settings())

        ids = {}
        for username, name, email, source, role, extra in USERS:
            extra = dict(extra)
            quota = extra.pop("quota_mb", None)
            pw = generate_password_hash(PASSWORD) if source == "local" else None
            uid = users.create(conn, username=username, source=source, role=role, password_hash=pw,
                               display_name=name, email=email, **extra)
            users.update(conn, uid, locale="es", theme="system", last_login=_ago(hours=len(ids) * 7 + 1),
                         **({"quota_mb": quota} if quota else {}))
            ids[username] = uid
        group_uids = {}  # los grupos se nombran por su uid (ADR 0023): las carpetas y las cuotas, abajo, lo usan
        for name, label, description, source, external, members in GROUPS:
            gid = group_core.create_group(conn, label=label, description=description, source=source,
                                          external_id=external)
            group = group_core.get_by_id(conn, gid)
            group_uids[name] = group["uid"]
            for member in members:
                if source == "local":
                    group_core.add_member(conn, group, users.get_by_id(conn, ids[member]))
                else:  # los de Entra ID llegan con el inicio de sesión, como en la realidad
                    group_core.sync_external(conn, ids[member], source, [external])
        for item in entities["shares"]:
            for key in ("groups", "read_only_groups"):
                item[key] = [group_uids.get(g, g) for g in item.get(key, [])]
        entities["group_quotas"] = {group_uids[g]: mb for g, mb in entities["group_quotas"].items()}
        store.apply_entities(conn, "default", store.read_entities(conn, "default"), entities, "demo")

        for username, agent, ip, hours in (("luis.martin", "Firefox en Windows", "192.0.2.41", 1),
                                           ("marta.lopez@ejemplo.com", "Edge en Windows", "198.51.100.23", 0.2),
                                           ("javier.moreno@ejemplo.com", "Safari en macOS", "198.51.100.40", 5)):
            sid = f"demo-{username}"
            sessions.create(conn, sid, ids[username], ip, agent)
            conn.execute("UPDATE sessions SET created_at = ?, last_seen = ? WHERE id = ?",
                         (_ago(hours=hours + 2), _ago(hours=hours), sid))
        ana = users.get_by_id(conn, ids["ana.garcia"])
        # Aplicaciones y API: tokens con su último uso y el programa con que se usaron (api_tokens.last_agent)
        for who, name, scope, days, used, ip, agent in (
                ("ana.garcia", "Visual Studio Code (PORTATIL-ANA)", "write", 90, 0.1, "192.0.2.15", "node"),
                ("ana.garcia", "Script de copias", "read", 90, 30, "192.0.2.15", "python-requests/2.32"),
                ("luis.martin", "Copias nocturnas", "write", 365, 3, "198.51.100.120", "rclone/v1.68.1"),
                ("elena.navarro", "Unidad de red casa", "read", 365, 2, "203.0.113.44",
                 "Microsoft-WebDAV-MiniRedir/10.0.22631"),
                ("javier.moreno@ejemplo.com", "Visual Studio Code (MAC-JAVIER)", "write", 90, 26, "198.51.100.40", "node"),
                ("carlos.diaz", "Script viejo", "read", 0, 24 * 140, None, "curl/8.4.0")):
            _plain, tid = tokens.create(conn, users.get_by_id(conn, ids[who]), name=name, scope=scope, days=days)
            conn.execute("UPDATE api_tokens SET last_used_at = ?, last_ip = ?, last_agent = ?, created_at = ? WHERE id = ?",
                         (_ago(hours=used), ip, agent, _ago(hours=used + 200), tid))
        conn.commit()

        # Verificación en dos pasos: Luis la tiene (pantalla del código al entrar) y Ana, un alta a medias (el QR)
        from storageweb.core import mfa
        from storageweb.core.mfa import totp
        key = app.extensions["storageweb.runtime"].secrets_key
        luis = users.get_by_id(conn, ids["luis.martin"])
        setup = mfa.enroll_begin(conn, key, luis, "StorageWeb")
        mfa.enroll_confirm(conn, key, luis, totp.code_at(setup["secret"], totp.current_step()))
        mfa.enroll_begin(conn, key, ana, "StorageWeb")

        from storageweb.db.repositories import favorites
        for root, rel, is_dir in (("home", "Documentos/Informes", True), ("proyectos", "Web corporativa", True),
                                  ("home", "Plan de proyecto.md", False)):
            favorites.add(conn, ana["id"], root, rel, is_dir)

        ipban.allow(conn, "192.0.2.0/24", by="ana.garcia", reason="Oficina central")
        ipban.ban(conn, "203.0.113.0/24", by="ana.garcia", reason="Intentos de acceso repetidos")

        for minutes, username, action, target, ip, detail in sorted(AUDIT, key=lambda a: -a[0]):  # en orden
            audit.log(conn, action, target, username=username, ip=ip, detail=detail)
            conn.execute("UPDATE audit_log SET ts = ? WHERE id = (SELECT MAX(id) FROM audit_log)",
                         (_ago(minutes=minutes),))
        _demo_saml_seen(conn)
        conn.commit()
        _demo_recent(conn)
        _demo_search_history(conn)

        from storageweb.core import backups, maintenance
        runtime = app.extensions["storageweb.runtime"]
        backups.create_backup(runtime.current(conn), prune=False)
        _fake_advisories(conn)
        _demo_links(app, conn, runtime, ids)
        _demo_trash(conn, runtime, ids, homes, shares)
        _demo_roles(conn, ids)
        _demo_maintenance(conn, runtime)
        _demo_integrity(conn, runtime)
        # (el archivo del enlace de la demo, fuera de la cuarentena: si no, su página diría «no disponible»)
        conn.execute("UPDATE integrity_events SET state = 'accepted', closed_at = ?, closed_by = 'ana.garcia' "
                     "WHERE rel = 'Web corporativa/Briefing web.pdf' AND state = 'open'", (_ago(minutes=1),))
        conn.commit()
        _demo_notifications(conn, ids)
    return config


def _demo_notifications(conn, ids) -> None:
    """El historial de *Sistema → Notificaciones*: unos envíos ya hechos (la demo no puede enviar nada)."""
    from storageweb.core.notify.delivery import HEALTH_KEY
    from storageweb.core import backups, maintenance
    from storageweb.core import notify
    from storageweb.db.repositories import notifications as repo
    from storageweb.db.repositories import users

    # Ana tiene su Telegram vinculado y elige por dónde le llega cada aviso (Mi perfil → Notificaciones)
    users.update(conn, ids["ana.garcia"], telegram_chat="5550001")
    notify.save_choices(conn, users.get_by_id(conn, ids["ana.garcia"]),
                        {"link_upload": ["email", "telegram"], "link_download": ["telegram"], "link_expiring": ["email"],
                         "new_sign_in": ["email", "telegram"], "account_security": ["email", "telegram"],
                         "quota_near": ["email"]}, ["email", "telegram"])

    def audit_event(minutes, action, target, user=None, ip=None, detail=None, level="info"):
        return {"kind": "audit", "event": {"ts": _ago(minutes=minutes), "level": level, "user": user,
                                           "action": action, "target": target, "ip": ip, "detail": detail}}
    rows = [
        (2900, "user_created", "teams", "admin", None, audit_event(2900, "user_created", "carlos.diaz",
                                                                   "ana.garcia", "192.0.2.15", "local:user"),
         "sent", "Teams", None),
        (1500, "alert", "email", "admin", None, {"kind": "alert", "state": "new", "key": "backup_stale",
                                                 "title": "Las copias automáticas no se están haciendo",
                                                 "level": "warn", "page": "backups"},
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (1500, "alert", "teams", "admin", None, {"kind": "alert", "state": "new", "key": "backup_stale",
                                                 "title": "Las copias automáticas no se están haciendo",
                                                 "level": "warn", "page": "backups"}, "sent", "Teams", None),
        (300, "link_upload", "email", "user", ids["luis.martin"],
         audit_event(300, "link_upload", "home:/Recibido/Factura 2026-118.pdf", None, "198.51.100.77",
                     "link=4f2a91c0 owner=luis.martin 482133"), "sent", "luis.martin@ejemplo.com", None),
        (95, "ip_banned", "email", "admin", None,
         audit_event(95, "ip_banned", "203.0.113.58", None, "203.0.113.58", "auto:login_failed:20", "critical"),
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (95, "ip_banned", "teams", "admin", None,
         audit_event(95, "ip_banned", "203.0.113.58", None, "203.0.113.58", "auto:login_failed:20", "critical"),
         "sent", "Teams", None),
        # Seguridad → Bloqueos → Avisos: un nombre trampa y una entrada bloqueada (Teams no llegó una vez)
        (620, "account_locked", "email", "admin", None,
         audit_event(620, "login_blocked", None, "pedro.sanz", "198.51.100.44", None, "critical"),
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (620, "account_locked", "teams", "admin", None,
         audit_event(620, "login_blocked", None, "pedro.sanz", "198.51.100.44", None, "critical"),
         "failed", "Teams", "HTTP 502"),
        (25, "ip_banned", "email", "admin", None,
         audit_event(25, "ip_banned", "198.51.100.23", None, "198.51.100.23", "auto:trap:admin", "critical"),
         "sent", "sistemas@ejemplo.com, ana.garcia@ejemplo.com", None),
        (25, "ip_banned", "teams", "admin", None,
         audit_event(25, "ip_banned", "198.51.100.23", None, "198.51.100.23", "auto:trap:admin", "critical"),
         "sent", "Teams", None),
        (40, "new_sign_in", "email", "user", ids["elena.navarro"],
         audit_event(40, "login", None, "elena.navarro", "198.51.100.31", "local"), "skipped", None,
         "not wanted"),
    ]
    for minutes, event, channel, audience, user_id, payload, state, recipient, error in rows:
        rid = repo.add(conn, event, channel, audience, payload, user_id=user_id)
        conn.execute("""UPDATE notifications SET created_at = ?, state = ?, recipient = ?, error = ?, tries = ?,
                        sent_at = ? WHERE id = ?""",
                     (_ago(minutes=minutes), state, recipient, error, 1 if state == "sent" else 0,
                      _ago(minutes=minutes - 0.5) if state == "sent" else None, rid))
    conn.commit()
    maintenance.put_state(conn, HEALTH_KEY, {"email": {"ok": True, "error": None, "at": _ago(minutes=95)},
                                             "teams": {"ok": True, "error": None, "at": _ago(minutes=95)}})


def _demo_maintenance(conn, runtime) -> None:
    """Las tareas de mantenimiento, ya hechas: la última vez, lo que encontraron y un historial de unas cuantas
    vueltas. Así el programador (que la demo sí arranca) no tiene ninguna pendiente mientras se hacen las capturas."""
    from storageweb.clock import now_iso
    from storageweb.core import backups, maintenance
    cfg = runtime.current(conn)
    for round_ in range(3):
        for task in maintenance.tasks():
            # (las vulnerabilidades ya están, inventadas; la copia, hecha arriba). El espacio del almacenamiento
            # guarda un dato por día y deja un apunte en la auditoría cada vez: una sola (si no, la actividad del
            # Resumen sería tres veces lo mismo)
            if round_ and task.name == "storage_usage":
                continue
            if task.hours(cfg) and task.name not in ("dependency_check", "backup"):
                maintenance.run_task(conn, cfg, task)
    maintenance.put_state(conn, "dependency_check", now_iso())          # (saldría a internet: la demo no puede)
    # Almacenamiento externo: el NAS de la demo (desde aquí no se llega) con su última prueba y su espacio
    from storageweb.core import locations as location_core
    location_core.note_tests(conn, {NAS_UID: {"ok": True, "error": None, "ms": 38, "at": _ago(hours=2), "by": "web"}})
    # (8 días de historia: unos 4 GB más al día, para el ritmo y «se llenaría en»)
    space = maintenance.state(conn).get("storage_space") or {}
    total, free = 4 * 1024 ** 4, int(1.2 * 1024 ** 4)
    history = [{"date": (NOW - timedelta(days=d)).date().isoformat(), "used": total - free - d * 4 * 1024 ** 3}
               for d in range(7, -1, -1)]
    space.setdefault("locations", {})[NAS_UID] = {"ok": True, "total": total, "free": free,
                                                        "at": _ago(hours=2), "history": history}
    maintenance.put_state(conn, "storage_space", space)


def _demo_integrity(conn, runtime) -> None:
    """Seguridad → Integridad con algo que enseñar: dos archivos cambiados fuera de StorageWeb, uno que ya no coincide
    con su huella, un cambio masivo de hace un rato (extensiones .locked) y 30 días de evolución. Con las funciones de
    verdad (core/integrity): solo las fechas y los archivos son inventados."""
    import random
    from storageweb.core import integrity
    from storageweb.core.finder import index
    cfg = runtime.current(conn)
    roots = index.index_roots(conn, cfg)
    files = conn.execute("SELECT place, rel, size, mtime, hash, verified_at FROM search_files WHERE gone_at IS NULL "
                         "AND hash != '' ORDER BY size DESC").fetchall()
    shared = [f for f in files if roots.get(f["place"], {}).get("name") == "proyectos"]
    if len(shared) < 3:
        return
    rng = random.Random(7)
    for f, grown in ((shared[0], 3_481_600), (shared[1], -1_258_291)):
        root = roots[f["place"]]
        integrity.record_outside(conn, cfg, f["place"], root, f["rel"], "modified",
                                 {"size": f["size"], "mtime": f["mtime"], "hash": f["hash"], "at": _ago(days=3)},
                                 {"size": f["size"] + grown, "mtime": f["mtime"] + 3600, "hash": ""},
                                 (NOW - timedelta(hours=5 + grown % 7)).timestamp())
    f = shared[2]
    integrity.record_mismatch(conn, cfg, f["place"], roots[f["place"]], f["rel"],
                              {"size": f["size"], "mtime": f["mtime"], "hash": f["hash"], "at": _ago(days=29)},
                              {"size": f["size"], "mtime": f["mtime"], "hash": "9f" * 32})
    place = shared[0]["place"]
    for day in range(1, 30):                                     # la evolución: lo normal de cada día
        when = (NOW - timedelta(days=day, hours=rng.randint(0, 8))).timestamp()
        for what, top in (("modified", 6), ("created", 4), ("removed", 2)):
            if rng.random() < 0.6:
                integrity.count_activity(conn, place, what, when, rng.randint(1, top))
        integrity.count_activity(conn, place, "verified", when, rng.randint(150, 400))
    integrity.count_activity(conn, place, "mismatch", (NOW - timedelta(days=1)).timestamp())
    names = ["Presupuesto", "Contrato", "Informe", "Factura", "Acta", "Plano"]
    changed = [{"what": "created", "rel": f"Web corporativa/{names[i % 6]} {i + 1}.pdf.locked", "ext": "locked"}
               for i in range(312)]
    integrity.count_activity(conn, place, "created", (NOW - timedelta(minutes=48)).timestamp(), 312)
    integrity.check_mass(conn, cfg, roots, {place: changed})
    conn.commit()


# Lo que hay en la papelera: (carpeta de StorageWeb, ruta, tamaño o None = carpeta, hace cuántos días se borró)
TRASH = [
    ("home", "Borradores", None, 2), ("home", "Borradores/Propuesta v1.docx", 86 * KB, 2),
    ("home", "Borradores/Propuesta v2.docx", 92 * KB, 2), ("home", "Borradores/Ideas sueltas.txt", 4 * KB, 2),
    ("home", "Presupuesto 2025 (antiguo).xlsx", 210 * KB, 5), ("home", "Captura pantalla.png", 640 * KB, 1),
    ("home", "Acta reunión enero.docx", 48 * KB, 12),
    ("proyectos", "Web corporativa/Maquetas/Inicio v2.png", 1_650 * KB, 3),
    ("proyectos", "Folleto feria (borrador).pdf", 3_200 * KB, 8),
]


def _demo_trash(conn, runtime, ids, homes, shares) -> None:
    """Lo que Ana borró estos días (la papelera, en sus dos vistas): primero se crea y luego se borra de verdad
    (core/trash.discard), como desde la web; después, la fecha de cada borrado."""
    from storageweb.core import storage, trash
    from storageweb.db.repositories import users
    tops = {"home": homes / "ana.garcia", "proyectos": shares / "proyectos"}
    for root, rel, size, days in TRASH:
        if size is not None:
            _file(tops[root] / rel, size, days + 20)
    cfg = runtime.current(conn)
    ana = users.get_by_id(conn, ids["ana.garcia"])
    for root, rel, size, days in TRASH:
        if root == "home" and "/" in rel:
            continue                                       # va con su carpeta
        trash.discard(conn, cfg, storage.find_root(ana, cfg, root), rel, ana)
        conn.execute("UPDATE trash SET deleted_at = ? WHERE id = (SELECT MAX(id) FROM trash)",
                     (_ago(days=days, hours=3),))
    conn.commit()


def _demo_roles(conn, ids) -> None:
    """Un rol propio (Acceso → Roles), que tiene Carlos."""
    from storageweb.core import roles
    from storageweb.db.repositories import users
    key = roles.create(conn, "Revisores", "Descargan, comparten y recuperan lo borrado; no suben ni cambian nada",
                       permissions=("download", "share", "trash"), username="ana.garcia")
    users.update(conn, ids["carlos.diaz"], role=key)
    conn.commit()


def _demo_recent(conn) -> None:
    """«Recientes» de cada persona, de lo abierto, descargado, subido o editado en el historial inventado (lo que
    haría StorageWeb al usarlo: core/recent.note)."""
    from storageweb.core import recent
    from storageweb.db.repositories import users
    rows = conn.execute("""SELECT username, target, action, MAX(ts) AS ts FROM audit_log
                           WHERE action IN ('download', 'upload', 'edit') AND target LIKE '%:/%'
                           GROUP BY username, target ORDER BY MAX(ts)""").fetchall()
    for row in rows:
        user = users.get_by_username(conn, row["username"])
        root, _sep, rel = row["target"].partition(":/")
        if user is not None and rel:
            recent.note(conn, user, root, rel, row["action"])
            conn.execute("UPDATE recent SET ts = ? WHERE user_id = ? AND root = ? AND rel = ?",
                         (row["ts"], user["id"], root, rel))
    conn.commit()


def _demo_search_history(conn) -> None:
    """El historial de búsquedas de Ana (Buscar → Historial): unas fijadas y unas cuantas de los últimos días, con lo
    que encontraron (lo que apuntaría core/finder/history al buscar)."""
    from storageweb.core import people
    from storageweb.core.finder import history
    user = people.get_by_username(conn, "ana.garcia")
    items = [  # q, match, inside, hace (horas), veces, encontrados, fijada
        ("presupuesto", "all", False, 2, 7, 6, True),
        ("informe ext:pdf", "all", False, 30, 4, 5, True),
        ('contenido:"orden de compra"', "all", False, 1, 1, 2, False),
        ("acta reunión", "any", False, 3, 2, 3, False),
        ("tamaño:>10MB", "all", False, 26, 1, 4, False),
        ("plan -borrador", "all", True, 27, 3, 2, False),
        ("maquetas tipo:imagen", "all", False, 29, 1, 8, False),
        ("factura modificado:<30d", "all", False, 74, 1, 0, False),
        ('logo en:"Web corporativa"', "all", False, 76, 2, 3, False),
    ]
    entries = [{"q": q, "match": m, "inside": inside, "at": _ago(hours=h), "n": n, "found": found, "more": False,
                "pinned": pinned} for q, m, inside, h, n, found, pinned in sorted(items, key=lambda i: i[3])]
    people.set_ui(conn, user, history.KEY, entries)
    conn.commit()


DEMO_LINK = {}   # el token de un enlace de la demo, para capturar su página pública


def _demo_links(app, conn, runtime, ids) -> None:
    """Unos enlaces para compartir: los de Ana (Mi perfil → Enlaces) y uno de Luis (Acceso → Enlaces)."""
    from storageweb.core import links, storage
    from storageweb.db.repositories import users
    cfg = runtime.current(conn)
    key = runtime.secrets_key
    ana = users.get_by_id(conn, ids["ana.garcia"])
    home = storage.find_root(ana, cfg, "home")
    proyectos = storage.find_root(ana, cfg, "proyectos")
    _row, token = links.create(conn, cfg, key, ana, proyectos, "Web corporativa", days=30,
                               note="Las maquetas y el briefing de la web nueva. Cualquier duda, me escribes.")
    DEMO_LINK["token"] = token
    # Uno a un archivo, con límite de descargas y mensaje (la página de un archivo: tiempo, descargas y huella)
    _row, token = links.create(conn, cfg, key, ana, proyectos, "Web corporativa/Briefing web.pdf", days=7, max_downloads=10,
                               note="Te paso el briefing revisado: mira el apartado de plazos.")
    DEMO_LINK["file"] = token
    conn.execute("UPDATE share_links SET downloads = 3 WHERE rel = 'Web corporativa/Briefing web.pdf'")
    links.create(conn, cfg, key, ana, home, "Informe trimestral T3.pdf", days=7, password="cliente-norte-2026",
                 max_downloads=5)
    links.create(conn, cfg, key, ana, home, "Documentos/Contratos", mode="upload", days=30,
                 note="Sube aquí el contrato firmado.")
    conn.execute("UPDATE share_links SET downloads = 3 WHERE max_downloads = 5")
    conn.commit()


# Una biblioteca y un aviso INVENTADOS (nunca se le atribuye un fallo a una biblioteca de verdad): lo que se ve en
# Seguridad → Vulnerabilidades. Las de verdad salen al día y sin avisos.
FAKE_LIBRARY = {"name": "visor-pdf-ejemplo", "ecosystem": "PyPI", "installed": "2.4.1", "group": "other", "required_by": ["storageweb-pdf"]}
FAKE_ADVISORY = {"id": "GHSA-demo-ejem-plo1", "aliases": ["CVE-2026-00000"],
                 "summary": "Lectura de archivos fuera de la carpeta al abrir un PDF preparado (ejemplo inventado)",
                 "severity": [{"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:H/I:N/A:N"}]}


# Las que en la demo tienen versión nueva: los días que lleva publicada cada una por encima de la instalada (la
# última, la de más a la derecha). Con el plazo de 7 días: markupsafe lista, idna y certifi esperando, jinja2 lista
# con la intermedia (la última, de ayer)
DEMO_NEWER = {"markupsafe": (30,), "idna": (2,), "certifi": (4,), "jinja2": (20, 1)}


def _demo_history(conn, result: dict) -> None:
    """El historial de la pestaña Estado de Vulnerabilidades: unas semanas de comprobaciones inventadas a partir de la de
    hoy (las versiones nuevas aún no salidas entonces, una vulnerabilidad que se arregló, dos bibliotecas que se
    actualizaron y la del ejemplo, vulnerable desde hace 12 días)."""
    from datetime import timedelta

    from storageweb import clock, versions
    from storageweb.core.advisories import history as advisory_history

    now = clock.utcnow()
    for days in (56, 49, 45, 42, 35, 28, 21, 18, 14, 12, 10, 7, 4, 2):
        when = now - timedelta(days=days)
        rows = []
        for row in result["rows"]:
            row = dict(row)
            name = versions.canonical(row["name"])
            published = versions.days_since(row.get("latest_at") or "", now)
            if row.get("state") == "behind" and published is not None and published < days:   # aún no había salido
                mature = versions.days_since(row.get("mature_at") or "", now)
                if row.get("mature") and mature is not None and mature >= days:
                    row.update(latest=row["mature"], latest_at=row["mature_at"], mature="")
                else:
                    row.update(state="current", latest=row["installed"])
            if row["name"] == FAKE_LIBRARY["name"] and days > 12:
                row["vulns"] = []
            if name in ("cryptography", "requests") and days > (20 if name == "requests" else 9):
                row.update(installed=_bump(row["installed"], -1), state="behind", latest=row["installed"],
                           latest_at=clock.iso_ago(days=(32 if name == "requests" else 22)))
            if name == "pyspnego" and days in (49, 45):
                row["vulns"] = [{"id": "GHSA-demo-0002", "severity": "moderate"}]
            rows.append(row)
        advisory_history.record(conn, {"at": when.isoformat(), "min_days": 7, "vulns_ok": True, "rows": rows}, 365,
                                now=when)
    advisory_history.record(conn, result, 365, now=now)


def _bump(version: str, step: int) -> str:
    """``version`` con su última parte numérica ``step`` más arriba: 3.1.6 → 3.1.7."""
    parts = version.split(".")
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].isdigit():
            parts[i] = str(int(parts[i]) + step)
            return ".".join(parts[:i + 1])
    return version + f".{step}"


def _fake_advisories(conn) -> None:
    """La comprobación de vulnerabilidades, hecha de verdad (core/advisories.check) pero contra respuestas
    inventadas: la demo no sale del equipo."""
    import urllib.parse

    from storageweb import clock, httpclient, versions
    from storageweb.core import advisories, backups, maintenance
    from storageweb.providers import osv

    # También para la comprobación automática del servidor (dependency_check), que la repite al arrancar
    real_rows = advisories.default_rows
    advisories.default_rows = lambda *args, **kwargs: real_rows(*args, **kwargs) + [FAKE_LIBRARY]
    rows = advisories.default_rows()
    installed = {versions.canonical(r["name"]): r["installed"] for r in rows}

    # Lo que contestarían OSV.dev, PyPI y npm, en el único punto por el que salen los proveedores
    # (storageweb.httpclient.transport); lo demás, al transporte de verdad (que no sale del equipo: _block_outbound)
    real = httpclient.transport
    sources = ("api.osv.dev", "pypi.org", "registry.npmjs.org")

    def answer(method, url, headers, data, timeout, verify, max_bytes):
        if urllib.parse.urlsplit(url).hostname not in sources:
            return real(method, url, headers, data, timeout, verify, max_bytes)
        if url == osv.BATCH_URL:
            queries = json.loads(data)["queries"]
            payload = {"results": [
                {"vulns": [{"id": FAKE_ADVISORY["id"]}]} if q["package"]["name"] == FAKE_LIBRARY["name"] else {}
                for q in queries]}
        elif url.startswith(osv.VULN_API.split("{")[0]):
            payload = FAKE_ADVISORY
        elif url.startswith("https://pypi.org/"):                       # …/<nombre>/json
            name = urllib.parse.unquote(url.rstrip("/").split("/")[-2])
            if name == FAKE_LIBRARY["name"]:
                # La última salió hace 2 días (reciente) y la 2.5.3 hace un mes: se recomienda esa
                payload = {"info": {"version": "2.6.0"}, "releases": {
                    v: [{"upload_time_iso_8601": clock.iso_ago(days=d)}]
                    for v, d in (("2.4.1", 200), ("2.5.3", 31), ("2.6.0", 2))}}
            elif versions.canonical(name) in DEMO_NEWER and installed.get(versions.canonical(name)):
                # Unas pocas con versión nueva, para que se vean los dos grupos: lista, esperando y lista con la
                # intermedia (la última aún espera)
                base = installed[versions.canonical(name)]
                ages = DEMO_NEWER[versions.canonical(name)]
                releases = {base: [{"upload_time_iso_8601": clock.iso_ago(days=400)}]}
                for step, days in enumerate(ages, 1):
                    releases[_bump(base, step)] = [{"upload_time_iso_8601": clock.iso_ago(days=days)}]
                payload = {"info": {"version": _bump(base, len(ages))}, "releases": releases}
            else:
                payload = {"info": {"version": installed.get(versions.canonical(name), "")}}
        else:                                                            # registry.npmjs.org/<nombre>
            name = urllib.parse.unquote(url.rstrip("/").split("/", 3)[-1])
            version = installed.get(versions.canonical(name), "")
            payload = {"dist-tags": {"latest": version}, "versions": {version: {}},
                       "time": {version: clock.iso_ago(days=90)}}
        return httpclient.Response(200, json.dumps(payload).encode("utf-8"))

    httpclient.transport = answer
    result = advisories.check(rows, min_days=7)
    maintenance.put_state(conn, advisories.STATE_KEY, result)
    _demo_history(conn, result)
    conn.commit()


# Personas del directorio de Entra ID (inventadas) para Personas → Importar
DIRECTORY = [
    {"id": "d1a0c3e2-0001-4f00-9000-000000000001", "displayName": "Marta López", "userPrincipalName":
     "marta.lopez@ejemplo.com", "mail": "marta.lopez@ejemplo.com", "accountEnabled": True,
     "jobTitle": "Contable", "department": "Administración"},
    {"id": "d1a0c3e2-0002-4f00-9000-000000000002", "displayName": "María Gómez", "userPrincipalName":
     "maria.gomez@ejemplo.com", "mail": "maria.gomez@ejemplo.com", "accountEnabled": True,
     "jobTitle": "Diseñadora", "department": "Diseño"},
    {"id": "d1a0c3e2-0003-4f00-9000-000000000003", "displayName": "Mario Fernández", "userPrincipalName":
     "mario.fernandez@ejemplo.com", "mail": "mario.fernandez@ejemplo.com", "accountEnabled": True,
     "jobTitle": "Comercial", "department": "Ventas"},
    {"id": "d1a0c3e2-0004-4f00-9000-000000000004", "displayName": "Manuel Torres", "userPrincipalName":
     "manuel.torres@ejemplo.com", "mail": "manuel.torres@ejemplo.com", "accountEnabled": True,
     "jobTitle": "Técnico de sistemas", "department": "IT"},
]


OIDC_ISSUER = "https://sso.ejemplo.com/realms/empresa"
SAML_IDP = "http://adfs.fabrica.ejemplo.com/adfs/services/trust"
SAML_GROUPS = "http://schemas.xmlsoap.org/claims/Group"
SAML_EMAIL = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"
SAML_NAME = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"
SAML_ROLE_BASE = "http://schemas.microsoft.com/ws/2008/06/identity/claims"


def _demo_saml() -> dict:
    """El AD FS de la demo: sus metadatos (con un certificado de firma hecho ahora, que vence en diez años) y la
    clave y el certificado de StorageWeb para él, como al darlo de alta."""
    from storageweb.providers.saml import metadata, protocol
    _key, idp_cert = protocol.new_sp_keypair("adfs.fabrica.ejemplo.com")
    sp_key, sp_cert = protocol.new_sp_keypair("adfs")
    der = "".join(line for line in idp_cert.splitlines() if "CERTIFICATE" not in line)
    sso = "https://adfs.fabrica.ejemplo.com/adfs/ls/"
    xml = (f'<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{SAML_IDP}">'
           '<md:IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
           '<md:KeyDescriptor use="signing"><ds:KeyInfo xmlns:ds="http://www.w3.org/2000/09/xmldsig#"><ds:X509Data>'
           f'<ds:X509Certificate>{der}</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>'
           f'<md:SingleLogoutService Binding="{metadata.REDIRECT}" Location="{sso}"/>'
           f'<md:SingleSignOnService Binding="{metadata.REDIRECT}" Location="{sso}"/>'
           f'<md:SingleSignOnService Binding="{metadata.POST}" Location="{sso}"/>'
           "</md:IDPSSODescriptor></md:EntityDescriptor>")
    return {"uid": ADFS_UID, "label": "AD FS de la fábrica", "preset": "adfs", "enabled": True,
            "metadata_url": "https://adfs.fabrica.ejemplo.com/FederationMetadata/2007-06/FederationMetadata.xml",
            "metadata_xml": xml, "metadata_at": (NOW - timedelta(days=12)).isoformat(timespec="seconds"),
            "email_attribute": SAML_EMAIL, "name_attribute": SAML_NAME, "groups_attribute": SAML_GROUPS,
            "strip_domain": True, "allowed_groups": ["Fabrica-Oficina"], "diagnostics": True,
            "role_mappings": {"Fabrica-Oficina": "user", "Fabrica-Sistemas": "admin"},
            "sp_key": sp_key, "sp_cert": sp_cert}


def _demo_saml_seen(conn) -> None:
    """Lo que mandó el AD FS en la última entrada (Usuarios y roles: «Lo que manda el proveedor»)."""
    from storageweb.core import state
    state.put(conn, f"state:signin_attributes:saml-{ADFS_UID}", {
        "at": _ago(minutes=95), "username": "irene.vidal",
        "values": {"NameID (urn:oasis:names:tc:SAML:1.1:nameid-format:WindowsDomainQualifiedName)":
                   [r"FABRICA\irene.vidal"], SAML_EMAIL: ["irene.vidal@ejemplo.com"],
                   SAML_NAME: ["Irene Vidal"], SAML_GROUPS: ["Fabrica-Oficina", "Fabrica-Calidad"]}})


def _fake_oidc() -> None:
    """Lo que dijo el descubrimiento del Keycloak de la demo (como si se hubiera probado la conexión): la página nunca
    conecta al abrirse, enseña lo último que se supo."""
    from storageweb.providers.oidc import client
    base = f"{OIDC_ISSUER}/protocol/openid-connect"
    client._note(OIDC_ISSUER, ok=True, document=client.summary({
        "issuer": OIDC_ISSUER, "authorization_endpoint": f"{base}/auth", "token_endpoint": f"{base}/token",
        "userinfo_endpoint": f"{base}/userinfo", "end_session_endpoint": f"{base}/logout",
        "jwks_uri": f"{base}/certs", "id_token_signing_alg_values_supported": ["RS256", "ES256"],
        "claims_supported": ["sub", "preferred_username", "email", "name", "groups"],
        "scopes_supported": ["openid", "profile", "email"]}))


def _fake_directory() -> None:
    """El directorio de Entra ID, inventado: la búsqueda y la lista de Personas → Importar, y quién tiene la
    aplicación asignada (Manuel no: sale el aviso)."""
    from storageweb.providers.entraid import directory

    people = {p["id"]: p for p in DIRECTORY}
    # Marta ya existe en la demo con su propio identificador: el del directorio es el suyo
    people["a41f7c02-9d3e-4b8a-8c51-2e6f0b9d7a14"] = {**DIRECTORY[0], "id": "a41f7c02-9d3e-4b8a-8c51-2e6f0b9d7a14"}
    del people[DIRECTORY[0]["id"]]
    ordered = sorted(people.values(), key=lambda p: p["displayName"])
    directory.search_users = lambda ecfg, text, limit=25: [
        p for p in ordered if p["displayName"].lower().startswith(text.lower())][:limit]
    directory.list_users = lambda ecfg, skiptoken="", page_size=50: (ordered, "")
    directory.get_user = lambda ecfg, oid: people.get(oid)
    directory.member_groups = lambda ecfg, oid: []
    directory.assignment = lambda ecfg: {"required": True,
                                         "users": {p["id"] for p in ordered if p["displayName"] != "Manuel Torres"}}


# --------------------------------------------------------------------------- capturas

def plan(uids: dict) -> list[dict]:
    """Qué se captura. ``js`` se ejecuta antes de la captura (seleccionar filas, abrir el buscador…)."""
    select = ("(names) => names.forEach(n => document.querySelector(`tr.file-row[data-name=\"${n}\"] "
              "input[type=checkbox]`).click())")
    return [
        # El Resumen, lo primero: su actividad reciente es la de la demo, no la de las capturas que vienen después
        {"file": "admin/resumen.webp", "path": "/admin/", "as": "ana.garcia", "height": 1000},
        # El Inicio, también antes de las demás: sus Novedades y Recientes son los de la demo
        {"file": "uso/inicio.webp", "path": "/home", "as": "ana.garcia", "height": 1000},
        {"file": "uso/inicio-personalizar.webp", "path": "/home", "as": "ana.garcia", "height": 760,
         "js": "document.querySelector('[data-home=toggle]').click()", "wait": 500},
        {"file": "uso/inicio-sesion.webp", "path": "/login?manual=1", "as": None},
        {"file": "uso/explorador.webp", "path": "/f/home/", "as": "ana.garcia",
         "js": f"({select})(['Informe trimestral T3.pdf'])"},
        {"file": "uso/seleccion.webp", "path": "/f/home/", "as": "ana.garcia",
         "js": f"({select})(['Presupuesto 2026.xlsx', 'Notas reunión dirección.docx', 'Plan de proyecto.md'])"},
        {"file": "uso/compartida.webp", "path": "/f/proyectos/", "as": "ana.garcia"},
        # Duplicados (con el índice): la pestaña, con la primera fila desplegada, y «Quedarme con una»
        {"file": "uso/duplicados.webp", "path": "/search/duplicates", "as": "ana.garcia", "height": 820,
         "js": "var b=document.querySelector('[data-dup-toggle]');if(b)b.click();"},
        {"file": "uso/duplicados-quedarme.webp", "path": "/search/duplicates", "as": "ana.garcia", "height": 820,
         "js": "var b=document.querySelector('[data-dedupe]');if(b)b.click();", "wait": 1500},
        # Buscar: los resultados llegan en segundo plano; con el panel de filtros abierto y el primero elegido
        {"file": "uso/buscar.webp", "path": "/search?q=presupuesto&inside=1", "as": "ana.garcia", "height": 860,
         "js": "setTimeout(function(){var b=document.querySelector('[data-finder-facets]');if(b&&b.getAttribute('aria-pressed')!=='true')b.click();"
               "var r=document.querySelector('tr.finder-row[data-trash=\"0\"]');if(r)r.click();},2500)", "wait": 5000},
        # El historial: fijadas arriba y la línea de tiempo; y el desplegable de la caja de Buscar
        {"file": "uso/buscar-historial.webp", "path": "/search/history", "as": "ana.garcia", "height": 820},
        {"file": "uso/buscar-desplegable.webp", "path": "/search", "as": "ana.garcia", "height": 620,
         "js": "var i=document.querySelector('.finder-search input[name=q]');if(i){i.focus();i.click();"
               "i.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));}"},
        {"file": "uso/recientes.webp", "path": "/recent", "as": "ana.garcia"},
        {"file": "uso/visor-markdown.webp", "path": "/view/home/Plan%20de%20proyecto.md", "as": "ana.garcia",
         "wait": 2500},   # el diagrama se dibuja en su marco
        {"file": "uso/visor-texto.webp", "path": "/view/home/Registro%20de%20copias.log", "as": "ana.garcia"},
        {"file": "uso/visor-codigo.webp", "path": "/view/proyectos/Web%20corporativa/publicar.py", "as": "ana.garcia"},
        {"file": "uso/compartir.webp", "path": "/f/home/", "as": "ana.garcia",
         "js": f"({select})(['Informe trimestral T3.pdf']);"
               " document.querySelector('#selection-bar [data-action=share]').click()", "wait": 900},
        {"file": "uso/enlace.webp", "path": f"/s/{DEMO_LINK.get('token', '')}", "as": None},
        {"file": "uso/enlace-archivo.webp", "path": f"/s/{DEMO_LINK.get('file', '')}", "as": None},
        {"file": "uso/visor-imagen.webp", "path": "/view/proyectos/Web%20corporativa/Maquetas/Inicio%20v3.png",
         "as": "ana.garcia", "wait": 900},
        {"file": "uso/editor.webp", "path": "/edit/home/Plan%20de%20proyecto.md", "as": "ana.garcia"},
        {"file": "uso/papelera.webp", "path": "/trash?view=list", "as": "ana.garcia",
         "js": "document.querySelector('.trash-row[data-dir=\"1\"] .trash-toggle')?.click()", "wait": 900},
        {"file": "uso/papelera-explorador.webp", "path": "/trash?view=explorer", "as": "ana.garcia",
         "js": "document.querySelector('#trash-pick tr[data-dir=\"0\"]')?.click()", "wait": 900},
        {"file": "uso/perfil.webp", "path": "/profile/security", "as": "ana.garcia"},
        {"file": "uso/perfil-tokens.webp", "path": "/profile/tokens", "as": "ana.garcia"},
        {"file": "uso/mi-actividad.webp", "path": "/profile/activity?view=table&period=7", "as": "ana.garcia",
         "height": 1150},
        {"file": "uso/mi-actividad-linea.webp", "path": "/profile/activity?view=timeline&period=7", "as": "ana.garcia",
         "height": 1150},
        {"file": "uso/mi-actividad-detalle.webp", "path": "/profile/activity?view=table&period=7", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('#activity .act-open')].find((b) => b.textContent.startsWith('Subiste'))?.click()",
         "wait": 400},
        {"file": "uso/mfa-alta.webp", "path": "/profile/mfa", "as": "ana.garcia"},
        {"file": "uso/mfa-codigo.webp", "path": "/login/mfa", "as": "luis.martin"},
        {"file": "uso/explorador-oscuro.webp", "path": "/f/home/Documentos/", "as": "ana.garcia", "scheme": "dark"},
        {"file": "uso/movil.webp", "path": "/f/home/", "as": "ana.garcia", "width": 390, "height": 760,
         "mobile": True},
        {"file": "admin/buscador.webp", "path": "/admin/", "as": "ana.garcia",
         "js": "(() => { const d = document.getElementById('admin-search'); d.showModal();"
               " const i = d.querySelector('input'); i.value = 'cuota'; i.dispatchEvent(new Event('input')); })()",
         "wait": 900},
        {"file": "admin/usuarios.webp", "path": "/admin/users/", "as": "ana.garcia"},
        {"file": "admin/usuario.webp", "path": f"/admin/users/{uids['marta.lopez@ejemplo.com']}", "as": "ana.garcia"},
        {"file": "admin/importar.webp", "path": "/admin/users/import?all=1", "as": "ana.garcia",
         "js": "document.querySelector('input[type=checkbox][name=ids]')?.click()", "wait": 900},
        {"file": "admin/examinar.webp", "path": f"/admin/users/{uids['ana.garcia']}", "as": "ana.garcia",
         "js": "(() => { const s = document.getElementById('sec-favorites'); s.scrollIntoView({block: 'center'});"
               " s.querySelector('.path-browse').click(); })()", "wait": 1200},
        {"file": "admin/grupos.webp", "path": "/admin/groups/", "as": "ana.garcia"},
        {"file": "admin/roles.webp", "path": "/admin/access/roles/list", "as": "ana.garcia"},
        {"file": "admin/matriz.webp", "path": "/admin/groups/matrix", "as": "ana.garcia"},
        {"file": "admin/carpetas.webp", "path": "/admin/access/folders", "as": "ana.garcia"},
        {"file": "admin/carpeta.webp", "path": "/admin/access/folders/contabilidad", "as": "ana.garcia"},
        # Seguridad → Inicio de sesión: una por pestaña (Ahora, Formas de entrar, Verificación en dos pasos, Local, Entra ID)
        {"file": "admin/inicio-sesion.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[0].click()", "wait": 500},
        {"file": "admin/inicio-sesion-formas.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[2].click()", "wait": 500},
        {"file": "admin/inicio-sesion-verificacion.webp", "path": "/admin/settings/auth", "as": "ana.garcia",
         "height": 1000, "js": "document.querySelectorAll('.js-tabs .tabs .tab')[1].click()", "wait": 500},
        # Probar una cuenta: una cuenta del sistema (PAM simulado) que aún no existe, como en la página de entrada
        {"file": "admin/inicio-sesion-probar.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.trim() === 'Probar').click();"
               "document.querySelector('[data-test-user]').value='juan';"
               "document.querySelector('[data-test-password]').value='demo';"
               "document.querySelector('[data-test-run]').click()", "wait": 1200},
        # Probar → SSO: el proveedor elegido (el AD FS de la fábrica), antes de ir a él
        {"file": "admin/inicio-sesion-probar-sso.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 800,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.textContent.trim() === 'Probar').click();"
               "document.querySelectorAll('.signin-tests > .tabs .tab')[1].click();"
               f"document.querySelector('[data-test-sso-select]').value = 'saml-{ADFS_UID}'", "wait": 600},
        {"file": "admin/inicio-sesion-local.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs > .tabs .tab')[3].click()", "wait": 500},
        {"file": "admin/inicio-sesion-pam.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs > .tabs .tab')[4].click()", "wait": 500},
        {"file": "admin/inicio-sesion-entra.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Entra ID').click()",
         "wait": 500},
        # Un proveedor OAuth2 / OIDC (el Keycloak de la demo) y la pestaña de dar de alta otro, con su plantilla elegida
        {"file": "admin/inicio-sesion-oidc.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Keycloak').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-oidc-entra.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Fabrikam').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-oidc-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=authentik]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'authentik de la oficina';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-oidc-add] [data-oidc-issuer]').value = 'https://auth.ejemplo.com/application/o/storageweb/'",
         "wait": 500},
        # El alta de un Entra ID: «Regístrala por mí» (solo el nombre y lo que va a pasar)
        {"file": "admin/inicio-sesion-entra-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=entraid]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'Entra ID de la filial';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-oidc-label]').scrollIntoView({block: 'center'})",
         "wait": 500},
        # Un proveedor SAML 2.0 (el AD FS de la demo)
        {"file": "admin/inicio-sesion-saml.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'AD FS de la fábrica').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-ldap.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Active Directory de la oficina').click()",
         "wait": 500},
        {"file": "admin/inicio-sesion-ldap-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'LDAP / AD').click();"
               "document.querySelector('input[name=preset][value=ad]').click();"
               "document.querySelector('[data-ldap-label]').value = 'Active Directory de la fábrica';"
               "document.querySelector('[data-ldap-server]').value = 'dc1.fabrica.local';"
               "document.querySelector('[data-ldap-base]').value = 'DC=fabrica,DC=local';"
               "document.querySelector('[data-ldap-bind]').value = 'CN=storageweb,OU=Servicios,DC=fabrica,DC=local';"
               "document.querySelector('[data-ldap-add]').scrollIntoView({block: 'start'})",
         "wait": 500},
        {"file": "admin/inicio-sesion-saml-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=adfs]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'AD FS de la oficina';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-saml-metadata]').value = "
               "'https://adfs.oficina.ejemplo.com/FederationMetadata/2007-06/FederationMetadata.xml';"
               "document.querySelector('[data-oidc-label]').scrollIntoView({block: 'center'})",
         "wait": 500},
        # Entra ID por SAML: el alta con «Regístrala por mí» y el asistente que crea su aplicación
        {"file": "admin/inicio-sesion-saml-entra-nuevo.webp", "path": "/admin/settings/auth", "as": "ana.garcia", "height": 900,
         "js": "[...document.querySelectorAll('.js-tabs > .tabs .tab')].find((b) => b.dataset.label === 'Añadir SSO').click();"
               "document.querySelector('input[name=preset][value=entraid]').click();"
               "document.querySelector('input[name=protocol][value=saml]').click();"
               "const l = document.querySelector('[data-oidc-label]'); l.value = 'Entra ID de la filial';"
               "l.dispatchEvent(new Event('input', {bubbles: true}));"
               "document.querySelector('[data-oidc-label]').scrollIntoView({block: 'center'})",
         "wait": 500},
        {"file": "admin/inicio-sesion-saml-entra.webp", "path": f"/admin/settings/auth/saml/{ENTRA_SAML_UID}/entra",
         "as": "ana.garcia", "height": 900},
        {"file": "admin/contrasenas-rechazadas.webp", "path": "/admin/settings/passwords", "as": "ana.garcia",
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[1].click()", "wait": 600},
        {"file": "admin/contrasenas.webp", "path": "/admin/settings/passwords", "as": "ana.garcia",
         "js": "(() => { document.querySelectorAll('.js-tabs .tabs .tab')[3].click();"
               " const t = document.getElementById('password-test');"
               " t.querySelector('[name=test_password]').value = 'Ejemplo-2026';"
               " t.querySelector('.js-show-password').click(); t.querySelector('.js-try').click();"
               " })()", "wait": 1400},
        {"file": "admin/estado-seguridad.webp", "path": "/admin/settings/security_status", "as": "ana.garcia"},
        {"file": "admin/vulnerabilidades.webp", "path": "/admin/settings/vulnerabilities", "as": "ana.garcia"},
        {"file": "admin/vulnerabilidades-estado.webp", "path": "/admin/settings/vulnerabilities", "as": "ana.garcia", "height": 1100,
         "js": "document.querySelectorAll('.adv-tabs .tabs .tab')[0].click()", "wait": 600},
        {"file": "admin/integridad.webp", "path": "/admin/settings/integrity", "as": "ana.garcia", "height": 1100,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[1].click()", "wait": 600},          # Por revisar
        {"file": "admin/integridad-evolucion.webp", "path": "/admin/settings/integrity?days=30", "as": "ana.garcia"},   # Vigilancia
        {"file": "admin/integridad-ajustes.webp", "path": "/admin/settings/integrity", "as": "ana.garcia",
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[2].click()", "wait": 600},
        {"file": "admin/carpetas-servidor.webp", "path": "/admin/settings/server_folders", "as": "ana.garcia"},
        {"file": "admin/compartir.webp", "path": "/admin/settings/sharing", "as": "ana.garcia"},
        {"file": "admin/cuotas.webp", "path": "/admin/settings/quotas", "as": "ana.garcia"},
        {"file": "admin/archivos.webp", "path": "/admin/settings/files", "as": "ana.garcia"},
        {"file": "admin/red.webp", "path": "/admin/settings/network", "as": "ana.garcia"},
        {"file": "admin/monitorizacion.webp", "path": "/admin/settings/monitoring", "as": "ana.garcia"},
        {"file": "admin/notificaciones-correo.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "height": 1000,
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim() === 'Correo')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "height": 1100,
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Qué se avisa')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones-telegram.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "height": 1250,
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim() === 'Telegram')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones-personales.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.trim() === 'Personales')"
               "?.click()", "wait": 600},
        {"file": "admin/notificaciones-historial.webp", "path": "/admin/settings/notifications", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Historial')"
               "?.click()", "wait": 600},
        {"file": "uso/perfil-notificaciones.webp", "path": "/profile/notifications", "as": "ana.garcia",
         "height": 1150},
        {"file": "admin/general.webp", "path": "/admin/settings/general", "as": "ana.garcia"},
        {"file": "admin/marca.webp", "path": "/admin/settings/appearance", "as": "ana.garcia"},
        {"file": "admin/apariencia-explorador.webp", "path": "/admin/settings/appearance", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.includes('Explorador'))"
               "?.click()", "wait": 600},
        {"file": "admin/ubicaciones.webp", "path": "/admin/storage/", "as": "ana.garcia"},
        {"file": "admin/papelera.webp", "path": "/admin/settings/trash", "as": "ana.garcia",
         "js": "[...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent.includes('Lo que hay'))"
               "?.click()", "wait": 600},
        {"file": "admin/copias.webp", "path": "/admin/settings/backups", "as": "ana.garcia"},
        {"file": "admin/mantenimiento.webp", "path": "/admin/settings/maintenance", "as": "ana.garcia"},
        {"file": "admin/mantenimiento-tarea.webp", "path": "/admin/settings/maintenance", "as": "ana.garcia",
         "js": "document.querySelector('#task-trash_check form button').click()", "wait": 2500},
        {"file": "admin/mantenimiento-programacion.webp", "path": "/admin/settings/maintenance", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Programación')"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-paneles.webp", "path": "/admin/settings/maintenance?sview=panels&stask=trash_check",
         "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Programación')"
               "?.click(); document.querySelector('.sched-views').scrollIntoView()", "wait": 900},
        {"file": "admin/mantenimiento-segundo-plano.webp", "path": "/admin/settings/maintenance", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'En segundo plano')"
               "?.click()", "wait": 600},
        {"file": "admin/mantenimiento-historial.webp", "path": "/admin/settings/maintenance", "as": "ana.garcia",
         "js": "document.querySelector('.job-dock')?.remove(); [...document.querySelectorAll('.js-tabs .tabs .tab')].find((b) => b.textContent === 'Tareas programadas')"
               "?.click(); document.querySelector('#task-trash_check a.task-history').click()", "wait": 1500},
        {"file": "admin/bloqueos.webp", "path": "/admin/settings/security", "as": "ana.garcia"},            # Ahora
        {"file": "admin/bloqueos-bloqueadas.webp", "path": "/admin/settings/security", "as": "ana.garcia",
         "js": "(() => { document.querySelectorAll('.js-tabs .tabs .tab')[1].click(); const i = document.querySelector('#ip-rules input[name=network]');"
               " i.value = '192.0.2.0/24'; i.dispatchEvent(new Event('input', {bubbles: true})); })()", "wait": 1200},
        {"file": "admin/bloqueos-reglas.webp", "path": "/admin/settings/security", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[3].click()", "wait": 600},
        # Las estadísticas de una dirección (la de más fallos de Ahora: bloqueada sola) y de una cuenta (ana.garcia)
        {"file": "admin/bloqueos-estadisticas-ip.webp", "path": "/admin/settings/security", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelector('#blk-now [data-ip-stats*=\"network=203.0.113.58\"]').click()", "wait": 1500},
        {"file": "admin/bloqueos-estadisticas-cuenta.webp", "path": "/admin/settings/security", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelector('#blk-now [data-ip-stats*=\"username=ana.garcia\"]').click()", "wait": 1500},
        {"file": "admin/bloqueos-avisos.webp", "path": "/admin/settings/security", "as": "ana.garcia", "height": 980,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[4].click()", "wait": 600},
        {"file": "admin/sesiones.webp", "path": "/admin/settings/sessions", "as": "ana.garcia"},
        {"file": "admin/aplicaciones.webp", "path": "/admin/settings/clients", "as": "ana.garcia", "height": 1050},
        {"file": "admin/aplicaciones-equipos.webp", "path": "/admin/settings/clients", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[3].click()", "wait": 600},
        # Seguridad → Auditoría: el registro y una captura por pestaña (Resumen, Ajustes, SIEM)
        # (con filtros puestos: cada control con lo suyo, resaltado y con su ✕)
        {"file": "admin/auditoria.webp", "path": "/admin/settings/audit?level=warning&t=security&u=",
         "as": "ana.garcia", "height": 1000},
        {"file": "admin/auditoria-resumen.webp", "path": "/admin/settings/audit?speriod=30d", "as": "ana.garcia",
         "height": 1050, "js": "document.querySelectorAll('.js-tabs .tabs .tab')[1].click()", "wait": 600},
        {"file": "admin/auditoria-ajustes.webp", "path": "/admin/settings/audit", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[2].click()", "wait": 600},
        # (con «Enviar una prueba» pulsada: el colector no está, así que dice por qué no llega)
        {"file": "admin/auditoria-siem.webp", "path": "/admin/settings/audit", "as": "ana.garcia", "height": 1000,
         "js": "document.querySelectorAll('.js-tabs .tabs .tab')[3].click();"
               " document.querySelector('button[form=siem-test-form]').click();"
               " setTimeout(() => document.querySelectorAll('.toast').forEach((t) => t.remove()), 7000)", "wait": 8000},
        {"file": "admin/sistema.webp", "path": "/admin/settings/system", "as": "ana.garcia"},
        # El menú de la zona plegado (solo la clase: sin guardarlo en la cuenta de Ana, que verían las siguientes)
        {"file": "admin/menu-plegado.webp", "path": "/admin/settings/audit", "as": "ana.garcia", "height": 700,
         "js": "document.querySelector('.zone-layout').classList.add('is-folded')", "wait": 400},
        # La última: deja el widget «Mi actividad» en el Inicio de Ana (las anteriores ven el Inicio de serie)
        {"file": "uso/inicio-actividad.webp", "path": "/home", "as": "ana.garcia",
         "js": "SW.fetch('/home/widgets', {method: 'POST', headers: {'Content-Type': 'application/json'},"
               " body: JSON.stringify({widgets: ['activity', 'recent', 'space', 'fav']})})"
               ".then(() => SW.nav.reload())", "wait": 2500},
    ]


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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--serve", action="store_true", help="solo dejar la demo en marcha (Ctrl+C para salir)")
    ap.add_argument("--port", type=int, default=0, help="puerto (por defecto, uno libre)")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "img", help="carpeta de las capturas")
    ap.add_argument("--only", default="", help="solo las capturas cuyo fichero empieza por esto")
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
        from storageweb.web.background import start_scheduler
        start_scheduler(app)                    # como «serve»: En segundo plano lo enseña en marcha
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
        shots = [s for s in plan(uids) if s["file"].startswith(args.only)]
        plan_file = base / "plan.json"
        # Las rutas de la carpeta temporal (llevan el usuario de este equipo) se ven como las de un servidor
        replace = []
        for real_path, shown_path in ((base / "data", "/var/lib/storageweb"), (base, SERVER_ROOT)):
            for form in (str(real_path), real_path.as_posix()):
                replace.append([form, shown_path])
        # /srv/storageweb, que en Windows lleva delante la unidad de la carpeta temporal («C:\srv\storageweb»)
        if base.drive:
            for form in (base.drive + SERVER_ROOT.replace("/", "\\"), base.drive + SERVER_ROOT):
                replace.append([form, SERVER_ROOT])
        replace.append([f"127.0.0.1:{port}", "127.0.0.1:8080"])   # el puerto libre que tocó, como el de serie
        if args.format == "png":
            for shot in shots:
                shot["file"] = shot["file"].rsplit(".", 1)[0] + ".png"
        plan_file.write_text(json.dumps({"base": url, "password": PASSWORD, "out": str(args.out), "shots": shots,
                                         "replace": replace, "format": args.format, "styles": args.styles},
                                        ensure_ascii=False), encoding="utf-8")
        node = _node()
        result = subprocess.run([node, str(Path(__file__).with_name("capture.mjs")), str(plan_file), _browser(node)],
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
