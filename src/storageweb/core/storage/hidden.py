"""Lo oculto para todos (``storage.hidden_patterns``: patrones como los de .gitignore, ``storageweb/patterns.py``) y lo interno
(la papelera, ``.sw-trash``): se comprueba en cada entrada (web, API, unidad de red) y no sale en los listados.
"""
from __future__ import annotations

from ... import patterns
from ...i18n import _
from .. import backends
from ..safe_paths import NameNotAllowed, is_internal_name


def is_internal(rel: str) -> bool:
    """Si algún trozo de la ruta es de StorageWeb (la papelera, una subida a medias): ``safe_paths.is_internal_name``."""
    return any(is_internal_name(part) for part in rel.split("/") if part)


def is_hidden(cfg: dict, rel: str, is_dir: bool = True) -> bool:
    """¿Está oculta para todos (``storage.hidden_patterns``) o es de StorageWeb (la papelera)? Sin saber si es carpeta, se
    trata como tal (lo más estricto)."""
    return bool(rel) and (is_internal(rel) or patterns.of(cfg)(rel, is_dir))


# Cuántas cosas se miran como mucho al buscar algo oculto dentro de una carpeta que se mueve o se renombra: más allá
# no se puede asegurar que no haya nada, y no se hace (solo con patrones que dependen de la ruta)
MAX_HIDDEN_SCAN = 20000


def hidden_follows_path(cfg: dict) -> bool:
    """Si algún patrón de ``storage.hidden_patterns`` depende de dónde está algo (``/dir/clave.txt``, ``a/b``,
    ``patterns.follows_path``): lo que oculta deja de estar oculto si se mueve o se renombra la carpeta que lo
    contiene. Los de un nombre (``*.tmp``, ``Thumbs.db``, ``.git/``) ocultan en cualquier sitio."""
    # «/privado» (un solo nivel desde la raíz) nunca está dentro de una carpeta que se mueve: no obliga a mirar
    return any(patterns.follows_path(p) and "/" in p.strip("/") for p in cfg["storage"].get("hidden_patterns") or ())


def hidden_inside(cfg: dict, backend, rel: str, logical: str | None = None) -> str | None:
    """Lo primero oculto para todos que hay dentro de la carpeta ``rel`` de ``backend`` y que dejaría de estarlo al
    moverla o renombrarla (solo con patrones que dependen de la ruta, :func:`hidden_follows_path`), o ``None``.
    ``logical``: la ruta de la carpeta dentro de su carpeta de StorageWeb si ``rel`` es otra (en la papelera). Si
    tiene más de :data:`MAX_HIDDEN_SCAN` cosas, la propia carpeta (no se puede asegurar)."""
    if not hidden_follows_path(cfg):
        return None
    entry = backend.stat(rel)
    if entry is None or not entry.is_dir:
        return None
    logical = rel if logical is None else logical
    hidden = patterns.of(cfg)
    # Lo oculto por su nombre lo sigue estando en cualquier sitio: eso no cuenta (ni lo de dentro de una carpeta así)
    by_name = patterns.matcher([p for p in cfg["storage"].get("hidden_patterns") or () if not patterns.follows_path(p)])
    pending, seen = [""], 0
    while pending:
        sub = pending.pop()
        for child in backend.listdir(backends.join_rel(rel, sub) if sub else rel):
            seen += 1
            if seen > MAX_HIDDEN_SCAN:
                return logical
            child_sub = backends.join_rel(sub, child.name) if sub else child.name
            if is_internal_name(child.name):
                continue
            if by_name(child.name, child.is_dir):
                continue
            if hidden(backends.join_rel(logical, child_sub), child.is_dir):
                return backends.join_rel(logical, child_sub)
            if child.is_dir:
                pending.append(child_sub)
    return None


def check_nothing_hidden_inside(cfg: dict, backend, rel: str, logical: str | None = None) -> None:
    """Para mover o renombrar una carpeta: :class:`NameNotAllowed` si dentro hay algo oculto para todos que
    dejaría de estarlo
    (:func:`hidden_inside`; copiarla sí se puede: se copia sin eso)."""
    if hidden_inside(cfg, backend, rel, logical) is not None:
        raise NameNotAllowed(_("«%(name)s» has items hidden for everyone inside: moving or renaming it would show "
                               "them. Copy it instead (they are left out).", name=backends.name_of(logical or rel)))


def check_visible_name(cfg: dict, rel: str) -> None:
    """Para crear o renombrar: un nombre oculto para todos no se puede usar. Lanza :class:`NameNotAllowed`."""
    if is_hidden(cfg, rel):
        raise NameNotAllowed(_("«%(name)s» is not allowed here.", name=backends.name_of(rel)))
