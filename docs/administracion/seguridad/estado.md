# Estado de la seguridad

![Seguridad → Estado de la seguridad: las cifras clave y la lista de comprobación](../../img/admin/estado-seguridad.webp)

*Seguridad → Estado de la seguridad* es el tablero de la seguridad, de solo lectura. La página **se pone al día sola** (cada `storage.live_seconds` mientras está a la vista) con cada suceso de nivel advertencia o superior, los ajustes que se guardan, los tokens que se crean o revocan, los cambios de la verificación en dos pasos, los bloqueos y un resultado nuevo de vulnerabilidades; cambian solo las cifras, los gráficos y las listas con algo nuevo, y lo que estés escribiendo o tengas desplegado se queda como está (si lo que cambia es justo eso, avisa con *Actualizar*).


- **La barra de arriba** dice cómo está todo de un vistazo: en rojo si hay algo **a corregir**, en naranja si hay algo
  **a revisar** y en verde si todo está bien, con cuántas comprobaciones están bien y una raya que las reparte por
  colores.
- **Cifras de un vistazo**, cuatro por fila: vulnerabilidades conocidas de las bibliotecas (y la peor), lo que
  *Integridad* tiene por revisar, cuentas con contraseña que tienen la verificación en dos pasos, intentos fallidos de
  inicio de sesión en las últimas 24 horas (y bloqueos), IPs bloqueadas ahora (y cuántas automáticamente), sesiones
  abiertas (y de administradores), tokens de API vigentes y la **última copia de seguridad** (cuánto hace y cada cuánto
  se hace sola). Una cifra que pide atención lleva el borde de su color. Cada cifra lleva a su página.
- **Lista de comprobación:** HTTPS y la dirección pública, el rol de las cuentas nuevas (solo si es *Administrador*:
  entonces es un problema), la verificación en dos pasos de los administradores y de
  los usuarios, las reglas de las contraseñas, la protección contra quien prueba contraseñas, los tokens de API (sin
  caducidad o sin usar), la unidad de red (si admite la contraseña de la cuenta), los enlaces para compartir, las copias (automáticas, recientes y
  fuera del servidor), la auditoría (si sale a un SIEM), la clave de cifrado, *Integridad* y las vulnerabilidades de las
  bibliotecas. Van **por grupos**: *A corregir* y *Por revisar* abiertos; *Para tu información* (lo que depende de la
  organización, como tener un SIEM) y *Bien*, plegados (se abren con un clic). Cada punto dice por qué y lleva a la
  página donde se cambia.
- **Últimos sucesos de seguridad**, al lado: lo último de la auditoría con nivel *warning* o más grave (contraseñas y
  códigos equivocados, bloqueos, IPs bloqueadas, accesos denegados, lo que *Integridad* puso en cuarentena…), cada uno
  en una frase, con desde dónde, en una cronología por días como las de *Ahora* (rojo si es un error o algo crítico);
  con un enlace a la auditoría filtrada.
