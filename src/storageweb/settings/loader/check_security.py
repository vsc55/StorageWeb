"""Comprobar la seguridad (inicio de sesión, contraseñas, bloqueos, tokens, unidad de red, verificación en dos pasos),
los métodos de inicio de sesión, la red, la auditoría y su reenvío, la integridad y las vulnerabilidades.
"""
from __future__ import annotations

import os
from pathlib import Path
import re

from ... import patterns
from ...audit_levels import LEVELS as AUDIT_LEVELS
from ...i18n import _
from .. import auth_methods, checks, credentials, server_paths, vscode_client
from ..defaults import AUDIT_FORMATS, DEFAULTS, MFA_POLICIES, PASSWORD_KINDS, SYSLOG_FACILITIES
from ..errors import ConfigError
from .check_system import _notifications
from .values import (_check_allowed, _int_range, _lines, _networks, _non_negative_int, _positive_int, _public_url,
    _resolve, _str_list)


def password_settings(sec: dict) -> dict:
    """Valida y deja en su forma las reglas de las contraseñas (``security.password_*``), en el sitio. La usan
    :func:`normalize` y el probador de *Seguridad → Contraseñas* (con lo que hay en la página, sin guardar)."""
    sec["password_reject_common"] = bool(sec.get("password_reject_common", True))
    sec["password_min_length"] = _positive_int(sec.get("password_min_length"), "security.password_min_length")
    if not 10 <= sec["password_min_length"] <= 128:
        raise ConfigError(_("security.password_min_length must be between 10 and 128"), "security.password_min_length")
    sec["password_min_distinct"] = _int_range(sec.get("password_min_distinct", 4), 1, 20,
                                              "security.password_min_distinct")
    require = _str_list(sec.get("password_require") or [], "security.password_require")
    unknown = [k for k in require if k not in PASSWORD_KINDS]
    if unknown:
        raise ConfigError(_("security.password_require: %(values)s; only %(allowed)s", values=", ".join(unknown),
                            allowed=", ".join(PASSWORD_KINDS)), "security.password_require")
    sec["password_require"] = [k for k in PASSWORD_KINDS if k in require]
    sec["password_reject_username"] = bool(sec.get("password_reject_username", True))
    sec["password_reject_breached"] = bool(sec.get("password_reject_breached", False))
    words = []
    for word in _lines(sec.get("password_reject_words") or [], "security.password_reject_words"):
        word = word.lower()
        if len(word) < 4:
            raise ConfigError(_("security.password_reject_words: «%(word)s» is too short (4 characters at least)",
                                word=word), "security.password_reject_words")
        if word not in words:
            words.append(word)
    sec["password_reject_words"] = words
    urls = _lines(sec.get("password_common_urls") or [], "security.password_common_urls")
    for url in urls:
        if not url.lower().startswith("https://") or any(c.isspace() for c in url):
            raise ConfigError(_("security.password_common_urls: %(url)s is not an https:// address", url=url),
                              "security.password_common_urls")
    sec["password_common_urls"] = urls
    return sec


def _check_audit_file(path: str, cfg: dict, config_path: Path) -> None:
    r"""``audit.file``: el servidor AÑADE líneas a ese fichero, así que no puede ser cualquiera. Dentro de
    ``storage.allowed_folders`` (si hay); nunca una ruta de red que no esté en ellas (escribir en ``\\equipo\x``
    es conectarse a ese equipo con la cuenta del servicio); nunca en la carpeta de datos ni el config.json
    (añadir líneas a la base de datos o a ``encryption.key`` los estropea)."""
    field = "audit.file"
    allowed = cfg["storage"]["allowed_folders"]
    _check_allowed(path, allowed, field, _("the audit log file"))
    own = server_paths.real(path)
    data = server_paths.real(cfg["data_dir"])
    if own == server_paths.real(str(config_path)) or own == data or own.startswith(data.rstrip("/\\") + os.sep):
        raise ConfigError(_("audit.file cannot be in the data folder of StorageWeb (%(data)s) nor be its config.json: "
                            "use a folder for logs.", data=cfg["data_dir"]), field)


def _auth(cfg) -> None:
    """Cada método de inicio de sesión valida su apartado (lo declara su proveedor); alguno, encendido."""
    for conf in auth_methods.configs():
        section = cfg["auth"][conf.key]
        if not conf.items:
            section["enabled"] = bool(section["enabled"])
        conf.validate(section, cfg)
    if not any(conf.any_enabled(cfg["auth"][conf.key]) for conf in auth_methods.configs()):
        raise ConfigError(_("At least one sign-in method must be enabled"), "auth")


def _network(cfg) -> None:
    """La red: la dirección pública y los proxies de confianza."""
    net = cfg["network"]
    net["public_url"] = _public_url(net.get("public_url"))
    net["proxy_hops"] = _int_range(net.get("proxy_hops", 1), 1, 10, "network.proxy_hops")
    net["trusted_proxies"] = _networks(net.get("trusted_proxies") or [], "network.trusted_proxies")


def _credentials(cfg) -> None:
    """Las credenciales guardadas (settings/credentials.py)."""
    cfg["security"]["credentials"] = credentials.check(cfg["security"].get("credentials"))


def _credential_refs(cfg) -> None:
    """Lo que nombra una credencial guardada fuera de las ubicaciones (la cuenta de servicio de un directorio LDAP, el
    correo SMTP): que exista y sea de usuario y contraseña. Después de validar todo lo demás."""
    saved = cfg["security"].get("credentials") or []
    wanted = [(f"auth.ldap.providers.{item.get('uid')}.bind_credential", item.get("bind_credential"))
              for item in ((cfg.get("auth") or {}).get("ldap") or {}).get("providers") or [] if isinstance(item, dict)]
    mail = ((cfg.get("notifications") or {}).get("email") or {})
    wanted.append(("notifications.email.credential", mail.get("credential")))
    for field, uid in wanted:
        found = _credential_ref(saved, field, uid)
        if found is not None and found["kind"] != "password":
            raise ConfigError(_("%(field)s: the credential %(name)s is not a user and password", field=field,
                                name=repr(found["label"])), field)
    # Los secretos de aplicación: de la misma aplicación (su ID de cliente)
    apps = [(f"auth.oidc.providers.{item.get('uid')}.client_credential", item.get("client_credential"),
             item.get("client_id")) for item in ((cfg.get("auth") or {}).get("oidc") or {}).get("providers") or []
            if isinstance(item, dict)]
    apps.append(("notifications.email.graph_credential", mail.get("graph_credential"), mail.get("graph_client_id")))
    for field, uid, client_id in apps:
        found = _credential_ref(saved, field, uid)
        if found is None:
            continue
        if found["kind"] != "app_secret":
            raise ConfigError(_("%(field)s: the credential %(name)s is not an application secret", field=field,
                                name=repr(found["label"])), field)
        if client_id and client_id.strip().lower() != found["client_id"].strip().lower():
            raise ConfigError(_("%(field)s: the credential %(name)s is of another application (client ID %(id)s)",
                                field=field, name=repr(found["label"]), id=found["client_id"]), field)


def _credential_ref(saved: list[dict], field: str, uid) -> dict | None:
    """La credencial ``uid`` que nombra ``field`` (``None`` sin una); :class:`ConfigError` si no existe."""
    if not uid:
        return None
    found = credentials.find(saved, uid)
    if found is None:
        raise ConfigError(_("%(field)s: the credential %(uid)s does not exist", field=field, uid=repr(uid)), field)
    return found


def _security(cfg) -> None:
    """La seguridad: inicio de sesión, contraseñas, bloqueos, tokens, unidad de red, verificación en dos pasos."""
    sec = cfg["security"]
    sec["ip_max_failures"] = _positive_int(sec["ip_max_failures"], "security.ip_max_failures")
    sec["admin_tokens_enabled"] = bool(sec.get("admin_tokens_enabled"))
    sec["api_explorer_enabled"] = bool(sec.get("api_explorer_enabled"))
    sec["admin_token_allowed_networks"] = _networks(sec.get("admin_token_allowed_networks") or [], "security.admin_token_allowed_networks")
    sec["account_max_failures"] = _positive_int(sec["account_max_failures"],
                                                    "security.account_max_failures")
    sec["account_free_failures"] = _int_range(sec["account_free_failures"], 0, 100, "security.account_free_failures")
    sec["account_max_wait_seconds"] = _int_range(sec["account_max_wait_seconds"], 1, 3600,
                                                 "security.account_max_wait_seconds")
    sec["block_minutes"] = _positive_int(sec["block_minutes"], "security.block_minutes")
    sec["ip_ban_enabled"] = bool(sec["ip_ban_enabled"])
    sec["ip_ban_threshold"] = _positive_int(sec["ip_ban_threshold"], "security.ip_ban_threshold")
    sec["ip_ban_window_minutes"] = _positive_int(sec["ip_ban_window_minutes"], "security.ip_ban_window_minutes")
    sec["ip_ban_minutes"] = _non_negative_int(sec["ip_ban_minutes"], "security.ip_ban_minutes")
    sec["ip_ban_escalate"] = bool(sec.get("ip_ban_escalate", True))
    sec["ip_ban_names_threshold"] = _non_negative_int(sec.get("ip_ban_names_threshold", 10), "security.ip_ban_names_threshold")
    sec["ip_ban_names_window_minutes"] = _positive_int(sec.get("ip_ban_names_window_minutes", 60),
                                                      "security.ip_ban_names_window_minutes")
    sec["ip_ban_trap_names"] = list(dict.fromkeys(n.strip().lower() for n in _lines(sec.get("ip_ban_trap_names") or [],
                                                                                   "security.ip_ban_trap_names")
                                                 if n.strip()))
    sec["ip_ban_shared_accounts"] = _non_negative_int(sec.get("ip_ban_shared_accounts", 3), "security.ip_ban_shared_accounts")
    sec["api_tokens_enabled"] = bool(sec["api_tokens_enabled"])
    sec["webdav_enabled"] = bool(sec["webdav_enabled"])
    sec["webdav_passwords_enabled"] = bool(sec["webdav_passwords_enabled"])
    sec["webdav_read_only"] = bool(sec.get("webdav_read_only"))
    sec["webdav_lock_minutes"] = _int_range(sec.get("webdav_lock_minutes", 60), 1, 1440, "security.webdav_lock_minutes")
    sec["webdav_allowed_networks"] = _networks(sec.get("webdav_allowed_networks") or [], "security.webdav_allowed_networks")
    sec["app_connect_enabled"] = bool(sec.get("app_connect_enabled", True))
    sec["api_token_mfa"] = bool(sec.get("api_token_mfa"))
    sec["api_token_max_per_user"] = _int_range(sec.get("api_token_max_per_user", 0), 0, 1000, "security.api_token_max_per_user")
    sec["api_token_max_scope"] = str(sec.get("api_token_max_scope") or "write").strip().lower()
    if sec["api_token_max_scope"] not in ("read", "write"):
        raise ConfigError(_("security.api_token_max_scope must be one of: %(values)s", values="read, write"),
                          "security.api_token_max_scope")
    sec["api_token_max_days"] = _non_negative_int(sec.get("api_token_max_days") or 0, "security.api_token_max_days")
    sec["api_token_unused_days"] = _int_range(sec.get("api_token_unused_days", 90), 0, 3650,
                                              "security.api_token_unused_days")
    sec["api_token_keep_days"] = _int_range(sec.get("api_token_keep_days", 365), 0, 3650, "security.api_token_keep_days")
    if sec["api_token_max_days"] > 3650:
        raise ConfigError(_("security.api_token_max_days cannot be more than %(num)s", num=3650),
                          "security.api_token_max_days")
    sec["passkeys_enabled"] = bool(sec.get("passkeys_enabled", True))
    sec["passkey_login_enabled"] = bool(sec.get("passkey_login_enabled", False))
    sec["login_order"] = list(dict.fromkeys(k.lower() for k in _lines(sec.get("login_order") or [], "security.login_order")))
    for key in sec["login_order"]:
        # Claves de método (también de uno que aún no está: se queda en su sitio para cuando llegue)
        if not re.fullmatch(r"[a-z0-9_-]{1,64}", key):        # oidc-<uid>: 41
            raise ConfigError(_("security.login_order: «%(value)s» is not the key of a sign-in method", value=key),
                              "security.login_order")
    password_settings(sec)
    sec["mfa_required"] = str(sec.get("mfa_required") or "off").strip().lower()
    if sec["mfa_required"] not in MFA_POLICIES:
        # Rechazado al guardar: un valor desconocido se leería como «nadie», que falla ABIERTO
        raise ConfigError(_("security.mfa_required must be one of: %(values)s", values=", ".join(MFA_POLICIES)),
                          "security.mfa_required")


def _audit(cfg, base_dir, config_path) -> None:
    """La auditoría y su reenvío (SIEM: syslog, fichero) y las notificaciones."""
    fwd = cfg["audit"]
    for key, default in (("min_level", "debug"), ("forward_min_level", "info"), ("own_activity_level", "debug")):
        fwd[key] = str(fwd.get(key) or default).strip().lower()
        if fwd[key] not in AUDIT_LEVELS:
            raise ConfigError(_("audit.%(key)s must be one of: %(values)s", key=key, values=", ".join(AUDIT_LEVELS)),
                              f"audit.{key}")
    fwd["syslog"] = str(fwd.get("syslog") or "").strip()
    if fwd["syslog"]:
        if checks.syslog_target(fwd["syslog"]) is None:
            raise ConfigError(_("audit.syslog must look like udp://host:514, tcp://host:514 or tls://host:6514"),
                              "audit.syslog")
    fwd["syslog_format"] = str(fwd.get("syslog_format") or "rfc5424").strip().lower()
    if fwd["syslog_format"] not in AUDIT_FORMATS:
        raise ConfigError(_("audit.syslog_format must be one of: %(values)s", values=", ".join(AUDIT_FORMATS)),
                          "audit.syslog_format")
    fwd["syslog_facility"] = str(fwd.get("syslog_facility") or "local0").strip().lower()
    if fwd["syslog_facility"] not in SYSLOG_FACILITIES:
        raise ConfigError(_("audit.syslog_facility must be one of: %(values)s", values=", ".join(SYSLOG_FACILITIES)),
                          "audit.syslog_facility")
    fwd["syslog_tls_verify"] = bool(fwd.get("syslog_tls_verify", True))
    fwd["own_activity_enabled"] = bool(fwd.get("own_activity_enabled", True))
    fwd["syslog_ca_file"] = str(_resolve(base_dir, fwd["syslog_ca_file"])) if str(fwd.get("syslog_ca_file") or "").strip() else ""
    fwd["file"] = str(_resolve(base_dir, fwd["file"])) if str(fwd.get("file") or "").strip() else ""
    if fwd["file"]:
        _check_audit_file(fwd["file"], cfg, config_path)

    cfg["notifications"] = _notifications(cfg["notifications"])


def _vscode(cfg) -> None:
    """Lo que el servidor propone y obliga a la extensión de VS Code (a todo el mundo y por grupo)."""
    cfg["vscode"] = vscode_client.clean(cfg["vscode"])


def _vulnerabilities(cfg) -> None:
    """Las vulnerabilidades."""
    adv = cfg["vulnerabilities"]
    adv["min_days"] = _int_range(adv.get("min_days", DEFAULTS["vulnerabilities"]["min_days"]), 0, 365, "vulnerabilities.min_days")
    adv["history_keep_days"] = _int_range(adv.get("history_keep_days", DEFAULTS["vulnerabilities"]["history_keep_days"]), 0, 3650,
                                     "vulnerabilities.history_keep_days")


def _integrity(cfg) -> None:
    """La integridad."""
    integ = cfg["integrity"]
    for key in ("watch_outside_enabled", "verify_enabled", "block_enabled", "mass_alert_enabled"):
        integ[key] = bool(integ.get(key, DEFAULTS["integrity"][key]))
    integ["mass_files"] = _int_range(integ.get("mass_files", 200), 10, 1_000_000, "integrity.mass_files")
    integ["mass_minutes"] = _int_range(integ.get("mass_minutes", 10), 10, 1440, "integrity.mass_minutes")
    integ["cycle_days"] = _int_range(integ.get("cycle_days", 30), 1, 3650, "integrity.cycle_days")
    integ["run_minutes"] = _int_range(integ.get("run_minutes", 20), 1, 600, "integrity.run_minutes")
    integ["activity_keep_days"] = _int_range(integ.get("activity_keep_days", 90), 0, 36500, "integrity.activity_keep_days")
    integ["closed_keep_days"] = _int_range(integ.get("closed_keep_days", 365), 0, 36500, "integrity.closed_keep_days")
    try:
        integ["exclude"] = patterns.normalize(_str_list(integ.get("exclude") or [], "integrity.exclude"))
    except patterns.PatternError as exc:
        raise ConfigError(str(exc), "integrity.exclude") from exc
