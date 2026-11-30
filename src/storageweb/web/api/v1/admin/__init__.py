"""API v1 de administración (``/api/v1/admin``): lo mismo que las páginas de la administración, para un programa.
Un blueprint (``api_v1_admin``, en ``common.py`` con quién entra) y un módulo por zona, cada uno con sus rutas:

    users.py      /admin/users…           cuentas: crear, cambiar, eliminar, contraseña, verificación, sesiones, tokens
    groups.py     /admin/groups…          grupos, sus miembros y su acceso a las carpetas compartidas
    roles.py      /admin/roles…           roles y el de las cuentas nuevas
    shares.py     /admin/shares…          carpetas compartidas y quién entra
    links.py      /admin/links…           los enlaces para compartir de todos
    security.py   /admin/sessions, /admin/tokens, /admin/ip-rules, /admin/audit…
    system.py     /admin/maintenance…, /admin/backups…, /admin/settings

Solo administradores, con la sesión o con un token de alcance administración (ver ``common.py``). Cada operación usa
las mismas funciones del núcleo que su página y deja la misma auditoría (con el nombre del token). Descrita en
web/api/openapi.yaml; guía en docs/uso/api.md; por qué, en la ADR 0020.
"""
from .common import admin_bp
from . import groups, links, roles, security, shares, system, users  # noqa: F401,E402 (registran sus rutas)

__all__ = ["admin_bp"]
