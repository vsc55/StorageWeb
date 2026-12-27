"""Las direcciones antiguas de las páginas movidas de la documentación (un *hook* de MkDocs: ``hooks`` en mkdocs.yml).

``extra.redirect_maps`` de ``mkdocs.yml`` dice la página vieja y la nueva (``vieja.md: nueva.md``, con ``#apartado`` si
hace falta): al construir la documentación se escribe en la dirección vieja una página que lleva a la nueva y conserva
el ``#…`` con el que se llegó. Una página nueva que no existe es un aviso, y con ``--strict``, un error."""
from __future__ import annotations

import html
import logging
import posixpath
from pathlib import Path

log = logging.getLogger("mkdocs.hooks.docs_redirects")

PAGE = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Esta página se ha movido</title>
<link rel="canonical" href="{url}">
<script>location.replace("{url}" + ({has_anchor} ? "" : location.hash))</script>
<meta http-equiv="refresh" content="0; url={url}">
</head>
<body><p>Esta página se ha movido: <a href="{url}">ir a la nueva</a>.</p></body>
</html>
"""


def page_url(source: str) -> str:
    """La dirección de una página de ``docs/`` en el sitio: ``a/b.md`` → ``a/b/``, ``a/index.md`` → ``a/``."""
    path = source[: -len(".md")]
    if path == "index" or path.endswith("/index"):
        path = path[: -len("index")]
    return path.rstrip("/") + "/" if path else ""


def redirect_page(old: str, new: str) -> tuple[str, str]:
    """``(archivo, contenido)``: dónde va la página de la dirección vieja y lo que lleva dentro."""
    target, _sep, anchor = new.partition("#")
    where = page_url(old)
    url = posixpath.relpath(page_url(target) or ".", where or ".") + "/" + (f"#{anchor}" if anchor else "")
    return where + "index.html", PAGE.format(url=html.escape(url), has_anchor="true" if anchor else "false")


def on_post_build(config, **_kwargs) -> None:
    docs, site = Path(config["docs_dir"]), Path(config["site_dir"])
    for old, new in (config["extra"].get("redirect_maps") or {}).items():
        if not (docs / new.partition("#")[0]).is_file():
            log.warning("redirect_maps: «%s» lleva a «%s», que no existe", old, new)
            continue
        if (docs / old).is_file():
            log.warning("redirect_maps: «%s» sigue existiendo", old)
            continue
        name, text = redirect_page(old, new)
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
