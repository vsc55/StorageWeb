-- Las funciones que usan las consultas y que en PostgreSQL no hay o se llaman de otra manera (db/sql.py).

CREATE FUNCTION instr(text, text) RETURNS integer LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS
$$SELECT strpos($1, $2)$$;

-- Sin tildes ni mayúsculas, como text.fold. El orden "C" de las columnas solo sabe de mayúsculas en ASCII
CREATE FUNCTION sw_fold(text) RETURNS text LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS
$$SELECT replace(lower(regexp_replace(normalize($1, NFKD), '[\u0300-\u036f]', '', 'g') COLLATE "und-x-icu"), 'ß', 'ss')$$;
