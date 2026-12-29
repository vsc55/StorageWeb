"""API REST versionada (``/api/v1``). Dos blueprints y un módulo por recurso (el primer tramo de su dirección),
cada uno con la lista de sus rutas:

    common.py     el blueprint ``api_v1``, quién entra y lo común (sin rutas)
    roots.py      /roots          mis carpetas de StorageWeb
    clients.py    /clients…       lo que el servidor fija a las aplicaciones (la extensión de VS Code)
    files.py      /files…         archivos y carpetas: ver, crear, subir, renombrar, mover, eliminar
    content.py    /content…       el contenido de un archivo: descargar y escribir
    locks.py      /locks…         soltar lo que alguien tiene en uso desde la unidad de red
    transfers.py  /transfers      mover o copiar varios
    zip.py        /zip…           descargar en ZIP
    search.py     /search         buscar
    uploads.py    /uploads…       subidas por partes
    trash.py      /trash…         la papelera de cada persona
    links.py      /links…         sus enlaces para compartir
    jobs.py       /jobs…          sus tareas en segundo plano
    admin/        /admin/…        la administración (blueprint ``api_v1_admin``, token de alcance administración)

Se entra con un token (``Authorization: Bearer``) o con la sesión de la web y ``X-CSRF-Token``. Todo responde JSON
(salvo las descargas), también los errores (``{"error"}``, y ``X-StorageWeb-Reason`` si el motivo es de los
conocidos). Las rutas de la web (``/f/…``, ``/download/…``) siguen siendo de la web.

Ver web/api/openapi.yaml (un test exige que describa exactamente estas rutas), docs/uso/api.md y la ADR 0020.
"""
from __future__ import annotations
from .common import bp
from . import (clients, content, files, jobs, links, locks, roots, search, transfers, trash, uploads,  # noqa: F401
               zip)  # (registran sus rutas en bp)
from .admin import admin_bp

__all__ = ["admin_bp", "bp"]
