-- 013: fuera de «Recientes» lo que la 012 trajo de la auditoría y ya estaba eliminado para siempre (ese archivo o una
-- carpeta que lo tenía, borrados después de la última vez que se abrió). Sin esto, la página lo iba quitando al verlo
-- (core/trash/recent.py), unos cuantos cada vez. Lo que se volvió a abrir después de eliminarlo (otro archivo con el
-- mismo nombre) se queda. En la carpeta personal, la papelera de su dueño; en una compartida, la de la carpeta.
DELETE FROM recent
WHERE EXISTS (
    SELECT 1 FROM trash t
    WHERE t.state = 'purged' AND t.root = recent.root
      AND t.owner_id IS (CASE WHEN recent.root = 'home' THEN recent.user_id END)
      AND (t.rel = recent.rel OR substr(recent.rel, 1, length(t.rel) + 1) = t.rel || '/')
      AND t.deleted_at >= recent.ts
);
