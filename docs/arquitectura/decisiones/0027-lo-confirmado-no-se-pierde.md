# 0027. Lo que se confirma no se pierde en un corte

- **Estado:** Aceptada
- **Fecha:** 2026-12-29

## Contexto

Con `synchronous = NORMAL`, SQLite en modo WAL hace más del triple de escrituras con ocho hilos. A cambio, en un corte de luz puede perder las últimas transacciones, aunque ya se haya contestado que estaban hechas. La base no se estropea, pero un usuario ve desaparecer lo que se le confirmó.

Tampoco basta con la base de datos. Hoy un archivo subido se escribe y se renombra, pero no se pide al sistema que lo lleve al disco (`fsync`): tras un corte, la fila puede estar y el archivo, no. Y mover un archivo y mover sus enlaces para compartir son dos pasos que un corte puede dejar a medias.

## Decisión

**Cada base de datos, según lo que valen sus datos:**

| Base de datos | Diario | `synchronous` | Por qué |
|---|---|---|---|
| Principal | WAL | `FULL` | Lo que se confirma se conserva |
| Índice de *Buscar* | WAL | `NORMAL` | Se rehace. Como mucho se pierde lo último, y la siguiente pasada lo repone |
| Otra que se pueda rehacer | WAL | Se mide | Solo si se nota |

- Se puede cambiar el de la principal con un ajuste avanzado del archivo de configuración, que explica qué se arriesga.
- El modo WAL necesita un disco del propio equipo. En uno de red se avisa, y no se confía en él.

**Los archivos, igual que la base:**

- Un archivo que se guarda se lleva al disco antes de ponerlo en su sitio, y en Linux también su carpeta. En una ubicación remota vale la confirmación de su servidor.
- **Orden:** primero el archivo, después la base de datos y, al final, la respuesta. Un corte deja como mucho un archivo sin apuntar, que se ve, y nunca un apunte sin archivo.
- **Lo que mueve o renombra** apunta antes lo que va a hacer y lo borra al terminar. Mientras dura, renueva su apunte; el que lleva minutos sin renovarse es de un servidor que se cortó: se mira en qué quedó y se termina. Así, uno que comparte la base de datos no toca lo que otro está haciendo.
- La papelera y la cuota ya se recuperan solas: `trash_check` y la medida periódica.

## Alternativas consideradas

- **`NORMAL` en todo:** más rápido, pero pierde en silencio lo que ya se confirmó.
- **Primero la base de datos y después el archivo:** un corte dejaría enlaces y favoritos que no llevan a nada.
- **No hacer `fsync` de los archivos:** `FULL` daría una falsa seguridad.

## Consecuencias

- Asegurar un archivo cuesta. En el equipo de desarrollo: 1,3 ms más con 1 KB, 4 ms con 1 MB y 270 ms con 100 MB. Los discos mecánicos tardarán más; se puede desactivar con el mismo ajuste avanzado.
- Muchas escrituras pequeñas seguidas van más despacio que con `NORMAL`. Se compensa juntándolas en una transacción y sacando el índice de *Buscar* a su archivo.
- Un disco que dice que ha guardado sin haberlo hecho queda fuera de lo que se puede garantizar.
