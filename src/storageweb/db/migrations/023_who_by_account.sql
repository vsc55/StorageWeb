-- 023: quién hizo algo, por su cuenta y no solo por su nombre (core/people.py lo enseña con su nombre visible).
--
-- El nombre de una cuenta puede cambiar (el UPN de Entra ID: accounts.rename_account) y una cuenta borrada deja su
-- nombre libre para otra. Por eso, junto al nombre de entonces (que se queda: sirve si la cuenta ya no existe, y para
-- el SIEM y los CSV), cada fila guarda ahora a qué cuenta se refiere. Se rellena al escribir (cuando el nombre aún es
-- de esa cuenta), nunca al leer.
--
-- La auditoría, con el uid (lo que sale de la base: CSV, SIEM, API): user_uid = quien lo hizo; target_uid = la
-- persona a la que se refiere la acción (la cuenta cambiada, el miembro añadido a un grupo, el dueño del enlace).
ALTER TABLE audit_log ADD COLUMN user_uid TEXT;
ALTER TABLE audit_log ADD COLUMN target_uid TEXT;
-- Lo de antes, lo que se pueda: quien lo hizo, si su nombre es hoy el de una cuenta (salvo «cli» y «system», que no
-- son cuentas); la persona afectada, en las acciones sobre una cuenta (objetivo = su nombre), en las altas y bajas en
-- grupos (detalle = su nombre) y en lo que pasa con un enlace (``owner=<nombre>`` en el detalle)
UPDATE audit_log SET user_uid = (SELECT uid FROM users WHERE users.username = audit_log.username)
 WHERE username IS NOT NULL AND username NOT IN ('cli', 'system');
UPDATE audit_log SET target_uid = (SELECT uid FROM users WHERE users.username = audit_log.target)
 WHERE action IN ('user_created', 'user_updated', 'user_enabled', 'user_disabled', 'user_imported', 'role_changed',
                  'password_reset_by_admin', 'mfa_reset_by_admin', 'sessions_closed', 'session_closed',
                  'api_token_revoked', 'favorite_added_by_admin', 'favorite_removed_by_admin',
                  'favorites_cleared_by_admin');
UPDATE audit_log SET target_uid = (SELECT uid FROM users WHERE users.username = audit_log.detail)
 WHERE action IN ('group_member_added', 'group_member_removed');
UPDATE audit_log SET target_uid = (SELECT uid FROM users WHERE ' ' || audit_log.detail || ' ' LIKE '% owner=' || users.username || ' %')
 WHERE target_uid IS NULL AND detail LIKE '%owner=%';
-- «Mi actividad» y el filtro por persona de la auditoría van por estas dos (como los de la 021 por nombre)
CREATE INDEX IF NOT EXISTS idx_audit_user_uid_ts ON audit_log(user_uid, ts);
CREATE INDEX IF NOT EXISTS idx_audit_target_uid_ts ON audit_log(target_uid, ts);

-- Las demás tablas, con el id de la cuenta (como trash.deleted_by_id y share_link_events.owner_id): quién vació
-- algo de la papelera, quién quitó un enlace, quién lanzó una tarea, quién puso una regla de IP y quién cambió los
-- ajustes. NULL: el sistema, la línea de órdenes o una cuenta que ya no existía.
ALTER TABLE trash ADD COLUMN purged_by_id INTEGER;
ALTER TABLE share_links ADD COLUMN revoked_by_id INTEGER;
ALTER TABLE maintenance_runs ADD COLUMN by_id INTEGER;
ALTER TABLE ip_rules ADD COLUMN created_by_id INTEGER;
ALTER TABLE settings ADD COLUMN updated_by_id INTEGER;
ALTER TABLE settings_profiles ADD COLUMN updated_by_id INTEGER;
ALTER TABLE settings_values ADD COLUMN updated_by_id INTEGER;
ALTER TABLE shares ADD COLUMN updated_by_id INTEGER;
ALTER TABLE locations ADD COLUMN updated_by_id INTEGER;
UPDATE trash SET purged_by_id = (SELECT id FROM users WHERE users.username = trash.purged_by) WHERE purged_by IS NOT NULL;
UPDATE share_links SET revoked_by_id = (SELECT id FROM users WHERE users.username = share_links.revoked_by)
 WHERE revoked_by IS NOT NULL;
UPDATE maintenance_runs SET by_id = (SELECT id FROM users WHERE users.username = maintenance_runs.by_user)
 WHERE by_user NOT IN ('cli', 'system');
UPDATE ip_rules SET created_by_id = (SELECT id FROM users WHERE users.username = ip_rules.created_by)
 WHERE created_by IS NOT NULL AND created_by NOT IN ('cli', 'system');
