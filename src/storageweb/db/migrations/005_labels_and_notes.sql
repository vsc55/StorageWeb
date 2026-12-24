-- 005: el nombre que pone una persona, el de un archivo y lo que escribe a mano se llaman igual en todas las tablas.
--
-- label es el nombre que una persona le pone a algo (un token, una passkey), como en carpetas, grupos y ubicaciones; name,
-- el nombre de un archivo; note, el texto libre que escribe alguien (por qué bloquea una dirección, un aviso a la gente).
-- reason queda para los motivos de una lista cerrada (disabled_reason, purge_reason, revoke_reason).

ALTER TABLE api_tokens RENAME COLUMN name TO label;
ALTER TABLE mfa_passkeys RENAME COLUMN name TO label;
ALTER TABLE uploads RENAME COLUMN filename TO name;
ALTER TABLE ip_rules RENAME COLUMN reason TO note;

-- Lo guardado en JSON: el aviso de los servicios cerrados y el de las ubicaciones en solo lectura o en mantenimiento
UPDATE settings SET value = (
    SELECT json_group_object(s.key, json(CASE WHEN json_type(s.value, '$.reason') IS NULL THEN s.value
           ELSE json_remove(json_set(s.value, '$.note', json_extract(s.value, '$.reason')), '$.reason') END))
      FROM json_each(settings.value) AS s)
 WHERE key = 'state:service_closures' AND json_valid(value) AND json_type(value) = 'object';
UPDATE settings SET value = (
    SELECT json_group_object(m.key, json(CASE WHEN json_type(m.value, '$.message') IS NULL THEN m.value
           ELSE json_remove(json_set(m.value, '$.note', json_extract(m.value, '$.message')), '$.message') END))
      FROM json_each(settings.value) AS m)
 WHERE key = 'state:location_modes' AND json_valid(value) AND json_type(value) = 'object';
