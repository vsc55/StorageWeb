-- 010: los verbos de lo guardado: limpiar lo viejo es siempre cleanup (la tarea) y cleaned (lo que hizo), «purge» es solo
-- de la papelera; conectar una cuenta, connected; y probar una conexión, tested.

-- Las tareas de mantenimiento: su programación, su historial y lo último que hicieron
CREATE TEMP TABLE renamed_tasks (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_tasks (old, new) VALUES
    ('audit_purge', 'audit_cleanup'),
    ('ip_ban_prune', 'ip_ban_cleanup'),
    ('cleanup', 'session_cleanup');
-- json() quita los espacios, y dentro de un texto las comillas van escapadas (\"): «"clave":» solo puede ser una clave
UPDATE settings_values
   SET value = replace(replace(replace(json(value),
               '"audit_purge":', '"audit_cleanup":'),
               '"ip_ban_prune":', '"ip_ban_cleanup":'),
               '"cleanup":', '"session_cleanup":')
 WHERE field IN ('maintenance.schedule', 'maintenance.schedule_at') AND json_valid(value);
UPDATE settings
   SET value = replace(replace(replace(json(value),
               '"audit_purge":', '"audit_cleanup":'),
               '"ip_ban_prune":', '"ip_ban_cleanup":'),
               '"cleanup":', '"session_cleanup":')
 WHERE key = 'maintenance_state' AND json_valid(value);
UPDATE maintenance_runs SET task = (SELECT new FROM renamed_tasks WHERE old = task)
 WHERE task IN (SELECT old FROM renamed_tasks);
UPDATE maintenance_hours SET task = (SELECT new FROM renamed_tasks WHERE old = task)
 WHERE task IN (SELECT old FROM renamed_tasks);

-- La auditoría: las acciones, y la tarea de las que empiezan su detalle por ella («task=<nombre> …»)
CREATE TEMP TABLE renamed_actions (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_actions (old, new) VALUES
    ('audit_purged', 'audit_cleaned'),
    ('links_purged', 'link_cleaned'),
    ('webdav_checked', 'webdav_tested'),
    ('telegram_linked', 'telegram_connected'),
    ('telegram_unlinked', 'telegram_disconnected'),
    ('mail_app_unlinked', 'mail_app_unregistered');
UPDATE audit_log SET action = (SELECT new FROM renamed_actions WHERE old = action)
 WHERE action IN (SELECT old FROM renamed_actions);
UPDATE audit_log
   SET detail = (SELECT 'task=' || new || substr(detail, length('task=' || old) + 1) FROM renamed_tasks
                  WHERE detail = 'task=' || old OR detail LIKE 'task=' || replace(old, '_', '\_') || ' %' ESCAPE '\')
 WHERE action LIKE 'maintenance\_%' ESCAPE '\'
   AND EXISTS (SELECT 1 FROM renamed_tasks
                WHERE detail = 'task=' || old OR detail LIKE 'task=' || replace(old, '_', '\_') || ' %' ESCAPE '\');
-- Los avisos que salieron de la auditoría llevan dentro su acción
UPDATE notifications SET payload = json_set(payload, '$.event.action',
           (SELECT new FROM renamed_actions WHERE old = json_extract(payload, '$.event.action')))
 WHERE json_valid(payload) AND json_extract(payload, '$.event.action') IN (SELECT old FROM renamed_actions);

DROP TABLE renamed_actions;
DROP TABLE renamed_tasks;
