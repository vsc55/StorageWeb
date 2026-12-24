-- 013: los ajustes y la tarea de las contraseñas comunes, con el nombre de lo que son. Lo guardado se pasa al de ahora:
-- los ajustes de la web, las opciones de las ubicaciones, las tareas (su historial, cuándo van y su último resultado) y la
-- auditoría. El fichero de la clave de cifrado (<data_dir>/encryption.key) no está en la base de datos.

-- Los ajustes guardados
CREATE TEMP TABLE renamed_fields (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_fields (old, new) VALUES
    ('audit.syslog_ca', 'audit.syslog_ca_file'),
    ('audit.tls_verify', 'audit.syslog_tls_verify'),
    ('notifications.personal_off', 'notifications.personal_not_offered'),
    ('security.admin_token_networks', 'security.admin_token_allowed_networks'),
    ('security.password_blocklist', 'security.password_reject_words'),
    ('security.password_breach_check', 'security.password_reject_breached'),
    ('security.password_check', 'security.password_reject_common'),
    ('security.password_list_urls', 'security.password_common_urls'),
    ('security.webdav_networks', 'security.webdav_allowed_networks');
UPDATE settings_values SET field = (SELECT new FROM renamed_fields WHERE old = field)
 WHERE field IN (SELECT old FROM renamed_fields);
UPDATE audit_log SET detail = 'fields=' || (SELECT new FROM renamed_fields WHERE 'fields=' || old = detail)
 WHERE action = 'settings_field_reset' AND detail IN (SELECT 'fields=' || old FROM renamed_fields);
DROP TABLE renamed_fields;
-- json() quita los espacios, y dentro de un texto las comillas van escapadas (\"): «"clave":» solo puede ser una clave
UPDATE settings_values SET value = replace(json(value), '"password_list":', '"common_passwords":')
 WHERE field IN ('maintenance.schedule', 'maintenance.schedule_at') AND json_valid(value);
UPDATE settings_values
   SET value = replace(replace(json(value), '"verify_cert":', '"tls_verify":'), '"timeout":', '"timeout_seconds":')
 WHERE field = 'auth.ldap.providers' AND json_valid(value);

-- Las opciones de las ubicaciones
UPDATE location_options SET name = 'tls_verify' WHERE name = 'verify_tls';
UPDATE location_options SET name = 'timeout_seconds' WHERE name = 'timeout';

-- La tarea que descarga la lista de contraseñas comunes: su historial, su último resultado y sus avisos
UPDATE maintenance_runs SET task = 'common_passwords' WHERE task = 'password_list';
UPDATE maintenance_hours SET task = 'common_passwords' WHERE task = 'password_list';
UPDATE settings
   SET value = replace(replace(json(value),
               '"password_list":', '"common_passwords":'),
               '"password_check":', '"password_reject_common":')
 WHERE key = 'state:maintenance' AND json_valid(value);
UPDATE alert_snoozes SET key = 'password_reject_common' WHERE key = 'password_check';

-- La auditoría
UPDATE audit_log SET detail = replace(detail, 'task=password_list', 'task=common_passwords')
 WHERE action IN ('maintenance_ran', 'maintenance_scheduled', 'maintenance_failed')
   AND (detail = 'task=password_list' OR detail LIKE 'task=password\_list %' ESCAPE '\');
UPDATE audit_log SET action = 'common_passwords_updated' WHERE action = 'password_list_updated';
UPDATE audit_log SET action = 'common_passwords_reset' WHERE action = 'password_list_reset';
UPDATE audit_log SET action = 'encryption_key_rotated' WHERE action = 'secrets_key_rotated';
