-- Una cuenta bloqueada un tiempo (Seguridad → Bloqueos → Bloqueadas): desactivada con disabled_reason = 'blocked',
-- hasta disabled_until (NULL = hasta desbloquearla; pasada esa hora se activa sola: core/accounts/blocks), con su
-- motivo (disabled_note, lo que se le dice al intentar entrar) y desde cuándo (disabled_at). Activarla o desactivarla
-- a mano lo borra.
ALTER TABLE users ADD COLUMN disabled_until TEXT;
ALTER TABLE users ADD COLUMN disabled_note TEXT;
ALTER TABLE users ADD COLUMN disabled_at TEXT;
CREATE INDEX idx_users_blocked ON users (disabled_reason, disabled_until) WHERE disabled_reason IS NOT NULL;
