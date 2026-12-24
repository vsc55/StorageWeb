-- 007: los bloqueos, y la carpeta compartida frente al enlace para compartir, se llaman igual en todas partes.
--
-- Una cuenta bloqueada un tiempo: blocked_*, como lo que se ve y la API (disabled_reason sigue diciendo por qué está
-- deshabilitada: 'blocked', 'directory'…), y también quién lo hizo con su nombre de entonces. share es la carpeta
-- compartida; link, el enlace para compartir.

ALTER TABLE users RENAME COLUMN disabled_until TO blocked_until;
ALTER TABLE users RENAME COLUMN disabled_note TO blocked_note;
ALTER TABLE users RENAME COLUMN disabled_at TO blocked_at;
ALTER TABLE users RENAME COLUMN disabled_by_id TO blocked_by_id;
ALTER TABLE users ADD COLUMN blocked_by TEXT;
UPDATE users SET blocked_by = (SELECT b.username FROM users AS b WHERE b.id = users.blocked_by_id)
 WHERE blocked_by_id IS NOT NULL;

-- Los ajustes guardados desde la web
WITH renamed (old, new) AS (VALUES
    ('sharing.links_enabled', 'links.enabled'),
    ('sharing.upload_links_enabled', 'links.drop_boxes_enabled'),
    ('sharing.default_days', 'links.default_days'),
    ('sharing.max_days', 'links.max_days'),
    ('sharing.require_password', 'links.require_password'),
    ('sharing.links_keep_days', 'links.keep_days'),
    ('sharing.history_keep_days', 'links.history_keep_days'),
    ('branding.share_art', 'branding.link_art'),
    ('branding.share_layout', 'branding.link_layout'),
    ('branding.share_panel', 'branding.link_panel'),
    ('branding.share_image', 'branding.link_image'),
    ('permissions.user.share', 'permissions.user.share_links'),
    ('security.lockout_minutes', 'security.block_minutes'))
UPDATE settings_values SET field = (SELECT new FROM renamed WHERE old = field) WHERE field IN (SELECT old FROM renamed);
UPDATE settings_values SET field = 'security.ip_ban_' || substr(field, length('security.ipban_') + 1)
 WHERE substr(field, 1, length('security.ipban_')) = 'security.ipban_';

-- El permiso de los enlaces en los roles propios (separados por comas)
UPDATE roles SET permissions = trim(replace(',' || permissions || ',', ',share,', ',share_links,'), ',')
 WHERE ',' || permissions || ',' LIKE '%,share,%';

-- La tarea que quita los bloqueos de direcciones vencidos: su programación, su historial y lo último que hizo
UPDATE settings_values SET value = replace(json(value), '"ipban_prune":', '"ip_ban_prune":')
 WHERE field IN ('maintenance.schedule', 'maintenance.schedule_at') AND json_valid(value);
UPDATE settings SET value = replace(json(value), '"ipban_prune":', '"ip_ban_prune":')
 WHERE key = 'maintenance_state' AND json_valid(value);
UPDATE maintenance_runs SET task = 'ip_ban_prune' WHERE task = 'ipban_prune';
UPDATE maintenance_hours SET task = 'ip_ban_prune' WHERE task = 'ipban_prune';

-- La auditoría: las acciones que cambian de nombre, la tarea y la página de los enlaces
UPDATE audit_log SET action = 'login_throttle_removed' WHERE action = 'login_throttle_released';
UPDATE audit_log SET action = 'branding_link_image_updated' WHERE action = 'branding_share_image_updated';
UPDATE audit_log SET action = 'branding_link_image_removed' WHERE action = 'branding_share_image_removed';
UPDATE audit_log SET detail = 'task=ip_ban_prune' || substr(detail, length('task=ipban_prune') + 1)
 WHERE action IN ('maintenance_scheduled', 'maintenance_run', 'maintenance_failed')
   AND (detail = 'task=ipban_prune' OR detail LIKE 'task=ipban_prune %');
UPDATE audit_log SET detail = 'links' WHERE action = 'settings_updated' AND detail = 'sharing';
