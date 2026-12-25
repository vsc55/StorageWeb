# Contraseñas

Las reglas de las contraseñas de las cuentas locales están en *Seguridad → Contraseñas*. Se aplican al ponerlas
(crear la cuenta, cambiarla en *Mi perfil*, un administrador a otra persona o `storageweb-admin user-create`/
`user-password`); las que ya existen no se tocan. Se guardan con el hash scrypt de Werkzeug.

La página tiene arriba una **banda** con cómo está la política (la longitud, cuántas comunes se rechazan, cuántas
palabras prohibidas hay y si se miran las filtraciones): verde mientras se rechacen las contraseñas comunes y naranja
si no (con un punto en *Rechazadas*). Las filtraciones conocidas apagadas, que es como vienen (van a internet), no la
ponen en naranja: se dice en gris dentro del texto y *Filtraciones* lleva un punto gris, igual que en
[*Estado de la seguridad*](estado.md), donde salen como *Para tu información*. Debajo, cuatro pestañas:

- **Reglas**: la longitud, los caracteres distintos, los tipos obligatorios y el nombre de usuario.
- **Rechazadas**: las contraseñas comunes (con [su lista](#la-lista-de-contrasenas-comunes) al lado) y las palabras
  prohibidas.
- **Filtraciones**: [Have I Been Pwned](#filtraciones-conocidas), con cómo funciona en cuatro pasos.
- **Probar**: el probador (más abajo).

Las tres primeras son un mismo formulario: se guardan juntas con la barra de guardar de siempre (aparece con el primer
cambio; *Descartar* las deja como estaban). Lo que se hace con la lista de comunes (descargarla, subir una, volver a
la predeterminada) va al momento, sin la barra y sin recargar la página. Las direcciones de descarga y las palabras
prohibidas se escriben una a una: se añaden con Intro y se quitan con su ×; cada dirección sale en su fila, con el
nombre del archivo y el servidor (la dirección entera al pasar el ratón) y un botón para copiarla.

![Seguridad → Contraseñas, pestaña Rechazadas: la banda, las comunes y las palabras prohibidas, y la lista al lado](../../img/admin/contrasenas-rechazadas.webp)

Quien escribe una contraseña nueva (*Mi perfil → Seguridad*, un administrador en *Cambiar contraseña* de otra
cuenta o en *Nuevo usuario*, donde se usa el nombre de usuario que se está escribiendo) ve **mientras escribe** un
medidor con su fortaleza (de *Muy débil* a *Muy fuerte*; orientativa: una que no
cumple las reglas nunca pasa de *Débil*) y la lista de reglas con lo que se cumple y lo que no, las mismas que se
aplicarán al guardar (las de esa cuenta: la del nombre de usuario es la suya). La de las filtraciones no se comprueba
mientras se escribe (iría a internet en cada tecla): se dice que se comprueba al guardar. **Generar** pone una
contraseña aleatoria que cumple las reglas (al menos 20 caracteres o el mínimo, si es mayor, con letras, números y
símbolos y sin los que se confunden, como `l`, `I`, `O`, `0`, `1`), la enseña para poder copiarla y la escribe en los
dos campos. También se ve si la repetida coincide. Sin JavaScript, debajo del campo sale lo que se pide («Al menos 12
caracteres, con una mayúscula, un número.»).

![Seguridad → Contraseñas, pestaña Probar: regla por regla, por qué se rechazaría](../../img/admin/contrasenas.webp)

| Regla | Ajuste | Predeterminado |
|---|---|---|
| Longitud mínima (de 10 a 128; nunca menos de 10) | `security.password_min_length` | 10 |
| Caracteres distintos como mínimo (`aaaaaaaaaa`, `abababababab`) | `security.password_min_distinct` | 4 |
| Tipos obligatorios: minúscula, mayúscula, número, símbolo | `security.password_require` | ninguno |
| No contener el nombre de usuario (si tiene 4 letras o más; si no, no ser igual) | `security.password_reject_username` | sí |
| No contener ninguna **palabra prohibida** (la empresa, el servicio, la ciudad…) | `security.password_reject_words` | ninguna |
| No ser una de las **más comunes** | `security.password_reject_common` | sí |
| No aparecer en **filtraciones conocidas** (Have I Been Pwned) | `security.password_reject_breached` | no |

La pestaña *Probar*, en la misma página, dice regla por regla si una contraseña (y, con *Probar como*, un nombre
de usuario) se aceptaría con las reglas que hay en las otras pestañas, aunque aún no estén guardadas, y sin guardarla
en ningún sitio. A la derecha, **Las reglas de ahora** están siempre a la vista: en gris hasta que escribes (también
las apagadas, para ver qué no se comprueba), y luego cada una con ✓ o ✗ y el porqué, el veredicto junto al título y la
misma barra de fortaleza. Cada regla lleva a la pestaña donde se cambia y dice *sin guardar* si su campo ha cambiado.
Se actualiza sola mientras escribes (y al cambiar las reglas de las otras pestañas); las filtraciones conocidas, que
van a internet, solo al pulsar *Probar*. Lo que se escribe en el probador no cuenta como un cambio por guardar.
**Generar** pone una aleatoria que cumple esas reglas (las de la página, guardadas o no) y la prueba.

Lo que más protege es la longitud. Obligar a mezclar tipos de caracteres las hace más difíciles de recordar más que
de adivinar (así lo dice NIST SP 800-63B): por eso viene apagado.

## La lista de contraseñas comunes

De forma predeterminada, unas 19 000 de 10 caracteres o más (`1234567890`, `qwertyuiop`, `password123`, `contraseña`…), de
[SecLists](https://github.com/danielmiessler/SecLists) (licencia MIT). Viaja con StorageWeb y **no se consulta nada
fuera**; la genera `tools/common_passwords.py` desde un commit fijo y con su huella.

Se puede cambiar por una **lista propia** del servidor (`<data_dir>/common_passwords.txt`), desde la misma página o
con la CLI:

- **Descargar ahora** la junta de las direcciones de `security.password_common_urls` (de forma predeterminada, la versión actual de
  las mismas listas de SecLists: el millón de las más usadas, de las que se quedan las de 10 caracteres o más). Solo
  `https://`, con un tope de 64 MB; una dirección que redirige no se sigue (el error dice adónde lleva: escribe esa).
  Es la tarea de mantenimiento *Lista de contraseñas comunes*, en segundo plano y con su ventana de progreso (qué
  archivo descarga y, al acabar, cuántas tiene y si cambió). Para tenerla al día sin acordarse, se programa en
  [*Sistema → Mantenimiento → Programación*](../sistema/mantenimiento.md) (de forma predeterminada, *Nunca*: sale a internet y cambia
  la predeterminada por la descargada); la tarjeta de la lista dice cada cuánto se descarga sola, cuándo toca y lleva
  ahí (*Cambiar la programación…*).
- **Subir una lista**: un archivo de texto con una por línea (la de tu organización, o una descargada en otro
  equipo para un servidor sin internet); se suelta en la franja o se elige, y se sube sola.
- **Volver a la lista predeterminada** borra la propia (pregunta antes).

La tarjeta dice cuántas tiene la que se usa, si es la propia o la predeterminada y, la propia, cuándo se puso y de qué
archivos salió. En la [auditoría](../../referencia/auditoria.md) queda `common_passwords_updated` con los archivos y
cuántas tiene.

De cualquier lista solo se guardan las de 10 caracteres o más (las más cortas ya las rechaza la longitud), en
minúsculas y sin repetir. Para añadir unas pocas palabras propias, mejor *Palabras prohibidas*, que además rechaza
las contraseñas que las **contienen**.

```bash
sudo storageweb-admin common-passwords                 # cuál se usa y cuántas tiene
sudo storageweb-admin common-passwords --download      # de security.password_common_urls (o --url …)
sudo storageweb-admin common-passwords --file lista.txt
sudo storageweb-admin common-passwords --reset         # vuelve la predeterminada
```

## Filtraciones conocidas

Con *Rechazar las contraseñas que aparecen en filtraciones conocidas* se pregunta a
[Pwned Passwords](https://haveibeenpwned.com/Passwords), con más de 900 millones de contraseñas filtradas, al
ponerla. Solo se envían los **5 primeros caracteres de su SHA-1** (k-anonimato, con relleno en la respuesta): ni la
contraseña ni su hash completo salen del servidor. Necesita salida a `api.pwnedpasswords.com`; si no contesta, la
contraseña se acepta (las demás reglas siguen valiendo) y queda un aviso en el log.
