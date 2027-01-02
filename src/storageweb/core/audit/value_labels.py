"""Cómo se llaman los códigos del detalle de un suceso (``reason=bad_password`` → «Contraseña equivocada») en la
ventana de una entrada de *Seguridad → Auditoría*. Aquí, los que solo usa la auditoría; los que ya tienen nombre en
otra parte (un rol, un permiso, una tarea, una página…) salen de su tabla:
``web/views/admin/audit_names`` lo junta todo.

Un código nuevo tiene que tener aquí su nombre: ``tests/unit/test_audit_value_labels.py``. Lo que no está (lo que
contesta un proveedor de fuera, un nombre, una ruta) se enseña tal cual."""
from __future__ import annotations

from ...i18n import _l

_YES_NO = {"yes": _l("Yes"), "no": _l("No")}
NEVER = {"never": _l("Never")}

_NOT_ALLOWED = _l("It is in none of the allowed groups")
_BAD_ANSWER = _l("The answer of the provider is not valid")
_NOT_OURS = _l("The answer was not for this StorageWeb")
_NO_ANSWER = _l("It could not be reached")
_LATE_ANSWER = _l("The answer arrived outside its validity")
_OTHER_SIGN_IN = _l("The answer was of another sign-in")
_PROVIDER_REFUSED = _l("The provider refused the request")
_PASSKEY_UNREADABLE = _l("The answer of the passkey could not be read")
_PASSKEY_OTHER = _l("The passkey answered another request")
_PASSKEY_UNKNOWN = _l("That passkey is not registered")

REASONS = {
    # La cuenta y su contraseña
    "bad_password": _l("Wrong password"), "no_user": _l("There is no account with that name"),
    "account_disabled": _l("The account is disabled"), "disabled": _l("The account is disabled"),
    "deleted": _l("It no longer exists in the directory"),
    "disabled_in_directory": _l("The account is disabled in the directory"),
    "password_expired": _l("The password has expired"), "locked": _l("The account is locked in the directory"),
    "not_permitted": _l("The directory does not let it sign in now (allowed hours or computers)"),
    "no_username": _l("The directory has no valid user name for that person"),
    "other_person": _l("The account belongs to another person of the directory"),
    "service_bind": _l("The service account of the directory is not valid"),
    "search": _l("The search in the directory failed"),
    "method_off": _l("Its sign-in method is disabled"), "sso_only": _l("It only signs in with its provider"),
    "not_testable": _l("That sign-in method cannot be tested with a password"),
    "nobody_creates": _l("It does not exist, and no method creates accounts on sign-in"),
    "not_provisioned": _l("It is not registered, and the method does not create accounts"),
    "conflict": _l("There is already another account with that name"),
    "taken": _l("The name already belongs to another account"),
    "folder": _l("It would get the personal folder of another account"),
    "directory": _l("Review against the directory"), "login": _l("On signing in"),
    # Un token de API
    "token_invalid": _l("Invalid API token"), "token_expired": _l("The token has expired"),
    "token_disabled": _l("The API token is disabled"),
    "password_not_allowed": _l("The password of the account is not accepted there, only API tokens"),
    "mfa_requires_token": _l("With two-step verification, only API tokens are accepted there"),
    "network_not_allowed": _l("From a network that is not allowed"),
    "owner": _l("Its owner"), "admin": _l("An administrator"), "late": _l("Nobody picked it up in time"),
    "date": _l("Its expiry date arrived"), "max_days": _l("It reached the maximum days of a token"),
    "reconnected": _l("Replaced when the application connected again"),
    "account_deleted": _l("The account was deleted"),
    # Una sesión, un bloqueo
    "max_age": _l("It had been open for too long"),
    "mfa_required": _l("Two-step verification is now required, and the account does not have it"),
    "signed_out": _l("The session was closed"), "expired": _l("Its time was up"),
    "login_failed": _l("Failed sign-ins"), "mfa_failed": _l("Failed two-step verifications"),
    "csrf": _l("Requests without a valid form"), "trap": _l("It tried a trap name"),
    "names": _l("It tried many names that do not exist"),
    # El segundo paso
    "empty": _l("Without a code"), "bad_code": _l("Wrong code"),
    **dict.fromkeys(("unknown_credential", "user_handle_does_not_match",
                     "this_credential_was_scoped_to_a_different_site"),
                    _PASSKEY_UNKNOWN),
    **dict.fromkeys(("challenge_does_not_match", "no_challenge", "wrong_ceremony_type", "origin_does_not_match"),
                    _PASSKEY_OTHER),
    "passkeys_unavailable": _l("Passkeys cannot be used on this server"),
    "signature_does_not_verify": _l("The signature of the passkey is not valid"),
    "nobody_was_present": _l("Nobody touched the passkey"),
    "user_verification_was_required_and_did_not_happen": _l("The passkey did not check who was using it"),
    **dict.fromkeys(("the_signature_counter_went_backwards", "concurrent_use_of_the_same_credential"),
                    _l("The passkey may have been copied")),
    "credential_already_registered": _l("That passkey was already registered"),
    "unsupported_key_algorithm": _l("The passkey uses a type of key that is not supported"),
    **dict.fromkeys(("trailing_bytes_in_authenticator_data", "extensions_are_not_readable",
                     "extensions_are_not_a_single_map", "authenticator_data_too_short",
                     "attested_credential_data_truncated", "credential_id_length_is_not_usable",
                     "credential_public_key_is_not_readable", "credential_public_key_is_not_a_COSE_key",
                     "credential_public_key_is_not_usable", "client_data_is_not_JSON", "client_data_is_not_an_object",
                     "attestation_object_is_not_readable", "attestation_object_has_no_authenticator_data",
                     "no_credential_was_attested"), _PASSKEY_UNREADABLE),
    # Lo que contesta un proveedor (OpenID Connect, Entra ID, SAML)
    "tenant": _l("The account is of another organization"), "not_allowed": _NOT_ALLOWED, "group": _NOT_ALLOWED,
    "claims": _l("The provider did not send a valid identifier or user name"),
    "groups_unknown": _l("Its groups could not be read"), "error": _BAD_ANSWER,
    "not_enabled": _l("Signing in from desktop applications is off"),
    "replay": _l("That answer had already been used"), "flow_expired": _l("It took too long to sign in"),
    "other_certificate": _l("Signed with a certificate that is not the one in use"),
    "encrypted_assertion": _l("The answer is encrypted, and that is not supported"),
    "no_metadata": _l("The provider has no valid metadata"), "no_keys": _l("The provider has no signing keys"),
    "unknown_provider": _l("The provider does not exist"), "status": _PROVIDER_REFUSED,
    "userinfo_failed": _l("The data of the person could not be read"), "access_denied": _PROVIDER_REFUSED,
    "invalid_client": _l("The provider does not accept the application or its secret"),
    **dict.fromkeys(("unreachable", "network_error", "unavailable", "http_error"), _NO_ANSWER),
    "invalid_signature": _l("The signature of the provider is not valid"),
    **dict.fromkeys(("invalid_audience", "invalid_destination", "client"), _NOT_OURS),
    **dict.fromkeys(("invalid_state", "invalid_nonce", "invalid_subject"), _OTHER_SIGN_IN),
    "token_not_yet_valid": _LATE_ANSWER,
    **dict.fromkeys(("invalid_issuer", "invalid_response", "invalid_id_token", "invalid_assertion", "missing_id_token",
                     "missing_code", "invalid_token", "version"), _BAD_ANSWER),
    # Archivos, papelera, copias y correo
    "replaced": _l("Replaced by another one"), "interrupted": _l("The server stopped halfway; noted afterwards"),
    "user": _l("Deleted by hand"), "missing": _l("It was no longer there"),
    "no_access": _l("They no longer have that folder"), "no_permission": _l("They no longer have permission"),
    "hidden": _l("The path became hidden"), "link_closed": _l("The link was revoked or expired"),
    "client_changed": _l("The application was changed"),
}

MFA = {"totp": _l("Code of the application"), "passkey": _l("Passkey"), "recovery": _l("Recovery code"),
       "passkey-only": _l("Passkey, without a password"), "yes": _l("Yes, at the provider"),
       "no": _l("No, the provider did not ask for it")}

# clave del detalle -> {código: nombre}
VALUE_LABELS = {
    "reason": REASONS,
    "mfa": MFA,
    "flow": {"sso": _l("Test sign-in"), "desktop": _l("VS Code, with the Windows account"),
             "frontchannel": _l("The provider closed it"), "connect": _l("On connecting an application"),
             "connect-desktop": _l("On connecting VS Code with the Windows account"),
             "import": _l("Imported from the directory"), "offer": _l("Prepared by an administrator"),
             "service": _l("Token of a service account")},
    "stage": {"verify": _l("The code, on signing in"), "passkey": _l("The passkey, on signing in"),
              "enroll": _l("On setting it up"), "manage": _l("On changing it in My profile"),
              "mfa": _l("Two-step verification"), "start": _l("On starting to sign in with Microsoft")},
    "trigger": {"auto": _l("StorageWeb, by itself"), "manual": _l("By hand"), "forced": _l("The policy requires it"),
                "web": _l("Web"), "api": _l("API"), "cli": _l("Command line")},
    "mode": {"view": _l("Opened in the viewer"), "zip": _l("In a ZIP"), "trash": _l("Trash"),
             "forever": _l("For good"), "upload": _l("Upload"), "download": _l("Download"),
             "list": _l("From the list of favorites"), "shortcut": _l("Shortcut to the copy that stays")},
    "action": {"move": _l("Move"), "copy": _l("Copy"), "edit": _l("Edit"), "delete": _l("Delete"),
               "rename": _l("Rename"), "restore": _l("Restore"), "share": _l("Share"), "view": _l("View"),
               "inline": _l("View"), "thumbnail": _l("Thumbnail"), "favorite_toggle": _l("Add to favorites"),
               "content": _l("Read or save its content"), "files": _l("Rename, move or delete"),
               **dict.fromkeys(("download", "public_download", "trash_content", "GET", "HEAD"), _l("Download")),
               **dict.fromkeys(("zip_folder", "zip_selection", "public_zip"), _l("Download as ZIP")),
               "PUT": _l("Save"), "MOVE": _l("Move"), "COPY": _l("Copy"), "DELETE": _l("Delete"), "LOCK": _l("Lock"),
               "PROPPATCH": _l("Change its properties")},
    "kind": {"all": _l("All"), "app": _l("Authenticator app"), "passkey": _l("Passkey"),
             "ip": _l("IP address"), "account": _l("Account"), "selected": _l("The selected ones"),
             "idle": _l("The inactive ones"), "connection": _l("Only the connection"), "ban": _l("Blocked addresses"),
             "allow": _l("Allowed addresses"), "register": _l("Register the application"),
             "repair": _l("Repair the application"), "rotate": _l("Renew the secret or the certificate"),
             "grant_groups": _l("Allow reading groups"), "groups": _l("Allow reading groups"),
             "connect": _l("Connect the account that sends"), "location": _l("Location"), "ldap": "LDAP",
             "smtp": "SMTP", "oidc": "OpenID Connect", "m365": "Microsoft 365"},
    "source": {"auto": _l("Scheduled download"), "download": _l("Downloaded by hand"), "upload": _l("Uploaded file")},
    "method": {"passkey": _l("Passkey")},
    "result": {"ok": _l("Right"), "failed": _l("Failed")},
    "home": {"moved": _l("Renamed too"), "kept": _l("It keeps the one it had")},
    "details": {"off": _l("Closed")},
    "channels": {"none": _l("No channel")},
    **dict.fromkeys(("email", "telegram"), {"none": _l("No notifications")}),
    "fields": {"secret": _l("The secret"), "details": _l("Name, description and date"), "label": _l("Name"),
               "description": _l("Description"), "display_name": _l("Full name"), "email": _l("Email"),
               "locale": _l("Language"), "theme": _l("Theme"), "role": _l("Role"), "enabled": _l("Enabled"),
               "groups": _l("Groups")},
    "section": {"saml": _l("SAML 2.0")},
    "fragment": {"rows": _l("The next rows")},
    "until": NEVER,
    **dict.fromkeys(("draft", "enabled", "read_only", "password", "locked", "delegated", "size_complete"), _YES_NO),
}

# En una acción, lo que una clave dice de otra manera que en las demás: acción -> {clave: {código: nombre}}
BY_ACTION = {
    "user_imported": {"kind": {"created": _l("New account"), "linked": _l("Linked to the account it had")}},
    "mail_app_unregistered": {"kind": {"app": _l("The one that sends as the application")}},
    "api_token_expiry_changed": {"from": NEVER, "to": NEVER},
    "upload_failed": {"reason": {"client": _l("The browser gave it up")}},
    "delete": {"mode": {"trash": _l("To the trash")}},
    "download": {"mode": {"trash": _l("From the trash")}},
    "mkdir": {"mode": {"upload": _l("On uploading a folder")}},
    "link_created": {"mode": {"download": _l("View and download"), "upload": _l("Upload only (drop box)")}},
}

# Las claves que llevan varias cosas separadas por comas: se nombra cada una
LISTS = frozenset({"section", "fields", "permissions", "services", "channels", "email", "telegram", "browse",
                   "widgets"})


def name_value(key: str, value: str, tables: dict[str, dict]) -> str:
    """Cómo se llama ``value`` según ``tables`` (``{clave: {código: nombre}}``), o ``""`` si no tiene nombre. En una
    lista (:data:`LISTS`), cada uno con el suyo y los que no lo tienen, tal cual."""
    names = tables.get(key, {})
    if key in LISTS and "," in value:
        found = [(v, str(names.get(v, ""))) for v in value.split(",")]
        return ", ".join(name or v for v, name in found) if any(name for _v, name in found) else ""
    return str(names.get(value, ""))
