-- 017: el Inicio de cada persona (core/home.py): las piezas que eligió y su orden, como lista JSON de claves
-- («["dev","space","shares"]»). NULL = las de serie (cambian solas si se añaden piezas nuevas).
ALTER TABLE users ADD COLUMN home_widgets TEXT;
