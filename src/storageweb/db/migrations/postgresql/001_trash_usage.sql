-- Los disparadores de trash_usage (001_initial.sql) en PostgreSQL: los tres llaman a la misma función.
-- Una línea en blanco separa cada orden de la siguiente.

CREATE FUNCTION trash_usage_follow() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' AND OLD.state = 'trash' THEN
        UPDATE trash_usage SET items = items - 1, size = size - OLD.size,
            partial_items = partial_items - CASE WHEN OLD.size_complete = 0 THEN 1 ELSE 0 END
         WHERE location_uid = OLD.location_uid AND base = OLD.base;
    END IF;
    IF TG_OP <> 'DELETE' AND NEW.state = 'trash' THEN
        INSERT INTO trash_usage (location_uid, base, root_key, owner_id, owner, items, size, partial_items)
        VALUES (NEW.location_uid, NEW.base, NEW.root_key, NEW.owner_id, NEW.owner, 1, NEW.size,
                CASE WHEN NEW.size_complete = 0 THEN 1 ELSE 0 END)
        ON CONFLICT (location_uid, base) DO UPDATE SET items = trash_usage.items + 1,
            size = trash_usage.size + excluded.size, partial_items = trash_usage.partial_items + excluded.partial_items,
            root_key = excluded.root_key, owner_id = excluded.owner_id, owner = excluded.owner;
    END IF;
    IF TG_OP <> 'INSERT' THEN
        DELETE FROM trash_usage WHERE location_uid = OLD.location_uid AND base = OLD.base AND items <= 0;
    END IF;
    RETURN NULL;
END;
$$

CREATE TRIGGER trash_usage_insert AFTER INSERT ON trash_items
    FOR EACH ROW EXECUTE FUNCTION trash_usage_follow()

CREATE TRIGGER trash_usage_delete AFTER DELETE ON trash_items
    FOR EACH ROW EXECUTE FUNCTION trash_usage_follow()

CREATE TRIGGER trash_usage_update AFTER UPDATE OF state, size, size_complete ON trash_items
    FOR EACH ROW EXECUTE FUNCTION trash_usage_follow()
