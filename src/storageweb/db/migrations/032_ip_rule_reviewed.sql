-- Seguridad → Bloqueos: un bloqueo automático queda «por revisar» (el punto de la pestaña Bloqueadas, la cifra de
-- Ahora) hasta que un administrador lo marca como visto: cuándo y quién (su nombre y su cuenta, como created_by).
-- Los puestos a mano nunca están por revisar. Un bloqueo que se renueva (la misma red otra vez) vuelve a estarlo.
ALTER TABLE ip_rules ADD COLUMN reviewed_at TEXT;
ALTER TABLE ip_rules ADD COLUMN reviewed_by TEXT;
ALTER TABLE ip_rules ADD COLUMN reviewed_by_id INTEGER;
