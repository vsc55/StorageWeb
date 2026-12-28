"""Tests en un navegador de verdad (Edge o Chrome sin ventana, tests/browser/*.test.mjs) contra un servidor real.

Prueban lo que solo existe en el navegador: el JavaScript de las páginas, la CSP (cualquier error de la consola
falla), el modal propio, cargar más al bajar y el filtro del servidor, el visor con un diagrama Mermaid en su
marco aislado, el editor con Ctrl+S, las imágenes del visor, el buscador Ctrl+K, la barra de guardar de los ajustes y las passkeys
(con un autenticador virtual del navegador, en ``http://localhost``: el único origen sin HTTPS donde se admiten),
también para entrar solo con una.

Hace falta Node 18 o posterior y Edge o Chrome (``STORAGEWEB_BROWSER``). Sin ellos se omite, salvo con
``STORAGEWEB_REQUIRE_BROWSER=1`` (la CI), que entonces falla: así no se deja de probar sin darse cuenta.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from tests.helpers import PASSWORD, ROOT, S, add_user, automatic_backup, browser, node, serve_in_thread, update_settings

REQUIRED = os.environ.get("STORAGEWEB_REQUIRE_BROWSER") == "1"
NODE = node()
BROWSER = browser()
pytestmark = pytest.mark.skipif(not REQUIRED and (NODE is None or BROWSER is None),
                                reason="hace falta Node 18+ y Edge o Chrome (STORAGEWEB_BROWSER)")

MARKDOWN = """# Notas

Texto con **negrita**.

```mermaid
flowchart LR
  A[Subir] --> B[Ver]
```

```mermaid
gantt
  dateFormat YYYY-MM-DD
  section Copias
  Completa :a1, 2026-01-01, 10d
```
"""


_CHECKS = []      # cuántas comprobaciones lleva (la segunda trae una vulnerabilidad)
FAILURE_LINES = 25   # de cada escenario que falla, las líneas de su error que se enseñan


def failures(text: str) -> str:
    """De la salida de ``node --test``, cada escenario que falla con su error: «not ok N - …» (TAP, el formato sin
    terminal, el del CI de Windows) o «✖ …» (spec) y las líneas que lo siguen. El final de la salida no basta: con
    muchos escenarios, los fallos quedan más arriba."""
    lines = text.splitlines()
    found = []
    for i, line in enumerate(lines):
        bare = line.strip()
        if bare.startswith("not ok ") or (bare.startswith("✖ ") and "failing tests" not in bare):
            found.append("\n".join(lines[i:i + FAILURE_LINES]))
    return "\n---\n".join(found)


def _slow_check(rows, timeout=None, progress=None, min_days=0):
    """La comprobación de vulnerabilidades sin salir a internet: avanza por sus fases despacio (para ver la barra y
    dejarla en segundo plano) y devuelve dos bibliotecas: zeta la pide StorageWeb y pide alfa (las dependencias)."""
    import time
    for done in range(4):
        progress("versions", done, 3)
        time.sleep(0.6)
    progress("vulnerabilities", 0, 1)
    time.sleep(0.4)
    progress("details", 1, 1)
    _CHECKS.append(1)
    # Las dos, al día (su versión más nueva es la instalada)
    row = {"ecosystem": "PyPI", "kind": "Python", "group": "other", "state": "current", "url": "",
           "error": "", "vulns": [], "risk": 0}
    # La segunda vez, alfa con una vulnerabilidad (inventada): el modal se queda con el resultado y el diagrama la marca
    vulns = [] if len(_CHECKS) == 1 else [{"id": "GHSA-prue-ba00-0001", "url": "https://osv.dev/", "aliases": [],
                                           "cve": "CVE-2026-00001", "cve_url": "https://www.cve.org/CVERecord?id=CVE-2026-00001",
                                           "severity": "high", "score": 8.1, "severity_published": True, "summary": "Inventada"}]
    return {"at": "2026-11-21T10:00:00+00:00", "checked_count": 2, "behind": 0, "vulns_ok": True, "vulns_error": "",
            "vuln_total": len(vulns), "vulnerable_count": int(bool(vulns)), "worst": "high" if vulns else "",
            "rows": [{**row, "name": "zeta", "installed": "1.10.0", "latest": "1.10.0", "group": "required",
                      "required_by": []},
                     {**row, "name": "alfa", "installed": "1.9.0", "latest": "1.9.0", "required_by": ["zeta"],
                      "vulns": vulns}]}


def test_in_a_real_browser(make_app, home, monkeypatch):
    assert NODE and BROWSER, "STORAGEWEB_REQUIRE_BROWSER=1 pero no hay Node 18+ o un navegador"
    from storageweb.core import advisories
    _CHECKS.clear()
    monkeypatch.setattr(advisories.job, "check", _slow_check)
    # Entra ID con el directorio simulado: Personas → Importar busca mientras se escribe
    from storageweb.providers.entraid import directory as entraid_directory
    from tests.integration.auth.test_entraid_import import JUAN, PEDRO
    people = {"oid-juan": JUAN, "oid-pedro": PEDRO}
    monkeypatch.setattr(entraid_directory, "search_users", lambda section, text, limit=25: [
        u for u in people.values() if u["displayName"].lower().startswith(text.lower())])
    monkeypatch.setattr(entraid_directory, "get_user", lambda section, oid: people.get(oid))
    monkeypatch.setattr(entraid_directory, "member_groups", lambda section, oid: [])
    monkeypatch.setattr(entraid_directory, "assignment", lambda section: {"required": True, "users": {"oid-pedro"}})
    everyone = sorted(people.values(), key=lambda u: u["displayName"])
    monkeypatch.setattr(entraid_directory, "list_users", lambda section, skiptoken="", page_size=50: (
        everyone[int(skiptoken or 0):int(skiptoken or 0) + 1],
        str(int(skiptoken or 0) + 1) if int(skiptoken or 0) + 1 < len(everyone) else ""))
    # El buscador de grupos de la tarjeta de Entra ID (tests/browser/admin-login.test.mjs): un grupo y los App Roles
    systems = {"external_id": "11111111-1111-1111-1111-111111111111", "label": "Sistemas", "description": "", "kind": "security"}
    monkeypatch.setattr(entraid_directory, "search_groups", lambda section, text, limit=20: [
        systems] if "sistemas".startswith(text.strip().lower()) else [])
    monkeypatch.setattr(entraid_directory, "info_for", lambda section, ids: {
        i: {k: systems[k] for k in ("label", "description", "kind")} for i in ids if i == systems["id"]})
    monkeypatch.setattr(entraid_directory, "app_roles", lambda section: [
        {"value": "Auditores", "label": "Auditores", "description": "Solo la auditoría"},
        {"value": "StorageWeb.Admin", "label": "StorageWeb Admin", "description": "Todo"}])
    # El inicio de sesión con Microsoft en el modal común (tests/browser/admin-notifications.test.mjs): un código que nunca se canjea
    from storageweb.providers.entraid import register as entraid_register
    monkeypatch.setattr(entraid_register, "device_start", lambda *a: {
        "device_code": "dc", "user_code": "CTHMX4422", "verification_uri": "https://microsoft.com/devicelogin",
        "expires_in": 900, "interval": 1})
    monkeypatch.setattr(entraid_register, "device_poll", lambda *a: {"error": "authorization_pending"})
    from tests.sso_helpers import entraid_auth, entraid_cfg
    # Una carpeta sin papelera: reemplazar en ella avisa de que es para siempre (tests/browser/user.test.mjs)
    bare = home.parent / "sin-papelera"
    bare.mkdir(parents=True)
    (bare / "texto.txt").write_text("el que ya estaba\n", encoding="utf-8")
    app = make_app({"tables": {"folder_page_size": 50, "listing_mode": "scroll"},
                    "storage": {"shares": [{"uid": S("bare"), "address": "bare", "label": "Sin papelera", "path": str(bare),
                                            "users": ["*"], "trash_enabled": False}]},
                    "permissions": {"user": {"edit": True, "share_links": True, "view_trash": True}},
                    "auth": entraid_auth(**entraid_cfg(role_mappings={"storageweb.admin": "admin", "lectores": "user"}))})
    app.config["SW_SYNC_JOBS"] = False       # la comprobación de vulnerabilidades en su hilo, como de verdad
    add_user(app, "ana")
    add_user(app, "root", role="admin")
    add_user(app, "pepa")      # la de las passkeys (tests/browser/passkeys.test.mjs)
    add_user(app, "luis", email="luis@example.com", display_name="Luis Gil")   # el del modal de contraseña y el
                                                                               # buscador de direcciones (admin-*.test.mjs)
    # «Mi actividad» (tests/browser/user.test.mjs): más de una página para pasar de página y abrir el detalle
    with app.app_context():
        from storageweb.db.repositories import audit
        from storageweb.web.context import get_db
        for i in range(30):
            audit.log(get_db(), "upload", f"home:/Actividad/a{i:02d}.txt", username="ana", ip="192.0.2.7",
                      detail=str(1000 + i))
        for i in range(60):           # carpetas alternas: no se juntan, la línea de tiempo trae más de un trozo
            audit.log(get_db(), "download", f"home:/{'XY'[i % 2]}/d{i:02d}.txt", username="ana", ip="192.0.2.7")
    for days in (1, 2):            # la retención de las copias (tests/browser/admin-backups.test.mjs)
        automatic_backup(app, days)
    # Eliminar varios en segundo plano (tests/browser/user.test.mjs): lento a propósito para ver la barra, dejarlo en
    # segundo plano y cambiar de página mientras sigue
    from storageweb.core import trash as trash_core
    real_delete = trash_core.delete_item

    def slow_delete(*args, **kwargs):
        time.sleep(0.25)
        return real_delete(*args, **kwargs)
    monkeypatch.setattr(trash_core, "delete_item", slow_delete)
    # «Ejecutar ahora» Comprobar la papelera (tests/browser/admin-maintenance.test.mjs): unos pasos lentos tras la de verdad,
    # para ver la barra, dejarla en segundo plano y volver a abrirla desde el aviso de la esquina
    from storageweb.core.trash import checking as trash_checking
    real_check = trash_checking.check

    def slow_check(conn, cfg, seconds=None, start=None, run=None):
        found = real_check(conn, cfg, seconds=seconds, start=start, run=run)
        if run is not None and run.by_hand:
            run.total, run.done = 15, 0
            for i in range(15):
                run.step(f"paso {i + 1}")
                time.sleep(0.2)
        return found
    monkeypatch.setattr(trash_checking, "check", slow_check)
    (home / "Viejo" / "sub").mkdir(parents=True)          # la papelera: una carpeta borrada que se despliega
    (home / "Viejo" / "sub" / "recuperar.txt").write_text("r", encoding="utf-8")
    (home / "Navegar" / "Sub").mkdir(parents=True)        # navegar sin recargar la web (softnav.js)
    (home / "Monton").mkdir()                             # más que tables.folder_page_size: «Mostrar más»
    for i in range(60):
        (home / "Monton" / f"m{i:02d}.txt").write_text("m", encoding="utf-8")
    (home / "Lejos").mkdir()                              # «Ir» de Recientes: un archivo más allá del primer trozo
    for i in range(60):
        (home / "Lejos" / f"l{i:02d}.txt").write_text("l", encoding="utf-8")
    batch = home / "Lote"
    batch.mkdir(parents=True)
    for i in range(12):
        (batch / f"l{i:02d}.txt").write_text("x", encoding="utf-8")
    many = home / "Muchos"
    many.mkdir(parents=True)
    for i in range(120):
        (many / f"f{i:03d}.txt").write_text("x", encoding="utf-8")
    (home / "notas.md").write_text(MARKDOWN, encoding="utf-8")
    (home / "texto.txt").write_text("primera línea\n", encoding="utf-8")
    (home / "borrar.txt").write_text("x", encoding="utf-8")
    (home / "borrador.txt").write_text("original\n", encoding="utf-8")   # el editor que recupera lo no guardado
    # Una imagen de verdad (Pillow, dependencia de desarrollo): también tiene miniatura en el explorador
    from PIL import Image
    Image.new("RGBA", (1, 1), (255, 255, 255, 255)).save(home / "foto.png", "PNG")
    (home / "script.py").write_text('def saluda(nombre):\n    """Varias\n    líneas"""\n    return f"hola {nombre}"  # fin\n',
                                    encoding="utf-8", newline="\n")      # LF también en Windows

    with serve_in_thread(app) as port:
        # Las passkeys se atan al nombre de network.public_url: localhost, que el navegador admite sin HTTPS
        update_settings(app, network={"public_url": f"http://localhost:{port}"}, security={"passkey_login_enabled": True})
        env = {**os.environ, "STORAGEWEB_TEST_URL": f"http://127.0.0.1:{port}", "STORAGEWEB_TEST_PASSWORD": PASSWORD,
               "STORAGEWEB_TEST_LOCALHOST_URL": f"http://localhost:{port}",
               "STORAGEWEB_BROWSER": BROWSER}
        tests = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests" / "browser").glob("*.test.mjs"))
        # Solo unos escenarios (al desarrollar): STORAGEWEB_BROWSER_ONLY=vulnerabilidades (una parte de su nombre); solo
        # los ficheros que lo tienen (los demás abrirían el navegador para nada)
        only = os.environ.get("STORAGEWEB_BROWSER_ONLY", "").strip()
        pattern = [f"--test-name-pattern={only}"] if only else []
        if only:
            tests = [t for t in tests if only in (ROOT / t).read_text(encoding="utf-8")]
            if not tests:            # sin ficheros, node buscaría pruebas por todo el proyecto
                pytest.fail(f"Ningún escenario del navegador contiene «{only}» (STORAGEWEB_BROWSER_ONLY)")
        try:
            result = subprocess.run([NODE, "--test", "--test-concurrency=1", *pattern, *tests], cwd=ROOT, env=env,
                                    capture_output=True, text=True, encoding="utf-8", timeout=600)
        except subprocess.TimeoutExpired as exc:
            # Lo que llegó a decir antes de cortarlo: dónde se quedó
            said = (exc.stdout or b"") if isinstance(exc.stdout, bytes) else (exc.stdout or "").encode("utf-8")
            pytest.fail("La prueba del navegador no acabó en 10 minutos. Lo último que dijo:\n"
                        + said.decode("utf-8", "replace")[-6000:])
    output = result.stdout[-6000:] + result.stderr[-3000:]
    if result.returncode != 0:
        # Primero qué falló (con su error) y luego el final de la salida
        output = f"{failures(result.stdout) or '(sin «not ok» ni «✖» en la salida)'}\n=== final de la salida ===\n{output}"
        sys.stderr.write(output)
    assert result.returncode == 0, output
    if only:                        # solo unos escenarios: lo demás se omite y lo que dejan los otros no está
        assert "fail 0" in result.stdout, output
        return
    assert "fail 0" in result.stdout and "skipped 0" in result.stdout, output   # nada se omite
    assert (home / "texto.txt").read_text(encoding="utf-8") == "primera línea\nañadida desde el navegador\n"
    assert (home / "subido.txt").read_text(encoding="utf-8") == "subido desde el navegador\n"   # files/upload.js
