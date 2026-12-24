-- 006: los sí/no, las cantidades, lo que se guarda y por dónde llega algo se llaman igual en todas las tablas.
--
-- is_secret y trash_enabled son sí/no; count y <algo>_items o <algo>_runs, cantidades; kind, el tipo de algo; access_method,
-- cómo entró una lectura de /metrics; duration_seconds, lo que tardó; access_level, lectura o escritura; wait, las versiones
-- que aún esperan (como en la página); y las vías (por dónde se hace algo) son web, webdav, vscode, api y links en todas partes.

ALTER TABLE settings_values RENAME COLUMN secret TO is_secret;
ALTER TABLE location_options RENAME COLUMN secret TO is_secret;
ALTER TABLE shares RENAME COLUMN trash TO trash_enabled;
ALTER TABLE users RENAME COLUMN quota_mb TO home_quota_mb;
ALTER TABLE maintenance_hours RENAME COLUMN by_hand TO manual_runs;
ALTER TABLE integrity_activity RENAME COLUMN what TO kind;
ALTER TABLE integrity_activity RENAME COLUMN n TO count;
ALTER TABLE metrics_reads RENAME COLUMN way TO access_method;
ALTER TABLE metrics_reads RENAME COLUMN seconds TO duration_seconds;
ALTER TABLE maintenance_runs RENAME COLUMN seconds TO duration_seconds;
ALTER TABLE maintenance_hours RENAME COLUMN seconds TO duration_seconds;
ALTER TABLE advisory_checks RENAME COLUMN waiting TO wait;
ALTER TABLE share_access RENAME COLUMN level TO access_level;

-- trash_places: cuántos están sin terminar de medir. Sus disparadores se rehacen: con el nombre nuevo en lo que insertan
DROP TRIGGER trash_places_insert;
DROP TRIGGER trash_places_delete;
DROP TRIGGER trash_places_update;
ALTER TABLE trash_places RENAME COLUMN partial TO partial_items;

CREATE TRIGGER trash_places_insert AFTER INSERT ON trash WHEN NEW.state = 'trash'
BEGIN
    INSERT INTO trash_places (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
        VALUES (NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0)
        ON CONFLICT (location_uid, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
            partial_items = partial_items + excluded.partial_items, root_key = excluded.root_key,
            owner_id = excluded.owner_id, owner = excluded.owner;
END;

CREATE TRIGGER trash_places_delete AFTER DELETE ON trash WHEN OLD.state = 'trash'
BEGIN
    UPDATE trash_places SET items = items - 1, size = size - OLD.size,
            partial_items = partial_items - (OLD.size_complete = 0)
        WHERE location_uid = OLD.location_uid AND base = OLD.base;
    DELETE FROM trash_places WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
END;

CREATE TRIGGER trash_places_update AFTER UPDATE OF state, size, size_complete ON trash
BEGIN
    UPDATE trash_places SET items = items - 1, size = size - OLD.size,
            partial_items = partial_items - (OLD.size_complete = 0)
        WHERE OLD.state = 'trash' AND location_uid = OLD.location_uid AND base = OLD.base;
    INSERT INTO trash_places (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
        SELECT NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0
        WHERE NEW.state = 'trash'
        ON CONFLICT (location_uid, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
            partial_items = partial_items + excluded.partial_items;
    DELETE FROM trash_places WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
END;

-- search_folders: que una carpeta conocida esté por volver a listar es una marca aparte (antes, listed_at = '0', que no es
-- una fecha). listed_at NULL sin la marca = nunca listada
ALTER TABLE search_folders ADD COLUMN dirty INTEGER NOT NULL DEFAULT 0;
UPDATE search_folders SET dirty = 1, listed_at = NULL WHERE listed_at = '0';
CREATE INDEX idx_search_folders_dirty ON search_folders (place) WHERE dirty = 1;

-- Los ajustes guardados desde la web que cambian de nombre: …_enabled, …_keep_days, …_max_…
WITH renamed (old, new) AS (VALUES
    ('storage.search_seconds', 'storage.search_max_seconds'),
    ('storage.search_history_max', 'storage.search_max_history'),
    ('security.api_tokens_per_user', 'security.api_token_max_per_user'),
    ('security.max_login_failures', 'security.ip_max_failures'),
    ('security.account_lockout_failures', 'security.account_max_failures'),
    ('maintenance.explorer_sizes', 'maintenance.location_max_sizes'),
    ('maintenance.history_runs', 'maintenance.max_history_runs'),
    ('maintenance.audit_retention_days', 'maintenance.audit_keep_days'),
    ('sharing.keep_days', 'sharing.links_keep_days'),
    ('sharing.history_days', 'sharing.history_keep_days'),
    ('advisories.history_days', 'advisories.history_keep_days'),
    ('notifications.history_days', 'notifications.history_keep_days'),
    ('integrity.closed_days', 'integrity.closed_keep_days'),
    ('integrity.activity_days', 'integrity.activity_keep_days'),
    ('metrics.reads_days', 'metrics.reads_keep_days'),
    ('storage.recent_days', 'storage.recent_keep_days'),
    ('maintenance.summary_days', 'maintenance.summary_keep_days'),
    ('maintenance.db_size_days', 'maintenance.db_size_keep_days'),
    ('maintenance.space_history_days', 'maintenance.space_history_keep_days'),
    ('storage.search_moves_days', 'storage.search_moves_keep_days'),
    ('storage.search_gone_hours', 'storage.search_gone_keep_hours'),
    ('storage.upload_stale_hours', 'storage.upload_keep_unused_hours'),
    ('preview.thumbnail_unused_days', 'preview.thumbnail_keep_unused_days'),
    ('maintenance.backup_keep', 'maintenance.backup_keep_count'),
    ('maintenance.offsite_keep', 'maintenance.offsite_keep_count'),
    ('sharing.links', 'sharing.links_enabled'),
    ('sharing.upload_links', 'sharing.upload_links_enabled'),
    ('security.api_tokens', 'security.api_tokens_enabled'),
    ('security.webdav', 'security.webdav_enabled'),
    ('security.admin_tokens', 'security.admin_tokens_enabled'),
    ('security.app_connect', 'security.app_connect_enabled'),
    ('security.webdav_passwords', 'security.webdav_passwords_enabled'),
    ('security.passkeys', 'security.passkeys_enabled'),
    ('security.passkey_login', 'security.passkey_login_enabled'),
    ('security.api_explorer', 'security.api_explorer_enabled'),
    ('trash.home', 'trash.home_enabled'),
    ('notifications.email.admins', 'notifications.email.to_admins'),
    ('notifications.personal', 'notifications.personal_enabled'),
    ('notifications.telegram.personal', 'notifications.telegram.personal_enabled'),
    ('audit.own_activity', 'audit.own_activity_enabled'),
    ('integrity.block', 'integrity.block_enabled'),
    ('integrity.verify', 'integrity.verify_enabled'),
    ('integrity.watch_outside', 'integrity.watch_outside_enabled'),
    ('integrity.mass_alert', 'integrity.mass_alert_enabled'))
UPDATE settings_values SET field = (SELECT new FROM renamed WHERE old = field) WHERE field IN (SELECT old FROM renamed);

-- Las vías: los servicios de un bloqueo y los cerrados, los contadores de intentos y, en la auditoría, por dónde se hizo
-- cada cosa (al final del detalle y antes del token: «… via=webdav token=<nombre>»; lo de la web, sin nada)
UPDATE ip_rules SET services = trim(replace(',' || services || ',', ',dav,', ',webdav,'), ',')
 WHERE ',' || services || ',' LIKE '%,dav,%';
UPDATE settings SET value = (
    SELECT json_group_object(CASE s.key WHEN 'dav' THEN 'webdav' ELSE s.key END, json(s.value))
      FROM json_each(settings.value) AS s)
 WHERE key = 'state:service_closures' AND json_valid(value) AND json_type(value) = 'object';
UPDATE login_failures SET key = 'web' || key WHERE key LIKE 'dav:%';
UPDATE login_failures SET key = 'links' || substr(key, 5) WHERE key LIKE 'link:%';
UPDATE audit_log SET target = 'webdav' WHERE action IN ('service_closed', 'service_opened') AND target = 'dav';
UPDATE audit_log SET detail = 'web' || detail WHERE action = 'service_closed' AND (detail = 'dav' OR detail LIKE 'dav %');
UPDATE audit_log SET detail = CASE substr(detail, 1, instr(detail, ':') - 1)
        WHEN 'web' THEN substr(detail, 5) || ' via=web' WHEN 'webdav' THEN substr(detail, 8) || ' via=webdav'
        WHEN 'api' THEN substr(detail, 5) || ' via=api' ELSE substr(detail, 6) || ' via=links' END
 WHERE action = 'integrity_refused' AND substr(detail, 1, instr(detail, ':') - 1) IN ('web', 'webdav', 'api', 'link');
-- Lo de WebDAV («webdav», «webdav:<qué>», «webdav <qué>»), con o sin la marca de la extensión y el token
WITH parts AS (
    SELECT id, detail, instr(detail || ' token=', ' token=') AS cut FROM audit_log
     WHERE (detail = 'webdav' OR detail LIKE 'webdav:%' OR detail LIKE 'webdav %')
       AND action IN ('upload', 'download', 'mkdir', 'delete', 'rename', 'move', 'copy', 'quota_exceeded', 'login_failed')),
     heads AS (
    SELECT id, trim(substr(replace(substr(detail, 1, cut - 1), ' app=vscode', ''), 8)) AS head, substr(detail, cut) AS token,
           detail LIKE '% app=vscode token=%' OR detail LIKE '% token=Visual Studio Code%' AS extension FROM parts)
UPDATE audit_log SET detail = trim(heads.head || CASE WHEN extension THEN ' via=vscode' ELSE ' via=webdav' END) || token
  FROM heads WHERE heads.id = audit_log.id;
-- Lo de la API («api», «api:<qué>», «api <qué>», «<qué> api»)
WITH parts AS (
    SELECT id, detail, instr(detail || ' token=', ' token=') AS cut FROM audit_log
     WHERE action IN ('upload', 'download', 'mkdir', 'delete', 'rename', 'folder_listed', 'quota_exceeded', 'search', 'link_revoked',
                      'settings_updated')
       AND (detail = 'api' OR detail LIKE 'api:%' OR detail LIKE 'api %' OR detail LIKE '% api' OR detail LIKE '% api token=%'
            OR detail LIKE '% api app=vscode token=%')),
     heads AS (
    SELECT id, replace(substr(detail, 1, cut - 1), ' app=vscode', '') AS head, substr(detail, cut) AS token,
           detail LIKE '%app=vscode token=%' OR detail LIKE '% token=Visual Studio Code%' AS extension FROM parts)
UPDATE audit_log SET detail = trim(CASE WHEN head = 'api' THEN '' WHEN head LIKE 'api:%' OR head LIKE 'api %' THEN trim(substr(head, 5))
        ELSE substr(head, 1, length(head) - 4) END || CASE WHEN extension THEN ' via=vscode' ELSE ' via=api' END) || token
  FROM heads WHERE heads.id = audit_log.id;
-- Lo demás hecho con un token, que no decía por dónde
UPDATE audit_log SET detail = CASE
        WHEN detail LIKE 'app=vscode token=%' OR detail LIKE '% app=vscode token=%' THEN replace(detail, 'app=vscode token=', 'via=vscode token=')
        WHEN detail LIKE 'token=%' THEN CASE WHEN detail LIKE 'token=Visual Studio Code%' THEN 'via=vscode ' ELSE 'via=api ' END || detail
        ELSE substr(detail, 1, instr(detail, ' token=')) || CASE WHEN detail LIKE '% token=Visual Studio Code%' THEN 'via=vscode'
             ELSE 'via=api' END || substr(detail, instr(detail, ' token=')) END
 WHERE (detail LIKE 'token=%' OR detail LIKE '% token=%') AND detail NOT LIKE '%via=%token=%';

-- Lo guardado en JSON: el historial de Buscar de cada persona y lo que apunta el mantenimiento
UPDATE users SET ui = json_set(ui, '$.search_history', (
    SELECT json_group_array(json(json_remove(json_set(h.value, '$.count', json_extract(h.value, '$.n'),
                                                      '$.has_more', json(CASE json_type(h.value, '$.more') WHEN 'true' THEN 'true' ELSE 'false' END)),
                                             '$.n', '$.more')))
      FROM json_each(users.ui, '$.search_history') AS h))
 WHERE json_valid(ui) AND json_type(ui, '$.search_history') = 'array';
UPDATE settings SET value = replace(replace(json(value), '"complete":', '"size_complete":'), '"vuln_packages":', '"vulnerable_count":')
 WHERE key = 'maintenance_state' AND json_valid(value);
UPDATE settings SET value = json_set(value, '$.advisories', json(replace(replace(json_extract(value, '$.advisories'),
        '"published":', '"severity_published":'), '"checked":', '"checked_count":')))
 WHERE key = 'maintenance_state' AND json_valid(value) AND json_type(value, '$.advisories') = 'object';
UPDATE settings SET value = json_remove(json_set(value, '$.db_integrity.duration_seconds', json_extract(value, '$.db_integrity.seconds')),
                                        '$.db_integrity.seconds')
 WHERE key = 'maintenance_state' AND json_valid(value) AND json_type(value, '$.db_integrity.seconds') IS NOT NULL;
-- Los avisos ya enviados y los que esperan salir: su gravedad es el tono (bad, warn, info), no un nivel
UPDATE settings SET value = json_set(value, '$.notify_alerts_seen', json(replace(replace(
        json_extract(value, '$.notify_alerts_seen'), '"level":"danger"', '"tone":"bad"'), '"level":"', '"tone":"')))
 WHERE key = 'maintenance_state' AND json_valid(value) AND json_type(value, '$.notify_alerts_seen') = 'object';
UPDATE notifications SET payload = replace(replace(json(payload), '"level":"danger"', '"tone":"bad"'), '"level":"', '"tone":"')
 WHERE event IN ('alert', 'alert_resolved') AND json_valid(payload);
