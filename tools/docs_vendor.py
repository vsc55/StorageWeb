"""Las bibliotecas de JavaScript de la documentación, de StorageWeb (un *hook* de MkDocs: ``hooks`` en mkdocs.yml).

Aquí se copian al sitio, en ``assets/<biblioteca>/``, las de ``static/vendor/`` (la versión fijada en
``tools/vendor.py``), para no pedirlas a servidores de otros:

- **Mermaid**, los diagramas: se carga solo en las páginas que tienen alguno. El tema Material lo pide a unpkg.com si la
  página no lo trae ya.
- **Scalar**, el explorador de la API: lo carga su página (``docs/referencia/explorador.html``)."""
from __future__ import annotations

from pathlib import Path

VENDOR = Path(__file__).resolve().parents[1] / "src" / "storageweb" / "web" / "static" / "vendor"
LIBRARIES = ("mermaid", "scalar")
MERMAID = "assets/mermaid/mermaid.min.js"
# El tema «base» pinta los grupos con las variables de docs/css/mermaid.css; el de serie les da un color fijo, que no
# vale en oscuro
BASE_THEME = """<script>
  const initialize = mermaid.initialize;
  mermaid.initialize = (options) => initialize({ ...options, theme: "base" });
</script>"""


def on_files(files, *, config, **_kwargs):
    from mkdocs.structure.files import File
    for library in LIBRARIES:
        for path in sorted((VENDOR / library).iterdir()):          # el programa y su licencia
            files.append(File.generated(config, f"assets/{library}/{path.name}", abs_src_path=str(path)))
    return files


def on_page_content(content: str, *, page, **_kwargs) -> str:
    """El programa va al final del contenido y sin ``defer``: tiene que estar cuando arranca el del tema."""
    from mkdocs.utils import get_relative_url
    if 'class="mermaid"' not in content:
        return content
    return f'{content}\n<script src="{get_relative_url(MERMAID, page.url)}"></script>\n{BASE_THEME}'
