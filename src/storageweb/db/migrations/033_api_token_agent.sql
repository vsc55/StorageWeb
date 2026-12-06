-- Aplicaciones y API → Ahora: con qué programa se usó cada token la última vez (su User-Agent, recortado): «Con qué
-- se conectan» (el Explorador de Windows, el Finder, rclone…) sin guardar cada petición.
ALTER TABLE api_tokens ADD COLUMN last_agent TEXT;
