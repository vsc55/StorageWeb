-- La caducidad de un token de API que fijó un administrador (1): al renovarlo, su dueño conserva la fecha en vez de empezar
-- otra vez el plazo.
ALTER TABLE api_tokens ADD COLUMN expiry_locked INTEGER NOT NULL DEFAULT 0 CHECK (expiry_locked IN (0, 1));
