-- 003: las personas y los identificadores se llaman igual en todas las tablas.
--
-- Una referencia dice de qué es y cómo: <entidad>_id (el id interno, solo dentro de la base) o <entidad>_uid (el
-- UUID público). Un papel lleva su nombre: owner_id es el dueño, no «un usuario». Lo que da otro sistema tiene nombre
-- propio: storage_id es el identificador que el almacenamiento da a un archivo (inodo, File ID de SMB, oc:fileid),
-- nunca search_files.id.
--
-- Sin clave ajena a propósito: trash.owner_id, trash_places.owner_id y share_link_events.owner_id (lo que cuentan
-- sobrevive a la cuenta).

ALTER TABLE api_tokens RENAME COLUMN last_agent TO last_user_agent;
ALTER TABLE metrics_reads RENAME COLUMN agent TO user_agent;
ALTER TABLE share_links RENAME COLUMN user_id TO owner_id;
ALTER TABLE shares RENAME COLUMN location TO location_uid;
ALTER TABLE location_options RENAME COLUMN location TO location_uid;
ALTER TABLE share_access RENAME COLUMN share TO share_uid;
ALTER TABLE trash RENAME COLUMN location TO location_uid;
ALTER TABLE trash RENAME COLUMN batch TO job_id;
ALTER TABLE trash_places RENAME COLUMN location TO location_uid;
ALTER TABLE search_files RENAME COLUMN file_id TO storage_id;
-- Lo que evita avisar dos veces de lo mismo («quota:<uid>», «link:<uid>»…)
ALTER TABLE notifications RENAME COLUMN ref TO dedupe_key;

-- Subidas por partes en curso: la única referencia a una cuenta que no era clave ajena. Al borrar la cuenta se van con
-- ella (los ficheros .part los quita antes core/uploads.discard_for_user).
CREATE TABLE uploads_new (
    id         TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    root       TEXT NOT NULL,
    dir_rel    TEXT NOT NULL,
    dir_path   TEXT NOT NULL,
    filename   TEXT NOT NULL,
    size       INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    updated_at TEXT NOT NULL,
    created_by TEXT,
    created_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by TEXT,
    updated_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
INSERT INTO uploads_new (id, user_id, root, dir_rel, dir_path, filename, size, created_at, updated_at, created_by,
                         created_by_id, updated_by, updated_by_id)
SELECT id, user_id, root, dir_rel, dir_path, filename, size, created_at, updated_at, created_by, created_by_id,
       updated_by, updated_by_id
  FROM uploads WHERE user_id IN (SELECT id FROM users);
DROP TABLE uploads;
ALTER TABLE uploads_new RENAME TO uploads;
CREATE INDEX idx_uploads_updated ON uploads(updated_at);
CREATE INDEX idx_uploads_user ON uploads(user_id);

-- --------------------------------------------------------------------------- índices: los mismos, con el nombre nuevo

DROP INDEX idx_share_links_user;
CREATE INDEX idx_share_links_owner ON share_links(owner_id);
DROP INDEX idx_trash_batch;
CREATE INDEX idx_trash_job ON trash(job_id);
DROP INDEX idx_search_files_file_id;
CREATE INDEX idx_search_files_storage_id ON search_files (place, storage_id) WHERE storage_id != '';

-- --------------------------------------------------------------------------- lo guardado en JSON

-- Los ajustes de la extensión de VS Code para un grupo: el grupo va por su uid
UPDATE settings_values SET value = (
    SELECT json_group_array(json(CASE WHEN json_type(g.value, '$.group') IS NULL THEN g.value
           ELSE json_set(json_remove(g.value, '$.group'), '$.group_uid', json_extract(g.value, '$.group')) END))
      FROM json_each(settings_values.value) AS g)
 WHERE path = 'vscode.groups' AND json_type(value) = 'array';

-- Las notificaciones: quién lo hizo es username, como en la auditoría; quién mandó la prueba, sent_by
UPDATE notifications SET payload = json_set(json_remove(payload, '$.event.user'), '$.event.username',
                                            json_extract(payload, '$.event.user'))
 WHERE json_type(payload, '$.event.user') IS NOT NULL;
UPDATE notifications SET payload = json_set(json_remove(payload, '$.event.user_name'), '$.event.shown_name',
                                            json_extract(payload, '$.event.user_name'))
 WHERE json_type(payload, '$.event.user_name') IS NOT NULL;
UPDATE notifications SET payload = json_set(json_remove(payload, '$.uid'), '$.link_uid', json_extract(payload, '$.uid'))
 WHERE json_extract(payload, '$.kind') = 'link_expiring' AND json_type(payload, '$.uid') IS NOT NULL;
UPDATE notifications SET payload = json_set(json_remove(payload, '$.by'), '$.sent_by', json_extract(payload, '$.by'))
 WHERE json_type(payload, '$.by') IS NOT NULL;

-- El estado interno: quién hizo la última comprobación de la base, quién lanzó cada tarea, y de dónde sale la última
-- prueba de cada ubicación (test_origin: web | task), que no es una persona
UPDATE settings SET value = json_set(json_remove(value, '$.db_integrity.by'), '$.db_integrity.checked_by',
                                     json_extract(value, '$.db_integrity.by'))
 WHERE key = 'maintenance_state' AND json_type(value, '$.db_integrity.by') IS NOT NULL;
UPDATE settings SET value = json_set(value, '$.task_results', (
    SELECT json_group_object(t.key, json(CASE WHEN json_type(t.value, '$.by') IS NULL THEN t.value
           ELSE json_set(json_remove(t.value, '$.by'), '$.created_by', json_extract(t.value, '$.by')) END))
      FROM json_each(settings.value, '$.task_results') AS t))
 WHERE key = 'maintenance_state' AND json_type(value, '$.task_results') = 'object';
UPDATE settings SET value = json_set(value, '$.location_tests', (
    SELECT json_group_object(t.key, json(CASE WHEN json_type(t.value, '$.by') IS NULL THEN t.value
           ELSE json_set(json_remove(t.value, '$.by'), '$.test_origin', json_extract(t.value, '$.by')) END))
      FROM json_each(settings.value, '$.location_tests') AS t))
 WHERE key = 'maintenance_state' AND json_type(value, '$.location_tests') = 'object';
UPDATE settings SET value = json_set(value, '$.location_tests', (
    SELECT json_group_object(t.key, json(CASE WHEN json_type(t.value, '$.changes') IS NOT 'array' THEN t.value
           ELSE json_set(t.value, '$.changes', (
                SELECT json_group_array(json(CASE WHEN json_type(c.value, '$.by') IS NULL THEN c.value
                       ELSE json_set(json_remove(c.value, '$.by'), '$.test_origin', json_extract(c.value, '$.by')) END))
                  FROM json_each(t.value, '$.changes') AS c)) END))
      FROM json_each(settings.value, '$.location_tests') AS t))
 WHERE key = 'maintenance_state' AND json_type(value, '$.location_tests') = 'object';

-- Las ubicaciones en mantenimiento o de solo lectura (set_by), los servicios cerrados (closed_by) y la cuenta de
-- Microsoft 365 que manda el correo (connected_by)
UPDATE settings SET value = (
    SELECT json_group_object(m.key, json(CASE WHEN json_type(m.value, '$.by') IS NULL THEN m.value
           ELSE json_set(json_remove(m.value, '$.by', '$.by_id', '$.at'), '$.set_by', json_extract(m.value, '$.by'),
                         '$.set_by_id', json_extract(m.value, '$.by_id'), '$.set_at', json_extract(m.value, '$.at')) END))
      FROM json_each(settings.value) AS m)
 WHERE key = 'state:location_modes';
UPDATE settings SET value = (
    SELECT json_group_object(c.key, json(CASE WHEN json_type(c.value, '$.by') IS NULL THEN c.value
           ELSE json_set(json_remove(c.value, '$.by', '$.at'), '$.closed_by', json_extract(c.value, '$.by'),
                         '$.closed_at', json_extract(c.value, '$.at')) END))
      FROM json_each(settings.value) AS c)
 WHERE key = 'state:service_closures';
UPDATE settings SET value = json_set(json_remove(value, '$.by', '$.by_id', '$.at'), '$.connected_by',
                                     json_extract(value, '$.by'), '$.connected_by_id', json_extract(value, '$.by_id'),
                                     '$.connected_at', json_extract(value, '$.at'))
 WHERE key = 'notify_m365_account' AND json_type(value, '$.by') IS NOT NULL;
