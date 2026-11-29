-- 012: a qué operación pertenece cada borrado (core/trash.py, vista «Por operaciones» de la papelera).
--
-- batch: el identificador de la tarea de «Eliminar» con varios elegidos (core/jobs.py) que lo mandó a la papelera;
-- NULL = se borró solo (un elemento desde la web, la unidad de red, VS Code). Lo borrado en la misma operación se ve
-- junto y se puede devolver de una vez («Deshacer este borrado»).
ALTER TABLE trash ADD COLUMN batch TEXT;
CREATE INDEX idx_trash_batch ON trash(batch);
