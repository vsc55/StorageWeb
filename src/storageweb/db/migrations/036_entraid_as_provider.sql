-- Microsoft Entra ID deja de ser un método aparte (auth.entraid) y es un proveedor más de la lista OAuth2 / OIDC
-- (auth.oidc.providers, plantilla «entraid», clave oidc-<id>). Lo guardado con el de antes pasa al de la lista:
--
-- * Si en el perfil ya hay un Entra ID en la lista con el mismo tenant (se dio de alta para probarlo), se usa ese: los
--   ajustes de antes se dejan (los suyos mandan).
-- * Si no, los ajustes de antes (los que no eran los de serie: así se guardan) pasan a ser un proveedor nuevo con id
--   «entraid» («entraid-2» si ya hay uno con ese id), al final de la lista. El secreto, cifrado como estaba (no depende
--   de la ruta).
--
-- Las cuentas y los grupos de origen «entraid» pasan al de la lista (el del perfil «default»; sin él, oidc-entraid,
-- el que se pone en config.json para el de antes). Una cuenta que ya existe en los dos (la misma persona entró por
-- ambos) se queda donde estaba: el índice único (origen, id externo) no deja moverla. También el orden de la página de
-- entrada (security.login_order) y lo último que se supo de los permisos concedidos al entrar. La auditoría no se
-- reescribe: sus filas dicen lo que pasó con la clave de entonces.

CREATE TEMP TABLE _entra AS
SELECT p.profile,
       (SELECT json_extract(t.value, '$') FROM settings_values t
         WHERE t.profile = p.profile AND t.path = 'auth.entraid.tenant_id') AS tenant,
       NULL AS existing, NULL AS new_id
  FROM (SELECT DISTINCT profile FROM settings_values WHERE path LIKE 'auth.entraid.%') p;

-- El de la lista con el mismo tenant, si lo hay
UPDATE _entra SET existing = (
    SELECT 'oidc-' || json_extract(j.value, '$.id')
      FROM settings_values pv, json_each(pv.value) j
     WHERE pv.profile = _entra.profile AND pv.path = 'auth.oidc.providers'
       AND json_extract(j.value, '$.preset') = 'entraid'
       AND coalesce(_entra.tenant, '') <> ''
       AND lower(coalesce(json_extract(j.value, '$.tenant_id'), '')) = lower(_entra.tenant)
     LIMIT 1);

-- Si no, el id del nuevo
UPDATE _entra SET new_id = CASE WHEN EXISTS (
    SELECT 1 FROM settings_values pv, json_each(pv.value) j
     WHERE pv.profile = _entra.profile AND pv.path = 'auth.oidc.providers' AND json_extract(j.value, '$.id') = 'entraid')
    THEN 'entraid-2' ELSE 'entraid' END
 WHERE existing IS NULL;

CREATE TEMP TABLE _entra_item AS
SELECT e.profile,
       json_patch(json_object('id', e.new_id, 'label', 'Entra ID', 'preset', 'entraid'),
                  (SELECT json_group_object(substr(s.path, length('auth.entraid.') + 1), json(s.value))
                     FROM settings_values s WHERE s.profile = e.profile AND s.path LIKE 'auth.entraid.%')) AS item
  FROM _entra e WHERE e.existing IS NULL;

-- Al final de la lista que ya hay…
UPDATE settings_values
   SET value = json_insert(value, '$[#]', json((SELECT i.item FROM _entra_item i WHERE i.profile = settings_values.profile))),
       secret = CASE WHEN secret = 1 OR (SELECT i.item FROM _entra_item i WHERE i.profile = settings_values.profile)
                          LIKE '%enc:v1:%' THEN 1 ELSE 0 END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'), updated_by = 'system'
 WHERE path = 'auth.oidc.providers' AND profile IN (SELECT profile FROM _entra_item);

-- … o una lista nueva
INSERT INTO settings_values (profile, path, value, secret, updated_at, updated_by)
SELECT i.profile, 'auth.oidc.providers', json_array(json(i.item)), CASE WHEN i.item LIKE '%enc:v1:%' THEN 1 ELSE 0 END,
       strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'), 'system'
  FROM _entra_item i
 WHERE NOT EXISTS (SELECT 1 FROM settings_values s WHERE s.profile = i.profile AND s.path = 'auth.oidc.providers');

DELETE FROM settings_values WHERE path = 'auth.entraid' OR path LIKE 'auth.entraid.%';

-- Adónde van las cuentas, los grupos y lo demás
CREATE TEMP TABLE _entra_target AS
SELECT coalesce((SELECT coalesce(existing, 'oidc-' || new_id) FROM _entra WHERE profile = 'default'),
                'oidc-entraid') AS key;

UPDATE users SET source = (SELECT key FROM _entra_target)
 WHERE source = 'entraid'
   AND NOT EXISTS (SELECT 1 FROM users o WHERE o.source = (SELECT key FROM _entra_target)
                                         AND o.external_id IS NOT NULL AND o.external_id = users.external_id);
UPDATE groups SET source = (SELECT key FROM _entra_target)
 WHERE source = 'entraid'
   AND NOT EXISTS (SELECT 1 FROM groups o WHERE o.source = (SELECT key FROM _entra_target)
                                          AND o.external_id IS NOT NULL AND o.external_id = groups.external_id);

UPDATE settings_values SET value = replace(value, '"entraid"', '"' || (SELECT key FROM _entra_target) || '"')
 WHERE path = 'security.login_order';

UPDATE settings SET key = 'state:signin_scopes:' || (SELECT key FROM _entra_target)
 WHERE key = 'state:signin_scopes:entraid'
   AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'state:signin_scopes:' || (SELECT key FROM _entra_target));
DELETE FROM settings WHERE key = 'state:signin_scopes:entraid';

DROP TABLE _entra_target;
DROP TABLE _entra_item;
DROP TABLE _entra;
