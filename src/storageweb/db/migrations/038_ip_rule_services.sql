-- En qué servicios vale un bloqueo de IP: vacío = en todos (como hasta ahora, y los automáticos); si no, una lista
-- separada por comas de core/ipban.SERVICES (web, dav —la unidad de red—, api, links —los enlaces públicos—).
ALTER TABLE ip_rules ADD COLUMN services TEXT NOT NULL DEFAULT '';
