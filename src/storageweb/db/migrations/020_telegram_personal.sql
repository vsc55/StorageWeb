-- 020: el chat de Telegram de cada persona (su número), para sus avisos personales por Telegram. Lo pone el enlace
-- «Vincular Telegram» de Mi perfil → Notificaciones (la persona pulsa Iniciar en el bot); vacío = sin vincular.
ALTER TABLE users ADD COLUMN telegram_chat TEXT;
