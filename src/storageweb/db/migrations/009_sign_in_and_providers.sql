-- 009: el inicio de sesión (login = el acto, auth = los métodos, mfa = la verificación en dos pasos) y Entra ID
-- (entraid) se llaman igual en lo guardado.

-- Los campos del correo por Microsoft 365: el tenant es un identificador
CREATE TEMP TABLE renamed_fields (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_fields (old, new) VALUES
    ('notifications.email.graph_tenant', 'notifications.email.graph_tenant_id'),
    ('notifications.email.graph_user_tenant', 'notifications.email.graph_user_tenant_id');
UPDATE settings_values SET field = (SELECT new FROM renamed_fields WHERE old = field)
 WHERE field IN (SELECT old FROM renamed_fields);

-- Los campos de cada proveedor: cada lista es un solo valor. json() quita los espacios, y dentro de un texto las
-- comillas van escapadas (\"): «"clave":» solo puede ser una clave
UPDATE settings_values
   SET value = replace(replace(replace(json(value),
               '"provider":"oauth2"', '"sso_library":"oauth2"'),
               '"provider":"msal"', '"sso_library":"msal"'),
               '"desktop_sign_in":', '"desktop_login":')
 WHERE field = 'auth.oidc.providers' AND json_valid(value);
UPDATE settings_values
   SET value = replace(replace(replace(replace(json(value),
               '"entra_app_id":', '"entraid_client_id":'),
               '"entra_tenant_id":', '"entraid_tenant_id":'),
               '"entra_cert_thumbprint":', '"entraid_cert_thumbprint":'),
               '"desktop_sign_in":', '"desktop_login":')
 WHERE field = 'auth.saml.providers' AND json_valid(value);
UPDATE settings_values
   SET value = replace(replace(json(value),
               '"groups":"memberof"', '"group_mode":"memberof"'),
               '"groups":"search"', '"group_mode":"search"')
 WHERE field = 'auth.ldap.providers' AND json_valid(value);

-- Los avisos del inicio de sesión: a qué canales va cada uno, lo que elige cada persona y los ya enviados
UPDATE settings_values
   SET value = replace(replace(replace(json(value),
               '"account_locked"', '"login_blocked"'),
               '"admin_sign_in"', '"admin_login"'),
               '"new_sign_in"', '"new_login"')
 WHERE field IN ('notifications.events', 'notifications.personal_off') AND json_valid(value);
UPDATE users
   SET notification_choices = replace(replace(replace(json(notification_choices),
               '"account_locked":', '"login_blocked":'),
               '"admin_sign_in":', '"admin_login":'),
               '"new_sign_in":', '"new_login":')
 WHERE json_valid(notification_choices);
UPDATE notifications
   SET event = CASE event WHEN 'account_locked' THEN 'login_blocked' WHEN 'admin_sign_in' THEN 'admin_login'
                          ELSE 'new_login' END
 WHERE event IN ('account_locked', 'admin_sign_in', 'new_sign_in');

-- Lo que se sabe del último inicio de sesión con cada proveedor
UPDATE settings SET value = replace(json(value), '"source":"signin"', '"source":"login"')
 WHERE key LIKE 'state:signin\_scopes:%' ESCAPE '\' AND json_valid(value);
UPDATE settings SET key = 'state:login_' || substr(key, length('state:signin_') + 1)
 WHERE key LIKE 'state:signin\_%' ESCAPE '\';

-- La auditoría. De un proveedor que se da de alta o se quita, el objeto es él; al darlo de alta, el detalle es su
-- plantilla
UPDATE audit_log SET target = substr(detail, 1, instr(detail, ':') - 1), detail = substr(detail, instr(detail, ':') + 1)
 WHERE action IN ('oidc_provider_added', 'saml_provider_added', 'ldap_provider_added')
   AND target IS NULL AND instr(detail, ':') > 0;
UPDATE audit_log SET target = detail, detail = NULL
 WHERE action IN ('oidc_provider_removed', 'saml_provider_removed', 'ldap_provider_removed') AND target IS NULL;
CREATE TEMP TABLE renamed_actions (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_actions (old, new) VALUES
    ('oidc_provider_added', 'provider_created'),
    ('saml_provider_added', 'provider_created'),
    ('ldap_provider_added', 'provider_created'),
    ('oidc_provider_removed', 'provider_deleted'),
    ('saml_provider_removed', 'provider_deleted'),
    ('ldap_provider_removed', 'provider_deleted'),
    ('entra_app_registered', 'entraid_app_registered'),
    ('saml_entra_registered', 'entraid_app_registered'),
    ('saml_entra_cert_renewed', 'entraid_cert_rotated'),
    ('entra_app_register_failed', 'entraid_app_failed'),
    ('entra_app_repaired', 'entraid_app_repaired'),
    ('entra_secret_rotated', 'entraid_secret_rotated'),
    ('entra_groups_granted', 'entraid_groups_granted'),
    ('entra_tested', 'entraid_tested'),
    ('entra_flow_started', 'entraid_flow_started'),
    ('entra_flow_cancelled', 'entraid_flow_cancelled'),
    ('metrics_token_removed', 'metrics_token_revoked'),
    ('mfa_enrol_started', 'mfa_enroll_started'),
    ('signin_diagnostics_cleared', 'login_diagnostics_cleared');
UPDATE audit_log SET action = (SELECT new FROM renamed_actions WHERE old = action)
 WHERE action IN (SELECT old FROM renamed_actions);
UPDATE audit_log SET detail = 'saml-rotate' || substr(detail, length('saml-renew') + 1)
 WHERE action IN ('entraid_flow_started', 'entraid_flow_cancelled', 'entraid_app_failed')
   AND (detail = 'saml-renew' OR detail LIKE 'saml-renew:%');
UPDATE audit_log SET detail = substr(detail, 1, length(detail) - length('signin')) || 'login'
 WHERE action = 'user_enabled' AND detail LIKE '%:signin';
UPDATE audit_log SET detail = 'stage=enroll' || substr(detail, length('stage=enrol') + 1)
 WHERE action = 'mfa_failed' AND (detail = 'stage=enrol' OR detail LIKE 'stage=enrol %');
UPDATE audit_log SET detail = (SELECT new FROM renamed_fields WHERE old = detail)
 WHERE action = 'settings_field_reset' AND detail IN (SELECT old FROM renamed_fields);

DROP TABLE renamed_actions;
DROP TABLE renamed_fields;
