-- Quién bloqueó una cuenta (Seguridad → Bloqueos → Cuentas, columna «Puesta por»): su cuenta; NULL = la CLI o una
-- cuenta que ya no está. Se borra con el bloqueo, como disabled_until/disabled_note/disabled_at (migración 040).
ALTER TABLE users ADD COLUMN disabled_by_id INTEGER;
