"""Visor de archivos (/view/…): Markdown renderizado o su código, texto con números de línea, HTML y SVG como
código, límites, permisos, carpetas ocultas, auditoría y enlaces desde el explorador."""
from __future__ import annotations

import re

from storageweb.db.repositories import audit
from storageweb.web.context import get_db

from tests.helpers import login, visible, signed_in


def _files(home):
    docs = home / "docs"
    docs.mkdir(parents=True)
    (docs / "guia.md").write_text(
        "# Guía\n\n## Instalar\n\nVer [la otra](otra.md#Pasos), [fuera](../../../../etc/passwd), "
        "[malo](javascript:alert(1)) y [web](https://ejemplo.com).\n\n"
        "![esquema](esquema.png) ![rastreo](https://tracker.example/p.gif)\n\n"
        "<script>alert('x')</script>\n", encoding="utf-8")
    (docs / "otra.md").write_text("## Pasos\n", encoding="utf-8")
    (docs / "esquema.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (docs / "app.log").write_text("2026 INFO ok\n2026 WARN cuidado\n2026 ERROR mal\n", encoding="utf-8")
    (docs / "pagina.html").write_text("<script>alert('x')</script>\n", encoding="utf-8")
    (docs / "datos.bin").write_bytes(b"\x00\x01\x02\x03")
    (docs / "latin.txt").write_bytes("año".encode("cp1252"))
    (docs / "falso.txt").write_bytes(bytes([0, 1]) + b"binario")
    return docs


def test_markdown_rendered_and_source(app, logged, home):
    client, _ = logged
    _files(home)
    page = client.get("/view/home/docs/guia.md")
    assert page.status_code == 200
    html = visible(page.get_data(as_text=True))
    assert '<h2 id="h-instalar">Instalar</h2>' in html
    assert "&lt;script&gt;alert" in html and "<script>alert" not in html          # el HTML del documento es texto
    assert 'href="/view/home/docs/otra.md#h-pasos"' in html                       # otro .md, al visor
    assert "passwd" not in html                                                   # fuera de la raíz: solo el texto
    assert 'href="javascript' not in html and 'href="https://ejemplo.com"' in html
    assert '<img src="/download/home/docs/esquema.png" alt="esquema"' in html
    assert 'src="https://tracker.example' not in html and "md-blocked" in html     # imágenes de fuera, no
    assert "En este documento" in html and 'href="#h-instalar"' in html
    assert 'class="segment is-active" href="/view/home/docs/guia.md"' in html
    source = visible(client.get("/view/home/docs/guia.md?view=code").get_data(as_text=True))
    assert 'id="viewer-text"' in source and "&lt;script&gt;alert" in source and "<h2" not in source


def test_text_log_markup_binary_and_encoding(app, logged, home):
    client, _ = logged
    _files(home)
    log = client.get("/view/home/docs/app.log").get_data(as_text=True)
    assert '<li class="level-warning">2026 WARN cuidado</li>' in log and '<li class="level-error">2026 ERROR mal</li>' in log
    assert "3 líneas" in log and "Ajustar líneas" in log
    markup = client.get("/view/home/docs/pagina.html").get_data(as_text=True)
    assert "Se muestra su código, no la página" in markup and "<script>alert" not in visible(markup)
    binary = client.get("/view/home/docs/falso.txt").get_data(as_text=True)    # .txt pero binario por dentro
    assert "no es un archivo de texto" in binary.lower() and 'id="viewer-text"' not in binary
    unknown = client.get("/view/home/docs/datos.bin")                            # fuera de la lista: se descarga
    assert unknown.status_code == 302 and unknown.location.endswith("/download/home/docs/datos.bin")
    latin = client.get("/view/home/docs/latin.txt").get_data(as_text=True)
    assert "<li>año</li>" in latin and "Windows-1252" in latin


def test_too_large(app, logged, home):
    client, _ = logged
    docs = _files(home)
    (docs / "grande.md").write_text("x" * (2 * 1024 * 1024 + 10), encoding="utf-8")
    page = client.get("/view/home/docs/grande.md").get_data(as_text=True)
    assert "demasiado grande" in page and "más de 2 MB" in page and 'id="viewer-text"' not in page


def test_previous_next_and_audit(app, logged, home):
    client, _ = logged
    _files(home)
    page = client.get("/view/home/docs/latin.txt").get_data(as_text=True)
    # Solo los que se ven, por nombre: app.log, esquema.png, falso.txt, guia.md, latin.txt, otra.md… (no .bin)
    assert 'href="/view/home/docs/guia.md"' in page and 'href="/view/home/docs/otra.md"' in page
    with app.app_context():
        row = audit.recent(get_db(), 1, action="download")[0]
    assert row["target"] == "home:/docs/latin.txt" and row["detail"] == "mode=view"
    # Desde otra página (?next=, Buscar → Duplicados): el botón vuelve allí y no hay anterior/siguiente; una dirección
    # de fuera no se acepta (vuelve a la carpeta)
    page = client.get("/view/home/docs/latin.txt?next=/search/duplicates").get_data(as_text=True)
    assert 'viewer-back" href="/search/duplicates"' in page and 'href="/view/home/docs/guia.md"' not in page
    page = client.get("/view/home/docs/latin.txt?next=//otro.sitio/x").get_data(as_text=True)
    assert 'viewer-back" href="/f/home/docs"' in page and 'href="/view/home/docs/guia.md"' in page


def test_permissions_hidden_and_folders(app, make_app, client, home):
    app = make_app({"permissions": {"user": {"download": False}}, "storage": {"hidden_patterns": ["secreto.md"]}})
    c, _ = signed_in(app, "ana", csrf_url=None)
    docs = _files(home)
    (docs / "secreto.md").write_text("x", encoding="utf-8")
    assert c.get("/view/home/docs/guia.md").status_code == 403                    # el permiso de descargar
    other = make_app({"storage": {"hidden_patterns": ["secreto.md"]}})
    c2, _ = signed_in(other, "luis", csrf_url=None)
    luis = home.parent / "luis"
    (luis / "d").mkdir(parents=True)
    (luis / "d" / "secreto.md").write_text("x", encoding="utf-8")
    assert c2.get("/view/home/d/secreto.md").status_code == 404                   # oculto: como si no existiera
    assert c2.get("/view/home/d").status_code == 404                              # una carpeta no se «ve»
    assert c2.get("/view/home/../ana/docs/guia.md").status_code == 404


def test_browser_links_to_the_viewer(app, logged, home):
    client, _ = logged
    _files(home)
    page = client.get("/f/home/docs/").get_data(as_text=True)
    assert 'data-href="/view/home/docs/guia.md"' in page and 'data-view-url="/view/home/docs/guia.md"' in page
    assert 'data-download-url="/download/home/docs/guia.md"' in page
    assert 'data-href="/download/home/docs/datos.bin"' in page and 'data-view-url=""' in page   # no se ve: se descarga
    found = client.get("/search?q=guia&wait=1").get_data(as_text=True)     # sin JavaScript: en el momento
    assert 'href="/view/home/docs/guia.md"' in found


def test_diagrams_are_drawn_in_an_isolated_frame(app, logged, home):
    client, _ = logged
    docs = _files(home)
    (docs / "flujo.md").write_text("# Flujo\n\n```mermaid\nflowchart LR\n  A --> B\n```\n", encoding="utf-8")
    page = client.get("/view/home/docs/flujo.md").get_data(as_text=True)
    assert 'data-diagram-frame-url="/diagram-frame"' in page and 'class="md-diagram"' in page
    assert "data-diagram-frame-url" not in client.get("/view/home/docs/otra.md").get_data(as_text=True)

    frame = app.test_client().get("/diagram-frame?dark=1")        # sin sesión: no lleva datos
    assert frame.status_code == 200
    csp = frame.headers["Content-Security-Policy"]
    assert csp.startswith("sandbox allow-scripts;") and "allow-same-origin" not in csp   # origen opaco
    assert "script-src 'self' http://localhost" in csp and "connect-src 'none'" in csp
    assert "frame-ancestors 'self' http://localhost" in csp and frame.headers["X-Frame-Options"] == "SAMEORIGIN"
    body = frame.get_data(as_text=True)
    assert "/static/vendor/mermaid/mermaid.min.js" in body and 'content="dark"' in body


def test_preview_settings(make_app, home):
    """preview.*: desactivar el visor, los diagramas, extensiones de más o excluidas y el tamaño máximo."""
    app = make_app({"preview": {"enabled": False}})
    c, _ = signed_in(app, "ana", csrf_url=None)
    docs = _files(home)
    resp = c.get("/view/home/docs/guia.md")                       # sin visor: a la descarga
    assert resp.status_code == 302 and resp.location.endswith("/download/home/docs/guia.md")
    assert 'data-href="/download/home/docs/guia.md"' in c.get("/f/home/docs/").get_data(as_text=True)

    from storageweb.settings.defaults import PREVIEW_EXTENSIONS
    app = make_app({"preview": {"diagrams": False, "extensions": [*PREVIEW_EXTENSIONS, "dat"],
                                "blocked_extensions": [".LOG"], "max_mb": 1}})
    c = app.test_client()
    login(c, "ana")
    (docs / "flujo.md").write_text("```mermaid\nflowchart LR\n  A --> B\n```\n", encoding="utf-8")
    (docs / "medidas.dat").write_text("1 2 3", encoding="utf-8")
    page = c.get("/view/home/docs/flujo.md").get_data(as_text=True)
    assert "data-diagram-frame-url" not in page and "language-mermaid" in page   # el código, sin Mermaid
    assert c.get("/diagram-frame").status_code == 404
    assert "<li>1 2 3</li>" in c.get("/view/home/docs/medidas.dat").get_data(as_text=True)
    assert c.get("/view/home/docs/app.log").status_code == 302              # excluida: se descarga
    listing = c.get("/f/home/docs/").get_data(as_text=True)
    assert 'data-href="/download/home/docs/app.log"' in listing and 'data-view-url="/view/home/docs/medidas.dat"' in listing
    (docs / "mediano.txt").write_text("y" * (1024 * 1024 + 5), encoding="utf-8")
    assert "Archivo grande" in c.get("/view/home/docs/mediano.txt").get_data(as_text=True)   # por partes


def test_preview_settings_page(app, admin):
    client, token = admin
    page = client.get("/admin/settings/preview").get_data(as_text=True)
    assert 'name="preview_diagrams"' in page and 'name="preview_blocked_extensions"' in page
    assert 'name="preview_extensions" id="pv-extensions" rows="5" class="mono" data-list' in page and "markdown, md" in page
    client.post("/admin/settings/preview", data={"_csrf": token, "preview_thumbnail_max_mb": "30", "preview_thumbnail_cache_mb": "500", "preview_enabled": "on", "preview_max_mb": "5",
                                                 "preview_extensions": "md, txt\ndat .OUT",
                                                 "preview_blocked_extensions": "env"})
    from tests.helpers import stored_settings
    stored = stored_settings(app)["preview"]
    assert stored["diagrams"] is False and stored["max_mb"] == 5
    assert stored["extensions"] == ["dat", "md", "out", "txt"] and stored["blocked_extensions"] == ["env"]
    bad = client.post("/admin/settings/preview", data={"_csrf": token, "preview_thumbnail_max_mb": "30", "preview_thumbnail_cache_mb": "500", "preview_enabled": "on", "preview_max_mb": "50"})
    assert "preview.max_mb no puede ser más de 20" in bad.get_data(as_text=True)
    bad = client.post("/admin/settings/preview", data={"_csrf": token, "preview_thumbnail_max_mb": "30", "preview_thumbnail_cache_mb": "500", "preview_enabled": "on", "preview_max_mb": "2",
                                                       "preview_extensions": "md, a/b"})
    assert "a/b no es una extensión de archivo" in bad.get_data(as_text=True)


def test_large_text_is_shown_by_parts(make_app, home):
    """Un texto más grande que preview.max_mb se ve por trozos con líneas enteras: un registro, de entrada por el final;
    lo demás, por el principio."""
    app = make_app({"preview": {"max_mb": 1}})
    c, _ = signed_in(app, "ana", csrf_url=None)
    docs = home / "docs"
    docs.mkdir(parents=True)
    lines = [f"2026-11-20 linea {i:06d} INFO todo bien" for i in range(60000)]   # ~2,2 MB
    (docs / "grande.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    tail = c.get("/view/home/docs/grande.log").get_data(as_text=True)
    assert "linea 059999" in tail and "linea 000000" not in tail and "Archivo grande" in tail
    assert 'class="code-lines no-numbers"' not in tail and "?from_byte=0" in tail   # en el disco se sabe su línea
    head = c.get("/view/home/docs/grande.log?from_byte=0").get_data(as_text=True)
    assert "<li>2026-11-20 linea 000000 INFO todo bien</li>" in head and "linea 059999" not in head
    middle = c.get("/view/home/docs/grande.log?from_byte=1000001").get_data(as_text=True)
    first = re.search(r'id="viewer-text"[^>]*>(<li[^<]*)', middle).group(1)
    assert first.startswith("<li>2026-11-20 linea ")                               # empieza en una línea entera
    assert "data-scroll-end" in tail and "?from_byte=end" in tail      # el final, y se baja hasta la última línea
    assert "data-scroll-end" not in c.get("/view/home/docs/grande.log?from_byte=1000001").get_data(as_text=True)
    # Un texto grande que no es un registro (código, traducciones): de entrada por el principio, sin bajar al final
    (docs / "grande.js").write_text("\n".join(f"var linea{i:06d} = 1;" for i in range(90000)) + "\n", encoding="utf-8")
    js = c.get("/view/home/docs/grande.js").get_data(as_text=True)
    assert "linea000000" in js and "linea089999" not in js and "data-scroll-end" not in js
    end = c.get("/view/home/docs/grande.js?from_byte=end").get_data(as_text=True)
    assert "linea089999" in end and "data-scroll-end" in end
    (docs / "grande.md").write_text("x" * (1024 * 1024 + 10), encoding="utf-8")
    assert "demasiado grande" in c.get("/view/home/docs/grande.md").get_data(as_text=True)   # el Markdown, no


def test_large_text_parts_follow_each_other(make_app, home):
    """Las partes que el visor añade al bajar (?fragment=text&from_byte=) y al subir (?fragment=text&before_byte=) encajan sin perder ni repetir
    una línea, con el número de su primera línea; juntas, el texto dice que se ve entero."""
    app = make_app({"preview": {"max_mb": 1}})
    c, _ = signed_in(app, "ana", csrf_url=None)
    docs = home / "docs"
    docs.mkdir(parents=True)
    lines = [f"var linea{i:06d} = 1;" for i in range(90000)]   # ~2 MB: tres partes
    (docs / "grande.js").write_text("\n".join(lines) + "\n", encoding="utf-8")
    page = c.get("/view/home/docs/grande.js").get_data(as_text=True)
    assert 'data-line="1"' in page and 'data-start="0"' in page and "data-part-url=" in page
    assert "Numerar líneas" in page and "Ajustar líneas" in page
    end = int(page.split('data-end="', 1)[1].split('"', 1)[0])

    def texts(part):
        return re.findall(r"<li>(.*?)</li>", part["html"])

    seen = re.findall(r"<li>(var linea\d+ = 1;)</li>", page)
    while end < (docs / "grande.js").stat().st_size:
        part = c.get(f"/view/home/docs/grande.js?fragment=text&from_byte={end}&seen_range=0-{end}").get_json()
        assert part["start"] == end and part["line"] == len(seen) + 1
        seen += texts(part)
        end = part["end"]
    assert seen == lines                                       # ni una línea perdida ni repetida
    assert part["label"].startswith("Archivo grande: lo ves entero")
    # Hacia arriba, desde el final: la parte acaba justo donde empieza lo que ya se ve
    tail = c.get("/view/home/docs/grande.js?from_byte=end").get_data(as_text=True)
    start = int(tail.split('data-start="', 1)[1].split('"', 1)[0])
    first = int(tail.split('data-line="', 1)[1].split('"', 1)[0])
    up = c.get(f"/view/home/docs/grande.js?fragment=text&before_byte={start}").get_json()
    assert up["end"] == start and texts(up)[-1] == lines[first - 2] and up["line"] + len(texts(up)) == first


def test_code_colors(make_app, home):
    """preview.highlight: el código lleva su lenguaje y la página carga highlight.js (con el lenguaje extra si hace
    falta); los logs, los archivos grandes y el ajuste desactivado, sin colores."""
    app = make_app()
    c, _ = signed_in(app, "ana", csrf_url=None)
    home.mkdir(parents=True, exist_ok=True)
    (home / "app.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (home / "deploy.ps1").write_text("Get-Item .\n", encoding="utf-8")
    (home / "Dockerfile").write_text("FROM python:3\n", encoding="utf-8")
    (home / "app.log").write_text("2026 ERROR mal\n", encoding="utf-8")
    (home / "notas.txt").write_text("hola\n", encoding="utf-8")
    (home / "guia.md").write_text("# G\n\n```python\nx = 1\n```\n", encoding="utf-8")
    (home / "grande.py").write_text("x = 1\n" * 200_000, encoding="utf-8")          # ~1,2 MB
    page = c.get("/view/home/app.py").get_data(as_text=True)
    assert 'data-lang="python"' in page and "vendor/highlight/highlight.min.js" in page
    assert "languages/powershell.min.js" not in page
    page = c.get("/view/home/deploy.ps1").get_data(as_text=True)
    assert 'data-lang="powershell"' in page and "languages/powershell.min.js" in page
    assert 'data-lang="dockerfile"' in c.get("/view/home/Dockerfile").get_data(as_text=True)
    for name in ("app.log", "notas.txt"):
        page = c.get(f"/view/home/{name}").get_data(as_text=True)
        assert "data-lang" not in page and "highlight.min.js" not in page
    md = c.get("/view/home/guia.md").get_data(as_text=True)
    assert 'class="language-python"' in md and "highlight.min.js" in md
    assert 'data-lang="markdown"' in c.get("/view/home/guia.md?view=code").get_data(as_text=True)
    assert "data-lang" not in c.get("/view/home/grande.py").get_data(as_text=True)
    off = make_app({"preview": {"highlight": False}})
    c2 = off.test_client()
    login(c2, "ana")
    page = c2.get("/view/home/app.py").get_data(as_text=True)
    assert "data-lang" not in page and "highlight.min.js" not in page
