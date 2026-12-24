-- 012: la auditoría: cada acción con su nombre y su detalle siempre en pares «clave=valor» (core/audit/details.py), y los
-- códigos de por qué se rechazó algo, iguales en todas partes. Lo guardado antes se pasa a la forma de ahora; un detalle
-- que no se reconoce queda como estaba (la página de la auditoría lo enseña tal cual).

CREATE TEMP TABLE renamed_actions (old TEXT PRIMARY KEY, new TEXT NOT NULL);
INSERT INTO renamed_actions (old, new) VALUES
    ('login_wait', 'login_throttled'),
    ('link_download', 'link_downloaded'),
    ('link_upload', 'link_uploaded'),
    ('link_changed', 'link_updated'),
    ('credential_changed', 'credential_updated'),
    ('ip_ban_changed', 'ip_ban_updated'),
    ('browse_layout_changed', 'browse_layout_updated'),
    ('preference_changed', 'preferences_updated'),
    ('integrity_download', 'integrity_downloaded'),
    ('integrity_review', 'integrity_quarantined'),
    ('integrity_read_only', 'integrity_set_read_only'),
    ('location_read_only', 'location_set_read_only'),
    ('location_maintenance', 'location_paused'),
    ('notification_test', 'notification_tested'),
    ('audit_forward_test', 'audit_forward_tested'),
    ('system_report', 'system_report_downloaded'),
    ('maintenance_run', 'maintenance_ran'),
    ('db_vacuum', 'db_vacuumed'),
    ('backup_offsite', 'backup_sent_offsite'),
    ('restore', 'backup_restored');
UPDATE audit_log SET action = (SELECT new FROM renamed_actions WHERE old = action)
 WHERE action IN (SELECT old FROM renamed_actions);

-- Cada detalle, en lo que dice (head, y quoted: lo mismo entre comillas) y por dónde se hizo (tail: «via=api token="…"»)
CREATE TEMP TABLE details (id INTEGER PRIMARY KEY, action TEXT, head TEXT, tail TEXT, quoted TEXT);
INSERT INTO details (id, action, head, tail)
SELECT id, action,
       CASE WHEN detail LIKE 'via=%' THEN ''
            WHEN instr(detail, ' via=') > 0 THEN substr(detail, 1, instr(detail, ' via=') - 1)
            ELSE detail END,
       CASE WHEN detail LIKE 'via=%' THEN detail
            WHEN instr(detail, ' via=') > 0 THEN substr(detail, instr(detail, ' via=') + 1)
            ELSE '' END
  FROM audit_log WHERE detail IS NOT NULL AND detail != '';
UPDATE details SET tail = substr(tail, 1, instr(tail, ' token=') + 6)
                          || replace(json_quote(substr(tail, instr(tail, ' token=') + 7)), '=', '\u003d')
 WHERE instr(tail, ' token=') > 0 AND substr(tail, instr(tail, ' token=') + 7, 1) != '"';
UPDATE details SET quoted = replace(json_quote(head), '=', '\u003d') WHERE head != '';

-- Lo que ya eran pares y solo cambia de nombre de clave
UPDATE details SET head = replace(replace(replace(replace(head, 'packages=', 'checked_count='), 'vulnerable=', 'vulnerable_count='),
                                  'advisories=', 'advisory_count='), 'behind=', 'behind_count=')
 WHERE action = 'vulnerabilities_checked' AND head LIKE 'packages=%';
UPDATE details SET head = replace(replace(head, 'users=', 'user_count='), 'groups=', 'group_count=')
 WHERE action = 'role_deleted' AND head LIKE 'users=%';
UPDATE details SET head = replace(replace(head, 'links=', 'link_count='), 'events=', 'event_count=')
 WHERE action = 'link_cleaned' AND head LIKE 'links=%';
UPDATE details SET head = 'method=' || replace(replace(head, ': ', ' '), ', ', ' ')
 WHERE action = 'directory_synced' AND head LIKE '%: %=%';
UPDATE details SET head = replace(replace(replace(head, 'enabled=True', 'enabled=yes'), 'enabled=False', 'enabled=no'), ' password', '')
 WHERE action = 'user_updated' AND head LIKE 'role=%';
UPDATE details SET head = replace(replace(replace(head, 'change=', 'kind='), ' bytes', ''), 'error=', 'reason=')
 WHERE action IN ('integrity_changed', 'mfa_failed') AND (head LIKE 'change=%' OR head LIKE 'stage=%');
UPDATE details SET head = replace(replace(head, 'size=', 'size_before='), ' -> ', ' size_after=')
 WHERE action = 'integrity_changed' AND head LIKE '%size=% -> %';
UPDATE details SET head = substr(head, instr(head, ' until=') + 1) WHERE action = 'service_closed' AND head LIKE '% until=%';
UPDATE details SET head = substr(head, 1, instr(head, ' ')) || 'note=' || replace(json_quote(substr(head, instr(head, ' ') + 1)), '=', '\u003d')
 WHERE action = 'service_closed' AND head LIKE 'until=% %' AND head NOT LIKE '% note="%';
UPDATE details SET head = 'source=' || head WHERE action = 'password_list_updated' AND head NOT LIKE 'source=%';
UPDATE details SET head = 'stage=mfa ' || substr(head, 5) WHERE action IN ('login_throttled', 'login_blocked') AND head LIKE 'mfa wait=%';
UPDATE details SET head = 'left_count=' || substr(head, 6) WHERE action = 'mfa_recovery_used' AND head LIKE 'left=%';

-- Una palabra, un número o un texto: con su clave
UPDATE details SET head = CASE
    WHEN head GLOB '[a-z]*' AND head GLOB '*=*' AND action IN ('search', 'share_updated', 'group_access_updated') THEN
        CASE action WHEN 'search' THEN 'query=' ELSE 'access=' END || quoted
    WHEN head NOT GLOB '*[^0-9]*' THEN
        CASE WHEN action IN ('upload', 'upload_started', 'edit', 'quota_exceeded', 'backup_uploaded', 'link_uploaded') THEN 'size='
             WHEN action = 'integrity_set_read_only' THEN 'event_id='
             WHEN action IN ('search', 'telegram_connected', 'ip_allowed', 'ip_unbanned') THEN
                 CASE action WHEN 'search' THEN 'query=' WHEN 'telegram_connected' THEN 'name=' ELSE 'note=' END
             WHEN action IN ('api_token_created', 'api_token_rotated', 'api_token_revoked', 'app_authorized') THEN 'label='
             ELSE 'count=' END
        || CASE WHEN action IN ('search', 'telegram_connected', 'ip_allowed', 'ip_unbanned', 'api_token_created',
                                'api_token_rotated', 'api_token_revoked', 'app_authorized') THEN quoted ELSE head END
    WHEN action IN ('delete', 'download', 'mkdir', 'favorite_removed') AND head IN ('trash', 'forever', 'view', 'zip', 'upload', 'list')
        THEN 'mode=' || head
    WHEN action = 'copy' AND head LIKE '%:/%' AND head NOT LIKE 'from="%' THEN 'from=' || quoted
    WHEN action IN ('move', 'rename') AND head NOT LIKE 'to="%' THEN
        'to=' || CASE WHEN head LIKE 'move:%' THEN replace(json_quote(substr(head, 6)), '=', '\u003d') ELSE quoted END
    WHEN action IN ('favorite_added_by_admin', 'favorite_removed_by_admin', 'location_browsed') AND head NOT LIKE 'path="%'
        THEN 'path=' || quoted
    WHEN action IN ('location_created', 'location_updated', 'location_deleted', 'share_created', 'share_deleted')
         AND head NOT LIKE 'where="%' THEN 'where=' || quoted
    WHEN action IN ('share_updated', 'group_access_updated') AND head NOT LIKE 'access="%' THEN 'access=' || quoted
    WHEN action IN ('notification_tested', 'location_tested', 'audit_forward_tested', 'webdav_tested', 'entraid_tested', 'ldap_tested')
         AND head NOT LIKE 'result=%' THEN CASE
        WHEN head IN ('ok', 'problems') THEN 'result=' || iif(head = 'ok', 'ok', 'failed')
        WHEN head = 'draft: ok' THEN 'result=ok draft=yes'
        WHEN head LIKE 'draft: %' THEN 'result=failed error=' || replace(json_quote(substr(head, 8)), '=', '\u003d') || ' draft=yes'
        WHEN head LIKE 'ok; %' THEN 'method=' || substr(head, 5) || ' result=ok'
        WHEN head LIKE 'problems; %' THEN 'method=' || substr(head, 11) || ' result=failed'
        WHEN head LIKE 'error: %' THEN 'result=failed error=' || replace(json_quote(substr(head, 8)), '=', '\u003d')
        WHEN head LIKE '%=ok%' THEN 'result=ok'
        ELSE 'result=failed error=' || quoted END
    WHEN action = 'login_tested' AND head LIKE '%:%' AND head NOT LIKE '%=%' THEN
        CASE WHEN head LIKE 'login:%' THEN '' ELSE 'method=' || substr(head, 1, instr(head, ':') - 1) || ' ' END
        || CASE WHEN head LIKE '%:sso:%' THEN 'flow=sso ' ELSE '' END
        || CASE WHEN head LIKE '%:ok' THEN 'result=ok'
                ELSE 'result=failed reason=' || replace(substr(head, instr(head, ':') + 1), 'sso:', '') END
    WHEN action = 'login' AND head NOT LIKE '%=%' AND head NOT LIKE '% %' THEN
        'method=' || CASE WHEN head LIKE '%+mfa' THEN replace(head, '+mfa', ' mfa=yes') WHEN head LIKE '%+no-mfa' THEN replace(head, '+no-mfa', ' mfa=no')
                         ELSE replace(head, '+', ' mfa=') END
    WHEN action IN ('login_failed', 'login_denied') AND head NOT LIKE '%=%' AND head NOT LIKE '% %' THEN CASE
        WHEN head LIKE '%:desktop:%' THEN
            'method=' || substr(head, 1, instr(head, ':') - 1) || ' flow=desktop reason=' || substr(head, instr(head, ':desktop:') + 9)
        WHEN head LIKE '%:%' THEN 'method=' || substr(head, 1, instr(head, ':') - 1) || ' reason=' || substr(head, instr(head, ':') + 1)
        ELSE 'reason=' || iif(head = 'bad_token', 'token_invalid', head) END
    WHEN action = 'login_throttle_removed' AND head IN ('ip', 'account', 'all') THEN 'kind=' || head
    WHEN action = 'backup_restored' AND head LIKE 'schema %->%; safety %; sessions %' THEN
        replace(replace(replace(replace(head, 'schema ', 'schema_from='), '->', ' schema_to='), '; safety ', ' safety='),
                '; sessions ', ' sessions_closed=')
    WHEN action IN ('link_downloaded', 'link_uploaded') AND head LIKE 'link=% owner=% zip' THEN replace(head, ' zip', ' mode=zip')
    WHEN action IN ('link_downloaded', 'link_uploaded') AND head GLOB 'link=* owner=* [0-9]*' THEN
        substr(head, 1, instr(head, ' owner=') + 6) || replace(substr(head, instr(head, ' owner=') + 7), ' ', ' size=')
    WHEN action = 'logout' AND head LIKE '%:frontchannel' THEN 'method=' || substr(head, 1, instr(head, ':') - 1) || ' flow=frontchannel'
    WHEN action IN ('api_token_created', 'api_token_rotated') AND head IN ('connect', 'connect-desktop') THEN 'flow=' || head
    WHEN action = 'app_authorized' AND head LIKE '%-%:desktop' THEN 'method=' || substr(head, 1, instr(head, ':') - 1) || ' flow=desktop'
    WHEN action IN ('api_token_created', 'api_token_rotated', 'api_token_revoked', 'app_authorized')
         AND head NOT LIKE '%label="%' AND head NOT LIKE 'flow=%' THEN 'label=' || quoted
    WHEN action IN ('credential_created', 'credential_deleted', 'integrity_accepted', 'integrity_blocked', 'integrity_gone',
                    'integrity_restored', 'integrity_downloaded') AND head NOT GLOB '*[^a-z_]*' THEN 'kind=' || head
    WHEN action = 'integrity_changed' AND head LIKE 'new % bytes' THEN 'kind=created size=' || replace(substr(head, 5), ' bytes', '')
    WHEN action = 'integrity_changed' AND head LIKE 'removed % bytes' THEN 'kind=removed size=' || replace(substr(head, 9), ' bytes', '')
    WHEN action = 'integrity_changed' AND head GLOB '[0-9]*->[0-9]* bytes*' THEN
        'kind=modified size_before=' || substr(head, 1, instr(head, '->') - 1) || ' size_after='
        || substr(head, instr(head, '->') + 2, instr(head, ' bytes') - instr(head, '->') - 2)
        || CASE WHEN head LIKE '%; sha256 %->%' THEN ' sha256_before=' || substr(head, instr(head, 'sha256 ') + 7, 64)
                || ' sha256_after=' || substr(head, instr(head, 'sha256 ') + 73) ELSE '' END
    WHEN action = 'integrity_mass_changed' AND head GLOB '[0-9]* files *..*' THEN
        'count=' || substr(head, 1, instr(head, ' ') - 1)
        || ' since=' || substr(head, instr(head, ' files ') + 7, instr(head, '..') - instr(head, ' files ') - 7)
        || ' until=' || substr(head, instr(head, '..') + 2)
    WHEN action IN ('group_member_added', 'group_member_removed') AND head NOT LIKE '%=%' AND head NOT LIKE '% %' THEN 'member=' || head
    WHEN action IN ('group_created', 'group_updated') AND head LIKE '%:%' AND head NOT LIKE '%=%' AND head NOT LIKE '% %' THEN
        'source=' || substr(head, 1, instr(head, ':') - 1)
        || CASE WHEN head LIKE '%:' THEN '' ELSE ' external_id=' || substr(head, instr(head, ':') + 1) END
    WHEN action = 'group_role_changed' AND head NOT LIKE '%=%' THEN 'role=' || iif(head = '-', 'none', head)
    WHEN action IN ('user_created', 'user_provisioned', 'user_imported') AND head LIKE '%:%' AND head NOT LIKE '%=%' THEN
        iif(action = 'user_imported', 'method=', 'source=') || substr(head, 1, instr(head, ':') - 1) || ' role='
        || replace(substr(head, instr(head, ':') + 1), ' ', ' kind=')
    WHEN action IN ('user_enabled', 'user_disabled') AND head NOT LIKE 'source=%' THEN CASE
        WHEN head LIKE '%; sessions=%' THEN 'source=' || replace(replace(head, ':', ' reason='), '; sessions=', ' sessions_closed=')
        WHEN head LIKE '%:%' THEN 'source=' || replace(head, ':', ' reason=')
        ELSE 'source=' || head END
    WHEN action = 'role_changed' AND head LIKE '%->% (%)' THEN
        'from="' || substr(head, 1, instr(head, '->') - 1) || '" to="'
        || substr(head, instr(head, '->') + 2, instr(head, ' (') - instr(head, '->') - 2) || '" method='
        || replace(substr(head, instr(head, ' (') + 2), ')', '')
    WHEN action IN ('ip_allowed', 'ip_unbanned', 'integrity_quarantined') AND head NOT LIKE 'note="%' THEN 'note=' || quoted
    WHEN action = 'ip_banned' AND head LIKE 'manual:% services=%' THEN 'trigger=manual' || substr(head, instr(head, ' services='))
        || CASE WHEN head LIKE 'manual: %' THEN '' ELSE ' note='
                || replace(json_quote(substr(head, 8, instr(head, ' services=') - 8)), '=', '\u003d') END
    WHEN action = 'ip_banned' AND head LIKE 'manual:%' THEN 'trigger=manual'
        || CASE WHEN head = 'manual:' THEN '' ELSE ' note=' || replace(json_quote(substr(head, 8)), '=', '\u003d') END
    WHEN action = 'ip_banned' AND head LIKE 'auto:trap:%' THEN
        'trigger=auto reason=trap name=' || replace(json_quote(substr(head, 11)), '=', '\u003d')
    WHEN action = 'ip_banned' AND head GLOB 'auto:*:[0-9]*' THEN
        'trigger=auto reason=' || replace(replace(replace(substr(head, 6), 'bad_token', 'token_invalid'), ':', ' count='), ' repeat=', ' repeat_count=')
    WHEN action IN ('link_created', 'link_updated') AND head NOT LIKE 'mode=%' THEN trim(
        CASE WHEN head LIKE 'download%' THEN 'mode=download' WHEN head LIKE 'upload%' THEN 'mode=upload' ELSE '' END
        || CASE WHEN head GLOB '*[0-9]d*' THEN ' days=' || CAST(replace(replace(head, 'download, ', ''), 'upload, ', '') AS INTEGER) ELSE '' END
        || CASE WHEN head LIKE '%password%' THEN ' password=yes' ELSE '' END
        || CASE WHEN head LIKE '%max=%' THEN ' max_downloads=' || CAST(substr(head, instr(head, 'max=') + 4) AS INTEGER) ELSE '' END)
    WHEN action = 'session_closed' AND head NOT LIKE '%=%' THEN iif(head GLOB '*[.:]*', 'session_ip=', 'reason=') || head
    WHEN action = 'settings_updated' AND head NOT LIKE '%=%' THEN 'section=' || replace(head, ', ', ',')
    WHEN action = 'settings_field_reset' AND head NOT LIKE 'fields=%' THEN 'fields=' || head
    WHEN action = 'provider_created' AND head NOT LIKE '%=%' THEN 'preset=' || head
    WHEN action IN ('saml_metadata_read', 'login_diagnostics_cleared') AND head NOT LIKE '%=%' THEN 'method=' || head
    WHEN action = 'search' AND head NOT LIKE 'query="%' THEN 'query=' || quoted
    WHEN action = 'telegram_connected' AND head NOT LIKE 'name="%' THEN 'name=' || quoted
    WHEN action IN ('role_created', 'role_updated') AND head NOT LIKE '%=%' THEN 'permissions=' || head
    WHEN action = 'mail_account_connected' AND head NOT LIKE '%=%' THEN 'client_id=' || head
    WHEN action = 'backup_created' AND head IN ('web', 'api', 'auto', 'cli') THEN 'trigger=' || head
    WHEN action = 'trash_purged' AND head NOT LIKE '%=%' AND head NOT LIKE '% %' THEN 'reason=' || head
    WHEN action IN ('entraid_flow_started', 'entraid_flow_cancelled') AND head NOT LIKE '%=%' THEN CASE
        WHEN head LIKE 'notifications-%' THEN 'section=notifications kind=' || substr(head, 15)
        WHEN head LIKE 'saml-%' THEN 'section=saml kind=' || substr(head, 6)
        ELSE 'kind=' || head END
    WHEN action = 'entraid_app_registered' AND head NOT LIKE '%=%' THEN CASE head
        WHEN 'notifications' THEN 'section=notifications'
        WHEN 'notifications delegated' THEN 'section=notifications delegated=yes'
        ELSE 'tenant_id=' || head END
    WHEN action IN ('entraid_secret_rotated', 'entraid_cert_rotated', 'entraid_app_repaired') AND head IN ('-', 'notifications', 'notifications ') THEN rtrim(replace(head, 'notifications', 'section=notifications'), '- ')
    WHEN action IN ('entraid_secret_rotated', 'entraid_cert_rotated') AND head GLOB '[0-9]*T*Z' THEN 'expires_at=' || head
    WHEN action IN ('entraid_secret_rotated', 'entraid_app_repaired') AND head LIKE 'notifications %' THEN
        'section=notifications fixed=' || replace(json_quote(substr(head, 15)), '=', '\u003d')
    WHEN action = 'entraid_app_repaired' AND head NOT LIKE 'fixed=%' AND head NOT LIKE 'section=%' THEN 'fixed=' || quoted
    WHEN head GLOB '[0-9]* rows' THEN 'format=csv count=' || CAST(head AS INTEGER)
    WHEN action LIKE '%\_exported' ESCAPE '\' AND head GLOB '[a-z]* [0-9]*' AND head NOT LIKE '%=%' THEN
        'format=' || replace(head, ' ', ' count=')
    WHEN action = 'db_vacuumed' AND head LIKE '%->%' THEN 'size_before=' || replace(head, '->', ' size_after=')
    WHEN action = 'csrf_rejected' AND head NOT LIKE '%=%' THEN 'http_method=' || head
    WHEN action = 'access_denied' AND head LIKE '%: %' AND head NOT LIKE 'http_method=%' THEN
        'http_method=' || substr(head, 1, instr(head, ':') - 1) || ' error='
        || replace(json_quote(substr(head, instr(head, ': ') + 2)), '=', '\u003d')
    WHEN action = 'alert_snoozed' AND head GLOB '[0-9]*d' THEN 'days=' || CAST(head AS INTEGER)
    ELSE head END
 WHERE head != '';
-- Quién entra en una carpeta: «ana:read, ventas:write» (con el «=» de antes, entre comillas iría escapado)
UPDATE details SET head = replace(head, '\u003d', ':')
 WHERE action IN ('share_updated', 'group_access_updated') AND head LIKE 'access="%';
UPDATE details SET head = 'task=' || head WHERE action = 'maintenance_ran' AND head != '' AND head NOT GLOB '*[^a-z_]*';
UPDATE audit_log
   SET detail = (SELECT nullif(trim(d.head || ' ' || d.tail), '') FROM details d WHERE d.id = audit_log.id)
 WHERE id IN (SELECT id FROM details)
   AND detail IS NOT (SELECT nullif(trim(d.head || ' ' || d.tail), '') FROM details d WHERE d.id = audit_log.id);
DROP TABLE details;

-- Los avisos: los que salieron de la auditoría llevan dentro su acción, y dos de los personales cambian de clave
UPDATE notifications SET payload = json_set(payload, '$.event.action',
           (SELECT new FROM renamed_actions WHERE old = json_extract(payload, '$.event.action')))
 WHERE json_valid(payload) AND json_extract(payload, '$.event.action') IN (SELECT old FROM renamed_actions);
UPDATE notifications SET event = event || 'ed' WHERE event IN ('link_download', 'link_upload');
UPDATE users
   SET notification_choices = replace(replace(json(notification_choices),
                              '"link_download":', '"link_downloaded":'), '"link_upload":', '"link_uploaded":')
 WHERE json_valid(notification_choices);
UPDATE settings_values
   SET value = replace(replace(json(value), '"link_download"', '"link_downloaded"'), '"link_upload"', '"link_uploaded"')
 WHERE field IN ('notifications.personal_off', 'notifications.events') AND json_valid(value);
DROP TABLE renamed_actions;

-- La actividad de un enlace: cambiado = updated, y sus detalles, también en pares
UPDATE share_link_events SET event = 'updated' WHERE event = 'changed';
UPDATE share_link_events SET detail = 'size=' || detail
 WHERE event IN ('download', 'upload') AND detail != '' AND detail NOT GLOB '*[^0-9]*';
UPDATE share_link_events SET detail = 'password=yes' WHERE event = 'opened' AND detail = 'password';
UPDATE share_link_events
   SET detail = 'reason=' || CASE detail WHEN 'integrity' THEN 'integrity_blocked' WHEN 'quota' THEN 'quota_exceeded'
                                         WHEN 'locked' THEN 'throttled' WHEN 'off' THEN 'disabled' ELSE detail END
 WHERE event = 'refused' AND detail != '' AND detail NOT LIKE '%=%';
UPDATE share_link_events
   SET detail = 'reason=' || substr(detail, 1, instr(detail, ':') - 1) || ' by=' || substr(detail, instr(detail, ':') + 1)
 WHERE event = 'revoked' AND detail LIKE '%:%' AND detail NOT LIKE '%=%';
UPDATE share_link_events
   SET detail = trim(
        CASE WHEN detail LIKE '%: download%' THEN 'mode=download' WHEN detail LIKE '%: upload%' THEN 'mode=upload' ELSE '' END
        || CASE WHEN substr(detail, instr(detail, ': ')) GLOB '*[0-9]d*' THEN ' days=' || CAST(replace(replace(
                substr(detail, instr(detail, ': ') + 2), 'download, ', ''), 'upload, ', '') AS INTEGER) ELSE '' END
        || CASE WHEN substr(detail, instr(detail, ': ')) LIKE '%password%' THEN ' password=yes' ELSE '' END
        || CASE WHEN detail LIKE '%max=%' THEN ' max_downloads=' || CAST(substr(detail, instr(detail, 'max=') + 4) AS INTEGER) ELSE '' END
        || ' by=' || substr(detail, 1, instr(detail, ': ') - 1))
 WHERE event IN ('created', 'updated') AND detail LIKE '%: %' AND detail NOT LIKE '%by=%';

-- Por qué se rechazó algo: el mismo código en la auditoría, los bloqueos y las lecturas de /metrics
UPDATE ip_offenses SET kind = 'token_invalid' WHERE kind = 'bad_token';
UPDATE metrics_reads SET reason = CASE reason WHEN 'bad_token' THEN 'token_invalid' ELSE 'network_not_allowed' END
 WHERE reason IN ('bad_token', 'not_allowed');
