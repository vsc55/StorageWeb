-- 011: la papelera, el buscador, las ubicaciones, las tareas y los avisos: cada cosa, con un solo nombre en las tablas, en
-- los ajustes guardados y en el estado interno.

-- La papelera: dónde está lo borrado dentro de .sw-trash (stored_rel, junto a rel = dónde estaba), el nombre para buscar
-- (name_fold) y lo que ocupa la papelera de cada carpeta (trash_usage: «place» es el almacenamiento del índice)
ALTER TABLE trash RENAME COLUMN folder TO stored_rel;
ALTER TABLE trash RENAME COLUMN fold TO name_fold;
DROP TRIGGER trash_places_insert;
DROP TRIGGER trash_places_update;
DROP TRIGGER trash_places_delete;
ALTER TABLE trash_places RENAME TO trash_usage;
CREATE TRIGGER trash_usage_insert AFTER INSERT ON trash WHEN NEW.state = 'trash' BEGIN
    INSERT INTO trash_usage (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
    VALUES (NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0)
    ON CONFLICT (location_uid, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
        partial_items = partial_items + excluded.partial_items, root_key = excluded.root_key,
        owner_id = excluded.owner_id, owner = excluded.owner;
END;
CREATE TRIGGER trash_usage_delete AFTER DELETE ON trash WHEN OLD.state = 'trash' BEGIN
    UPDATE trash_usage SET items = items - 1, size = size - OLD.size,
        partial_items = partial_items - (OLD.size_complete = 0)
     WHERE location_uid = OLD.location_uid AND base = OLD.base;
    DELETE FROM trash_usage WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
END;
CREATE TRIGGER trash_usage_update AFTER UPDATE OF state, size, size_complete ON trash BEGIN
    UPDATE trash_usage SET items = items - 1, size = size - OLD.size,
        partial_items = partial_items - (OLD.size_complete = 0)
     WHERE OLD.state = 'trash' AND location_uid = OLD.location_uid AND base = OLD.base;
    INSERT INTO trash_usage (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
    SELECT NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0
     WHERE NEW.state = 'trash'
    ON CONFLICT (location_uid, base) DO UPDATE SET items = items + 1, size = size + excluded.size,
        partial_items = partial_items + excluded.partial_items;
    DELETE FROM trash_usage WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
END;
ALTER TABLE recent RENAME COLUMN fold TO rel_fold;

-- El buscador de archivos es «finder» (search es la búsqueda de la administración, Ctrl+K). La tabla FTS5 lleva consigo las
-- suyas; head_hash = el SHA-256 de los primeros 64 KB, no los bytes
ALTER TABLE search_files RENAME COLUMN fold TO name_fold;
ALTER TABLE search_files RENAME COLUMN head TO head_hash;
DROP INDEX idx_search_folders_listed;
DROP INDEX idx_search_folders_dirty;
DROP INDEX idx_search_files_parent;
DROP INDEX idx_search_files_text;
DROP INDEX idx_search_files_hash;
DROP INDEX idx_search_files_size;
DROP INDEX idx_search_files_gone;
DROP INDEX idx_search_files_verified;
DROP INDEX idx_search_files_storage_id;
DROP INDEX idx_search_moves_to;
DROP INDEX idx_search_moves_at;
ALTER TABLE search_folders RENAME TO finder_folders;
ALTER TABLE search_files RENAME TO finder_files;
ALTER TABLE search_moves RENAME TO finder_moves;
ALTER TABLE search_text RENAME TO finder_text;
CREATE INDEX idx_finder_folders_listed ON finder_folders (listed_at, place);
CREATE INDEX idx_finder_folders_dirty ON finder_folders (place) WHERE dirty = 1;
CREATE INDEX idx_finder_files_parent ON finder_files (place, parent);
CREATE INDEX idx_finder_files_text ON finder_files (text_state, place);
CREATE INDEX idx_finder_files_hash ON finder_files (hash_kind, hash) WHERE hash != '';
CREATE INDEX idx_finder_files_size ON finder_files (size) WHERE is_dir = 0;
CREATE INDEX idx_finder_files_gone ON finder_files (gone_at) WHERE gone_at IS NOT NULL;
CREATE INDEX idx_finder_files_verified ON finder_files (verified_at) WHERE hash_kind = 'sha256';
CREATE INDEX idx_finder_files_storage_id ON finder_files (place, storage_id) WHERE storage_id != '';
CREATE INDEX idx_finder_moves_to ON finder_moves (place, new_rel);
CREATE INDEX idx_finder_moves_at ON finder_moves (at);

-- Integridad: un caso resuelto está cerrado, y por qué: lo aceptó alguien o el archivo ya no estaba
ALTER TABLE integrity_events ADD COLUMN closed_reason TEXT;
UPDATE integrity_events
   SET state = 'closed',
       closed_reason = CASE WHEN detail = 'gone' THEN 'gone' ELSE 'accepted' END,
       detail = CASE WHEN detail = 'gone' THEN '' ELSE detail END
 WHERE state = 'accepted';

-- Las personas
ALTER TABLE users RENAME COLUMN ui TO ui_prefs;
ALTER TABLE users RENAME COLUMN telegram_chat TO telegram_chat_id;

-- Los permisos se llaman con un verbo: ver la papelera y descargar lo que está en cuarentena
UPDATE roles SET permissions = trim(replace(replace(',' || permissions || ',',
           ',trash,', ',view_trash,'), ',quarantine,', ',download_quarantined,'), ',')
 WHERE ',' || permissions || ',' LIKE '%,trash,%' OR ',' || permissions || ',' LIKE '%,quarantine,%';

-- Los ajustes guardados
CREATE TEMP TABLE renamed_fields (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_fields (old, new) VALUES
    ('permissions.user.trash', 'permissions.user.view_trash'),
    ('permissions.user.quarantine', 'permissions.user.download_quarantined'),
    ('storage.hidden', 'storage.hidden_patterns'),
    ('storage.show_hidden', 'storage.show_dotfiles'),
    ('trash.replaced_folders', 'trash.keep_replaced_folders');
UPDATE settings_values SET field = (SELECT new FROM renamed_fields WHERE old = field)
 WHERE field IN (SELECT old FROM renamed_fields);
UPDATE audit_log SET detail = (SELECT new FROM renamed_fields WHERE old = detail)
 WHERE action = 'settings_field_reset' AND detail IN (SELECT old FROM renamed_fields);
UPDATE audit_log SET detail = 'finder.' || substr(detail, length('search.') + 1)
 WHERE action = 'settings_field_reset' AND detail LIKE 'search.%';
UPDATE audit_log SET detail = 'finder' WHERE action IN ('settings_updated', 'settings_reset') AND detail = 'search';
UPDATE notifications SET payload = json_set(payload, '$.page', 'finder')
 WHERE json_valid(payload) AND json_extract(payload, '$.page') = 'search';
DROP TABLE renamed_fields;
UPDATE settings_values SET field = 'finder.' || substr(field, length('search.') + 1) WHERE field LIKE 'search.%';
-- json() quita los espacios, y dentro de un texto las comillas van escapadas (\"): «"clave":» solo puede ser una clave
UPDATE settings_values
   SET value = replace(replace(json(value),
               '"search_index":', '"finder_index":'),
               '"monitoring":', '"monitoring_measure":')
 WHERE field IN ('maintenance.schedule', 'maintenance.schedule_at') AND json_valid(value);
UPDATE settings_values SET value = replace(json(value), '"integrity_mass":', '"integrity_mass_changed":')
 WHERE field = 'notifications.events' AND json_valid(value);
UPDATE settings_values SET value = replace(json(value), '"security":"ldaps"', '"security":"tls"')
 WHERE field = 'auth.ldap.providers' AND json_valid(value);
UPDATE settings_values SET value = replace(json(value), '"kind":"azure"', '"kind":"storage_key"')
 WHERE field = 'security.credentials' AND json_valid(value);

-- Las opciones de las ubicaciones: cómo se busca en ella, y el servidor igual en todos los tipos
UPDATE location_options SET name = 'search_mode' WHERE name = 'search';
UPDATE location_options SET name = 'host'
 WHERE name = 'server' AND (profile, location_uid) IN (SELECT profile, uid FROM locations WHERE type = 'smb');
UPDATE location_options SET name = 'endpoint_url'
 WHERE name = 'endpoint' AND (profile, location_uid) IN (SELECT profile, uid FROM locations WHERE type = 'azure');

-- El estado interno: todo como «state:<qué>», y dentro del de las tareas, <tema>_<qué> (las claves de los avisos ya
-- notificados van también ahí)
DELETE FROM settings WHERE key IN ('state:maintenance', 'state:m365_account', 'service_closures');
UPDATE settings SET key = 'state:maintenance' WHERE key = 'maintenance_state';
UPDATE settings SET key = 'state:m365_account' WHERE key = 'notify_m365_account';
UPDATE settings SET value = json_set(json_remove(value, '$.offsite'), '$.backup_offsite', json_quote(json_extract(value, '$.offsite')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.offsite') IS NOT NULL;
UPDATE settings SET value = json_set(json_remove(value, '$.advisories'), '$.advisories_result', json_quote(json_extract(value, '$.advisories')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.advisories') IS NOT NULL;
UPDATE settings SET value = json_set(json_remove(value, '$.trash_check_state'), '$.trash_check_cursor', json_quote(json_extract(value, '$.trash_check_state')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.trash_check_state') IS NOT NULL;
UPDATE settings SET value = json_set(json_remove(value, '$.trash_measure_state'), '$.trash_measure_cursor', json_quote(json_extract(value, '$.trash_measure_state')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.trash_measure_state') IS NOT NULL;
UPDATE settings SET value = json_set(json_remove(value, '$.search_index'), '$.finder_index', json_quote(json_extract(value, '$.search_index')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.search_index') IS NOT NULL;
UPDATE settings SET value = json_set(json_remove(value, '$.monitoring'), '$.monitoring_measure', json_quote(json_extract(value, '$.monitoring')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.monitoring') IS NOT NULL;
UPDATE settings SET value = json_set(json_remove(value, '$.task_results.search_index'), '$.task_results.finder_index', json_quote(json_extract(value, '$.task_results.search_index')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.task_results.search_index') IS NOT NULL;
UPDATE settings SET value = json_set(json_remove(value, '$.task_results.monitoring'), '$.task_results.monitoring_measure', json_quote(json_extract(value, '$.task_results.monitoring')))
 WHERE key = 'state:maintenance' AND json_valid(value) AND json_type(value, '$.task_results.monitoring') IS NOT NULL;
UPDATE settings
   SET value = replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(replace(json(value),
               '"offsite_failed":', '"backup_offsite_failed":'),
               '"search_index_off":', '"finder_index_off":'),
               '"search_index_failed":', '"finder_index_failed":'),
               '"search_index_stale":', '"finder_index_stale":'),
               '"integrity_mass":', '"integrity_mass_changed":'),
               '"notify_email":', '"notify_failing:email":'),
               '"notify_teams":', '"notify_failing:teams":'),
               '"notify_telegram":', '"notify_failing:telegram":'),
               '"notify_webhook":', '"notify_failing:webhook":'),
               '"credential_late_', '"credential_late:'),
               '"credential_due_', '"credential_due:'),
               '"credential_failing_', '"credential_failing:'),
               '"location_failing_', '"location_failing:'),
               '"location_mode_', '"location_mode:'),
               '"location_space_', '"location_space:'),
               '"service_closed_', '"service_closed:'),
               '"auth_unavailable_', '"auth_unavailable:'),
               '"auth_state_', '"auth_state:')
 WHERE key = 'state:maintenance' AND json_valid(value);

-- Las tareas, en su historial
CREATE TEMP TABLE renamed_tasks (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_tasks (old, new) VALUES
    ('search_index', 'finder_index'),
    ('monitoring', 'monitoring_measure');
UPDATE maintenance_runs SET task = (SELECT new FROM renamed_tasks WHERE old = task)
 WHERE task IN (SELECT old FROM renamed_tasks);
UPDATE maintenance_hours SET task = (SELECT new FROM renamed_tasks WHERE old = task)
 WHERE task IN (SELECT old FROM renamed_tasks);

-- La auditoría: las acciones, y la tarea de las que empiezan su detalle por ella («task=<nombre> …»)
CREATE TEMP TABLE renamed_actions (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_actions (old, new) VALUES
    ('integrity_mass_change', 'integrity_mass_changed'),
    ('search_index_cleared', 'finder_index_cleared'),
    ('alert_unsnoozed', 'alert_woken');
UPDATE audit_log SET action = (SELECT new FROM renamed_actions WHERE old = action)
 WHERE action IN (SELECT old FROM renamed_actions);
UPDATE audit_log
   SET detail = (SELECT 'task=' || new || substr(detail, length('task=' || old) + 1) FROM renamed_tasks
                  WHERE detail = 'task=' || old OR detail LIKE 'task=' || replace(old, '_', '\_') || ' %' ESCAPE '\')
 WHERE action LIKE 'maintenance\_%' ESCAPE '\'
   AND EXISTS (SELECT 1 FROM renamed_tasks
                WHERE detail = 'task=' || old OR detail LIKE 'task=' || replace(old, '_', '\_') || ' %' ESCAPE '\');

-- Las notificaciones de esos sucesos, y los avisos: su clave es <entidad>_<estado>, con «:» antes de cuál
UPDATE notifications SET event = 'integrity_mass_changed' WHERE event = 'integrity_mass';
UPDATE notifications SET payload = json_set(payload, '$.event.action',
           (SELECT new FROM renamed_actions WHERE old = json_extract(payload, '$.event.action')))
 WHERE json_valid(payload) AND json_extract(payload, '$.event.action') IN (SELECT old FROM renamed_actions);
CREATE TEMP TABLE renamed_alerts (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_alerts (old, new) VALUES
    ('offsite_failed', 'backup_offsite_failed'),
    ('search_index_off', 'finder_index_off'),
    ('search_index_failed', 'finder_index_failed'),
    ('search_index_stale', 'finder_index_stale'),
    ('integrity_mass', 'integrity_mass_changed'),
    ('notify_email', 'notify_failing:email'),
    ('notify_teams', 'notify_failing:teams'),
    ('notify_telegram', 'notify_failing:telegram'),
    ('notify_webhook', 'notify_failing:webhook');
UPDATE OR REPLACE alert_snoozes SET key = (SELECT new FROM renamed_alerts WHERE old = key)
 WHERE key IN (SELECT old FROM renamed_alerts);
UPDATE notifications SET dedupe_key = (SELECT new FROM renamed_alerts WHERE old = dedupe_key),
       payload = CASE WHEN json_valid(payload)
                      THEN json_set(payload, '$.key', (SELECT new FROM renamed_alerts WHERE old = dedupe_key))
                      ELSE payload END
 WHERE event IN ('alert', 'alert_resolved') AND dedupe_key IN (SELECT old FROM renamed_alerts);
CREATE TEMP TABLE renamed_prefixes (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_prefixes (old, new) VALUES
    ('credential_late_', 'credential_late:'),
    ('credential_due_', 'credential_due:'),
    ('credential_failing_', 'credential_failing:'),
    ('location_failing_', 'location_failing:'),
    ('location_mode_', 'location_mode:'),
    ('location_space_', 'location_space:'),
    ('service_closed_', 'service_closed:'),
    ('auth_unavailable_', 'auth_unavailable:'),
    ('auth_state_', 'auth_state:');
UPDATE OR REPLACE alert_snoozes
   SET key = (SELECT new || substr(key, length(old) + 1) FROM renamed_prefixes WHERE substr(key, 1, length(old)) = old)
 WHERE EXISTS (SELECT 1 FROM renamed_prefixes WHERE substr(key, 1, length(old)) = old);
UPDATE notifications
   SET dedupe_key = (SELECT new || substr(dedupe_key, length(old) + 1) FROM renamed_prefixes
                      WHERE substr(dedupe_key, 1, length(old)) = old),
       payload = CASE WHEN json_valid(payload)
                      THEN json_set(payload, '$.key', (SELECT new || substr(dedupe_key, length(old) + 1)
                             FROM renamed_prefixes WHERE substr(dedupe_key, 1, length(old)) = old))
                      ELSE payload END
 WHERE event IN ('alert', 'alert_resolved')
   AND EXISTS (SELECT 1 FROM renamed_prefixes WHERE substr(dedupe_key, 1, length(old)) = old);

DROP TABLE renamed_prefixes;
DROP TABLE renamed_alerts;
DROP TABLE renamed_actions;
DROP TABLE renamed_tasks;
