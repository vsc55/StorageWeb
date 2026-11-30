-- 018: el dueño de cada suceso de un enlace para compartir, por su id (no solo por su nombre). El historial de un
-- enlace ya borrado se enseña a su dueño: comparando el nombre, una cuenta nueva con el mismo nombre que otra ya
-- eliminada veía el historial (IPs, navegadores, rutas) de la anterior. Los sucesos de enlaces que aún existen
-- toman el id de su enlace; los de enlaces ya borrados se quedan sin dueño (solo los ve un administrador).
ALTER TABLE share_link_events ADD COLUMN owner_id INTEGER;
UPDATE share_link_events SET owner_id = (SELECT user_id FROM share_links WHERE share_links.uid = share_link_events.link_uid);
CREATE INDEX idx_share_link_events_owner ON share_link_events(owner_id, at);
