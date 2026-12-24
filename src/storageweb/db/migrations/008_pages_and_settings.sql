-- 008: cada página tiene una clave, y sus ajustes, su sección (search, quotas, uploads, tables; storage se queda con
-- las carpetas).

-- Lo que cada persona elige de sus avisos personales (aviso por aviso y canal por canal)
ALTER TABLE users RENAME COLUMN notify TO notification_choices;

-- Los ajustes guardados desde la web
CREATE TEMP TABLE renamed_fields (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_fields (old, new) VALUES
    ('storage.search_max_results', 'search.max_results'),
    ('storage.search_max_seconds', 'search.max_seconds'),
    ('storage.search_max_folders', 'search.max_folders'),
    ('storage.search_engine', 'search.engine'),
    ('storage.search_index_content', 'search.index_content'),
    ('storage.search_hashes', 'search.hashes'),
    ('storage.search_service_hashes', 'search.service_hashes'),
    ('storage.search_hash_min_mb', 'search.hash_min_mb'),
    ('storage.search_content', 'search.content'),
    ('storage.search_content_max_mb', 'search.content_max_mb'),
    ('storage.search_moves_keep_days', 'search.moves_keep_days'),
    ('storage.search_gone_keep_hours', 'search.gone_keep_hours'),
    ('storage.search_max_history', 'search.max_history'),
    ('storage.home_quota_mb', 'quotas.home_quota_mb'),
    ('storage.quota_enforce', 'quotas.enforce'),
    ('storage.quota_warn_percent', 'quotas.warn_percent'),
    ('storage.max_file_size_mb', 'uploads.max_file_size_mb'),
    ('storage.upload_keep_unused_hours', 'uploads.keep_unused_hours'),
    ('storage.page_size', 'tables.folder_page_size'),
    ('storage.listing_mode', 'tables.listing_mode'),
    ('storage.browse_columns', 'tables.browse_columns'),
    ('storage.browse_widths', 'tables.browse_widths'),
    ('storage.browse_details', 'tables.browse_details'),
    ('advisories.min_days', 'vulnerabilities.min_days'),
    ('advisories.history_keep_days', 'vulnerabilities.history_keep_days');
UPDATE settings_values SET field = (SELECT new FROM renamed_fields WHERE old = field)
 WHERE field IN (SELECT old FROM renamed_fields);

-- La tarea que comprueba las vulnerabilidades: su programación, su historial, lo último que hizo y sus avisos
UPDATE settings_values SET value = replace(json(value), '"dependency_check":', '"vulnerability_check":')
 WHERE field IN ('maintenance.schedule', 'maintenance.schedule_at') AND json_valid(value);
UPDATE settings SET value = replace(value, 'dependency_check', 'vulnerability_check') WHERE key = 'maintenance_state';
UPDATE maintenance_runs SET task = 'vulnerability_check' WHERE task = 'dependency_check';
UPDATE maintenance_hours SET task = 'vulnerability_check' WHERE task = 'dependency_check';
UPDATE alert_snoozes SET key = replace(key, 'dependency_check', 'vulnerability_check')
 WHERE key LIKE '%dependency_check%';
UPDATE notifications SET payload = replace(payload, 'dependency_check', 'vulnerability_check'),
       dedupe_key = replace(dedupe_key, 'dependency_check', 'vulnerability_check')
 WHERE payload LIKE '%dependency_check%' OR dedupe_key LIKE '%dependency_check%';

-- La clave de las páginas: en los avisos (a cuál lleva cada uno) y en la auditoría (qué página de ajustes se guardó)
CREATE TEMP TABLE renamed_pages (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_pages (old, new) VALUES
    ('storage', 'homes'), ('security', 'blocking'), ('clients', 'apps'), ('permissions', 'roles'),
    ('folders', 'shares'), ('system', 'about');
UPDATE notifications SET payload = json_set(payload, '$.page',
           (SELECT new FROM renamed_pages WHERE old = json_extract(payload, '$.page')))
 WHERE json_valid(payload) AND json_extract(payload, '$.page') IN (SELECT old FROM renamed_pages);
UPDATE audit_log SET detail = (SELECT new FROM renamed_pages WHERE old = detail)
 WHERE action = 'settings_updated' AND detail IN (SELECT old FROM renamed_pages);
UPDATE audit_log SET detail = (SELECT new FROM renamed_fields WHERE old = detail)
 WHERE action = 'settings_field_reset' AND detail IN (SELECT old FROM renamed_fields);
UPDATE audit_log SET action = 'vulnerabilities_checked' WHERE action = 'dependencies_checked';
UPDATE audit_log SET detail = 'task=vulnerability_check' || substr(detail, length('task=dependency_check') + 1)
 WHERE action IN ('maintenance_scheduled', 'maintenance_run', 'maintenance_failed')
   AND (detail = 'task=dependency_check' OR detail LIKE 'task=dependency_check %');

DROP TABLE renamed_fields;
DROP TABLE renamed_pages;
