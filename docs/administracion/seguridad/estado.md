# Estado de la seguridad

![Seguridad → Estado de la seguridad: las cifras clave y la lista de comprobación](../../img/admin/estado-seguridad.webp)

*Seguridad → Estado de la seguridad* es el tablero de la seguridad, de solo lectura:

- **Cifras de un vistazo:** vulnerabilidades conocidas de las bibliotecas (y la peor), IPs bloqueadas ahora (y cuántas
  automáticamente), intentos fallidos de inicio de sesión en las últimas 24 horas (y bloqueos), sesiones abiertas (y
  de administradores), cuentas con contraseña que tienen la verificación en dos pasos y tokens de API vigentes. Cada
  cifra lleva a su página.
- **Lista de comprobación:** HTTPS y la dirección pública, el rol de las cuentas nuevas (solo si es *Administrador*:
  entonces es un problema), la verificación en dos pasos de los administradores y de
  los usuarios, las reglas de las contraseñas, la protección contra quien prueba contraseñas, los tokens de API (sin
  caducidad o sin usar), la unidad de red (si admite la contraseña de la cuenta), las copias (automáticas, recientes y
  fuera del servidor), la auditoría (si sale a un SIEM), la clave de los secretos y las vulnerabilidades de las
  bibliotecas. Cada punto dice **A corregir**, **A revisar**, **Bien** o **Para tu información** (lo que depende de la
  organización, como tener un SIEM), por qué, y lleva a la página donde se cambia. Lo grave sale arriba.
- **Últimos sucesos de seguridad:** lo último de la auditoría con nivel *warning* o más grave (contraseñas y códigos
  equivocados, bloqueos, IPs bloqueadas, accesos denegados…), con un enlace a la auditoría filtrada.
