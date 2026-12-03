-- «Mi actividad» (Mi perfil): cada persona ve lo suyo de la auditoría. La consulta busca por quién lo hizo
-- (username), por sobre quién se hizo (target: lo de un administrador sobre su cuenta) y por acción (las descargas de
-- sus enlaces, que lleva el detalle), siempre de lo más nuevo a lo más viejo: un índice para cada vía, para que SQLite
-- junte las tres (OR) sin recorrer la tabla entera.
CREATE INDEX IF NOT EXISTS idx_audit_user_ts ON audit_log(username, ts);
CREATE INDEX IF NOT EXISTS idx_audit_target_ts ON audit_log(target, ts);
CREATE INDEX IF NOT EXISTS idx_audit_action_ts ON audit_log(action, ts);
