-- foreign_keys: off
-- 003: las carpetas compartidas se identifican por su uid (ADR 0024), y las personas de sus accesos, por el suyo.
--
-- Hasta aquí una carpeta era su `name` («compartido»), que es también su dirección (/f/compartido/, WebDAV, la
-- API): cambiarlo dejaba huérfano todo lo que la nombraba (favoritos, recientes, enlaces, papelera, subidas a
-- medias, Integridad). Ahora su identidad es un `uid` (un UUID, como las ubicaciones, ADR 0022) y `name` queda solo
-- como dirección legible, que se puede cambiar sin romper nada guardado. Lo guardado lleva la «clave» de la raíz:
-- `home` para la carpeta personal de cada uno, el uid de la carpeta compartida para las demás.
--
-- En `share_access`, una persona (kind = 'user') pasa de su nombre de usuario a su uid, como los grupos: dentro de la
-- base de datos, el id, nunca el nombre. Una persona que ya no existe pierde su fila.
--
-- La auditoría (audit_log.target) se queda como está: es texto con el nombre de entonces. Los sucesos de los enlaces
-- (share_link_events.target), en cambio, guardan la clave: con ellos se rehace un enlace ya borrado.

-- 1) Un uid nuevo y aleatorio (UUID v4) por nombre: el mismo en todos los perfiles de ajustes, porque lo que la nombra
--    (favoritos, papelera, enlaces…) no va por perfil
CREATE TEMP TABLE share_map AS
    SELECT name,
           lower(hex(randomblob(4))) || '-' || lower(hex(randomblob(2))) || '-4' || substr(lower(hex(randomblob(2))), 2)
               || '-' || substr('89ab', 1 + abs(random()) % 4, 1) || substr(lower(hex(randomblob(2))), 2)
               || '-' || lower(hex(randomblob(6))) AS uid
    FROM (SELECT DISTINCT name FROM shares);

CREATE TABLE shares_new (
    profile    TEXT NOT NULL,
    uid        TEXT NOT NULL,                -- su identidad (UUID): lo que guarda todo lo que la nombra
    name       TEXT NOT NULL,                -- su dirección (/f/<name>/, WebDAV, la API): se puede cambiar
    label      TEXT NOT NULL,
    location   TEXT NOT NULL DEFAULT '',     -- '' = el disco del servidor; si no, el uid de una ubicación
    path       TEXT NOT NULL,                -- ruta absoluta en el disco, o dentro de la ubicación
    read_only  INTEGER NOT NULL DEFAULT 0,
    quota_mb   INTEGER NOT NULL DEFAULT 0,   -- 0 = sin cuota
    position   INTEGER NOT NULL DEFAULT 0,   -- orden en la lista
    trash      INTEGER NOT NULL DEFAULT 1,   -- 1 = tiene papelera (si trash.enabled)
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, uid),
    UNIQUE (profile, name COLLATE NOCASE)
);
INSERT INTO shares_new (profile, uid, name, label, location, path, read_only, quota_mb, position, trash,
                        created_at, created_by, created_by_id, updated_at, updated_by, updated_by_id)
    SELECT s.profile, m.uid, s.name, s.label, s.location, s.path, s.read_only, s.quota_mb, s.position, s.trash,
           s.created_at, s.created_by, s.created_by_id, s.updated_at, s.updated_by, s.updated_by_id
    FROM shares s JOIN share_map m ON m.name = s.name;

-- 2) Quién entra: la carpeta por su uid y la persona por el suyo
CREATE TABLE share_access_new (
    profile TEXT NOT NULL,
    share   TEXT NOT NULL,                   -- el uid de la carpeta
    kind    TEXT NOT NULL CHECK (kind IN ('all', 'user', 'group')),
    ref     TEXT NOT NULL,                   -- '*' (all), el uid de la persona (user) o el del grupo (group)
    level   TEXT NOT NULL CHECK (level IN ('read', 'write')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (profile, share, kind, ref),
    FOREIGN KEY (profile, share) REFERENCES shares(profile, uid) ON DELETE CASCADE
);
INSERT OR IGNORE INTO share_access_new (profile, share, kind, ref, level, created_at, updated_at, created_by,
                                        created_by_id, updated_by, updated_by_id)
    SELECT a.profile, s.uid, a.kind,
           CASE a.kind WHEN 'user' THEN (SELECT u.uid FROM users u WHERE u.username = a.ref COLLATE NOCASE)
                       ELSE a.ref END,
           a.level, a.created_at, a.updated_at, a.created_by, a.created_by_id, a.updated_by, a.updated_by_id
    FROM share_access a JOIN shares_new s ON s.profile = a.profile AND s.name = a.share
    WHERE a.kind <> 'user' OR EXISTS (SELECT 1 FROM users u WHERE u.username = a.ref COLLATE NOCASE);

DROP TABLE share_access;
DROP TABLE shares;
ALTER TABLE shares_new RENAME TO shares;
ALTER TABLE share_access_new RENAME TO share_access;
CREATE INDEX idx_share_access_ref ON share_access(kind, ref);

-- 3) Lo que guardaba el nombre de una carpeta como raíz pasa a su uid («home» se queda: la carpeta personal)
UPDATE favorites SET root = (SELECT uid FROM share_map WHERE share_map.name = favorites.root)
    WHERE root IN (SELECT name FROM share_map);
UPDATE recent SET root = (SELECT uid FROM share_map WHERE share_map.name = recent.root)
    WHERE root IN (SELECT name FROM share_map);
UPDATE share_links SET root = (SELECT uid FROM share_map WHERE share_map.name = share_links.root)
    WHERE root IN (SELECT name FROM share_map);
UPDATE trash SET root = (SELECT uid FROM share_map WHERE share_map.name = trash.root)
    WHERE root IN (SELECT name FROM share_map);
UPDATE trash_favorites SET root = (SELECT uid FROM share_map WHERE share_map.name = trash_favorites.root)
    WHERE root IN (SELECT name FROM share_map);
UPDATE trash_places SET root = (SELECT uid FROM share_map WHERE share_map.name = trash_places.root)
    WHERE root IN (SELECT name FROM share_map);
UPDATE uploads SET root = (SELECT uid FROM share_map WHERE share_map.name = uploads.root)
    WHERE root IN (SELECT name FROM share_map);
UPDATE integrity_events SET root = (SELECT uid FROM share_map WHERE share_map.name = integrity_events.root)
    WHERE root IN (SELECT name FROM share_map);

-- Los sucesos de los enlaces guardan su destino como «clave:/ruta» (con él se rehace un enlace ya borrado): el
-- nombre de una carpeta, por su uid
UPDATE share_link_events
    SET target = (SELECT m.uid FROM share_map m WHERE substr(share_link_events.target, 1, length(m.name) + 2) = m.name || ':/')
        || substr(target, instr(target, ':/'))
    WHERE EXISTS (SELECT 1 FROM share_map m WHERE substr(share_link_events.target, 1, length(m.name) + 2) = m.name || ':/');

-- Las carpetas nuevas ya vistas de Inicio (users.ui.shares_seen, por nombre): se vuelven a anotar en la próxima
-- visita (la primera vez solo toma nota, sin marcar nada como nuevo)
UPDATE users SET ui = json_remove(ui, '$.shares_seen') WHERE ui IS NOT NULL AND json_valid(ui)
    AND json_extract(ui, '$.shares_seen') IS NOT NULL;

DROP TABLE share_map;
