# General

*Sistema → General* tiene lo regional: el **nombre de la aplicación**, el **idioma predeterminado** (`default_locale`: de forma predeterminada, español; el de quien no ha elegido uno y cuyo navegador no pide ninguno disponible) y la **zona horaria** (`timezone`: predeterminado: `Europe/Madrid`; vacía, la del sistema, que en Docker o con systemd es la variable `TZ`: en ella se enseñan todas las fechas de la web, que se guardan en UTC, y van las [tareas de mantenimiento que van a una hora](mantenimiento.md#a-una-hora); las exportaciones a CSV siguen en UTC).

Son tres tarjetas, cada una con su muestra, que sigue a lo escrito antes de guardar:

- **Nombre de la aplicación**: cómo queda en la pestaña del navegador, la barra lateral y el asunto de los avisos.
- **Idioma predeterminado**: una tarjeta por idioma, con unos textos de la web en él.
- **Zona horaria**: se busca por ciudad, país, nombre (`Europe/Madrid`) o diferencia con UTC (`+01`, `-05`), y cada zona sale con su diferencia y la hora de allí; al abrirlo sugiere la elegida, la del sistema (dejar el campo vacío), UTC y las del mismo país. Debajo, la hora de esa zona ahora, cómo se ven las fechas de la web, la próxima tarea de mantenimiento que va a una hora fija y que las exportaciones CSV van en UTC.

![Sistema → General: el nombre con su muestra, el idioma predeterminado y la zona horaria con la hora de allí](../../img/admin/general.webp)

Cómo se ve la web (tema, logo, color, tablas y el explorador predeterminado), en [Apariencia](apariencia.md).

Los ajustes de esta página también se pueden fijar en `config.json` o con variables de entorno (entonces salen bloqueados en la web): ver [Primera configuración](../../instalacion/configuracion.md) y la [lista de ajustes](../../referencia/configuracion.md).
