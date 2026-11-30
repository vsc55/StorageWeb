# La papelera

Borrar (web, unidad de red, VS Code) **mueve** el archivo o la carpeta, con todo lo de dentro, a `.sw-trash/` dentro de
la misma carpeta de StorageWeb (la personal o cada compartida), en el mismo almacenamiento. `.sw-trash` no existe para
nadie: no se lista, no se abre, no se descarga, no se puede crear ni renombrar (tampoco por la unidad de red, los
enlaces o la búsqueda) y no va en los ZIP. Cada borrado se apunta en la base de datos (dónde estaba, quién, cuándo,
cuánto ocupa). Lo que se **sobrescribe** (guardar encima, subir con el mismo nombre, mover o copiar un archivo encima
de otro por la unidad de red) no va a la papelera; mover algo a otra carpeta de StorageWeb tampoco (no es un borrado).
Una **carpeta sustituida** sí (ver el aviso de abajo).

!!! warning "Sustituir una carpeta la elimina entera, con todo lo que tiene dentro"
    Por la unidad de red (WebDAV) y en VS Code, **mover o copiar una carpeta encima de otra con el mismo nombre y
    elegir *Reemplazar*** no mezcla las dos: **elimina la carpeta de destino entera**, con todo lo que tenía dentro
    (también lo que habían dejado otras personas en una carpeta compartida), y pone la nueva en su lugar. Es lo que
    manda el estándar de WebDAV (RFC 4918: `COPY` y `MOVE` con `Overwrite: T` hacen antes un `DELETE` del destino).

    Ejemplo: la carpeta `Proyecto` tiene `A.txt`, `B.txt` y `C.txt`. Se copia encima otra `Proyecto` con `B.txt` y
    `C.txt` y se elige *Reemplazar*: queda **solo** `B.txt` y `C.txt` nuevos; **`A.txt` desaparece**.

    - Con **Las carpetas sustituidas van a la papelera** (`trash.replaced_folders`, *Sistema → Papelera*, **encendido
      de serie**) la carpeta sustituida va a la papelera de su carpeta de StorageWeb y se puede **restaurar** entera,
      con `A.txt`. En la auditoría queda como `delete` con detalle `webdav:replaced:trash`.
    - **Apagado**, o en una carpeta sin papelera, **se elimina para siempre al momento** y no hay forma de
      recuperarla (salvo una copia de seguridad del almacenamiento). Queda como `delete` con `webdav:replaced`.
      Ojo: así, quien tiene permiso para eliminar puede borrar para siempre una carpeta entera aunque no pueda
      *Eliminar para siempre* (eso queda solo para administradores y quien ve la papelera).
    - Los **archivos** sustituidos (mover o copiar un archivo encima de otro, subir o guardar encima) **no van nunca
      a la papelera**: la versión anterior se pierde. Si no, la papelera se llenaría de versiones (la sincronización de
      VS Code y Office guardan encima continuamente).
    - **Combinar** carpetas (lo que ofrece el Explorador de Windows: *¿Combinar?*) no es sustituir: el Explorador
      copia archivo por archivo, así que solo se sustituyen los que coinciden (`B.txt` y `C.txt`) y `A.txt` se queda.
    - Mover o copiar **sobre sí misma**, dentro de sí misma o **encima de la carpeta que la contiene** se rechaza
      siempre (403, motivo `same_path`), y en Windows, macOS o SMB `caso.txt` y `CASO.txt` son el mismo archivo.

Ajustes en *Sistema → Papelera* (`trash.*`):

- **Papelera** (`trash.enabled`), **en las carpetas personales** (`trash.home`) y en cada carpeta compartida (casilla
  *Papelera en esta carpeta* de su ficha, `storage.shares[].trash`). Sin papelera, borrar elimina al momento (lo que ya
  estaba en ella se queda y caduca).
- **Cuenta para la cuota** (`trash.counts_quota`, apagado de serie): si no cuenta, borrar libera la cuota al momento y
  restaurar necesita que quepa.
- **Las carpetas sustituidas van a la papelera** (`trash.replaced_folders`, encendido de serie): una carpeta que
  desaparece al mover o copiar otra encima con *Reemplazar* (unidad de red, VS Code) va a la papelera en vez de
  eliminarse para siempre. Ver el aviso de arriba.
- **Limpieza** (cada hora): lo borrado hace más de `trash.keep_days` días (30 de serie) y, mientras la papelera de una
  carpeta pase de `trash.max_percent` (de su cuota; sin cuota, del tamaño de su almacenamiento, que no se sabe en S3 ni
  Azure) o de `trash.max_mb`, lo más antiguo. `0` = sin ese límite; los tres a `0`, no se elimina nada solo.
- **Comprobación** (una vuelta completa al día): lo apuntado que ya no está (alguien lo borró a mano del disco, el
  bucket o el NAS) sale de la papelera (`trash_missing` en la auditoría) y lo que hay en `.sw-trash/` sin apuntar (por
  ejemplo, tras restaurar una copia de la base de datos) vuelve como una entrada más, en la raíz de su carpeta
  (`trash_adopted`). Si la carpeta no está o el almacenamiento no responde (un disco desmontado, una caída), no se toca
  nada. En el disco mira además que dentro siga lo borrado; en un almacenamiento remoto, que esté su carpeta. No
  confunde lo que pasa a la vez: lo que llegó a `.sw-trash/` hace menos de una hora no se adopta (puede ser un borrado
  que todavía se está copiando, en S3 o Azure) y lo que dio por desaparecido y vuelve a estar (un disco que no
  respondía) vuelve a la papelera, nunca se borra.

![Sistema → Papelera, pestaña Lo que hay en la papelera: cuánto hay, la limpieza y cada carpeta frente a su límite](../../img/admin/papelera.webp)

## Con muchos elementos

La papelera está pensada para millones de elementos sin que nada lea todo de golpe:

- **En el almacenamiento**, cada borrado va a `.sw-trash/<ab>/<uid>/` (`ab` = los dos primeros caracteres de su
  identificador): nunca millones de carpetas en un mismo sitio.
- **La página** pinta solo un trozo (*Archivos → Elementos por página*, `storage.page_size`) y carga el siguiente al
  bajar (*Mostrar más*); se ordena y se busca en la base de datos. Lo de dentro de una carpeta borrada se lista del
  almacenamiento, como en el explorador, y se pinta por trozos igual.
- **Lo que ocupa cada papelera** se lleva al día en la base de datos (tabla `trash_places`): el límite de tamaño, las
  barras y el aviso del *Resumen* no recorren nada.
- **Una carpeta enorme** se mide al borrarla como mucho 2 segundos; si no da tiempo, su tamaño sale como «≥ …» y la
  tarea `trash_measure` (cada hora, como mucho 2 minutos y siguiendo donde se quedó) termina de medirla; si ni así,
  se queda la mayor medida, todavía «≥».
- **Vaciar** y eliminar para siempre una carpeta son tareas en segundo plano con su barra (como borrar varios), y vaciar
  deja una sola entrada en la auditoría con cuántos (`trash_emptied`); la limpieza, igual (`trash_cleaned`).
- **La limpieza y la comprobación** van por tandas de como mucho 2 minutos por hora y siguen donde se quedaron: no
  paran las demás tareas de mantenimiento.

El *Resumen* de la administración dice cuánto hay en la papelera (y cuántas carpetas están casi llenas) y tiene la
tarea frecuente *Restaurar algo borrado*. La pestaña *Lo que hay* resume cuánto hay (elementos, espacio y carpetas), cómo está la limpieza y si cuenta para la
cuota, y cada carpeta con su papelera frente a su límite. Cuando una pasa del 90 % de su límite, lo avisa ahí y en el
*Resumen* de la administración: la limpieza empezará a eliminar lo más antiguo. La barra de cada carpeta frente a su límite se ve en la carpeta personal propia; en las compartidas,
solo los administradores (es lo que borran todos). Quién la ve es el permiso *Ver la papelera*
del rol ([Usuarios, roles y permisos](../personas/roles.md#permisos-sobre-archivos)); los administradores ven la de
todas, también la de las carpetas personales de cuentas que ya no existen.

En **S3 y Azure** no hay renombrar: mandar a la papelera es copiar cada objeto y borrarlo, así que una carpeta grande
tarda (la confirmación lo avisa, y la ficha de la carpeta y la página de ajustes también; desde la web se hace como
tarea en segundo plano). En el disco, SMB, SFTP, FTP y WebDAV es un renombrado.
