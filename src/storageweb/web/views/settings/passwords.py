"""Seguridad → Contraseñas: la lista de contraseñas comunes (subir una o volver a la de serie; acciones sin recargar:
``action_done``; descargarla de las direcciones guardadas es la tarea de mantenimiento ``common_passwords``, que la
página lanza con su barra de progreso: ``POST /jobs`` o, sin JavaScript, ``settings.maintenance_run``). Las reglas se guardan con el formulario de la página (``security_forms._passwords``); la lista la
lleva ``core/passwords``. Y el probador: qué reglas cumple una contraseña escrita, sin guardar nada."""
from __future__ import annotations

import copy

from flask import jsonify, request

from ....core import passwords
from ....i18n import _, _l, ngettext
from ....providers import local
from ....settings import ConfigError, loader
from ...context import boot_config, runtime, settings
from ...forms import uploaded
from ...guards import admin_required, audit_event
from . import bp, security_forms
from .common import action_done


@bp.route("/passwords/list/upload", methods=["POST"])
@admin_required
def common_passwords_upload():
    file = uploaded("file")
    if file is None:
        return action_done("passwords", "common-list", _("Choose a text file with one password per line."), ok=False)
    try:
        count = passwords.upload(boot_config()["data_dir"], file.read(passwords.MAX_BYTES + 1), file.filename)
    except passwords.PasswordListError as exc:
        return action_done("passwords", "common-list", exc.message, ok=False)
    audit_event("common_passwords_updated", (file.filename or "")[:300] or None, passwords.audit_detail("upload", count))
    return action_done("passwords", "common-list", _("Common passwords list updated: %(num)s passwords.", num=count))


@bp.route("/passwords/list/reset", methods=["POST"])
@admin_required
def common_passwords_reset():
    if not passwords.reset(boot_config()["data_dir"]):
        return action_done("passwords", "common-list")
    audit_event("common_passwords_reset")
    return action_done("passwords", "common-list", _("The default list is used again."))


def _page_rules() -> dict:
    """Las reglas que hay en la página ahora (el formulario va con la petición), aunque no estén guardadas: así se
    prueba lo que se está cambiando. Los campos bloqueados (config.json/entorno) se quedan con su valor; sin el
    formulario, las guardadas. Validadas como al guardar (:class:`ConfigError` si algo no vale)."""
    sec = copy.deepcopy(settings()["security"])
    if request.form.get("use_form_rules") == "1":
        for key, value in security_forms._passwords()["security"].items():
            if not runtime().lock_of(f"security.{key}"):
                sec[key] = value
        loader.password_settings(sec)
    return local.rules({"security": sec, "data_dir": settings().get("data_dir")})


# Cada regla del probador: su pestaña (0 Reglas, 1 Rechazadas, 2 Filtraciones) y el campo que la cambia (el de la
# página: su nombre en el formulario y el ajuste, para el enlace #f-… y la marca «sin guardar»)
RULE_PLACES = {"length": (0, "password_min_length"), "require": (0, "password_require"),
               "distinct": (0, "password_min_distinct"), "username": (0, "password_reject_username"),
               "blocklist": (1, "password_reject_words"), "common": (1, "password_reject_common"),
               "breach": (2, "password_reject_breached")}
TAB_LABELS = (_l("Rules"), _l("Rejected"), _l("Breaches"))


def tester_rows(password: str, username: str, rules: dict, *, typing: bool = False) -> list[dict]:
    """Las reglas del probador, todas y en el orden de la página: las que se comprueban (``state`` ok / bad / wait —sin
    contraseña aún, o sin poder comprobarse—) y las apagadas (``off``), cada una con su pestaña (``tab``), el ancla de
    su campo (``anchor``) y el nombre de ese campo en el formulario (``field``). Sin contraseña, todas esperan (y sin ir
    a internet); ``typing``: mientras se escribe, las filtraciones esperan al botón."""
    found = {r["key"]: r for r in local.checks(password or "", username=username,
                                                **{**rules, "breach_check": rules["breach_check"] and bool(password)
                                                   and not typing})}
    rows = []
    for key, (tab, field) in RULE_PLACES.items():
        row = found.get(key)
        if row is not None:
            row = dict(row)
            row["state"] = "wait" if not password or row["ok"] is None else ("ok" if row["ok"] else "bad")
            if not password:
                row.update(ok=None, message="")
        elif key == "username" and rules["reject_username"]:
            row = {"key": key, "label": _("Does not contain the user name"), "ok": None, "state": "wait",
                   "message": _("Write whose password it would be to check it.") if password else ""}
        elif key == "breach" and rules["breach_check"]:
            # Va a internet: solo con el botón (lo que se envía, dicho aquí, que es donde se ve)
            row = {"key": key, "label": _("Does not appear in known data breaches"), "ok": None, "state": "wait",
                   "message": _("Press «Try» to check it: the start of its SHA-1 is sent to Have I Been Pwned.")}
        elif key in ("username", "blocklist", "common", "breach"):     # las defensas apagadas: se ven, en gris
            label = {"username": _("Does not contain the user name"),
                     "blocklist": _("Does not contain forbidden words"),
                     "common": _("Is not one of the common passwords"),
                     "breach": _("Does not appear in known data breaches")}[key]
            row = {"key": key, "label": label, "ok": None, "state": "off",
                   "message": _("There are no forbidden words.") if key == "blocklist" else _("Off: not checked.")}
        else:
            continue
        row.update(tab=str(TAB_LABELS[tab]), anchor=f"f-security-{field}", field=f"security_{field}")
        rows.append(row)
    return rows


@bp.route("/passwords/check", methods=["POST"])
@admin_required
def password_check():
    """El probador de la página: cada regla, con lo que hay en la página, para la contraseña escrita (y un nombre de
    usuario, si se da); sin contraseña, la lista de las reglas de ahora, todas esperando. POST con el token CSRF (en la
    cabecera ``X-CSRF-Token``); no guarda nada ni la escribe en ningún sitio."""
    password = request.form.get("test_password", "")[:local.MAX_PASSWORD_LENGTH * 8]
    username = request.form.get("test_username", "").strip()[:200]
    try:
        rules = _page_rules()
    except ConfigError as exc:
        return jsonify({"ok": False, "checks": [], "summary": exc.message})
    rows = tester_rows(password, username, rules, typing=request.form.get("typing") == "1")
    if not password:
        return jsonify({"ok": None, "pending": True, "checks": rows, "summary": ""})
    failed = [r for r in rows if r["state"] == "bad"]
    return jsonify({**local.verdict(password, [r for r in rows if r["state"] != "off"]), "checks": rows,
                    "summary": _("It would be accepted.") if not failed else
                    ngettext("It would be rejected: %(num)s rule is not met.",
                             "It would be rejected: %(num)s rules are not met.", len(failed))})


@bp.route("/passwords/generate", methods=["POST"])
@admin_required
def password_generate():
    """El botón «Generar» del probador: una aleatoria que cumple las reglas que hay en la página (guardadas o no)."""
    try:
        rules = _page_rules()
        password = local.generate(username=request.form.get("test_username", "").strip()[:200], **rules)
    except (ConfigError, ValueError) as exc:
        return jsonify(error=getattr(exc, "message", str(exc))), 400
    return jsonify(password=password)
