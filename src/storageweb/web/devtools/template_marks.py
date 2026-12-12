"""Las plantillas que se pintan: su tiempo, su contexto y su fichero; y con ``_DevTemplate``, una marca invisible
(``<!--sw-tpl nombre-->`` … ``<!--/sw-tpl nombre-->``) alrededor de cada plantilla y bloque para que el panel diga
de dónde sale un elemento.
"""
from __future__ import annotations

import inspect
from pathlib import Path
import time

from flask import current_app
import jinja2
import jinja2.runtime

from .common import CONTEXT_KEYS, _notes
from .masking import _masked


def _marked(func, label: str):
    """Envuelve el pintado de una plantilla o de un bloque para dejar sus marcas alrededor. Solo lo que es marcado
    HTML (empieza por «<»): no un texto (un título, el valor de un atributo, JSON). El documento entero, con la marca
    después del ``<!doctype>`` (un comentario antes pondría el navegador en modo de compatibilidad)."""
    def render(context):
        chunks = func(context)
        head = []
        for chunk in chunks:
            head.append(chunk)
            if chunk.strip():
                break
        first = "".join(head).lstrip()
        if not first.startswith("<"):
            yield from head
            yield from chunks
            return
        if first[:9].lower() == "<!doctype":
            end = first.index(">") + 1
            yield first[:end]
            yield f"<!--sw-tpl {label}-->"
            yield first[end:]
        else:
            yield f"<!--sw-tpl {label}-->"
            yield from head
        yield from chunks
        yield f"<!--/sw-tpl {label}-->"
    _WRAPPED[func] = render
    return render


_WRAPPED: dict = {}           # el pintado de cada bloque → su envoltorio con marcas (para {{ super() }})


class _DevContext(jinja2.runtime.Context):
    """``{{ super() }}`` busca el bloque que llama entre los de la plantilla, y el código compilado se nombra a sí
    mismo con la función sin envolver: se le da la envuelta."""

    def super(self, name, current):
        return super().super(name, _WRAPPED.get(current, current))


class _DevTemplate(jinja2.Template):
    """Las plantillas en desarrollo: cada una (y cada bloque) marca en el HTML dónde empieza y acaba lo suyo."""

    @classmethod
    def _from_namespace(cls, environment, namespace, globals):
        t = super()._from_namespace(environment, namespace, globals)
        name = t.name or "?"
        if name.endswith(".html"):
            t.root_render_func = _marked(t.root_render_func, name)
            t.blocks = {key: _marked(fn, f"{name}#{key}") for key, fn in t.blocks.items()}
        return t


def _before_template(_app, template, context):
    notes = _notes()
    if notes is not None:
        notes["rendering"].append((template.name, time.perf_counter()))
        if template.name not in notes["contexts"]:
            notes["contexts"][template.name] = _context_of(context)


def _context_of(context: dict) -> dict:
    """Las variables que recibe una plantilla (no las funciones ni los módulos), con su forma y los secretos
    tapados."""
    out = {}
    for key in sorted(context):
        value = context[key]
        if key.startswith("_") or callable(value) or inspect.ismodule(value):
            continue
        if len(out) >= CONTEXT_KEYS:
            out["…"] = f"{len(context) - CONTEXT_KEYS} más"
            break
        out[key] = _masked(key, value)
    return out


def _after_template(_app, template, context):
    notes = _notes()
    if notes is None or not notes["rendering"]:
        return
    name, started = notes["rendering"].pop()
    took = round((time.perf_counter() - started) * 1000, 1)
    notes["templates"].append({"name": name, "ms": took})
    if not notes["rendering"]:                     # solo la de fuera: las incluidas ya están dentro de su tiempo
        notes["render_ms"] += took


_template_files: dict[str, str] = {}


def _templates_on_disk() -> dict[str, str]:
    """Cada plantilla → su fichero (para abrirla en el editor): recorriendo las carpetas de plantillas de la aplicación
    y de sus blueprints, en el orden en que Flask las busca, sin leerlas (leer cada una costaba ~0,2 s en la primera
    página tras cada arranque)."""
    if not _template_files:
        loaders = [current_app.jinja_loader] + [bp.jinja_loader for bp in current_app.iter_blueprints()]
        for loader in loaders:
            for base in getattr(loader, "searchpath", None) or []:
                root = Path(base)
                for path in root.rglob("*.html"):
                    _template_files.setdefault(path.relative_to(root).as_posix(), str(path))
    return _template_files
