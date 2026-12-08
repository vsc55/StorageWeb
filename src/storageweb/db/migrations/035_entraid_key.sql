-- El método de Microsoft Entra ID cambia de clave: «entra» → «entraid» (auth.entraid.*, /auth/entraid/callback,
-- STORAGEWEB_AUTH__ENTRAID__…). Lo guardado con la de antes pasa a la nueva: el origen de las cuentas y los grupos,
-- los ajustes guardados desde la web (sus secretos no dependen de la ruta: se descifran igual) y el estado interno de
-- los permisos concedidos al entrar. La auditoría no se reescribe: sus filas dicen lo que pasó con la clave de entonces.
UPDATE users SET source = 'entraid' WHERE source = 'entra';
UPDATE groups SET source = 'entraid' WHERE source = 'entra';
UPDATE settings_values SET path = 'auth.entraid' || substr(path, length('auth.entra') + 1)
 WHERE path = 'auth.entra' OR path LIKE 'auth.entra.%';
UPDATE settings SET key = 'state:signin_scopes:entraid' WHERE key = 'state:signin_scopes:entra';
