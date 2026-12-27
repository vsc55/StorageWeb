"""API v1 de administración (``/api/v1/admin``): lo mismo que las páginas de la administración, para un programa.
Un blueprint (``api_v1_admin``, en ``common.py`` con quién entra) y un módulo por recurso (el primer tramo de su
dirección), cada uno con sus rutas:

    users.py      /admin/users…           cuentas: crear, cambiar, eliminar, contraseña, verificación, sesiones, tokens
    groups.py     /admin/groups…          grupos, sus miembros y su acceso a las carpetas compartidas
    roles.py      /admin/roles…           roles y el de las cuentas nuevas
    shares.py     /admin/shares…          carpetas compartidas y quién entra
    links.py        /admin/links…         los enlaces para compartir de todos
    sessions.py     /admin/sessions…      las sesiones abiertas de todos
    tokens.py       /admin/tokens…        los tokens de API de todos
    ip_rules.py     /admin/ip-rules…      las IP bloqueadas y las permitidas
    services.py     /admin/services…      los servicios cerrados para todos (la unidad de red, la API, los enlaces)
    audit.py        /admin/audit…         la auditoría: leerla, exportarla, purgarla
    maintenance.py  /admin/maintenance…   las tareas de mantenimiento y compactar la base de datos
    backups.py      /admin/backups…       las copias de seguridad
    settings.py     /admin/settings       los ajustes

Solo administradores, con la sesión o con un token de alcance administración (ver ``common.py``). Cada operación usa
las mismas funciones del núcleo que su página y deja la misma auditoría (con el nombre del token). Descrita en
web/api/openapi.yaml; guía en docs/uso/api.md; por qué, en la ADR 0020.
"""
from __future__ import annotations
from .common import admin_bp
from . import (audit, backups, groups, ip_rules, links, maintenance, roles, services,  # noqa: F401 (sus rutas)
               sessions, settings, shares, tokens, users)

__all__ = ["admin_bp"]
