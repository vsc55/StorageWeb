-- 002: los instantes se llaman igual en todas las tablas.
--
-- El momento de un suceso es at; los demás, <qué>_at (last_login_at, next_try_at…); hasta cuándo o desde cuándo dura
-- algo, <qué>_until y <qué>_since. Siempre texto ISO 8601 en UTC. Una excepción, a propósito: login_failures.at son
-- segundos con decimales, porque el freno de los intentos fallidos cuenta esperas de un segundo y el texto no lleva
-- fracciones. mtime es siempre la fecha de un archivo tal como la da el almacenamiento (segundos).
--
-- Las tablas de sucesos (audit_log, ip_offenses, share_link_events, search_moves, advisory_checks, login_failures)
-- llevan at, cuándo pasó, y además created_at, cuándo se guardó la fila, como todas las tablas. updated_at vacío es
-- «nunca cambió»; shares, locations, settings, settings_values, uploads, roles y mfa_factors lo rellenan ya al crear.
--
-- Dos notas al esquema de 001, que no se edita: el explorador de archivos guarda sus columnas en users.ui desde
-- core/browse.py, y integrity_events.kind puede ser también «created» (un archivo que apareció fuera de StorageWeb).

-- --------------------------------------------------------------------------- columnas

ALTER TABLE audit_log RENAME COLUMN ts TO at;
ALTER TABLE ip_offenses RENAME COLUMN ts TO at;
ALTER TABLE recent RENAME COLUMN ts TO last_used_at;
ALTER TABLE users RENAME COLUMN last_login TO last_login_at;
ALTER TABLE sessions RENAME COLUMN last_seen TO last_seen_at;
ALTER TABLE maintenance_runs RENAME COLUMN started TO started_at;
ALTER TABLE maintenance_runs RENAME COLUMN finished TO finished_at;
ALTER TABLE notifications RENAME COLUMN next_try TO next_try_at;
ALTER TABLE alert_snoozes RENAME COLUMN until TO snoozed_until;
ALTER TABLE integrity_events RENAME COLUMN before_at TO before_verified_at;

-- --------------------------------------------------------------------------- índices: los mismos, con el nombre nuevo

DROP INDEX idx_audit_ts;
DROP INDEX idx_audit_user_ts;
DROP INDEX idx_audit_target_ts;
DROP INDEX idx_audit_action_ts;
DROP INDEX idx_audit_user_uid_ts;
DROP INDEX idx_audit_target_uid_ts;
DROP INDEX idx_audit_ts_level_ip;
DROP INDEX idx_recent_user_ts;
DROP INDEX idx_recent_ts;
CREATE INDEX idx_audit_at ON audit_log(at);
-- «Mi actividad» y el filtro por persona: por el nombre y por la cuenta, de quien lo hizo y de sobre quién se hizo
CREATE INDEX idx_audit_user_at ON audit_log(username, at);
CREATE INDEX idx_audit_target_at ON audit_log(target, at);
CREATE INDEX idx_audit_user_uid_at ON audit_log(user_uid, at);
CREATE INDEX idx_audit_target_uid_at ON audit_log(target_uid, at);
CREATE INDEX idx_audit_action_at ON audit_log(action, at);
-- Seguridad → Auditoría → Resumen: las columnas por nivel y «Desde dónde», sin leer la tabla fila a fila
CREATE INDEX idx_audit_at_level_ip ON audit_log(at, level, ip);
-- Recientes: la página de una persona, y lo antiguo que se borra
CREATE INDEX idx_recent_user_last_used ON recent(user_id, last_used_at DESC);
CREATE INDEX idx_recent_last_used ON recent(last_used_at);

-- --------------------------------------------------------------------------- ajustes guardados

-- Cuándo caducan el secreto y el certificado de una aplicación de Entra ID
UPDATE settings_values SET path = 'notifications.email.graph_secret_expires_at'
 WHERE path = 'notifications.email.graph_secret_expires';
UPDATE settings_values SET value = (
    SELECT json_group_array(json(CASE WHEN json_type(p.value, '$.secret_expires') IS NULL THEN p.value
           ELSE json_set(json_remove(p.value, '$.secret_expires'), '$.secret_expires_at',
                         json_extract(p.value, '$.secret_expires')) END))
      FROM json_each(settings_values.value) AS p)
 WHERE path IN ('auth.oidc.providers', 'auth.saml.providers') AND value LIKE '%"secret_expires"%';
UPDATE settings_values SET value = (
    SELECT json_group_array(json(CASE WHEN json_type(p.value, '$.cert_expires') IS NULL THEN p.value
           ELSE json_set(json_remove(p.value, '$.cert_expires'), '$.cert_expires_at',
                         json_extract(p.value, '$.cert_expires')) END))
      FROM json_each(settings_values.value) AS p)
 WHERE path IN ('auth.oidc.providers', 'auth.saml.providers') AND value LIKE '%"cert_expires"%';

-- --------------------------------------------------------------------------- notificaciones: lo que aún está en la cola

UPDATE notifications SET payload = json_set(json_remove(payload, '$.event.ts'), '$.event.at',
                                            json_extract(payload, '$.event.ts'))
 WHERE json_type(payload, '$.event.ts') IS NOT NULL;
UPDATE notifications SET payload = json_set(json_remove(payload, '$.expires'), '$.expires_at',
                                            json_extract(payload, '$.expires'))
 WHERE json_type(payload, '$.expires') IS NOT NULL;
UPDATE notifications SET payload = json_set(json_remove(payload, '$.since'), '$.alert_since',
                                            json_extract(payload, '$.since'))
 WHERE json_type(payload, '$.since') IS NOT NULL;

-- Los avisos del Resumen que ya se notificaron (desde cuándo están y cuándo se envió el último mensaje)
UPDATE settings SET value = json_set(value, '$.notify_alerts_seen', (
    SELECT json_group_object(a.key, json(json_set(json_remove(a.value, '$.since', '$.sent'),
               '$.alert_since', json_extract(a.value, '$.since'), '$.sent_at', json_extract(a.value, '$.sent'))))
      FROM json_each(settings.value, '$.notify_alerts_seen') AS a))
 WHERE key = 'maintenance_state' AND json_type(value, '$.notify_alerts_seen') = 'object';
