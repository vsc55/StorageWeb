"""El resto de botones del panel DEV: cerrar la sesión, PAM simulado (también en Windows; se recuerda en data_dir),
adelantar el reloj, las personas para «Ver como», lo que corre por detrás, las cachés del proceso, el CSS en vivo y
la versión de cada estático (¿tiene la página los de ahora?).
"""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import threading

from flask import Flask, current_app, jsonify, request, session

from ... import clock, i18n
from .common import bp


@bp.post("/_dev/end-session")
def end_session():
    """Cierra la sesión de esta pestaña de verdad (su fila de ``sessions``, como al cerrarla un administrador): la
    siguiente petición de la página recibe el 401 ``signed_out`` y sale el aviso «Tu sesión ha terminado» (para
    probarlo; pestaña Sesión del panel)."""
    from ...core import sessions  # noqa: PLC0415
    from ..context import get_db  # noqa: PLC0415
    session_id = session.get("session_id")
    if session_id:
        sessions.delete(get_db(), session_id)
    return jsonify(ok=bool(session_id))


PAM_MARK = "dev-pam-simulated"     # en data_dir: la simulación de PAM sigue tras reiniciar (el recargador de --dev)


def _pam_mark(app: Flask) -> Path:
    return Path(app.config["SW"]["data_dir"]) / PAM_MARK


def _pam_status() -> dict:
    from ...providers import pam  # noqa: PLC0415
    return {"on": pam.simulated(), "accounts": [{"name": name, "password": a["password"], "groups": a["groups"]}
                                                for name, a in pam.SIMULATED_ACCOUNTS.items()]}


@bp.route("/_dev/pam", methods=["GET", "POST"])
def pam_sim():
    """PAM simulado (``providers.pam.simulate``): ``{"on": bool}``. Encendido, PAM cuenta como disponible en este
    servidor (también en Windows) y responden las cuentas de ejemplo; se recuerda en ``data_dir`` para que siga tras
    reiniciar. Al apagarlo, si PAM estaba encendido desde la web se apaga antes: en Windows ya no sería válido y los
    ajustes de la web dejarían de leerse."""
    from ...providers import pam  # noqa: PLC0415
    from ..context import runtime, settings  # noqa: PLC0415
    from ..views.settings.common import save_partial  # noqa: PLC0415
    if request.method == "POST":
        on = bool((request.get_json(silent=True) or {}).get("on"))
        mark = _pam_mark(current_app)
        if not on and pam.simulated() and settings()["auth"].get("pam", {}).get("enabled"):
            _draft, error = save_partial(lambda: {"auth": {"pam": {"enabled": False}}}, by="system")
            if error is not None:
                return jsonify(error=error.message, **_pam_status())
        pam.simulate(on)
        if on:
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.write_text("on\n", encoding="utf-8")
        else:
            mark.unlink(missing_ok=True)
        runtime().forget()
    return jsonify(_pam_status())


@bp.post("/_dev/clock")
def shift_clock():
    """Adelanta (o atrasa) el reloj de la aplicación ``days`` días; 0 lo devuelve a la hora de verdad."""
    days = int((request.get_json(silent=True) or {}).get("days") or 0)
    clock.set_offset(timedelta(days=max(-365, min(days, 3650))))
    return jsonify(days=clock.offset().days, now=clock.now_iso())


@bp.get("/_dev/people")
def people():
    """Las personas y los roles para «Ver como»."""
    from ...core import roles  # noqa: PLC0415
    from ...core import people as people_core  # noqa: PLC0415
    from ..context import get_db, settings  # noqa: PLC0415
    found = [{"uid": u["uid"], "username": u["username"], "role": u["role"], "enabled": bool(u["enabled"])}
             for u in people_core.list_all(get_db())][:200]
    return jsonify(people=found, roles=[{"key": k, "label": str(v)} for k, v in roles.choices(settings(), True)])


@bp.get("/_dev/background")
def background():
    """Lo que corre por detrás: el programador, los trabajos y las tareas de mantenimiento."""
    from ...core import jobs, maintenance, people  # noqa: PLC0415
    from ..background import scheduler_status  # noqa: PLC0415
    from ..context import get_db  # noqa: PLC0415

    def owner(job) -> str:
        user = people.get_by_id(get_db(), job.user_id)
        return user["username"] if user is not None else ""

    status = scheduler_status(current_app)
    return jsonify(scheduler={k: v for k, v in status.items() if k != "last_ran"} | {"last_ran": status["last_ran"]},
                   jobs=[{**j.view(), "username": owner(j)} for j in jobs.everyone()[:50]],
                   tasks=[{"name": t.name, "label": str(t.label), "minutes": t.minutes} for t in maintenance.tasks()],
                   threads=sorted(t.name for t in threading.enumerate() if t.name.startswith("storageweb")))


def _caches() -> list[dict]:
    from ...providers import telegram  # noqa: PLC0415
    from ..views.settings import device_flow  # noqa: PLC0415
    info = i18n.translations.cache_info()
    flows = getattr(device_flow, "_FLOWS", None)
    return [
        {"name": "Ajustes", "what": "la configuración efectiva y los roles (se renueva sola al guardar)", "size": "—"},
        {"name": "Cuotas", "what": "lo que ocupa cada carpeta con cuota, medido", "size": "—"},
        {"name": "Bloqueos de IP", "what": "las reglas y bloqueos leídos", "size": "—"},
        {"name": "Ubicaciones", "what": "los clientes abiertos (S3, SMB…)", "size": "—"},
        {"name": "Directorios", "what": "los nombres de grupos de Entra ID y demás", "size": "—"},
        {"name": "Traducciones", "what": "los catálogos .po compilados (se releen al vaciar)", "size": str(info.currsize)},
        {"name": "Telegram", "what": "el bot y los chats recientes", "size": str(len(telegram._recent) + len(telegram._info))},
        {"name": "Inicios con Microsoft", "what": "los códigos de dispositivo a medias", "size": str(len(flows)) if flows is not None else "—"},
    ]


@bp.get("/_dev/caches")
def caches():
    return jsonify(caches=_caches())


@bp.post("/_dev/caches/clear")
def caches_clear():
    """Vacía las cachés del proceso: las de una restauración (``settings.backups.forget_caches``), las traducciones y
    Telegram."""
    from ...providers import telegram  # noqa: PLC0415
    from ..views.settings.backups import forget_caches  # noqa: PLC0415
    forget_caches()
    i18n.translations.cache_clear()
    telegram.forget()
    return jsonify(caches=_caches())


@bp.get("/_dev/static-versions")
def static_versions():
    """La versión de ahora de cada ``.js`` y ``.css`` de ``static/`` (``{ruta: versión}``, la misma del ``?v=`` de
    ``url_for('static', …)``: :func:`static_files.version`): la pestaña «Estáticos» del panel la compara con la de
    lo que tiene cargado la página."""
    from ..static_files import version  # noqa: PLC0415
    app = current_app._get_current_object()  # type: ignore[attr-defined]
    folder = Path(app.static_folder or "")
    files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.suffix in (".js", ".css"))
    return jsonify(versions={name: version(app, name) for name in files})


@bp.get("/_dev/css-version")
def css_version():
    """La hora del último cambio en las hojas de estilo: el panel recarga el CSS cuando cambia."""
    folder = Path(current_app.static_folder or "") / "css"
    newest = max((p.stat().st_mtime for p in folder.rglob("*.css")), default=0)
    return jsonify(version=newest)
