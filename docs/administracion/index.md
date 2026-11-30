# La administración

La barra lateral tiene el [*Inicio*](../uso/inicio.md) de cada persona, *Archivos*, *Recientes* y *Papelera* y, para los administradores, el **Resumen** y cuatro zonas. Cada zona tiene un submenú a la izquierda (arriba en pantallas estrechas). **Esta documentación sigue el mismo orden**, y cada pantalla de la administración lleva un enlace **Ayuda** a su página.

El **Resumen** es lo primero que ve un administrador. El número rojo de la barra lateral cuenta los avisos que necesitan atención (secreto de Entra ID a punto de caducar, carpetas que no existen, copias automáticas que no se hacen, problemas de red…), y una línea encima de cada vista dice cuáles son. Tiene **cinco vistas**, que se eligen arriba; la que eliges se recuerda:

- **Por zonas** (la de serie): una tarjeta por zona con su estado (*En orden*, *A revisar*, *Atención*), lo que más se hace y la actividad reciente contada en frases («ana subió Proyectos/plan.pdf»).
- **Pendientes**: cada aviso como algo por hacer, de lo urgente (*Ahora*) a las *Sugerencias*, con su botón. Lo que no es urgente se puede **posponer** 1, 7 o 30 días: deja de salir para ti (en el número de la barra lateral también) hasta entonces, no para los demás administradores. Al lado, el programador de mantenimiento y lo pospuesto, que se puede volver a enseñar.
- **Tendencias**: la actividad de los últimos 7 o 30 días, día a día, sacada de la auditoría: entradas, lo subido, las entradas fallidas, el espacio usado en el servidor, los archivos subidos por día y quién más trabaja con archivos.
- **Espacio**: cada disco del servidor que usa StorageWeb y cada [ubicación](sistema/ubicaciones.md) con lo que le queda (y, con unos días de historia, cuántos días quedan al ritmo de ahora), las cuotas de más llena a menos, las copias de seguridad (también la de fuera del servidor y la próxima), la papelera y los enlaces activos.
- **Seguridad**: la lista de comprobación de [*Estado de la seguridad*](seguridad/estado.md) (lo que falta y lo que está en orden), quién intenta entrar, la verificación en dos pasos, la API y la unidad de red, y la auditoría.

Las ubicaciones remotas no se consultan al abrir el Resumen: lo hace una vez al día la tarea [*Espacio del almacenamiento*](sistema/mantenimiento.md), que también guarda la historia del espacio usado. Los discos del servidor sí se miran al momento.

| Zona | Páginas de la aplicación | Documentación |
|---|---|---|
| **Personas** | Usuarios · Grupos · Sesiones y tokens | [Usuarios](personas/usuarios.md) · [Grupos](personas/grupos.md) · [Roles y permisos](personas/roles.md) · [Sesiones y tokens](personas/sesiones.md) · [PAM](personas/pam.md) · [Microsoft Entra ID](personas/entra-id.md) |
| **Acceso** | Carpetas compartidas · Matriz de accesos · Enlaces para compartir · Roles · Carpetas personales · Cuotas | [Carpetas compartidas](acceso/carpetas.md) · [Enlaces para compartir](acceso/enlaces.md) · [Cuotas](acceso/cuotas.md) |
| **Seguridad** | Estado de la seguridad · Vulnerabilidades · Inicio de sesión · Contraseñas · Reglas de bloqueo · API y unidad de red · IPs bloqueadas · Auditoría · Registro de auditoría | [Estado](seguridad/estado.md) · [Contraseñas](seguridad/contrasenas.md) · [Verificación en dos pasos](seguridad/verificacion.md) · [Intentos fallidos y bloqueo de IPs](seguridad/intentos.md) · [Secretos guardados](seguridad/secretos.md) · [Auditoría y SIEM](seguridad/auditoria.md) · [Vulnerabilidades](seguridad/vulnerabilidades.md) |
| **Sistema** | General y marca · Red y HTTPS · Ubicaciones · Carpetas del servidor · Archivos y explorador · Papelera · Vista previa · Copias de seguridad · Mantenimiento · Monitorización · Información | [General y marca](sistema/general.md) · [Almacenamiento y ubicaciones](sistema/ubicaciones.md) · [Carpetas del servidor](sistema/carpetas-del-servidor.md) · [Archivos ocultos](sistema/ocultos.md) · [Papelera](sistema/papelera.md) · [Copias de seguridad](sistema/copias.md) · [Mantenimiento](sistema/mantenimiento.md) · [Monitorización](sistema/monitorizacion.md) |

La instalación, `config.json` y HTTPS están en [Instalación](../instalacion/index.md); ponerlo en producción y resolver problemas, en [Operación](../operacion/produccion.md).

**Ajustes bloqueados:** lo que está en `config.json` o en una variable de entorno no se cambia desde la web. En el menú de cada zona, junto a la página, un candado dice cuántos ajustes suyos están así; arriba de la página, la lista de esos ajustes (con su variable de entorno o `config.json`) enlaza a cada uno, y el campo sale desactivado con su origen.

Cada página dice de qué tipo es:

- **Configuración · se aplica al guardar:** un formulario. La barra de guardar aparece al cambiar algo y dice cuántos cambios hay; el navegador avisa si sales sin guardar. Si un valor no es válido, el error sale junto al campo y no se guarda nada.
- **Operación · se aplica al momento:** acciones que se hacen al pulsar (cerrar sesiones, bloquear una IP, crear una copia, ejecutar una tarea de mantenimiento…).
- **Solo lectura:** *Información* y *Auditoría*.

Las direcciones de las secciones de ajustes no cambian (`/admin/settings/auth`, `/admin/settings/ips`…); `/admin/settings/shares` redirige a *Acceso → Carpetas compartidas*.

![El Resumen en la vista Por zonas: la línea de lo que necesita atención, una tarjeta por zona con su estado, tareas frecuentes y la actividad reciente en frases](../img/admin/resumen.webp)

## Buscador

**Ctrl+K** (o la tecla `/`) abre el buscador desde cualquier página. Encuentra páginas, ajustes, acciones frecuentes, usuarios, grupos y carpetas compartidas, sin distinguir mayúsculas ni tildes. Un ajuste lleva a su página, abre la pestaña que lo contiene y resalta el campo. Sin JavaScript, el cuadro del Resumen lleva a una página de resultados (`/admin/search?q=…`).

![El buscador (Ctrl+K) con los ajustes de cuotas](../img/admin/buscador.webp)
