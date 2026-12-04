-- foreign_keys: off
-- 025: los grupos se nombran por su uid (como las ubicaciones, ADR 0022; ADR 0023), no por un nombre que se escribía
-- al crearlo y no se podía cambiar: las carpetas compartidas, las cuotas por grupo, la lista efectiva de cada persona
-- (users.groups) y config.json guardan el uid. Un nombre libre lo podía coger un grupo nuevo y heredar el acceso a las
-- carpetas de uno borrado. Lo que viene de serie tiene un uid fijo de un rango reservado (core/identity):
--   grupos   00000000-0000-5000-8000-000000000001 (admins)
--   cuentas  00000000-0000-1000-8000-000000000001 (system: StorageWeb solo), …0002 (cli: la línea de órdenes)

-- El grupo de serie, con su uid fijo (user_groups va por el id: no cambia)
UPDATE groups SET uid = '00000000-0000-5000-8000-000000000001' WHERE builtin = 1;

-- Los accesos de las carpetas compartidas: del nombre al uid (los identificadores externos, como estaban)
UPDATE share_access SET ref = (SELECT g.uid FROM groups g WHERE g.name = share_access.ref)
 WHERE kind = 'group' AND EXISTS (SELECT 1 FROM groups g WHERE g.name = share_access.ref);

-- La lista efectiva de cada persona: los grupos de su proveedor y los uid de sus grupos, sin los desactivados (lo que
-- hace core/groups.refresh_user)
UPDATE users SET groups = COALESCE((
    SELECT group_concat(v, ',') FROM (
        SELECT DISTINCT lower(trim(v)) AS v FROM (
            SELECT j.value AS v FROM json_each(CASE WHEN users.external_groups <> ''
                                               THEN '["' || replace(users.external_groups, ',', '","') || '"]'
                                               ELSE '[]' END) AS j
            UNION
            SELECT g.uid FROM user_groups ug JOIN groups g ON g.id = ug.group_id
             WHERE ug.user_id = users.id AND g.enabled = 1
        )
        WHERE v <> ''
          AND lower(trim(v)) NOT IN (SELECT uid FROM groups WHERE enabled = 0)
          AND lower(trim(v)) NOT IN (SELECT lower(external_id) FROM groups WHERE enabled = 0 AND external_id IS NOT NULL)
        ORDER BY v
    )
), '');

-- La tabla, sin la columna name
CREATE TABLE groups_new (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    label         TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT 'local' CHECK (source <> ''),
    external_id   TEXT,
    builtin       INTEGER NOT NULL DEFAULT 0,
    home_quota_mb INTEGER,
    created_at    TEXT NOT NULL,
    role          TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1
);
INSERT INTO groups_new (id, uid, label, description, source, external_id, builtin, home_quota_mb, created_at, role,
                        enabled)
    SELECT id, uid, label, description, source, external_id, builtin, home_quota_mb, created_at, role, enabled FROM groups;
DROP TABLE groups;
ALTER TABLE groups_new RENAME TO groups;
CREATE UNIQUE INDEX idx_groups_external ON groups(source, external_id) WHERE external_id IS NOT NULL;

-- Quien firma la auditoría sin ser una cuenta, con su uid fijo
UPDATE audit_log SET user_uid = '00000000-0000-1000-8000-000000000001' WHERE username = 'system' AND user_uid IS NULL;
UPDATE audit_log SET user_uid = '00000000-0000-1000-8000-000000000002' WHERE username = 'cli' AND user_uid IS NULL;
