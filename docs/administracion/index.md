# La administración

La barra lateral tiene el [*Inicio*](../uso/inicio.md) de cada persona, *Archivos*, *Recientes* y *Papelera* y, para los administradores, el **Resumen** y cuatro zonas. Cada zona tiene un submenú a la izquierda (arriba en pantallas estrechas), con un icono por página; **‹** junto al nombre de la zona lo **pliega** a solo el icono y un nombre corto debajo (unos 90 px, para que la página tenga más sitio) y lo vuelve a desplegar. Se recuerda en tu cuenta, para todas las zonas. **Esta documentación sigue el mismo orden**, y las pantallas de la administración llevan un botón **Ayuda** arriba a la derecha que abre su página.

El **Resumen** es lo primero que ve un administrador. El número rojo de la barra lateral cuenta los avisos que necesitan atención (secreto de Entra ID a punto de caducar, carpetas que no existen, copias automáticas que no se hacen, problemas de red…), y una línea encima de cada vista dice cuáles son. Tiene **cinco vistas**, que se eligen arriba; la que eliges se recuerda:

- **Por zonas** (la predeterminada): una tarjeta por zona con su estado (*En orden*, *Por revisar*, *Atención*), lo que más se hace y la actividad reciente contada en frases («ana subió Proyectos/plan.pdf»). La de *Seguridad* dice también lo que hay por revisar en [Integridad](seguridad/integridad.md) y cuánto lleva comprobado; la de *Sistema*, cómo va el [índice de búsqueda](sistema/buscador.md#ahora) (el % de carpetas miradas, *al día*, y cuándo terminó su última vuelta).
- **Pendientes**: cada aviso como algo por hacer, de lo urgente (*Ahora*) a las *Sugerencias*, con su botón. Lo que no es urgente se puede **posponer** 1, 7 o 30 días: deja de salir para ti (en el número de la barra lateral también) hasta entonces, no para los demás administradores. Al lado, el programador de mantenimiento y lo pospuesto, que se puede volver a enseñar.
- **Tendencias**: la actividad de los últimos 7 o 30 días, día a día, sacada de la auditoría: entradas, lo subido, las entradas fallidas, el espacio usado en el servidor, los archivos subidos por día y quién más trabaja con archivos.
- **Espacio**: cada disco del servidor que usa StorageWeb y cada [ubicación](sistema/ubicaciones.md) con lo que le queda (y, con unos días de historial, cuántos días quedan al ritmo de ahora), las cuotas de más llena a menos, las copias de seguridad (también la de fuera del servidor y la próxima), la papelera y los enlaces activos.
- **Seguridad**: la lista de comprobación de [*Estado de la seguridad*](seguridad/estado.md) (lo que falta y lo que está en orden), quién intenta entrar, la verificación en dos pasos, la API y la unidad de red, la auditoría e [Integridad](seguridad/integridad.md) (lo que hay por revisar, cuánto de la vuelta lleva comprobado y cómo va el índice del que depende).

**Los puntos del menú de la zona** salen de esos mismos avisos: una página lleva un **punto rojo** si tiene alguno
que necesita atención y un **punto ámbar** si hay algo que hacer en ella sin prisa (un aviso informativo). Así
coinciden con lo que la propia página enseña en su banda o en el punto de sus pestañas: lo que pone una página en
rojo es un aviso; lo que la pone en naranja, un informativo con punto. Algunos ejemplos:

- **Rojo**: una ubicación que no conecta en su última prueba, una credencial que no entra donde se usa, una carpeta
  del disco del servidor fuera de las permitidas, un método de inicio de sesión encendido que no funciona aquí, un componente
  que falta o el esquema de la base de datos atrasado.
- **Ámbar**: sin dirección pública, el disco del servidor sin carpetas permitidas, la papelera que solo ven los
  administradores, el bloqueo automático apagado, bloqueos por revisar o cuentas bloqueadas, los avisos de bloqueos
  sin canal, tareas de mantenimiento cuya última ejecución salió mal o el programador parado, métricas que nadie lee,
  contraseñas comunes sin comprobar, miniaturas sin Pillow, cuentas que deben la verificación en dos pasos o lo que
  les falta a las aplicaciones y a VS Code.

Lo que se ve en dos páginas pone el punto en las dos (un servicio cerrado, en *Bloqueos* y en *Mantenimiento*; una
carpeta compartida que no existe, en *Carpetas compartidas*, *Archivos* y, si está en el disco, *Almacenamiento*).
Un aviso pospuesto deja de poner su punto para quien lo pospuso.

Las ubicaciones remotas no se consultan al abrir el Resumen: lo hace una vez al día la tarea [*Espacio del almacenamiento*](sistema/mantenimiento.md), que también guarda el historial del espacio usado. Los discos del servidor sí se miran al momento.

![El menú de la zona plegado: cada página con su icono y un nombre corto](../img/admin/menu-plegado.webp)

| Zona | Páginas de la aplicación | Documentación |
|---|---|---|
| **Personas** | Usuarios · Grupos · Sesiones y tokens | [Usuarios](personas/usuarios.md) · [Grupos](personas/grupos.md) · [Roles y permisos](personas/roles.md) · [Sesiones y tokens](personas/sesiones.md) · [PAM](personas/pam.md) · [Microsoft Entra ID](personas/entra-id.md) |
| **Acceso** | Carpetas compartidas (Lista · Matriz) · Enlaces para compartir · Roles · Carpetas personales · Cuotas | [Carpetas compartidas](acceso/carpetas.md) · [Enlaces para compartir](acceso/enlaces.md) · [Cuotas](acceso/cuotas.md) |
| **Seguridad** | Estado de la seguridad · Vulnerabilidades · Integridad · Inicio de sesión · Contraseñas · Bloqueos · API y WebDAV · Auditoría | [Estado](seguridad/estado.md) · [Contraseñas](seguridad/contrasenas.md) · [Verificación en dos pasos](seguridad/verificacion.md) · [Intentos fallidos y bloqueo de IPs](seguridad/intentos.md) · [Secretos guardados](seguridad/secretos.md) · [Auditoría y SIEM](seguridad/auditoria.md) · [Vulnerabilidades](seguridad/vulnerabilidades.md) · [Integridad](seguridad/integridad.md) |
| **Sistema** | General · Apariencia · Red y HTTPS · Almacenamiento · Archivos · Buscador · Papelera · Vista previa · Copias de seguridad · Mantenimiento · Monitorización · Información | [General](sistema/general.md) · [Apariencia](sistema/apariencia.md) · [Almacenamiento y ubicaciones](sistema/ubicaciones.md) · [El disco del servidor](sistema/ubicaciones.md#el-disco-del-servidor) · [Archivos](sistema/archivos.md) · [Buscador](sistema/buscador.md) · [Papelera](sistema/papelera.md) · [Vista previa](sistema/vista-previa.md) · [Copias de seguridad](sistema/copias.md) · [Mantenimiento](sistema/mantenimiento.md) · [Monitorización](sistema/monitorizacion.md) |

La instalación, `config.json` y HTTPS están en [Instalación](../instalacion/index.md); ponerlo en producción y resolver problemas, en [Operación](../operacion/produccion.md).

**Ajustes bloqueados:** lo que está en `config.json` o en una variable de entorno no se cambia desde la web. En el menú de cada zona, junto a la página, un candado dice cuántos ajustes suyos están así; arriba de la página, la lista de esos ajustes (con su variable de entorno o `config.json`) enlaza a cada uno, y el campo sale desactivado, con una raya gris discontinua a la izquierda y un candado que dice de dónde sale.

**Ajustes cambiados:** un campo con un valor distinto del predeterminado lleva una **raya de color a la izquierda** (al pasar el ratón dice cuál es el predeterminado) y, al final de la línea de su título, **↺** para volver al predeterminado: el campo lo toma al momento y se aplica al guardar, como cualquier cambio (*Descartar* lo deshace). Un secreto guardado lleva una papelera en su lugar, que pregunta antes de borrarlo.

**Qué es cada ajuste (ⓘ):** todos los campos llevan **ⓘ** al final de la línea de su título. Abre una ficha con:

- lo que hace (el mismo texto que la [referencia de configuración](../referencia/configuracion.md)) y su ruta (`preview.max_mb`), para copiarla;
- el valor de ahora, el predeterminado, de qué tipo es, qué valores admite (las opciones de un desplegable o los límites de un número) y en qué página está;
- **cómo fijarlo fuera de la web**, en pestañas *config.json*, *Variable de entorno* y *Docker Compose*, con el valor de ahora ya puesto y *Copiar*. Si ya lo fija `config.json` o el entorno, dice cuál y cómo volver a cambiarlo desde la web. Un secreto nunca se enseña: dice cómo cifrarlo con `storageweb secret-encrypt`.

La ficha sale en una ventana centrada; el botón de su cabecera la pasa a un **panel a la derecha**, que se queda abierto al pulsar ⓘ en otro campo. El navegador recuerda cuál prefieres.

**Ajustes sí/no:** se ven como filas con un interruptor, juntas en una lista: el texto y su explicación a la izquierda; ⓘ, ↺ y el interruptor a la derecha. Si uno depende de otro (en *Vista previa*, ver las imágenes o los PDF necesita *Abrir los archivos en el navegador*), con el otro apagado sale atenuado, dice por qué y no se puede cambiar.

En una misma página puede haber ajustes y acciones:

- **Los ajustes se aplican al guardar.** La barra de guardar aparece al cambiar algo y dice cuántos cambios hay; el navegador avisa si sales sin guardar. Si un valor no es válido, el error sale junto al campo y no se guarda nada.
- **Las acciones se aplican al momento** (cerrar sesiones, bloquear una IP, crear una copia, ejecutar una tarea de mantenimiento, descargar la lista de contraseñas comunes…), sin recargar la página: responden con un aviso o, si tardan, con una ventana de progreso.
- Las páginas que solo enseñan llevan **Solo lectura** junto al título: el *Resumen*, *Estado de la seguridad*, *Información* y *Auditoría*.

Cada página de ajustes tiene su dirección (`/admin/settings/auth`, `/admin/settings/blocking`…).

![El Resumen en la vista Por zonas: la línea de lo que necesita atención, una tarjeta por zona con su estado, tareas frecuentes y la actividad reciente en frases](../img/admin/resumen.webp)

## Buscador

**Ctrl+K** (o la tecla `/`) abre el buscador desde cualquier página. Encuentra páginas, ajustes, acciones frecuentes, usuarios, grupos y carpetas compartidas, sin distinguir mayúsculas ni tildes. Un ajuste lleva a su página, abre la pestaña que lo contiene y resalta el campo. Sin JavaScript, el cuadro del Resumen lleva a una página de resultados (`/admin/search?q=…`).

![El buscador (Ctrl+K) con los ajustes de cuotas](../img/admin/buscador.webp)
