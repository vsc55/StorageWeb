"""Lo que contiene la demo de las capturas (tools/screenshots/demo): personas, grupos, archivos y sus textos, la
auditoría, la papelera, el directorio de Entra ID y los proveedores inventados, y los ficheros que los crean en
disco. Todo inventado."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path


KB, MB = 1024, 1024 * 1024


PASSWORD = "demo-1234"


NOW = datetime.now(timezone.utc).replace(microsecond=0)


TENANT = "8f2a6c1e-4b7d-4e19-9a3c-5d0e7f1b2c48"   # inventados


CLIENT = "3c9e1f7a-2d4b-4a8e-b6f0-91c2d5e8a7b3"


# Los uid de los proveedores de inicio de sesión de la demo (fijos: las cuentas y los grupos los nombran por su clave,
# oidc-<uid> o saml-<uid>)
ENTRAID_UID = "3f6a1c2e-8b4d-4e7a-9c1f-5d2b8e6a0c41"


KEYCLOAK_UID = "7b2e9d4a-1c6f-4a3b-8e5d-0f9c2a7b6e13"


GOOGLE_UID = "c4d8a2f1-6e3b-4f9a-b7c2-1e5d8a3f0b62"


FABRIKAM_UID = "e9a1b5c3-2d7f-4c8e-a6b4-3f1d9e5c7a28"


ADFS_UID = "5a3c7e1b-9d2f-4b6a-8c4e-2f7a1d9b3e56"


ENTRAID_SAML_UID = "1d8f4b2a-7c3e-4a9d-b5f1-6e2c8a4d0b97"


LDAP_UID = "6e4e836f-340e-4c66-b29f-c55f007bcc41"


# El uid de la ubicación de la demo (las ubicaciones se identifican por un UUID): fijo, para que las capturas salgan
# iguales cada vez
NAS_UID = "5b1e7c2a-9d34-4f8e-a6b0-3c7d2e9f1a48"
# Las credenciales guardadas de la demo (Seguridad → Credenciales): la del NAS la usa la ubicación
CRED_UID = "7c1e4b2a-5d0f-4e3a-9b61-2f8c0d7a1e55"
CRED_S3_UID = "2a9d6f3e-1b7c-4e8a-b5d2-9c0f4e6a8b13"
# Las carpetas compartidas de la demo (cada una es su uid, ADR 0024; su nombre es su dirección): fijos, como el de
# la ubicación
SHARE_UIDS = {"proyectos": "3f6a1c9e-7b2d-4e58-a0c4-8d1e5b7f2a36", "contabilidad": "8e2b5d7a-1c4f-4a96-b3e0-6f9d2c8a1b47",
              "plantillas": "c4d8a2e6-5f1b-4c37-9e2a-7b0d3f6c8e19", "marketing": "61b9e3f7-2a8c-4d05-8f1e-4c7a9b2d6e53"}


SERVER_ROOT = "/srv/storageweb"   # cómo se ven las carpetas en las pantallas (las de un servidor Linux)
# y el equipo (lo que dice core/diagnostics.system de él)
SERVER = {"hostname": "archivos", "os": "Debian GNU/Linux 13 (trixie)", "kernel": "Linux 6.12.57+deb13-amd64", "arch": "x86_64",
          "cpus": 8, "memory": 16 * 1024 ** 3, "load": [0.42, 0.31, 0.28], "run_mode": "systemd", "container": "",
          "timezone": "CET", "utc_offset": "+0100"}
SIEM_PORT = 6514                   # el del colector de la demo, en este equipo: nadie escucha en él
# El espacio del NAS
NAS_SPACE = {"total": 4 * 1024 ** 4, "free": int(1.2 * 1024 ** 4)}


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
    resolve = loader._resolve
    loader._resolve = lambda base_dir, value: (PurePosixPath(value) if str(value).startswith(SERVER_ROOT)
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
    # y el disco entero (Resumen → Espacio, Carpetas personales, Copias, Información), el mismo
    import shutil
    from types import SimpleNamespace
    total, free = 2 * 1024 ** 4, int(1.22 * 1024 ** 4)
    shutil.disk_usage = lambda path: SimpleNamespace(total=total, used=total - free, free=free)
    server_folders.usage_of = shutil.disk_usage
    server_folders.mount_of = lambda path: "/"

    backend_for, local_exists = backends.backend_for, locations.local_exists
    backends.backend_for = lambda location, path, staging, *rest: backend_for(location, real(path), staging, *rest)
    locations.local_exists = lambda location, path: local_exists(location, real(path))
    LocalBackend.space = lambda self, dir_rel="": {"total": 2 * 1024 ** 4, "free": int(1.22 * 1024 ** 4)}


def _fake_server() -> None:
    """El equipo de *Sistema → Información*: el servidor Linux de la documentación, no este."""
    from storageweb import __version__
    from storageweb.core import diagnostics
    system, installed = diagnostics.system, diagnostics._installed
    diagnostics.system = lambda *args, **kwargs: {**system(*args, **kwargs), **SERVER}
    # La demo corre con el código de src/: los metadatos que haya al lado pueden ser de otra versión («hay que instalarlo»)
    diagnostics._installed = lambda name: __version__ if name == diagnostics.DISTRIBUTION else installed(name)


def _fake_nas() -> None:
    """El NAS de la demo contesta: su prueba va bien y dice su espacio (no existe, y la demo no sale del equipo)."""
    from storageweb.clock import now_iso
    from storageweb.core import locations
    from storageweb.core.locations import space
    connection_error, measure = locations.connection_error, space.measure
    locations.connection_error = lambda cfg, loc, *rest: None if loc.get("uid") == NAS_UID else connection_error(cfg, loc, *rest)
    space.measure = lambda cfg, loc, *args, **kwargs: (
        {"ok": True, **NAS_SPACE, "at": now_iso()} if loc.get("uid") == NAS_UID else measure(cfg, loc, *args, **kwargs))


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
        draw.line([(0, y), (width, y)], fill=tuple(int(a + (b - a) * k) for a, b in zip(top, bottom, strict=True)))
    sun = 200 + seed[4] % 700
    draw.ellipse([sun, 140, sun + 140, 280], fill=(255, 236, 180))
    for i, shade in enumerate(((60, 80, 90), (40, 60, 70))):
        base = 520 + i * 90
        points = [(0, height)] + [(x, base - (seed[(x // 150 + i) % 32] % 160)) for x in range(0, width + 150, 150)]
        draw.polygon(points + [(width, height)], fill=shade)
    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=82)
    return buffer.getvalue()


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
    ("ana.garcia", "Ana García", "ana.garcia@ejemplo.com", "local", "admin", {"home_quota_mb": 2048}),
    ("luis.martin", "Luis Martín", "luis.martin@ejemplo.com", "local", "user", {}),
    ("marta.lopez@ejemplo.com", "Marta López", "marta.lopez@ejemplo.com", f"oidc-{ENTRAID_UID}", "user",
     {"external_id": "a41f7c02-9d3e-4b8a-8c51-2e6f0b9d7a14"}),
    ("javier.moreno@ejemplo.com", "Javier Moreno", "javier.moreno@ejemplo.com", f"oidc-{ENTRAID_UID}", "admin",
     {"external_id": "c7d2e9a1-5b4f-4c3e-9f08-7a1b6d2e4c95"}),
    ("pedro.sanz", "Pedro Sanz", None, "pam", "user", {}),
    ("elena.navarro", "Elena Navarro", "elena.navarro@ejemplo.com", "local", "user", {"home_quota_mb": 1024}),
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
    ("contabilidad", "Contabilidad", "Administración y contabilidad", f"oidc-{ENTRAID_UID}", "5e8b1d3c-7a2f-4c6e-b9d0-3f1a8e2c6b47",
     ["marta.lopez@ejemplo.com"]),
    ("direccion", "Dirección", "Comité de dirección", f"oidc-{ENTRAID_UID}", "9b4c2e7f-1d8a-4f3b-a6e5-0c7d9f2b1e83",
     ["javier.moreno@ejemplo.com"]),
]


AUDIT = [
    # (hace cuántos minutos, usuario, acción, objetivo, ip, detalle)
    (2, "ana.garcia", "download", "home:/Plan de proyecto.md", "192.0.2.15", "mode=view"),
    (7, "ana.garcia", "download", "home:/Registro de copias.log", "192.0.2.15", "mode=view"),
    (26, "ana.garcia", "download", "home:/Documentos/Informes/Informe ventas octubre.pdf", "192.0.2.15", None),
    (70, "ana.garcia", "download", "proyectos:/Web corporativa/Briefing web.pdf", "192.0.2.15", None),
    (4, "ana.garcia", "upload", "home:/Presupuesto 2026.xlsx", "192.0.2.15", None),
    (11, "marta.lopez@ejemplo.com", "login", None, "198.51.100.23", f"method=oidc-{ENTRAID_UID} mfa=yes"),
    (12, "marta.lopez@ejemplo.com", "download", "contabilidad:/Cierre trimestral T3.xlsx", "198.51.100.23", None),
    (35, "luis.martin", "upload", "proyectos:/Web corporativa/Maquetas/Inicio v3.png", "192.0.2.41", None),
    (58, "ana.garcia", "share_updated", "proyectos", "192.0.2.15", None),
    (95, "carlos.diaz", "login_failed", None, "203.0.113.50", None),
    (96, "carlos.diaz", "login", None, "192.0.2.77", "method=local"),
    (140, "ana.garcia", "api_token_created", "Visual Studio Code (PORTATIL-ANA)", "192.0.2.15", "flow=connect"),
    (2000, "javier.moreno@ejemplo.com", "api_token_created", "Visual Studio Code (MAC-JAVIER)", "198.51.100.40",
     "flow=connect-desktop"),
    (300, "javier.moreno@ejemplo.com", "login", None, "198.51.100.40", f"method=oidc-{ENTRAID_UID}"),
    (180, "raul.gil", "login", None, "192.0.2.60", f"method=oidc-{KEYCLOAK_UID} mfa=yes"),
    (95, "irene.vidal", "login", None, "192.0.2.75", f"method=saml-{ADFS_UID} mfa=yes"),
    (420, "ana.garcia", "user_created", "elena.navarro", "192.0.2.15", None),
    (600, "elena.navarro", "mkdir", "marketing:/Redes sociales", "192.0.2.88", None),
    (1500, None, "ip_banned", "203.0.113.50", None, "trigger=auto reason=login_failed count=20"),
    (4300, "ana.garcia", "settings_updated", "general", "192.0.2.15", None),
]


# Lo que hay en la papelera: (carpeta de StorageWeb, ruta, tamaño o None = carpeta, hace cuántos días se borró)
TRASH = [
    ("home", "Borradores", None, 2), ("home", "Borradores/Propuesta v1.docx", 86 * KB, 2),
    ("home", "Borradores/Propuesta v2.docx", 92 * KB, 2), ("home", "Borradores/Ideas sueltas.txt", 4 * KB, 2),
    ("home", "Presupuesto 2025 (antiguo).xlsx", 210 * KB, 5), ("home", "Captura pantalla.png", 640 * KB, 1),
    ("home", "Acta reunión enero.docx", 48 * KB, 12),
    ("proyectos", "Web corporativa/Maquetas/Inicio v2.png", 1_650 * KB, 3),
    ("proyectos", "Folleto feria (borrador).pdf", 3_200 * KB, 8),
]


# La auditoría de esos borrados (los de la papelera, sin lo que iba dentro de una carpeta) y dos cosas restauradas
AUDIT += [(days * 1440 + 180, "ana.garcia", "delete", f"{root}:/{rel}", "192.0.2.15", "mode=trash")
          for root, rel, _size, days in TRASH if not rel.startswith("Borradores/")]
AUDIT += [(6 * 1440 + 90, "luis.martin", "delete", "proyectos:/Catálogo 2026/Portada antigua.png", "192.0.2.41", "mode=trash"),
          (6 * 1440 + 80, "luis.martin", "trash_restored", "proyectos:/Catálogo 2026/Portada antigua.png", "192.0.2.41", None),
          (4 * 1440 + 200, "ana.garcia", "delete", "home:/Logo empresa.svg", "192.0.2.15", "mode=trash"),
          (4 * 1440 + 190, "ana.garcia", "trash_restored", "home:/Logo empresa.svg", "192.0.2.15", None)]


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
