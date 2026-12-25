-- foreign_keys: off
-- 016: la estructura de la base de datos se llama por lo que es.
--
-- * Las tablas, en plural de lo que es una fila: trash_items, recent_items y mfa_recovery_codes. La del estado interno
--   (clave → JSON: core/state) es state: los ajustes están en settings_values.
-- * Los índices, idx_<tabla>_<columnas>.
-- * NULL = no hay valor: un texto opcional no se guarda vacío ('') en ninguna tabla. Vacío solo es un valor donde dice
--   algo: una lista sin elementos (users.effective_groups, users.external_groups, roles.permissions; ip_rules.services:
--   vacío = en todos), una ruta que es la propia carpeta (rel), un archivo sin extensión (ext), el disco del servidor
--   (location_uid), el motivo de metrics_reads (parte de su clave) y lo que el índice del Buscador aún no ha calculado.
-- * Las listas dentro de un texto son de dos formas: de claves cortas, separadas por comas (las cuatro de arriba); de lo
--   demás, JSON (users.home_widgets, users.notification_choices, users.ui_prefs…).
-- * users.effective_groups (antes groups, como la tabla): los del proveedor y los suyos, sin los desactivados.
-- * users.role vale none si no se dice: un olvido da menos permisos, no más.

-- --------------------------------------------------------------------------- tablas con otro nombre

ALTER TABLE settings RENAME TO state;
ALTER TABLE trash RENAME TO trash_items;
ALTER TABLE recent RENAME TO recent_items;
ALTER TABLE mfa_recovery RENAME TO mfa_recovery_codes;

-- --------------------------------------------------------------------------- tablas que se rehacen

-- * role: admin, user, none o la clave de un rol propio (tabla roles, core/roles.py).
-- * external_groups: los grupos tal como los da el proveedor.
-- * effective_groups: esos y los uid de sus grupos activos: los que dan carpetas, rol y cuota.
-- * home_quota_mb: cuota de su carpeta personal (NULL = la de sus grupos o la predeterminada; 0 = sin cuota).
-- * disabled_reason: NULL = desactivada a mano; 'directory' = la desactivó la revisión contra su proveedor; 'blocked' =
--   bloqueada hasta blocked_until (NULL = hasta desbloquearla), por blocked_by, con su motivo (blocked_note).
-- * home_widgets, notification_choices y ui_prefs (JSON): NULL = lo predeterminado.
CREATE TABLE users_new (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    uid                  TEXT NOT NULL UNIQUE,
    username             TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name         TEXT,
    email                TEXT,
    source               TEXT NOT NULL CHECK (source <> ''),
    external_id          TEXT,
    role                 TEXT NOT NULL DEFAULT 'none' CHECK (role <> ''),
    password_hash        TEXT,
    external_groups      TEXT NOT NULL DEFAULT '',
    effective_groups     TEXT NOT NULL DEFAULT '',
    home_path            TEXT,
    home_quota_mb        INTEGER,
    enabled              INTEGER NOT NULL DEFAULT 1,
    disabled_reason      TEXT,
    blocked_until        TEXT,
    blocked_note         TEXT,
    blocked_at           TEXT,
    blocked_by           TEXT,
    blocked_by_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    locale               TEXT,
    theme                TEXT,
    last_login_at        TEXT,
    home_widgets         TEXT,
    notification_choices TEXT,
    telegram_chat_id     TEXT,
    ui_prefs             TEXT,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at           TEXT,
    created_by           TEXT,
    created_by_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by           TEXT,
    updated_by_id        INTEGER REFERENCES users(id) ON DELETE SET NULL
);
INSERT INTO users_new (id, uid, username, display_name, email, source, external_id, role, password_hash, external_groups,
                       effective_groups, home_path, home_quota_mb, enabled, disabled_reason, blocked_until, blocked_note,
                       blocked_at, blocked_by, blocked_by_id, locale, theme, last_login_at, home_widgets,
                       notification_choices, telegram_chat_id, ui_prefs, created_at, updated_at, created_by,
                       created_by_id, updated_by, updated_by_id)
SELECT id, uid, username, nullif(display_name, ''), nullif(email, ''), source, nullif(external_id, ''), role,
       nullif(password_hash, ''), external_groups, groups, nullif(home_path, ''), home_quota_mb, enabled,
       nullif(disabled_reason, ''), blocked_until, nullif(blocked_note, ''), blocked_at, blocked_by, blocked_by_id,
       nullif(locale, ''), nullif(theme, ''), last_login_at, nullif(home_widgets, ''), nullif(notification_choices, ''),
       nullif(telegram_chat_id, ''), nullif(ui_prefs, ''), created_at, updated_at, created_by, created_by_id, updated_by,
       updated_by_id
  FROM users;
-- El último número dado se conserva: el de una cuenta borrada no se vuelve a usar (y así en cada una)
DELETE FROM sqlite_sequence WHERE name = 'users_new';
INSERT INTO sqlite_sequence (name, seq) SELECT 'users_new', seq FROM sqlite_sequence WHERE name = 'users';
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
CREATE UNIQUE INDEX idx_users_external ON users(source, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX idx_users_blocked ON users(disabled_reason, blocked_until) WHERE disabled_reason IS NOT NULL;

CREATE TABLE groups_new (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT NOT NULL UNIQUE,
    label         TEXT NOT NULL,
    description   TEXT,
    source        TEXT NOT NULL DEFAULT 'local' CHECK (source <> ''),
    external_id   TEXT,
    builtin       INTEGER NOT NULL DEFAULT 0,
    home_quota_mb INTEGER,
    role          TEXT,
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
INSERT INTO groups_new (id, uid, label, description, source, external_id, builtin, home_quota_mb, role, enabled, created_at,
                        updated_at, created_by, created_by_id, updated_by, updated_by_id)
SELECT id, uid, label, nullif(description, ''), source, nullif(external_id, ''), builtin, home_quota_mb, nullif(role, ''),
       enabled, created_at, updated_at, created_by, created_by_id, updated_by, updated_by_id
  FROM groups;
DELETE FROM sqlite_sequence WHERE name = 'groups_new';
INSERT INTO sqlite_sequence (name, seq) SELECT 'groups_new', seq FROM sqlite_sequence WHERE name = 'groups';
DROP TABLE groups;
ALTER TABLE groups_new RENAME TO groups;
CREATE UNIQUE INDEX idx_groups_external ON groups(source, external_id) WHERE external_id IS NOT NULL;

CREATE TABLE roles_new (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    key           TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (key NOT IN ('admin', 'user') AND key <> ''),
    label         TEXT NOT NULL,
    description   TEXT,
    permissions   TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT NOT NULL,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
INSERT INTO roles_new (id, key, label, description, permissions, created_at, updated_at, created_by, created_by_id,
                       updated_by, updated_by_id)
SELECT id, key, label, nullif(description, ''), permissions, created_at, updated_at, created_by, created_by_id, updated_by,
       updated_by_id
  FROM roles;
DELETE FROM sqlite_sequence WHERE name = 'roles_new';
INSERT INTO sqlite_sequence (name, seq) SELECT 'roles_new', seq FROM sqlite_sequence WHERE name = 'roles';
DROP TABLE roles;
ALTER TABLE roles_new RENAME TO roles;

-- * services: en cuáles vale un bloqueo (web, webdav, api, links; core/blocking/services), separados por comas; vacío =
--   en todos (también los automáticos).
-- * reviewed_*: un bloqueo automático está por revisar hasta que un administrador lo marca como visto; si se renueva,
--   vuelve a estarlo. Los puestos a mano, nunca.
CREATE TABLE ip_rules_new (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL CHECK (kind IN ('ban', 'allow')),
    network        TEXT NOT NULL,
    note           TEXT,
    automatic      INTEGER NOT NULL DEFAULT 0,
    services       TEXT NOT NULL DEFAULT '',
    expires_at     TEXT,
    reviewed_at    TEXT,
    reviewed_by    TEXT,
    reviewed_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at     TEXT,
    created_by     TEXT,
    created_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by     TEXT,
    updated_by_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    UNIQUE (kind, network)
);
INSERT INTO ip_rules_new (id, kind, network, note, automatic, services, expires_at, reviewed_at, reviewed_by,
                          reviewed_by_id, created_at, updated_at, created_by, created_by_id, updated_by, updated_by_id)
SELECT id, kind, network, nullif(note, ''), automatic, services, nullif(expires_at, ''), reviewed_at, reviewed_by,
       reviewed_by_id, created_at, updated_at, created_by, created_by_id, updated_by, updated_by_id
  FROM ip_rules;
DELETE FROM sqlite_sequence WHERE name = 'ip_rules_new';
INSERT INTO sqlite_sequence (name, seq) SELECT 'ip_rules_new', seq FROM sqlite_sequence WHERE name = 'ip_rules';
DROP TABLE ip_rules;
ALTER TABLE ip_rules_new RENAME TO ip_rules;

-- * root_key, root_label, rel: la carpeta de StorageWeb y la ruta dentro (vacía en un aviso masivo: es la carpeta).
-- * detail: en un aviso masivo, un JSON (desde y hasta cuándo, extensiones, muestra y cuántos por trozo); en uno puesto
--   en cuarentena a mano, quién lo puso.
CREATE TABLE integrity_events_new (
    id                 INTEGER PRIMARY KEY,
    kind               TEXT NOT NULL,
    place              TEXT NOT NULL,
    root_key           TEXT NOT NULL,
    root_label         TEXT NOT NULL,
    rel                TEXT NOT NULL,
    seen_at            TEXT NOT NULL,
    changed_at         TEXT,
    before_size        INTEGER,
    before_mtime       REAL,
    before_hash        TEXT,
    before_verified_at TEXT,
    after_size         INTEGER,
    after_mtime        REAL,
    after_hash         TEXT,
    count              INTEGER NOT NULL DEFAULT 0,
    detail             TEXT,
    state              TEXT NOT NULL DEFAULT 'open',
    closed_reason      TEXT,
    closed_at          TEXT,
    closed_by          TEXT,
    closed_by_id       INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at         TEXT,
    created_by         TEXT,
    created_by_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by         TEXT,
    updated_by_id      INTEGER REFERENCES users(id) ON DELETE SET NULL
);
INSERT INTO integrity_events_new (id, kind, place, root_key, root_label, rel, seen_at, changed_at, before_size,
                                  before_mtime, before_hash, before_verified_at, after_size, after_mtime, after_hash, count,
                                  detail, state, closed_reason, closed_at, closed_by, closed_by_id, created_at, updated_at,
                                  created_by, created_by_id, updated_by, updated_by_id)
SELECT id, kind, place, root_key, root_label, rel, seen_at, nullif(changed_at, ''), before_size, before_mtime,
       nullif(before_hash, ''), nullif(before_verified_at, ''), after_size, after_mtime, nullif(after_hash, ''), count,
       nullif(detail, ''), state, nullif(closed_reason, ''), closed_at, closed_by, closed_by_id, created_at, updated_at,
       created_by, created_by_id, updated_by, updated_by_id
  FROM integrity_events;
DROP TABLE integrity_events;
ALTER TABLE integrity_events_new RENAME TO integrity_events;
CREATE INDEX idx_integrity_events_state ON integrity_events(state, seen_at);
CREATE INDEX idx_integrity_events_file ON integrity_events(place, rel);

CREATE TABLE mfa_passkeys_new (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    credential_id TEXT NOT NULL UNIQUE,
    public_key    TEXT NOT NULL,
    alg           INTEGER NOT NULL,
    sign_count    INTEGER NOT NULL DEFAULT 0,
    label         TEXT NOT NULL,
    aaguid        TEXT,
    last_used_at  TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at    TEXT,
    created_by    TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by    TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
INSERT INTO mfa_passkeys_new (id, user_id, credential_id, public_key, alg, sign_count, label, aaguid, last_used_at,
                              created_at, updated_at, created_by, created_by_id, updated_by, updated_by_id)
SELECT id, user_id, credential_id, public_key, alg, sign_count, label, nullif(aaguid, ''), last_used_at, created_at,
       updated_at, created_by, created_by_id, updated_by, updated_by_id
  FROM mfa_passkeys;
DELETE FROM sqlite_sequence WHERE name = 'mfa_passkeys_new';
INSERT INTO sqlite_sequence (name, seq) SELECT 'mfa_passkeys_new', seq FROM sqlite_sequence WHERE name = 'mfa_passkeys';
DROP TABLE mfa_passkeys;
ALTER TABLE mfa_passkeys_new RENAME TO mfa_passkeys;
CREATE INDEX idx_mfa_passkeys_user ON mfa_passkeys(user_id);

-- reason es parte de la clave: vacío = se dejó leer
CREATE TABLE metrics_reads_new (
    hour             TEXT NOT NULL,
    ip               TEXT NOT NULL,
    access_method    TEXT NOT NULL,
    reason           TEXT NOT NULL DEFAULT '',
    reads            INTEGER NOT NULL DEFAULT 0,
    duration_seconds REAL NOT NULL DEFAULT 0,
    bytes            INTEGER NOT NULL DEFAULT 0,
    user_agent       TEXT,
    last_at          TEXT NOT NULL,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at       TEXT,
    PRIMARY KEY (hour, ip, access_method, reason)
);
INSERT INTO metrics_reads_new (hour, ip, access_method, reason, reads, duration_seconds, bytes, user_agent, last_at,
                               created_at, updated_at)
SELECT hour, ip, access_method, reason, reads, duration_seconds, bytes, nullif(user_agent, ''), last_at, created_at,
       updated_at
  FROM metrics_reads;
DROP TABLE metrics_reads;
ALTER TABLE metrics_reads_new RENAME TO metrics_reads;

-- --------------------------------------------------------------------------- textos vacíos en las demás

UPDATE audit_log SET target = NULL WHERE target = '';
UPDATE audit_log SET detail = NULL WHERE detail = '';
UPDATE audit_log SET ip = NULL WHERE ip = '';
UPDATE audit_log SET username = NULL WHERE username = '';
UPDATE share_links SET note = nullif(note, ''), revoke_reason = nullif(revoke_reason, '') WHERE '' IN (note, revoke_reason);
UPDATE share_link_events SET detail = nullif(detail, ''), ip = nullif(ip, ''), user_agent = nullif(user_agent, '')
 WHERE '' IN (detail, ip, user_agent);
UPDATE sessions SET ip = nullif(ip, ''), user_agent = nullif(user_agent, ''), provider_sid = nullif(provider_sid, '')
 WHERE '' IN (ip, user_agent, provider_sid);
UPDATE api_tokens SET last_ip = nullif(last_ip, ''), last_user_agent = nullif(last_user_agent, '')
 WHERE '' IN (last_ip, last_user_agent);
UPDATE notifications SET recipient = nullif(recipient, ''), error = nullif(error, ''), dedupe_key = nullif(dedupe_key, '')
 WHERE '' IN (recipient, error, dedupe_key);
UPDATE trash_items SET via = nullif(via, ''), purge_reason = nullif(purge_reason, ''), job_id = nullif(job_id, '')
 WHERE '' IN (via, purge_reason, job_id);

-- --------------------------------------------------------------------------- índices: idx_<tabla>_<columnas>

DROP INDEX idx_audit_action_at;
DROP INDEX idx_audit_at;
DROP INDEX idx_audit_at_level_ip;
DROP INDEX idx_audit_level;
DROP INDEX idx_audit_target_at;
DROP INDEX idx_audit_target_uid_at;
DROP INDEX idx_audit_user_at;
DROP INDEX idx_audit_user_uid_at;
CREATE INDEX idx_audit_log_action_at ON audit_log(action, at);
CREATE INDEX idx_audit_log_at ON audit_log(at);
CREATE INDEX idx_audit_log_at_level_ip ON audit_log(at, level, ip);
CREATE INDEX idx_audit_log_level ON audit_log(level, id);
CREATE INDEX idx_audit_log_target_at ON audit_log(target, at);
CREATE INDEX idx_audit_log_target_uid_at ON audit_log(target_uid, at);
CREATE INDEX idx_audit_log_username_at ON audit_log(username, at);
CREATE INDEX idx_audit_log_user_uid_at ON audit_log(user_uid, at);

DROP INDEX idx_ip_offenses;
CREATE INDEX idx_ip_offenses_ip_at ON ip_offenses(ip, at);
DROP INDEX idx_notifications_ref;
CREATE INDEX idx_notifications_dedupe_key ON notifications(event, dedupe_key, created_at) WHERE dedupe_key IS NOT NULL;
DROP INDEX idx_mfa_recovery_user;
CREATE INDEX idx_mfa_recovery_codes_user ON mfa_recovery_codes(user_id);
DROP INDEX idx_trash_favorites;
CREATE INDEX idx_trash_favorites_trash ON trash_favorites(trash_id);

DROP INDEX idx_recent_last_used;
DROP INDEX idx_recent_rel;
DROP INDEX idx_recent_user_last_used;
CREATE INDEX idx_recent_items_last_used_at ON recent_items(last_used_at);
CREATE INDEX idx_recent_items_root_rel ON recent_items(root_key, rel);
CREATE INDEX idx_recent_items_user_last_used_at ON recent_items(user_id, last_used_at DESC);

-- Los de la papelera: uno por orden de la página, de todo y de una carpeta (db/repositories/trash los nombra)
DROP INDEX idx_trash_by;
DROP INDEX idx_trash_date;
DROP INDEX idx_trash_deleted;
DROP INDEX idx_trash_job;
DROP INDEX idx_trash_list;
DROP INDEX idx_trash_partial;
DROP INDEX idx_trash_place;
DROP INDEX idx_trash_place_uid;
DROP INDEX idx_trash_purged;
DROP INDEX idx_trash_rel;
DROP INDEX idx_trash_root;
DROP INDEX idx_trash_root_date;
DROP INDEX idx_trash_root_size;
DROP INDEX idx_trash_root_type;
DROP INDEX idx_trash_size;
DROP INDEX idx_trash_type;
CREATE INDEX idx_trash_items_name ON trash_items(state, is_dir DESC, name_fold, id);
CREATE INDEX idx_trash_items_size ON trash_items(state, is_dir, size, id);
CREATE INDEX idx_trash_items_deleted_at ON trash_items(state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_items_ext ON trash_items(state, is_dir, ext, name_fold, id);
CREATE INDEX idx_trash_items_root_name ON trash_items(root_key, owner_id, state, is_dir DESC, name_fold, id);
CREATE INDEX idx_trash_items_root_size ON trash_items(root_key, owner_id, state, is_dir, size, id);
CREATE INDEX idx_trash_items_root_deleted_at ON trash_items(root_key, owner_id, state, is_dir, deleted_at, id);
CREATE INDEX idx_trash_items_root_ext ON trash_items(root_key, owner_id, state, is_dir, ext, name_fold, id);
CREATE INDEX idx_trash_items_root_rel ON trash_items(root_key, owner_id, rel);
CREATE INDEX idx_trash_items_deleted_by ON trash_items(deleted_by_id, root_key, state, is_dir, size, size_complete);
CREATE INDEX idx_trash_items_state_deleted_at ON trash_items(state, deleted_at);
CREATE INDEX idx_trash_items_place_deleted_at ON trash_items(location_uid, base, state, deleted_at, id);
CREATE INDEX idx_trash_items_place_uid ON trash_items(location_uid, base, uid);
CREATE INDEX idx_trash_items_job ON trash_items(job_id);
CREATE INDEX idx_trash_items_purged_at ON trash_items(purged_at) WHERE state = 'purged';
CREATE INDEX idx_trash_items_size_complete ON trash_items(size_complete) WHERE size_complete = 0;
