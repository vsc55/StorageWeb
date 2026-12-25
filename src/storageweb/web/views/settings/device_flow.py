"""Inicios de sesión con Microsoft por código de dispositivo de la administración: registrar, renovar el secreto,
reparar o dar permisos a la aplicación del inicio de sesión (``entra``) y a la del correo de las notificaciones
(``notifications``), e iniciar sesión con la cuenta que envía el correo. Un solo sitio para todos:

- :func:`start` pide el código y lo aparca; :func:`current` lo devuelve en las páginas siguientes y la plantilla
  ``admin/settings/_device_flow.html`` lo enseña en un modal (``static/js/admin/device-flow.js`` pregunta cada pocos
  segundos y, al terminar o al cancelar, vuelve a la página: el modal desaparece).
- :func:`poll` pregunta a Microsoft; :func:`answer` contesta al JavaScript (JSON) o al botón «Ya he iniciado sesión»
  (redirección). Lo que se hace al terminar es de cada página (sus vistas de ``poll``).

Uno por administrador a la vez: empezar otro sustituye al anterior (nunca se queda nada bloqueado). Viven en la
memoria del proceso a propósito: el ``device_code`` no sale del servidor (la sesión solo guarda una clave aleatoria)
y un reinicio los descarta, que es lo esperable para algo que caduca en 15 minutos.
"""
from __future__ import annotations

import secrets
import threading
import time

from flask import flash, g, jsonify, redirect, render_template, request, session, url_for

from ....providers.entraid import register as entraid_register
from ...guards import audit_event, wants_json
from ....i18n import _l
from ....core.audit.details import detail_of

SESSION_KEY = "ms_device_flow"
SLOW_DOWN_STEP_SECONDS, MAX_INTERVAL_SECONDS = 5, 30
# Quien registra o cambia una aplicación: a quién se le pide que inicie sesión (Entra ID y el correo de Microsoft 365)
ADMIN_WHO = _l("Sign in with an account that can register applications and grant admin consent (Application "
               "Administrator or Global Administrator), and accept.")
_FLOWS: dict[str, dict] = {}
_LOCK = threading.Lock()


def current(owner: str | None = None) -> tuple[str | None, dict | None]:
    """El inicio de sesión en marcha de este administrador (de ``owner``, si se dice): ``(clave, flujo)``."""
    key = session.get(SESSION_KEY)
    with _LOCK:
        for k in [k for k, f in _FLOWS.items() if time.time() > f["expires_at"]]:
            _FLOWS.pop(k, None)
        flow = _FLOWS.get(key) if key else None
    if flow and (flow["user_id"] != g.user["id"] or (owner and flow["owner"] != owner)):
        flow = None
    return key, flow


def drop(key: str | None) -> None:
    with _LOCK:
        _FLOWS.pop(key, None)
    session.pop(SESSION_KEY, None)
    session.pop(SESSION_KEY + ":until", None)


def missing_message() -> str:
    """Por qué ya no hay inicio de sesión en marcha: caducó o se canceló o, si aún no había caducado, se perdió
    porque el servidor se reinició (vive en la memoria del proceso, como el código de dispositivo, que no se
    guarda en ningún sitio)."""
    from ....i18n import _  # noqa: PLC0415
    until = session.get(SESSION_KEY + ":until")
    if session.get(SESSION_KEY) and until and time.time() < float(until):
        return _("The sign-in was lost because the server restarted (it is only kept in memory). Start again.")
    return _("The sign-in code has expired or was cancelled. Start again.")


def start(owner: str, kind: str, options: dict, *, title, who, poll: str, cancel: str,
          scopes: str = entraid_register.REGISTER_SCOPES, client_id: str = entraid_register.DEVICE_CLIENT_ID,
          authority: str = entraid_register.DEVICE_AUTHORITY) -> dict:
    """Pide un código a Microsoft y lo aparca (sustituye al que hubiera). ``title`` y ``who`` (``_l``): el título del
    modal y con qué cuenta hay que iniciar sesión; ``poll`` y ``cancel``: los endpoints de la página. Lanza
    :class:`~storageweb.providers.entraid.register.RegisterError` si Microsoft no da el código."""
    code = entraid_register.device_start(scopes, client_id, authority)
    old, _flow = current()
    drop(old)
    key = secrets.token_urlsafe(16)
    flow = {"owner": owner, "kind": kind, "options": options, "device_code": code["device_code"],
            "user_code": code["user_code"],
            "verification_uri": code.get("verification_uri") or entraid_register.DEVICE_LOGIN_URL,
            "expires_at": time.time() + int(code.get("expires_in", 900)), "interval": int(code.get("interval", 5)),
            "user_id": g.user["id"], "client_id": client_id, "authority": authority, "title": title, "who": who,
            "poll": poll, "cancel": cancel}
    with _LOCK:
        _FLOWS[key] = flow
    session[SESSION_KEY] = key
    session[SESSION_KEY + ":until"] = flow["expires_at"]     # para saber si se perdió antes de caducar
    return flow


def begin(owner: str, kind: str, options: dict, back: str, *, section: str = "", target=None, **asked):
    """Empieza un inicio de sesión con Microsoft (:func:`start`, con ``asked``: título, cuenta, endpoints, cliente) y
    contesta: el modal (:func:`opened`) o, si Microsoft no da el código, el motivo (:func:`refused`). Lo audita
    (``entraid_flow_started`` / ``entraid_app_failed``, con ``section`` — ``saml``, ``notifications`` — y ``kind`` en el detalle); ``target``: el
    *target* de la auditoría, o una función del flujo que lo da."""
    from ....i18n import _  # noqa: PLC0415
    try:
        flow = start(owner, kind, options, **asked)
    except entraid_register.RegisterError as exc:
        audit_event("entraid_app_failed", None if callable(target) else target,
                    detail_of(section=section, kind=kind, stage="start", error=str(exc)[:200]))
        return refused(_("Could not start the sign-in with Microsoft: %(error)s", error=exc), back)
    audit_event("entraid_flow_started", target(flow) if callable(target) else target, detail_of(section=section, kind=kind))
    return opened(back)


def opened(back: str):
    """La respuesta al empezar: al JavaScript (``device-flow.js``), el HTML del modal, que se abre sin recargar la
    página; sin él, de vuelta a la página, que lo enseña."""
    if wants_json():
        return jsonify(html=render_template("admin/settings/_device_flow.html", device_flow_state=modal()))
    return redirect(back)


def refused(message: str, back: str):
    """No se pudo empezar (un campo fijado, Microsoft no da el código): el aviso, en la misma página."""
    if wants_json():
        return jsonify(ok=False, message=message)
    flash(message, "error")
    return redirect(back)


def cancelled(back: str):
    """Cancelado: el JavaScript cierra el modal sin recargar; sin él, de vuelta a la página."""
    return jsonify(ok=True) if wants_json() else redirect(back)


def poll(key: str, flow: dict) -> dict:
    """Pregunta a Microsoft. ``{"state": "pending", "message"?}``, ``{"state": "error", "error", "message"}`` o
    ``{"state": "done", "body"}`` (con el token). Un código canjeado o rechazado ya no se reutiliza."""
    try:
        body = entraid_register.device_poll(flow["device_code"], flow["client_id"], flow["authority"])
    except entraid_register.RegisterError as exc:
        return {"state": "pending", "message": str(exc)}
    error = body.get("error", "")
    if error == "authorization_pending":
        return {"state": "pending"}
    if error == "slow_down":
        flow["interval"] = min(flow["interval"] + SLOW_DOWN_STEP_SECONDS, MAX_INTERVAL_SECONDS)
        return {"state": "pending"}
    drop(key)
    if error:
        return {"state": "error", "error": error, "message": entraid_register._message(body) or error}  # noqa: SLF001
    return {"state": "done", "body": body}



def unfinished(got: dict, flow: dict, as_json: bool, answer, section: str = ""):
    """La respuesta mientras lo que dijo :func:`poll` (``got``) aún no es el token: ``pending`` (se sigue preguntando)
    o el rechazo de Microsoft (auditado, con ``section`` en el detalle). ``None`` si ya está
    (``got["body"]``). ``answer(state, message, interval=)``: la de la vista."""
    from ....i18n import _  # noqa: PLC0415
    if got["state"] == "pending":
        return answer("pending", got.get("message") or ("" if as_json else _("Microsoft has not confirmed the sign-in "
                                                                              "yet.")), interval=flow["interval"])
    if got["state"] == "error":
        audit_event("entraid_app_failed", None, detail_of(section=section, kind=flow.get("kind"), error=str(got["error"])[:200]))
        return answer("error", _("Microsoft refused the sign-in: %(error)s", error=got["message"]))
    return None

def answer(as_json: bool, state: str, message: str = "", url: str | None = None, interval: int | None = None,
           steps: list[dict] | None = None, checks: list[dict] | None = None, swap: str | None = None,
           recheck: str | None = None):
    """La respuesta de una vista de ``poll``: JSON para ``device-flow.js`` (``pending`` sigue preguntando) o, sin
    JavaScript, el aviso y una redirección. Al terminar, el modal enseña ``message``, ``steps`` (lo que se hizo, paso
    a paso) y ``checks`` (la comprobación de después), también si no fue bien, y se queda abierto hasta que se cierra;
    entonces va a ``url`` o, con ``swap`` (selectores), renueva solo esas partes de la página, sin volver a
    montarla (renovar o reparar una aplicación que ya está: cambian el estado y la prueba, no el formulario).
    ``recheck``: dónde repetir la prueba (un POST que contesta ``checks``) mientras algo siga «activándose»: un
    secreto o un permiso recién creados tardan en llegar a Microsoft, y el modal la repite solo poco después."""
    if as_json:                                      # el modal lo enseña todo, también un error: sin aviso aparte
        return jsonify(state=state, message=message, redirect=url, interval=interval, steps=steps or [],
                       checks=checks or [], swap=swap, recheck=recheck)
    if message:
        flash(message, "info" if state in ("pending", "done") else "error")
    return redirect(url or "/")


# Un secreto recién creado tarda en valer en todos los servidores de Microsoft (a veces un minuto), y un permiso recién
# concedido, en llegar a los tokens (unos minutos): durante este tiempo, que falte no se da como error sino como
# «activándose», y la comprobación se repite sola
SECRET_SETTLE_SECONDS = 600


def saver(paths: dict):
    """Cómo guardar lo que crea Entra ID (:func:`save_secret`, :func:`save_expiry`) en ajustes sueltos: ``paths`` da
    el ajuste de cada campo (``{"client_secret": "notifications.email.graph_client_secret", …}``). Un proveedor de
    una lista pasa el suyo (``Target.save``). ``save(fields)`` → el error (un campo fijado) o ``None``."""
    from ....settings.layers import set_path  # noqa: PLC0415
    from .common import save_partial  # noqa: PLC0415 (common importa el paquete)

    def save(fields: dict):
        partial: dict = {}
        for name, value in fields.items():
            set_path(partial, paths[name], value)
        return save_partial(lambda: partial, strict=True)[1]
    return save


def save_secret(app_name: str, save, result: dict):
    """Guarda el secreto que acaba de crear Entra ID (``client_secret`` y ``secret_expires_at`` de ``result``) con
    ``save`` (:func:`saver`) y lo apunta como recién creado para ``app_name``. El error si no se pudo guardar, o ``None``."""
    error = save({"client_secret": result["client_secret"], "secret_expires_at": result["secret_expires_at"]})
    if error is None:
        mark_new_secret(app_name)
    return error


def form_months(current: int, locked: bool) -> tuple[int, bool]:
    """Los meses que vale el secreto que va a crear un registro, del primer paso del asistente (``secret_months``,
    de 1 a ``MAX_SECRET_MONTHS``: la API acepta más de los 24 del portal), y si se guardan como los de los secretos
    de después; si ese ajuste está fijado en config.json o el entorno (``locked``), vale el suyo (``current``) y no
    se guarda."""
    from ....settings.defaults import MAX_SECRET_MONTHS  # noqa: PLC0415
    if locked:
        return current, False
    try:
        months = int(request.form.get("secret_months", ""))
    except ValueError:
        return current, False
    return max(1, min(MAX_SECRET_MONTHS, months)), True


def secret_months(field: str) -> tuple[int, bool]:
    """:func:`form_months` de un ajuste suelto (``field``: «meses que vale un secreto nuevo»)."""
    from ...context import runtime, settings  # noqa: PLC0415
    from ....settings import get_path  # noqa: PLC0415
    return form_months(int(get_path(settings(), field) or 24), bool(runtime().lock_of(field)))


def saved_step() -> dict:
    """El último paso de la lista del modal: lo creado quedó guardado en los ajustes."""
    from ....i18n import _  # noqa: PLC0415
    return {"key": "saved", "ok": True, "message": _("Saved in the settings")}


def save_expiry(save, expires: str) -> list[dict]:
    """Guarda con ``save`` (:func:`saver`) la caducidad del secreto leída de Entra ID al reparar. El paso para la
    lista."""
    from ....i18n import _, format_datetime  # noqa: PLC0415
    error = save({"secret_expires_at": expires})
    if error:
        return [{"key": "expiry", "ok": False, "message": str(error)}]
    return [{"key": "expiry", "ok": True, "message": _("Expiry of the client secret saved: %(date)s",
                                                         date=format_datetime(expires))}]


def mark_new_secret(app_name: str) -> None:
    session[f"new_secret:{app_name}"] = time.time()


def secret_is_new(app_name: str) -> bool:
    at = session.get(f"new_secret:{app_name}")
    return isinstance(at, (int, float)) and 0 <= time.time() - at < SECRET_SETTLE_SECONDS


def modal() -> dict | None:
    """Lo que enseña el modal en cualquier página de la administración, si hay un inicio de sesión en marcha."""
    if g.get("user") is None:
        return None
    _key, flow = current()
    if not flow:
        return None
    return {"title": str(flow["title"]), "who": str(flow["who"]), "user_code": flow["user_code"],
            "verification_uri": flow["verification_uri"], "interval": flow["interval"],
            "minutes": max(int((flow["expires_at"] - time.time()) // 60), 1),
            "poll_url": url_for(flow["poll"]), "cancel_url": url_for(flow["cancel"]),
            "public_client": flow["client_id"] == entraid_register.DEVICE_CLIENT_ID, "client_id": flow["client_id"]}
