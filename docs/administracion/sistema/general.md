# General y marca

*Sistema → General y marca* tiene el nombre de la aplicación, el idioma por defecto, la **zona horaria** (`timezone`: de serie, `Europe/Madrid`; vacía, la del sistema, que en Docker o con systemd es la variable `TZ`: en ella se enseñan todas las fechas de la web, que se guardan en UTC, y van las [tareas de mantenimiento que van a una hora](mantenimiento.md#a-una-hora); las exportaciones a CSV siguen en UTC), el **color principal**, el **logo** (sustituye al cubo de serie en la barra lateral, el inicio de sesión y la pestaña del navegador) y la **imagen del inicio de sesión**: una de las cinco ilustraciones de serie, que toman el color principal, *Aleatoria* para una distinta en cada carga, o una foto propia que se sube ahí mismo.

![Sistema → General y marca: aplicación, color principal, logo e imagen del inicio de sesión](../../img/admin/marca.webp)

Los ajustes de esta página también se pueden fijar en `config.json` o con variables de entorno (entonces salen bloqueados en la web): ver [Primera configuración](../../instalacion/configuracion.md) y la [lista de ajustes](../../referencia/configuracion.md).
