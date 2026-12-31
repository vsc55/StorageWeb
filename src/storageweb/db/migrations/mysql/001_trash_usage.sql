-- Los disparadores de trash_usage (001_initial.sql) en MySQL y MariaDB.
-- Una línea en blanco separa cada orden de la siguiente.

CREATE TRIGGER trash_usage_insert AFTER INSERT ON trash_items FOR EACH ROW
BEGIN
    IF NEW.state = 'trash' THEN
        INSERT INTO trash_usage (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
        VALUES (NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0)
        ON DUPLICATE KEY UPDATE items = items + 1, size = size + VALUES(size),
            partial_items = partial_items + VALUES(partial_items), root_key = VALUES(root_key),
            owner_id = VALUES(owner_id), owner = VALUES(owner);
    END IF;
END

CREATE TRIGGER trash_usage_delete AFTER DELETE ON trash_items FOR EACH ROW
BEGIN
    IF OLD.state = 'trash' THEN
        UPDATE trash_usage SET items = items - 1, size = size - OLD.size,
            partial_items = partial_items - (OLD.size_complete = 0)
         WHERE location_uid = OLD.location_uid AND base = OLD.base;
        DELETE FROM trash_usage WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
    END IF;
END

CREATE TRIGGER trash_usage_update AFTER UPDATE ON trash_items FOR EACH ROW
BEGIN
    IF OLD.state = 'trash' THEN
        UPDATE trash_usage SET items = items - 1, size = size - OLD.size,
            partial_items = partial_items - (OLD.size_complete = 0)
         WHERE location_uid = OLD.location_uid AND base = OLD.base;
    END IF;
    IF NEW.state = 'trash' THEN
        INSERT INTO trash_usage (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
        VALUES (NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size, NEW.size_complete = 0)
        ON DUPLICATE KEY UPDATE items = items + 1, size = size + VALUES(size),
            partial_items = partial_items + VALUES(partial_items);
    END IF;
    DELETE FROM trash_usage WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
END
