"""API de administración: el sistema (*Sistema → Mantenimiento*, *Copias de seguridad* y los ajustes).

    GET    /api/v1/admin/maintenance/tasks                  las tareas, con su última ejecución y lo que encontraron
    GET    /api/v1/admin/maintenance/tasks/{name}/history   las últimas ejecuciones de una
    POST   /api/v1/admin/maintenance/runs                   ejecutar tareas ya (202: se siguen en /api/v1/jobs/{id})
    POST   /api/v1/admin/maintenance/vacuum                 compactar la base de datos
    GET    /api/v1/admin/backups                            las copias de seguridad del servidor
    POST   /api/v1/admin/backups                            hacer una ahora (y enviarla fuera, si está configurado)
    DELETE /api/v1/admin/backups/{name}                     eliminar una
    GET    /api/v1/admin/settings                           los ajustes (secretos tapados, ``locked``, ``origins``)
    PATCH  /api/v1/admin/settings                           cambiar solo los ajustes que se manden

Fuera de la API, a propósito: restaurar y descargar copias (llevan la clave de los secretos y sustituyen la base de
datos: se hacen mirando, en la web) y las ubicaciones con sus credenciales. Mismas funciones que
``web/views/settings/maintenance.py``, ``backups.py`` y ``forms.py`` (``save_partial`` estricto), y misma auditoría.
"""
from __future__ import annotations

from flask import abort, g

from .....core import backups, jobs, maintenance
from .....core.backups.archive import BackupError
from .....i18n import _
from .....settings.defaults import is_secret
from .....settings.layers import runtime_view
from .....settings.loader import mask_secrets
from ....context import boot_config, get_db, runtime, settings
from ....guards import audit_event, client_ip, deny
from ..common import _int_arg, _json
from .common import MASK, _save, admin_bp

NOT_HERE = ("storage.shares", "storage.locations")   # las carpetas, por /admin/shares; las ubicaciones, en la web
# Lo que limita a los propios tokens de administración y el segundo paso: solo con la sesión de la web (un token no
# puede quitarse sus límites, encender los suyos ni rebajar la verificación en dos pasos)
SESSION_ONLY = ("security.admin_tokens", "security.admin_token_networks", "security.mfa_required")


# --------------------------------------------------------------------------- mantenimiento

@admin_bp.route("/maintenance/tasks")
def maintenance_tasks():
    cfg, state = settings(), maintenance.state(get_db())
    results = state.get(maintenance.RESULTS_KEY) or {}
    return {"tasks": [{"name": t.name, "label": str(t.label), "available": t.available(cfg),
                       "every_hours": t.hours(cfg),
                       "last_run": state.get(t.name) if isinstance(state.get(t.name), str) else None,
                       "running": maintenance.is_running(t.name),
                       "result": maintenance.describe(results.get(t.name)) if results.get(t.name) else None}
                      for t in maintenance.tasks()]}


@admin_bp.route("/maintenance/tasks/<name>/history")
def maintenance_history(name: str):
    if maintenance.find_task(name) is None:
        abort(404)
    return {"task": name, "runs": maintenance.history(get_db(), name, limit=_int_arg("limit", 50, 200))}


@admin_bp.route("/maintenance/runs", methods=["POST"])
def maintenance_run():
    """Lanza tareas (``{"tasks": [...]}`` o ``{"all": true}``, las activas) en segundo plano: 202 con la tarea, que
    se sigue en ``/api/v1/jobs/{id}``."""
    from ....views.jobs import start_maintenance, view_of  # noqa: PLC0415 (jobs importa las vistas)
    data = _json()
    names = data.get("tasks") or []
    if not isinstance(names, list):
        abort(400, description=_("«tasks» must be a list of task names."))
    try:
        job = start_maintenance([str(n) for n in names], every=data.get("all") is True)
    except jobs.JobError as exc:
        return {"error": exc.message}, exc.status
    return view_of(job), 202


@admin_bp.route("/maintenance/vacuum", methods=["POST"])
def maintenance_vacuum():
    before, after = maintenance.vacuum(get_db(), boot_config()["database"])
    audit_event("db_vacuum", None, f"{before}->{after}")
    return {"before": before, "after": after}


# --------------------------------------------------------------------------- copias de seguridad

@admin_bp.route("/backups")
def backups_list():
    return {"backups": backups.list_backups(boot_config())}


@admin_bp.route("/backups", methods=["POST"])
def backups_create():
    """Una copia ahora (y fuera del servidor, si está configurado: ``offsite_error`` si falló el envío)."""
    try:
        path = backups.create_backup({**boot_config(), "maintenance": settings()["maintenance"]})
    except (BackupError, OSError) as exc:
        abort(502, description=str(exc))
    offsite_error = backups.backup_made(get_db(), settings(), path, g.user["username"], "api", ip=client_ip())
    return {"name": path.name, "size": path.stat().st_size,
            "offsite_error": str(offsite_error) if offsite_error else None}, 201


@admin_bp.route("/backups/<name>", methods=["DELETE"])
def backups_delete(name: str):
    path = backups.backup_path(boot_config(), name)
    if path is None:
        abort(404)
    path.unlink()
    audit_event("backup_deleted", name)
    return "", 204


# --------------------------------------------------------------------------- ajustes

@admin_bp.route("/settings")
def settings_get():
    """Los ajustes que se cambian desde la web, con los secretos tapados, de dónde viene cada uno y los fijados."""
    rt = runtime()
    return {"settings": mask_secrets(runtime_view(settings())), "locked": rt.locked(),
            "origins": rt.origins(get_db(), settings())}


def _flat(prefix: str, value, out: dict) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flat(f"{prefix}.{k}" if prefix else k, v, out)
    else:
        out[prefix] = value


def _drop_masked(node: dict, prefix: str = "") -> dict:
    """``node`` sin los secretos que vienen tapados (``********``: lo que enseñó ``GET``, no un valor nuevo)."""
    out = {}
    for k, v in node.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            out[k] = _drop_masked(v, path)
        elif not (is_secret(path) and v == MASK):
            out[k] = v
    return out


@admin_bp.route("/settings", methods=["PATCH"])
def settings_update():
    """Cambia los ajustes que se manden (un trozo con la misma forma que ``GET``). Lo fijado en config.json o el
    entorno, o un valor que no vale: 400 con el ajuste en ``field``. Un secreto con ``********`` no cambia."""
    data = _json()
    flat: dict = {}
    _flat("", data, flat)
    if any(p == n or p.startswith(n + ".") for p in flat for n in NOT_HERE):
        abort(400, description=_("Shared folders go through /api/v1/admin/shares; storage locations, in the web."))
    if g.get("api_token") is not None:
        held = sorted(p for p in flat if p in SESSION_ONLY)
        if held:
            deny(403, "session_required", _("«%(field)s» can only be changed from the web, signed in, not with a "
                                            "token.", field=held[0]))
    failed = _save(_drop_masked(data))
    if failed:
        return failed
    audit_event("settings_updated", None, ("api: " + ", ".join(sorted({p.split(".")[0] for p in flat})))[:200])
    return settings_get()
