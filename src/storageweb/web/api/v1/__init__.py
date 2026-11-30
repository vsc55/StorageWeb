"""API REST versionada (``/api/v1``). Dos blueprints y un módulo por tema, cada uno con la lista de sus rutas:

    common.py     el blueprint ``api_v1``, quién entra y lo común (sin rutas)
    files.py      /roots, /files…, /content…, /transfers, /zip…, /search, /uploads…   los archivos
    mine.py       /trash…, /links…, /jobs…                                           lo de cada persona
    admin/        /admin/…   la administración (blueprint ``api_v1_admin``, token de alcance administración)

Ver web/api/openapi.yaml (un test exige que describa exactamente estas rutas), docs/uso/api.md y la ADR 0020.
"""
from .common import bp
from . import files, mine  # noqa: F401,E402 (registran sus rutas en bp)
from .admin import admin_bp  # noqa: E402
