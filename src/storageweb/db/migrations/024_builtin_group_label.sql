-- 024: el nombre visible y la descripción del grupo de serie (admins) se pueden cambiar. Vacíos (lo de serie) se
-- enseñan traducidos en el idioma de cada uno (core/groups.label/description); escritos, tal cual. El alta lo guardaba
-- como «Administrators»: eso era lo de serie, así que se vacía.
UPDATE groups SET label = '' WHERE builtin = 1 AND label = 'Administrators';
