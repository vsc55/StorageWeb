"""Buscar: la página y sus pestañas. Rutas del blueprint del explorador (``files``: ``files.search``…), que
``files.py`` importa al final, como el visor; un módulo por página:

* ``search.py``     — la página Buscar (``/search``), la búsqueda en segundo plano y el panel de un resultado
* ``history.py``    — la pestaña Historial y fijar, olvidar o vaciar búsquedas
* ``duplicates.py`` — la pestaña Duplicados (y su exportación y «Quedarme con una»)
* ``about.py``      — lo que cuenta de un archivo el panel de detalles del explorador
"""
from __future__ import annotations
from . import about, duplicates, history, search  # noqa: F401  (registran sus rutas)
