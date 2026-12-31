"""Lo que se lee de los formularios de las páginas de ajustes de la zona Seguridad (vulnerabilidades, integridad,
contraseñas, inicio de sesión y bloqueos, aplicaciones y API, auditoría); el de los métodos de inicio de sesión, en auth_forms."""
from __future__ import annotations

from flask import request

from ....i18n import _
from ....settings import vscode_client
from ...context import settings
from ...forms import split_lines, split_list
from .common import checked, form_int


def _passwords() -> dict:
    return {"security": {
        "password_min_length": form_int("security_password_min_length", "security.password_min_length",
                                        _("Minimum password length")),
        "password_min_distinct": form_int("security_password_min_distinct", "security.password_min_distinct",
                                          _("Different characters at least")),
        "password_require": request.form.getlist("security_password_require"),
        "password_reject_username": checked("security_password_reject_username"),
        "password_reject_common": checked("security_password_reject_common"),
        "password_common_urls": split_lines("security_password_common_urls"),
        "password_reject_words": split_lines("security_password_reject_words"),
        "password_reject_breached": checked("security_password_reject_breached"),
    }}


def _vulnerabilities() -> dict:
    """Seguridad → Vulnerabilidades, pestaña Ajustes: desde cuántos días publicada se recomienda una versión y cuánto se
    guarda el historial de comprobaciones."""
    return {"vulnerabilities": {
        "min_days": form_int("vulnerabilities_min_days", "vulnerabilities.min_days",
                             _("Recommend versions published at least (days)"))}}


def _integrity() -> dict:
    """Seguridad → Integridad, pestaña Ajustes (I5)."""
    return {"integrity": {
        "watch_outside_enabled": checked("integrity_watch_outside_enabled"),
        "verify_enabled": checked("integrity_verify_enabled"),
        "block_enabled": checked("integrity_block_enabled"),
        "mass_alert_enabled": checked("integrity_mass_alert_enabled"),
        "mass_files": form_int("integrity_mass_files", "integrity.mass_files", _("Mass change: files")),
        "mass_minutes": form_int("integrity_mass_minutes", "integrity.mass_minutes", _("Mass change: in minutes")),
        "cycle_days": form_int("integrity_cycle_days", "integrity.cycle_days", _("Full round in (days)")),
        "run_minutes": form_int("integrity_run_minutes", "integrity.run_minutes", _("Each run, at most (minutes)")),
        "exclude": split_lines("integrity_exclude"),
    }}


def _blocking() -> dict:
    """Los ajustes de *Bloqueos* como llegan en su formulario. ``ConfigError`` si un número no lo es."""
    return {"security": {
        "ip_max_failures": form_int("security_ip_max_failures", "security.ip_max_failures", _("Failed attempts")),
        "account_max_failures": form_int("security_account_max_failures", "security.account_max_failures",
                                             _("Failed attempts")),
        "account_free_failures": form_int("security_account_free_failures", "security.account_free_failures",
                                          _("Failed attempts")),
        "account_max_wait_seconds": form_int("security_account_max_wait_seconds", "security.account_max_wait_seconds",
                                             _("Seconds")),
        "block_minutes": form_int("security_block_minutes", "security.block_minutes", _("Block minutes")),
        "ip_ban_enabled": checked("security_ip_ban_enabled"),
        "ip_ban_threshold": form_int("security_ip_ban_threshold", "security.ip_ban_threshold", _("Offenses")),
        "ip_ban_window_minutes": form_int("security_ip_ban_window_minutes", "security.ip_ban_window_minutes", _("Window")),
        "ip_ban_minutes": form_int("security_ip_ban_minutes", "security.ip_ban_minutes", _("Block duration")),
        "ip_ban_escalate": checked("security_ip_ban_escalate"),
        "ip_ban_names_threshold": form_int("security_ip_ban_names_threshold", "security.ip_ban_names_threshold",
                                          _("Different names that do not exist")),
        "ip_ban_names_window_minutes": form_int("security_ip_ban_names_window_minutes", "security.ip_ban_names_window_minutes",
                                               _("Window")),
        "ip_ban_trap_names": split_lines("security_ip_ban_trap_names"),
        "ip_ban_shared_accounts": form_int("security_ip_ban_shared_accounts", "security.ip_ban_shared_accounts",
                                          _("A shared address: people who signed in from it (7 days)")),
    }}


def _apps() -> dict:
    """Los ajustes de *API y WebDAV* como llegan en su formulario. Una casilla que no llega está apagada; lo demás,
    si no llega, no se cambia."""
    return {"security": {
        "api_tokens_enabled": checked("security_api_tokens_enabled"),
        "api_explorer_enabled": checked("security_api_explorer_enabled"),
        "api_token_max_days": form_int("security_api_token_max_days", "security.api_token_max_days",
                                       _("Longest API token lifetime (days)")),
        "api_token_unused_days": form_int("security_api_token_unused_days", "security.api_token_unused_days",
                                          _("Warn about tokens unused for (days)")),
        "webdav_enabled": checked("security_webdav_enabled"),
        "webdav_passwords_enabled": checked("security_webdav_passwords_enabled"),
        "webdav_read_only": checked("security_webdav_read_only"),
        "webdav_allowed_networks": split_list(request.form.get("security_webdav_allowed_networks", "")),
        "admin_tokens_enabled": checked("security_admin_tokens_enabled"),
        "admin_token_allowed_networks": split_list(request.form.get("security_admin_token_allowed_networks", "")),
        "api_token_mfa": checked("security_api_token_mfa"),
        # Los que no son casillas, solo si llegan (un formulario a medias no los borra)
        **({"api_token_max_scope": "read" if request.form["security_api_token_max_scope"] == "read" else "write"}
           if "security_api_token_max_scope" in request.form else {}),
        **({"api_token_max_per_user": form_int("security_api_token_max_per_user", "security.api_token_max_per_user",
                                            _("Tokens per person, at most"))}
           if "security_api_token_max_per_user" in request.form else {}),
        **({"webdav_lock_minutes": form_int("security_webdav_lock_minutes", "security.webdav_lock_minutes",
                                            _("Keep a file in use for at most (minutes)"))}
           if "security_webdav_lock_minutes" in request.form else {}),
    },
        # Reemplazar carpetas solo pasa por la unidad de red (y VS Code): su ajuste está aquí, aunque sea de la papelera
        "trash": {"keep_replaced_folders": checked("trash_keep_replaced_folders")}}


def _audit() -> dict:
    return {"audit": {
        "min_level": request.form.get("audit_min_level", "debug"),
        "forward_min_level": request.form.get("audit_forward_min_level", "info"),
        "syslog": request.form.get("audit_syslog", "").strip(),
        "syslog_format": request.form.get("audit_syslog_format", "rfc5424"),
        "syslog_facility": request.form.get("audit_syslog_facility", "local0"),
        "syslog_ca_file": request.form.get("audit_syslog_ca_file", "").strip(),
        "syslog_tls_verify": checked("audit_syslog_tls_verify"),
        "file": request.form.get("audit_file", "").strip(),
        "own_activity_enabled": checked("audit_own_activity_enabled"),
        "own_activity_level": request.form.get("audit_own_activity_level", "debug"),
    }}


# Página → lo que se lee de su formulario (forms.PARSERS los junta)
def _vscode() -> dict:
    """Extensión de VS Code (pantalla Ajustes): lo que dice el perfil enviado (``vscode_group_uid``: vacío, todo el mundo;
    si no, el uid de un grupo de la lista) de cada ajuste (``vscode_<ajuste>_mode``: free, proposed, required o, en un
    grupo, inherit) y su valor; un grupo, también si hereda de todo el mundo (``vscode_inherit``). Un grupo cambia solo
    su entrada; la lista y su orden, en la pantalla Grupos."""
    from .vscode import chosen_group  # noqa: PLC0415 (importa este paquete)
    if request.form.get("vscode_part") == "connect":
        # Pestaña Conexión: conectar desde el navegador (un ajuste de seguridad, pero de VS Code: la única aplicación)
        return {"security": {"app_connect_enabled": checked("security_app_connect_enabled")}}
    if request.form.get("vscode_part") == "servers":
        # Pestaña Servidores: solo este servidor (y los permitidos, por su identificador, uno por línea)
        mode = request.form.get("vscode_servers_mode", "any")
        return {"vscode": {"exclusive": mode in ("only", "list"),
                           "allowed_server_ids": split_lines("vscode_allowed_server_ids") if mode == "list" else []}}
    current = settings()["vscode"]
    if request.form.get("vscode_part") == "groups":
        # Pestaña Grupos: el orden (uno por fila, como quedaron al arrastrarlas) y si cada uno hereda de todo el mundo;
        # los que no llegaron (añadidos mientras tanto), detrás, como estaban
        order = list(dict.fromkeys(u.strip().lower() for u in request.form.getlist("vscode_group_order")))
        by = {g["group_uid"]: g for g in current["groups"]}
        ordered = [by[u] for u in order if u in by] + [g for g in current["groups"] if g["group_uid"] not in order]
        return {"vscode": {"groups": [{**g, "inherit": checked(f"vscode_inherit_{g['group_uid']}")} if g["group_uid"] in order
                                      else dict(g) for g in ordered]}}
    group = chosen_group(current)
    proposed, required, free = {}, {}, []
    for key, item in vscode_client.settings().items():
        mode = request.form.get(f"vscode_{key}_mode", "")
        if mode == vscode_client.FREE:
            free.append(key)
        if mode not in (vscode_client.PROPOSED, vscode_client.REQUIRED):
            continue
        name = f"vscode_{key}"
        if item["type"] == "boolean":
            value = checked(name)
        elif item["type"] in ("number", "integer"):
            value = form_int(name, "vscode.required", key)
        elif item["type"] == "array":
            value = split_lines(name)
        else:
            value = request.form.get(name, "").strip()
        (proposed if mode == vscode_client.PROPOSED else required)[key] = value
    if not group:
        return {"vscode": {"proposed": proposed, "required": required}}
    # Solo el suyo cambia (se añade y se quita en la pantalla Grupos; vacío, sigue: hace como para todo el mundo), con
    # su «Hereda de Todos» (sin herencia, «Como para todos» no cuenta: lo que no dice, cada persona)
    inherit = checked("vscode_inherit")
    groups = [{"group_uid": group, "proposed": proposed, "required": required, "free": free, "inherit": inherit}
              if g["group_uid"] == group else dict(g) for g in current["groups"]]
    return {"vscode": {"groups": groups}}


PARSERS = {"vscode": _vscode, "vulnerabilities": _vulnerabilities, "integrity": _integrity, "passwords": _passwords, "blocking": _blocking, "apps": _apps, "audit": _audit}
