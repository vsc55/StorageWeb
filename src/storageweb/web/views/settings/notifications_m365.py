"""*Sistema → Notificaciones*, el correo por Microsoft 365 (Graph): se prepara desde aquí con el código de dispositivo,
como el registro de Entra ID del inicio de sesión. *Registrar la aplicación en Entra ID* (un administrador: crea la
aplicación con ``Mail.Send`` y guarda tenant, cliente y secreto), renovar su secreto, repararla o desvincularla, e
*Iniciar sesión con la cuenta* (la que enviará: su token, cifrado). Los flujos a medias viven en la memoria del
proceso (``device_flow``); la sesión solo lleva una clave aleatoria. Lo que habla con Microsoft está en
``providers/entraid/mail.py`` y ``core/notifications/m365.py``.
"""
from __future__ import annotations

from flask import g, request, session, url_for

from ....core import notifications
from ....core.audit.details import detail_of
from ....core.notifications import m365
from ....i18n import _, _l, format_datetime
from ....settings import credentials
from ....providers.entraid import check as entraid_check
from ....providers.entraid import mail as graph_mail
from ....providers.entraid import register as entraid_register
from ...context import get_db, invalidate_settings, runtime, settings
from ...guards import admin_required, audit_event, wants_json
from . import bp, device_flow
from .common import action_done, save_partial
from .notifications import BACK, FLOW_WRITES, SECRET_WRITES, _run_check, default_app_name


# Los inicios de sesión con código de dispositivo, con los de Entra ID del inicio de sesión: device_flow.py (y su modal)
FLOW_TITLES = {"register": _l("Register the application in Entra ID"), "rotate": _l("Renew the client secret"),
               "repair": _l("Repair the application in Entra ID"), "connect": _l("Sign in with the account that sends")}
ACCOUNT_WHO = _l("Sign in with the account (or shared mailbox with a password) the notifications will be sent as, and "
                 "accept.")
device_flow.LOOKS["notifications"] = device_flow.Look(FLOW_TITLES, "settings.notifications_m365_poll",
                                                      "settings.notifications_m365_cancel",
                                                      who_for={"connect": ACCOUNT_WHO})
# Lo que cambia en la página al renovar, reparar o conectar
SWAP_STATE = "#notify-email-state, #m365-check-slot, #m365-account, #m365-sender"


def _flow() -> tuple[str | None, dict | None]:
    return device_flow.current("notifications")


def _start(kind: str, options: dict | None = None, **client):
    """Pide un código de dispositivo: el modal sale en la pestaña Correo, adonde se vuelve. ``client``: el cliente,
    la autoridad y los permisos de iniciar sesión con la cuenta (si no, los de un administrador)."""
    options = options or {}
    needs_secret = options.get("new_secret") or (kind == "register" and not options.get("delegated_only"))
    writes = (FLOW_WRITES["register_user"] if kind == "register" and options.get("delegated_only") else
              FLOW_WRITES[kind]) + (SECRET_WRITES if needs_secret else ())
    back = url_for("settings.page", page_key=BACK[0]) + "#" + BACK[1]
    for field in writes:
        if runtime().lock_of(field):
            return device_flow.refused(runtime().lock_message(field), back)
    return device_flow.begin(
        "notifications", kind, options, back, section="notifications",
        target=lambda flow: options.get("app") or (flow["client_id"] if kind == "connect" else None), **client)


@bp.route("/notifications/m365/register", methods=["POST"])
@admin_required
def notifications_m365_register():
    """Un administrador inicia sesión y StorageWeb crea la aplicación de Entra ID que envía el correo, con el nombre y
    los permisos elegidos en el primer paso del modal: los de enviar como un buzón (y los de una cuenta) o, con
    «solo con una cuenta», solo los delegados y sin secreto."""
    name = request.form.get("app_name", "").strip()[:120] or default_app_name()
    # De la entrada oculta del primer paso o, sin JavaScript, del botón que lo envía (de «Aplicación» o de «Cuenta»)
    delegated = "on" in request.form.getlist("delegated_only")
    months, keep = device_flow.secret_months("notifications.email.graph_secret_months")
    return _start("register", {"name": name, "delegated_only": delegated, "secret_months": months,
                               "keep_months": keep and not delegated})


def _admin_flow(kind: str, options: dict):
    """Renovar o reparar: un administrador inicia sesión (como al registrar) sobre la aplicación configurada."""
    client = settings()["notifications"]["email"]["graph_client_id"]
    if not client:
        return device_flow.refused(_("Write the client ID first, or register the application."),
                                   url_for("settings.page", page_key=BACK[0]) + "#" + BACK[1])
    return _start(kind, {**options, "app": client})


@bp.route("/notifications/m365/rotate", methods=["POST"])
@admin_required
def notifications_m365_rotate():
    """Crea un secreto nuevo en la aplicación de correo y lo guarda (el anterior vale hasta que caduque)."""
    return _admin_flow("rotate", {})


@bp.route("/notifications/m365/repair", methods=["POST"])
@admin_required
def notifications_m365_repair():
    """Revisa la aplicación de correo y arregla lo que falte (permisos, consentimiento, cliente público y, si la
    comprobación dijo que el secreto no vale, uno nuevo)."""
    results = (session.get("m365_check") or {}).get("results") or []
    wanted = entraid_check.repairs(results) or {}
    return _admin_flow("repair", {"new_secret": bool(wanted.get("new_secret") or request.form.get("new_secret"))})


@bp.route("/notifications/m365/connect", methods=["POST"])
@admin_required
def notifications_m365_connect():
    """Inicia sesión la cuenta que enviará el correo (con la aplicación configurada, si la hay)."""
    client_id, authority = m365.device_client(settings()["notifications"]["email"])
    return _start("connect", scopes=graph_mail.USER_SCOPES, client_id=client_id, authority=authority)


@bp.route("/notifications/m365/cancel", methods=["POST"])
@admin_required
def notifications_m365_cancel():
    key, flow = _flow()
    device_flow.drop(key)
    if flow:
        audit_event("entraid_flow_cancelled", None, detail_of(section="notifications", kind=flow["kind"]))
    return device_flow.cancelled(url_for("settings.page", page_key=BACK[0]) + "#" + BACK[1])


@bp.route("/notifications/m365/disconnect", methods=["POST"])
@admin_required
def notifications_m365_disconnect():
    found = m365.account(get_db())
    m365.disconnect(get_db(), g.user["username"])
    audit_event("mail_account_disconnected", (found or {}).get("account"))
    return action_done("notifications", "notify-email", _(
        "The account was disconnected: StorageWeb no longer keeps its token. Email by Microsoft 365 with the account "
        "stops until someone signs in again."))


@bp.route("/notifications/m365/unregister", methods=["POST"])
@admin_required
def notifications_m365_unregister():
    """Deja de usar una aplicación de Entra ID del correo; sigue en Entra ID (se borra allí, si ya no se quiere).

    * ``unlink=app`` (modo aplicación): borra tenant, cliente y secreto; si el correo estaba encendido con ese modo, se
      apaga (no podría enviar).
    * si no (modo cuenta): la aplicación propia de iniciar sesión (``graph_user_client_id``); vuelve el cliente
      público de Microsoft y la cuenta conectada se desconecta (su token es de esa aplicación)."""
    if request.form.get("unlink") == "app":
        return _unlink_app()
    client = settings()["notifications"]["email"]["graph_user_client_id"]
    if runtime().lock_of("notifications.email.graph_user_client_id"):
        return action_done("notifications", "notify-email",
                           runtime().lock_message("notifications.email.graph_user_client_id"), False)
    found = m365.account(get_db())
    if found:
        m365.disconnect(get_db(), g.user["username"])
        audit_event("mail_account_disconnected", found.get("account"))
    _draft, error = save_partial(lambda: {"notifications": {"email": {"graph_user_client_id": "",
                                                                      "graph_user_tenant_id": "",
                                                                      "graph_user_app_name": ""}}}, strict=True)
    if error:
        return action_done("notifications", "notify-email", error.message, False)
    m365.clear_cache()
    audit_event("mail_app_unregistered", client or None)
    return action_done("notifications", "notify-email", _(
        "It signs in with the public client of Microsoft again. The application is still in Entra ID: delete it there "
        "if you no longer need it."))


APP_FIELDS = ("graph_tenant_id", "graph_client_id", "graph_client_secret", "graph_secret_expires_at")


def _unlink_app():
    """Deja de usar la aplicación de Microsoft 365 para el correo: borra aquí sus datos y su secreto y, si el correo
    salía por ella, lo apaga. En Entra ID la aplicación sigue."""
    mail = settings()["notifications"]["email"]
    client = mail["graph_client_id"]
    for key in APP_FIELDS:
        if runtime().lock_of(f"notifications.email.{key}"):
            return action_done("notifications", "notify-email",
                               runtime().lock_message(f"notifications.email.{key}"), False)
    turn_off = mail["enabled"] and mail["method"] == "graph" and mail["graph_auth"] != "user"
    fields = {"graph_tenant_id": "", "graph_client_id": "", "graph_secret_expires_at": "",
              **({"enabled": False} if turn_off else {})}
    _draft, error = save_partial(lambda: {"notifications": {"email": fields}}, strict=True)
    if error:
        return action_done("notifications", "notify-email", error.message, False)
    # Un secreto en blanco es «conservar»: se quita como su «Eliminar» (vuelve al de serie, vacío)
    runtime().reset_path(get_db(), "notifications.email.graph_client_secret", g.user["username"])
    invalidate_settings()
    m365.clear_cache()
    session.pop("m365_check", None)
    audit_event("mail_app_unregistered", client or None, detail_of(kind="app"))
    return action_done("notifications", "notify-email", _(
        "The application was unlinked: StorageWeb no longer uses it to send email.") + (
        " " + _("Email was on with it: it is off now.") if turn_off else "") + " " + _(
        "It is still in Entra ID: delete it there if you no longer need it."))


@bp.route("/notifications/m365/poll", methods=["POST"])
@admin_required
def notifications_m365_poll():
    """Si ya se inició sesión, termina: registra la aplicación o guarda la cuenta. JSON para el JavaScript de la
    página; sin él (el botón «Ya he iniciado sesión»), vuelve a la página."""
    as_json = wants_json()
    back = url_for("settings.page", page_key=BACK[0]) + "#" + BACK[1]

    def answer(state: str, message: str = "", interval: int | None = None, steps: list[dict] | None = None):
        # La comprobación de después, también en el modal; no tras registrar la aplicación de solo iniciar sesión:
        # aún no hay cuenta conectada (es el paso siguiente), y la prueba solo diría eso
        only_login = flow and flow.get("kind") == "register" and (flow.get("options") or {}).get("delegated_only")
        checks = _run_check() if steps and not only_login else None
        # Renovar, reparar o conectar la cuenta: al cerrar, solo el estado y la prueba (registrar cambia los campos)
        swap = None if flow and flow.get("kind") == "register" else SWAP_STATE
        return device_flow.answer(as_json, state, message, back, interval, steps, checks, swap,
                                  url_for("settings.notifications_m365_test"))

    key, flow = _flow()
    if not flow:
        return answer("expired", device_flow.missing_message())
    got = device_flow.poll(key, flow)
    if (waiting := device_flow.unfinished(got, flow, as_json, answer, f"notifications-{flow['kind']}:")) is not None:
        return waiting
    body = got["body"]
    if flow["kind"] == "register":
        state, message, steps = _finish_register(body["access_token"], flow["options"])
        return answer(state, message, steps=steps)
    if flow["kind"] in ("rotate", "repair"):
        state, message, steps = _finish_app(flow["kind"], body["access_token"], flow["options"])
        return answer(state, message, steps=steps)
    state, message, steps = _finish_connect(body, flow)
    return answer(state, message, steps=steps)


def _months() -> int:
    return int(settings()["notifications"]["email"].get("graph_secret_months") or 24)


def _mail_fields(fields: dict) -> tuple[dict, dict]:
    """Los campos del correo que se van a guardar, con el secreto en su sitio: el del correo, o su credencial guardada
    de aplicación si usa una (core/credentials.put_secret). ``(campos del correo, lo demás que guardar)``."""
    from ....core import credentials as saved_credentials  # noqa: PLC0415
    cfg = settings()
    return saved_credentials.put_secret(
        cfg, cfg["notifications"]["email"].get("graph_credential", ""), fields, secret_key="graph_client_secret",
        expires_key="graph_secret_expires_at", client_key="graph_client_id", link_key="graph_credential",
        by=g.user["username"] if getattr(g, "user", None) else "system")


_MAIL_PATHS = {"client_secret": "graph_client_secret", "secret_expires_at": "graph_secret_expires_at"}


def _save_app_secret(fields: dict):  # hace de device_flow.saver: guardar lo que crea Entra ID
    """El secreto y su caducidad, o solo la caducidad (``device_flow.save_expiry``), en el correo o su credencial."""
    mail, extra = _mail_fields({_MAIL_PATHS[name]: value for name, value in fields.items()})
    return save_partial(lambda: {"notifications": {"email": mail}, **extra}, strict=True)[1]


def _save_secret(secret: dict):
    error = device_flow.save_secret("notifications", _save_app_secret, secret)
    if error is None:
        m365.clear_cache()
    return error


def _finish_app(kind: str, token: str, options: dict) -> tuple[str, str, list[dict] | None]:
    """Renovar o reparar: lo hecho, para el modal (``(estado, aviso, pasos)``); la comprobación la añade ``answer``."""
    client = options["app"]
    mail = settings()["notifications"]["email"]
    try:
        if kind == "rotate":
            result = entraid_register.rotate_secret(token, client, secret_months=_months())
            result.update(fixed=[_("New client secret created")], warnings=[],
                          steps=[{"key": "secret", "ok": True, "message": _("New client secret created")}])
        else:
            result = entraid_register.repair_mail_app(token, client, new_secret=bool(options.get("new_secret")),
                                                    delegated_only=mail["graph_auth"] == "user",
                                                    current_secret=credentials.with_secret(
                                                        settings(), mail, "graph_credential",
                                                        "graph_client_secret").get("graph_client_secret", ""),
                                                    secret_months=_months())
    except entraid_register.RegisterError as exc:
        audit_event("entraid_app_failed", client,
                    detail_of(section="notifications", kind=kind, error=exc.message[:200]))
        return "error", (_("The secret could not be renewed: %(error)s", error=exc.message) if kind == "rotate"
                         else _("The application could not be repaired: %(error)s", error=exc.message)), None
    steps = list(result.get("steps") or [])
    if result.get("client_secret"):
        error = _save_secret(result)
        if error:
            return "error", error.message, None
        steps.append(device_flow.saved_step())
    elif result.get("secret_expires_at"):
        steps += device_flow.save_expiry(_save_app_secret, result["secret_expires_at"])
    device_flow.mark_new_secret("notifications")      # los permisos tardan unos minutos en llegar a los tokens
    m365.clear_cache()
    audit_event("entraid_secret_rotated" if kind == "rotate" else "entraid_app_repaired", client,
                detail_of(section="notifications", fixed="; ".join(result["fixed"])[:200]))
    if kind == "rotate":
        text = _("New secret saved; it expires on %(date)s. The previous one keeps working until it expires: delete "
                 "it in Entra ID when you no longer need it.", date=format_datetime(result["secret_expires_at"]))
    elif result["fixed"]:
        text = _("Application repaired: %(list)s.", list="; ".join(result["fixed"]))
    else:
        text = _("The application was already right: nothing to repair.")
    if result["warnings"]:
        text += " " + " ".join(result["warnings"])
    return "done", text, steps


def _finish_register(token: str, options: dict) -> tuple[str, str, list[dict] | None]:
    """Con el código de dispositivo ya aceptado (``token``), registra la aplicación del correo y guarda sus datos.
    Devuelve ``(estado, texto, pasos)``. ``delegated_only``: la del modo cuenta, que no pisa la del otro modo."""
    name, delegated = options.get("name") or default_app_name(), bool(options.get("delegated_only"))
    try:
        result = entraid_register.register_mail_app(token, name=name, delegated_only=delegated,
                                                  secret_months=options.get("secret_months") or _months())
    except entraid_register.RegisterError as exc:
        audit_event("entraid_app_failed", None,
                    detail_of(section="notifications", kind="register", error=exc.message[:200]))
        return "error", _("The application could not be registered: %(error)s", error=exc.message), None
    # Cada modo, la suya: la de solo iniciar sesión (modo cuenta) no pisa la del modo aplicación, ni al revés
    fields = ({"method": "graph", "graph_auth": "user", "graph_user_tenant_id": result["tenant_id"],
               "graph_user_client_id": result["client_id"], "graph_user_app_name": name[:120]} if delegated else
              {"method": "graph", "graph_auth": "app", "graph_tenant_id": result["tenant_id"],
               "graph_client_id": result["client_id"]})
    if not delegated:
        fields.update(graph_client_secret=result["client_secret"], graph_secret_expires_at=result["secret_expires_at"])
    if options.get("keep_months"):           # la duración elegida en el primer paso, para los secretos de después
        fields["graph_secret_months"] = options["secret_months"]
    fields, extra = _mail_fields(fields)
    _draft, error = save_partial(lambda: {"notifications": {"email": fields}, **extra}, strict=True)
    if error:
        return "error", error.message, None
    device_flow.mark_new_secret("notifications")      # el secreto y el permiso tardan en llegar a los tokens
    m365.clear_cache()
    audit_event("entraid_app_registered", result["client_id"], detail_of(section="notifications", delegated=delegated or None))
    if delegated:
        text = _("Application «%(name)s» registered in Entra ID and saved. Now sign in with the account that sends "
                 "(«Sign in with the account»), turn the channel on and send a test.", name=name)
    else:
        text = _("Application «%(name)s» registered in Entra ID and saved. Write the mailbox it sends as in «Sender "
                 "address», turn the channel on and send a test (a new secret can take a minute to work).", name=name)
    if result["warnings"]:
        text += " " + " ".join(result["warnings"])
    return "done", text, [*(result.get("steps") or []), device_flow.saved_step()]


def _finish_connect(body: dict, flow: dict) -> tuple[str, str, list[dict] | None]:
    try:
        found = m365.connect(get_db(), runtime().encryption_key, body, flow["client_id"], flow["authority"],
                             g.user["username"])
    except notifications.NotifyError as exc:
        return "error", exc.message, None
    _draft, error = save_partial(lambda: {"notifications": {"email": {"method": "graph", "graph_auth": "user"}}},
                                 strict=True)
    if error:
        return "error", error.message, None
    audit_event("mail_account_connected", found["account"] or None, detail_of(client_id=flow["client_id"]))
    return "done", _("Signed in as %(account)s: the notifications are sent as this account. Turn the channel on "
                         "and send a test.", account=found["account"] or "?"), [
        {"key": "account", "ok": True, "message": _("Signed in as %(account)s", account=found["account"] or "?")},
        {"key": "token", "ok": True, "message": _("Its token, saved encrypted")}, device_flow.saved_step()]
