-- Los proveedores de inicio de sesión de las listas (auth.oidc.providers, auth.saml.providers) dejan de identificarse
-- por un id sacado de su nombre («microsoft-entra-id») y pasan a un uid (un UUID al azar), como las ubicaciones: su
-- clave es oidc-<uid> o saml-<uid>. El campo «id» de cada uno pasa a ser «uid» con un UUID nuevo, y todo lo que
-- nombraba su clave de antes se pasa a la nueva:
--
-- * las cuentas y los grupos de ese origen (users.source, groups.source);
-- * el orden de la página de entrada (security.login_order);
-- * lo último que se supo de cada uno (el estado interno: los permisos de la última entrada y lo que mandó, su
--   pestaña Diagnóstico).
--
-- Un mismo id en varios perfiles recibe el mismo uid (las cuentas no son de un perfil). La auditoría no se reescribe:
-- sus filas dicen lo que pasó con la clave de entonces. Sus direcciones cambian (la de vuelta, el Entity ID de SAML):
-- en el proveedor hay que registrar la nueva (en Entra ID, «Reparar la aplicación»). Lo que se fije en config.json o
-- en el entorno se escribe ya con su uid.

CREATE TEMP TABLE _provider_ids (prefix TEXT NOT NULL, path TEXT NOT NULL, old TEXT NOT NULL, uid TEXT NOT NULL,
                                 PRIMARY KEY (prefix, old));

INSERT OR IGNORE INTO _provider_ids (prefix, path, old, uid)
SELECT CASE v.path WHEN 'auth.oidc.providers' THEN 'oidc-' ELSE 'saml-' END, v.path,
       lower(json_extract(j.value, '$.id')),
       -- Un UUID v4: 8-4-4-4-12 cifras hexadecimales, la versión (4) y la variante (8, 9, a o b) en su sitio
       lower(hex(randomblob(4))) || '-' || lower(hex(randomblob(2))) || '-4' || substr(lower(hex(randomblob(2))), 2)
         || '-' || substr('89ab', 1 + (abs(random()) % 4), 1) || substr(lower(hex(randomblob(2))), 2)
         || '-' || lower(hex(randomblob(6)))
  FROM settings_values v, json_each(v.value) j
 WHERE v.path IN ('auth.oidc.providers', 'auth.saml.providers')
   AND json_type(j.value) = 'object'
   AND coalesce(json_extract(j.value, '$.id'), '') <> ''
   AND json_extract(j.value, '$.uid') IS NULL;

-- Cada lista: el mismo orden, cada proveedor con su uid en vez de su id
UPDATE settings_values
   SET value = (SELECT json_group_array(json(x.item)) FROM (
                  SELECT CASE WHEN m.uid IS NULL THEN j.value
                              ELSE json_set(json_remove(j.value, '$.id'), '$.uid', m.uid) END AS item
                    FROM json_each(settings_values.value) j
                    LEFT JOIN _provider_ids m
                      ON m.path = settings_values.path AND m.old = lower(json_extract(j.value, '$.id'))
                   ORDER BY j.key) x),
       updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'), updated_by = 'system'
 WHERE path IN ('auth.oidc.providers', 'auth.saml.providers')
   AND EXISTS (SELECT 1 FROM _provider_ids m WHERE m.path = settings_values.path);

-- Sus cuentas y sus grupos
UPDATE users SET source = (SELECT m.prefix || m.uid FROM _provider_ids m WHERE m.prefix || m.old = users.source)
 WHERE source IN (SELECT prefix || old FROM _provider_ids);
UPDATE groups SET source = (SELECT m.prefix || m.uid FROM _provider_ids m WHERE m.prefix || m.old = groups.source)
 WHERE source IN (SELECT prefix || old FROM _provider_ids);

-- El orden de la página de entrada
UPDATE settings_values
   SET value = (SELECT json_group_array(x.key) FROM (
                  SELECT coalesce((SELECT m.prefix || m.uid FROM _provider_ids m WHERE m.prefix || m.old = j.value),
                                  j.value) AS key
                    FROM json_each(settings_values.value) j ORDER BY j.key) x)
 WHERE path = 'security.login_order' AND json_valid(value) AND json_type(value) = 'array';

-- Lo último que se supo de cada uno (el estado interno)
UPDATE settings
   SET key = (SELECT 'state:signin_scopes:' || m.prefix || m.uid FROM _provider_ids m
               WHERE settings.key = 'state:signin_scopes:' || m.prefix || m.old)
 WHERE key IN (SELECT 'state:signin_scopes:' || prefix || old FROM _provider_ids);
UPDATE settings
   SET key = (SELECT 'state:signin_attributes:' || m.prefix || m.uid FROM _provider_ids m
               WHERE settings.key = 'state:signin_attributes:' || m.prefix || m.old)
 WHERE key IN (SELECT 'state:signin_attributes:' || prefix || old FROM _provider_ids);

DROP TABLE _provider_ids;
