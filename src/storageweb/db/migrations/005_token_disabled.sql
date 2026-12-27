-- Un token de API en pausa (core/tokens.set_enabled): no vale mientras disabled_at tenga fecha, y se puede volver a activar con
-- el mismo secreto. Quién lo desactivó (su nombre y su cuenta) y el motivo que escribió; al activarlo, las cuatro se vacían.
ALTER TABLE api_tokens ADD COLUMN disabled_at TEXT;
ALTER TABLE api_tokens ADD COLUMN disabled_by TEXT;
ALTER TABLE api_tokens ADD COLUMN disabled_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE api_tokens ADD COLUMN disable_note TEXT;
