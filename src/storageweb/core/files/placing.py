"""Poner algo en su sitio al mover o copiar, también encima de lo que ya hay: lo de antes no se quita hasta que lo nuevo
está entero. Lo usan la unidad de red (``COPY`` y ``MOVE``) y «Mover a…» y «Copiar a…»."""
from __future__ import annotations

from collections.abc import Callable

from .. import backends
from ..safe_paths import PathError
from .operations import Spots


def place(src_root: dict, rel: str, dst_root: dict, dst_rel: str, *, move: bool,
          existing: backends.Entry | None = None, retire: Callable[[str], object] | None = None,
          skip: Callable[[str, bool], bool] | None = None, spots: Spots | None = None) -> None:
    """Mueve o copia ``rel`` a la ruta exacta ``dst_rel``. ``existing``: lo que hay ahí y se sustituye;
    ``retire(ruta)`` lo quita (a la papelera), y sin él se borra. Los permisos los mira quien llama. ``skip``: lo de
    dentro que no se copia (:func:`backends.copy_between`). ``spots``: los nombres que se apuntaron
    (:func:`operations.relocating`); sin ellos, otros cualquiera.

    Un archivo sobre otro es un solo paso. Con carpetas no se puede: lo nuevo se copia al lado con otro nombre, se
    retira lo de antes y se renombra."""
    source, target = src_root["backend"], dst_root["backend"]
    renaming = move and src_root["key"] == dst_root["key"]
    if existing is None:
        if renaming:
            source.move(rel, dst_rel)
        else:
            backends.copy_between(source, rel, target, dst_rel, skip)
    elif retire is None and not existing.is_dir and source.is_file(rel):
        if renaming:
            source.replace(rel, dst_rel)
        else:
            backends.copy_over(source, rel, target, dst_rel)
    else:
        spots = spots or Spots(target.beside(dst_rel), target.beside(dst_rel))
        _place_over(source, rel, target, dst_rel, renaming, retire, skip, spots)
    if move and not renaming:
        source.delete(rel)


def _place_over(source, rel: str, target, dst_rel: str, renaming: bool, retire, skip, spots: Spots) -> None:
    incoming, aside = rel, None
    if not renaming:
        incoming = spots.incoming
        try:
            backends.copy_between(source, rel, target, incoming, skip)
        except BaseException:
            _drop(target, incoming)
            raise
    try:
        if retire is not None:
            retire(dst_rel)
        else:
            aside = target.move(dst_rel, spots.aside)
        target.move(incoming, dst_rel)
    except BaseException:
        if aside is not None and not target.exists(dst_rel):
            target.move(aside, dst_rel)
        if not renaming:
            _drop(target, incoming)
        raise
    if aside is not None:
        target.delete(aside)


def _drop(backend, rel: str) -> None:
    """Quita una copia a medias, si se puede."""
    try:
        backend.delete(rel)
    except (backends.BackendError, PathError, OSError):
        pass
