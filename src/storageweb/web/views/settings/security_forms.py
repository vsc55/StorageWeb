"""Lo que se lee de los formularios de las páginas de ajustes de la zona Seguridad (vulnerabilidades, integridad,
contraseñas, inicio de sesión y bloqueos, aplicaciones y API, auditoría); el de las formas de entrar, en auth_forms."""
from __future__ import annotations

from flask import request

from ....i18n import _
from ....settings import vscode_client
from ...context import settings
from ...forms import split_lines, split_list
from .common import checked, form_int


def _passwords() -> dict:
    return {"security": {
        "password_min_length": form_int("password_min_length", "security.password_min_length",
                                        _("Minimum password length")),
        "password_min_distinct": form_int("password_min_distinct", "security.password_min_distinct",
                                          _("Different characters at least")),
        "password_require": request.form.getlist("password_require"),
        "password_reject_username": checked("password_reject_username"),
        "password_check": checked("password_check"),
        "password_list_urls": split_lines("password_list_urls"),
        "password_blocklist": split_lines("password_blocklist"),
        "password_breach_check": checked("password_breach_check"),
    }}


def _vulnerabilities() -> dict:
    """Seguridad → Vulnerabilidades, pestaña Ajustes: desde cuántos días publicada se recomienda una versión y cuánto se
    guarda el historial de comprobaciones."""
    return {"advisories": {
        "min_days": form_int("advisories_min_days", "advisories.min_days",
                             _("Recommend versions published at least (days)")),
        "history_days": form_int("advisories_history_days", "advisories.history_days",
                                 _("Keep the history of checks (days)"))}}


def _integrity() -> dict:
    """Seguridad → Integridad, pestaña Ajustes (I5)."""
    return {"integrity": {
        "watch_outside": checked("integrity_watch_outside"),
        "verify": checked("integrity_verify"),
        "block": checked("integrity_block"),
        "mass_alert": checked("integrity_mass_alert"),
        "mass_files": form_int("integrity_mass_files", "integrity.mass_files", _("Mass change: files")),
        "mass_minutes": form_int("integrity_mass_minutes", "integrity.mass_minutes", _("Mass change: in minutes")),
        "cycle_days": form_int("integrity_cycle_days", "integrity.cycle_days", _("Full round in (days)")),
        "run_minutes": form_int("integrity_run_minutes", "integrity.run_minutes", _("Each run, at most (minutes)")),
        "exclude": split_lines("integrity_exclude"),
    }}


def _security() -> dict:
    return {"security": {
        "max_login_failures": form_int("max_login_failures", "security.max_login_failures", _("Failed attempts")),
        "account_lockout_failures": form_int("account_lockout_failures", "security.account_lockout_failures",
                                             _("Failed attempts")),
        "account_free_failures": form_int("account_free_failures", "security.account_free_failures",
                                          _("Failed attempts")),
        "account_max_wait_seconds": form_int("account_max_wait_seconds", "security.account_max_wait_seconds",
                                             _("Seconds")),
        "lockout_minutes": form_int("lockout_minutes", "security.lockout_minutes", _("Lockout minutes")),
        "ipban_enabled": checked("ipban_enabled"),
        "ipban_threshold": form_int("ipban_threshold", "security.ipban_threshold", _("Offenses")),
        "ipban_window_minutes": form_int("ipban_window_minutes", "security.ipban_window_minutes", _("Window")),
        "ipban_minutes": form_int("ipban_minutes", "security.ipban_minutes", _("Block duration")),
        "ipban_escalate": checked("ipban_escalate"),
        "ipban_names_threshold": form_int("ipban_names_threshold", "security.ipban_names_threshold",
                                          _("Different names that do not exist")),
        "ipban_names_window_minutes": form_int("ipban_names_window_minutes", "security.ipban_names_window_minutes",
                                               _("Window")),
        "ipban_trap_names": split_lines("ipban_trap_names"),
        "ipban_shared_accounts": form_int("ipban_shared_accounts", "security.ipban_shared_accounts",
                                          _("A shared address: people who signed in from it (7 days)")),
    }}


def _clients() -> dict:
    return {"security": {
        "api_tokens": checked("api_tokens"),
        "api_explorer": checked("api_explorer"),
        "api_token_max_days": form_int("api_token_max_days", "security.api_token_max_days",
                                       _("Longest API token lifetime (days)")),
        "api_token_unused_days": form_int("api_token_unused_days", "security.api_token_unused_days",
                                          _("Warn about tokens unused for (days)")),
        "webdav": checked("webdav"),
        "webdav_passwords": checked("webdav_passwords"),
        "webdav_read_only": checked("webdav_read_only"),
        "webdav_networks": split_list(request.form.get("webdav_networks", "")),
        "admin_tokens": checked("admin_tokens"),
        "admin_token_networks": split_list(request.form.get("admin_token_networks", "")),
        "api_token_mfa": checked("api_token_mfa"),
        # Los que no son casillas, solo si llegan (un formulario a medias no los borra)
        **({"api_token_max_scope": "read" if request.form["api_token_max_scope"] == "read" else "write"}
           if "api_token_max_scope" in request.form else {}),
        **({"api_tokens_per_user": form_int("api_tokens_per_user", "security.api_tokens_per_user",
                                            _("Tokens per person, at most"))}
           if "api_tokens_per_user" in request.form else {}),
    },
        # Reemplazar carpetas solo pasa por la unidad de red (y VS Code): su ajuste está aquí, aunque sea de la papelera
        "trash": {"replaced_folders": checked("trash_replaced_folders")}}


def _audit() -> dict:
    return {"maintenance": {
        "audit_retention_days": form_int("audit_retention_days", "maintenance.audit_retention_days", _("Audit retention")),
    }, "audit": {
        "min_level": request.form.get("audit_min_level", "debug"),
        "forward_min_level": request.form.get("audit_forward_min_level", "info"),
        "syslog": request.form.get("audit_syslog", "").strip(),
        "syslog_format": request.form.get("audit_syslog_format", "rfc5424"),
        "syslog_facility": request.form.get("audit_syslog_facility", "local0"),
        "syslog_ca": request.form.get("audit_syslog_ca", "").strip(),
        "tls_verify": checked("audit_tls_verify"),
        "file": request.form.get("audit_file", "").strip(),
        "own_activity": checked("audit_own_activity"),
        "own_activity_level": request.form.get("audit_own_activity_level", "debug"),
    }}


# Página → lo que se lee de su formulario (forms.PARSERS los junta)
def _vscode() -> dict:
    """Extensión de VS Code (pantalla Ajustes): lo que dice el perfil enviado (``vscode_profile``: vacío, todo el mundo;
    si no, el uid de un grupo de la lista) de cada ajuste (``vscode_<ajuste>_mode``: free, default, locked o, en un
    grupo, inherit) y su valor; un grupo, también si hereda de todo el mundo (``vscode_inherit``). Un grupo cambia solo
    su entrada; la lista y su orden, en la pantalla Grupos."""
    from .vscode import chosen_group  # noqa: PLC0415 (importa este paquete)
    if request.form.get("vscode_part") == "connect":
        # Pestaña Conexión: conectar desde el navegador (un ajuste de seguridad, pero de VS Code: la única aplicación)
        return {"security": {"app_connect": checked("app_connect")}}
    if request.form.get("vscode_part") == "servers":
        # Pestaña Servidores: solo este servidor (y los permitidos, por su identificador, uno por línea)
        mode = request.form.get("vscode_exclusive", "any")
        return {"vscode": {"exclusive": mode in ("only", "list"),
                           "allowed_servers": split_lines("vscode_allowed_servers") if mode == "list" else []}}
    current = settings()["vscode"]
    if request.form.get("vscode_part") == "groups":
        # Pestaña Grupos: el orden (uno por fila, como quedaron al arrastrarlas) y si cada uno hereda de todo el mundo;
        # los que no llegaron (añadidos mientras tanto), detrás, como estaban
        order = list(dict.fromkeys(u.strip().lower() for u in request.form.getlist("vscode_group_order")))
        by = {g["group"]: g for g in current["groups"]}
        ordered = [by[u] for u in order if u in by] + [g for g in current["groups"] if g["group"] not in order]
        return {"vscode": {"groups": [{**g, "inherit": checked(f"vscode_inherit_{g['group']}")} if g["group"] in order
                                      else dict(g) for g in ordered]}}
    group = chosen_group(current)
    defaults, locked, free = {}, {}, []
    for key, item in vscode_client.settings().items():
        mode = request.form.get(f"vscode_{key}_mode", "")
        if mode == vscode_client.FREE:
            free.append(key)
        if mode not in (vscode_client.DEFAULT, vscode_client.LOCKED):
            continue
        name = f"vscode_{key}"
        if item["type"] == "boolean":
            value = checked(name)
        elif item["type"] in ("number", "integer"):
            value = form_int(name, "vscode.locked", key)
        elif item["type"] == "array":
            value = split_lines(name)
        else:
            value = request.form.get(name, "").strip()
        (defaults if mode == vscode_client.DEFAULT else locked)[key] = value
    if not group:
        return {"vscode": {"defaults": defaults, "locked": locked}}
    # Solo el suyo cambia (se añade y se quita en la pantalla Grupos; vacío, sigue: hace como para todo el mundo), con
    # su «Hereda de Todos» (sin herencia, «Como para todos» no cuenta: lo que no dice, cada persona)
    inherit = checked("vscode_inherit")
    groups = [{"group": group, "defaults": defaults, "locked": locked, "free": free, "inherit": inherit}
              if g["group"] == group else dict(g) for g in current["groups"]]
    return {"vscode": {"groups": groups}}


PARSERS = {"vscode": _vscode, "vulnerabilities": _vulnerabilities, "integrity": _integrity, "passwords": _passwords, "security": _security, "clients": _clients, "audit": _audit}
