# La papelera

Borrar (web, WebDAV, VS Code) **mueve** el archivo o la carpeta, con todo lo de dentro, a `.sw-trash/` dentro de
la misma carpeta de StorageWeb (la personal o cada compartida), en el mismo almacenamiento. `.sw-trash` no existe para
nadie: no se lista, no se abre, no se descarga, no se puede crear ni renombrar (tampoco por WebDAV, los
enlaces o la búsqueda) y no va en los ZIP. Cada borrado se apunta en la base de datos (dónde estaba, quién, cuándo,
cuánto ocupa). Lo que se **sobrescribe** (guardar encima, subir con el mismo nombre, mover o copiar un archivo encima
de otro por WebDAV) no va a la papelera; mover algo a otra carpeta de StorageWeb tampoco (no es un borrado).
Una **carpeta sustituida** sí (ver el aviso de abajo).

!!! warning "Sustituir una carpeta la elimina entera, con todo lo que tiene dentro"
    Por WebDAV y en VS Code, **mover o copiar una carpeta encima de otra con el mismo nombre y
    elegir *Reemplazar*** no mezcla las dos: **elimina la carpeta de destino entera**, con todo lo que tenía dentro
    (también lo que habían dejado otras personas en una carpeta compartida), y pone la nueva en su lugar. Es lo que
    manda el estándar de WebDAV (RFC 4918: `COPY` y `MOVE` con `Overwrite: T` hacen antes un `DELETE` del destino).

    Ejemplo: la carpeta `Proyecto` tiene `A.txt`, `B.txt` y `C.txt`. Se copia encima otra `Proyecto` con `B.txt` y
    `C.txt` y se elige *Reemplazar*: queda **solo** `B.txt` y `C.txt` nuevos; **`A.txt` desaparece**.

    - Con **Las carpetas sustituidas van a la papelera** (`trash.keep_replaced_folders`, *Seguridad → API y WebDAV*, **encendido
      de forma predeterminada**) la carpeta sustituida va a la papelera de su carpeta de StorageWeb y se puede **restaurar** entera,
      con `A.txt`. En la auditoría queda como `delete` con `mode=trash reason=replaced via=webdav`.
    - **Apagado**, o en una carpeta sin papelera, **se elimina para siempre al momento** y no hay forma de
      recuperarla (salvo una copia de seguridad del almacenamiento). Queda como `delete` con `reason=replaced via=webdav`.
      Ojo: así, quien tiene permiso para eliminar puede borrar para siempre una carpeta entera aunque no pueda
      *Eliminar para siempre* (eso queda solo para administradores y quien ve la papelera).
    - Los **archivos** sustituidos por la unidad de red (mover o copiar un archivo encima de otro) y lo que se sube o
      se guarda encima por cualquier vía **no van a la papelera**: la versión anterior se pierde. Si no, la papelera se llenaría de versiones (la sincronización de
      VS Code y Office guardan encima continuamente). Tampoco va lo que Office aparta al guardar (`4BCD3427.tmp`) ni lo que
      deja mientras tiene algo abierto (`~$informe.docx`). *Reemplazar* al mover o copiar en la web sí manda
      a la papelera lo que había, si esa carpeta la tiene.
    - **Combinar** carpetas (lo que ofrece el Explorador de Windows: *¿Combinar?*) no es sustituir: el Explorador
      copia archivo por archivo, así que solo se sustituyen los que coinciden (`B.txt` y `C.txt`) y `A.txt` se queda.
    - Mover o copiar **sobre sí misma**, dentro de sí misma o **encima de la carpeta que la contiene** se rechaza
      siempre (403, motivo `same_path`), y en Windows o SMB `caso.txt` y `CASO.txt` son el mismo archivo.

## La página

*Sistema → Papelera* tiene arriba una banda que dice cómo está en una línea: si está encendida y cuánto se conserva, lo
que hay, las papeleras cerca de su límite y si solo la ven los administradores (en naranja: nadie más puede
restaurar). Las dos cosas llegan también al menú de *Sistema* (*Papelera*, con su punto) y al
[Resumen](../index.md): cerca del límite, como aviso; solo los administradores, como informativo.
El interruptor de la cabecera (`trash.enabled`) la apaga en todas las carpetas: borrar es para siempre. Lo que ya estaba en
ella se queda y caduca, así que los límites de *Limpieza* se pueden seguir cambiando. Debajo, cuatro pestañas.

![Sistema → Papelera](../../img/admin/papelera.webp)

### Ahora

Solo datos, del periodo elegido (24 horas, 7 días, 30 días o todo), sacados de la [auditoría](../../referencia/auditoria.md):

- **Las cifras**: lo que hay en la papelera (y en cuántas carpetas, y lo más antiguo); lo **borrado**, a la papelera o
  para siempre (y de eso, cuánto por WebDAV y cuánto a mano); lo **restaurado** (qué parte de lo que fue a la papelera,
  y cuánto en otra carpeta); y lo que **salió para siempre** (por la limpieza, al vaciar o a mano).
- **Cerca del límite**: las papeleras que pasan del 90 % de su límite: la limpieza empezará a eliminar lo más antiguo.
- **Lo que entra y lo que sale**: un gráfico por hora o por día.
- **Por qué sale de la papelera** (restaurado, limpieza por los días, limpieza por el tamaño, vaciado, eliminado a mano,
  ya no estaba) y **Quién elimina más**.
- **Lo que ha pasado**: los borrados seguidos de una persona en una carpeta, en una línea; lo restaurado, lo vaciado, lo
  que eliminó la limpieza y lo que encontró la comprobación diaria.

### General

- **Papelera en las carpetas personales** (`trash.home_enabled`) y en cada carpeta compartida (interruptor
  *Papelera en esta carpeta* de su ficha, `storage.shares[].trash_enabled`; la página dice cuántas la tienen). Sin papelera,
  borrar elimina al momento.
- **Cuenta para la cuota** (`trash.counts_quota`, apagado de forma predeterminada): si no cuenta, borrar libera la cuota al momento y
  restaurar necesita que quepa.
- **Quién la ve**: cada rol, si tiene el permiso *Ver la papelera* y, los propios, cuántas personas y grupos lo tienen
  ([Usuarios, roles y permisos](../personas/roles.md#permisos-sobre-archivos)). Los administradores ven la de todas,
  también la de las carpetas personales de cuentas que ya no existen; quien no la ve no puede restaurar.
- **Lo que conviene saber**: las ubicaciones donde mandar a la papelera es copiar cada archivo (ver abajo) y dónde se
  elige qué pasa con una carpeta sustituida por WebDAV: **Las carpetas sustituidas van a la papelera**
  (`trash.keep_replaced_folders`, encendido de forma predeterminada) está en [API y WebDAV](../seguridad/aplicaciones.md), porque solo pasa
  por WebDAV. Ver el aviso de arriba.

### Limpieza

Cada hora (y, los límites de tamaño, también al borrar), la limpieza elimina lo borrado hace más de **`trash.keep_days`** días (30 de forma predeterminada) y, mientras la papelera
de una carpeta pase de **`trash.max_percent`** (de su cuota; sin cuota, del tamaño de su almacenamiento, que no se sabe
en S3 ni Azure) o de **`trash.max_mb`**, lo más antiguo. Con los dos límites de tamaño vale el más pequeño de cada
carpeta. `0` = sin ese límite; los tres a `0`, no se elimina nada solo. Cada límite dice cuántos elementos eliminó en
los últimos 30 días.

Debajo, **Las tareas que lo hacen**, con su último resultado y *Ejecutar ahora* (en segundo plano, como en
[Mantenimiento](mantenimiento.md)): la limpieza, medir lo que ocupa y la **comprobación** (una vuelta completa al día):
lo apuntado que ya no está (alguien lo borró a mano del disco, el bucket o el NAS) sale de la papelera (`trash_missing`
en la auditoría) y lo que hay en `.sw-trash/` sin apuntar (por ejemplo, tras restaurar una copia de la base de datos)
vuelve como una entrada más, en la raíz de su carpeta (`trash_adopted`). Si la carpeta no está o el almacenamiento no
responde (un disco desmontado, una caída), no se toca nada. En el disco mira además que dentro siga lo borrado; en un
almacenamiento remoto, que esté su carpeta. No confunde lo que pasa a la vez: lo que llegó a `.sw-trash/` hace menos de
una hora no se adopta (puede ser un borrado que todavía se está copiando, en S3 o Azure) y lo que dio por desaparecido y
vuelve a estar (un disco que no respondía) vuelve a la papelera, nunca se borra.

### Carpetas

La papelera de cada carpeta: cuántos elementos, cuánto ocupa (con «≥» si una carpeta grande aún se está midiendo), su
barra frente a su límite, lo más antiguo y cuándo se irá por los días, con **Abrir** (la papelera filtrada por esa
carpeta) y **Exportar** (CSV o JSON). Las carpetas sin papelera no salen.

## Con muchos elementos

La papelera está pensada para millones de elementos sin que nada lea todo de golpe:

- **En el almacenamiento**, cada borrado va a `.sw-trash/<ab>/<uid>/` (`ab` = los dos primeros caracteres de su
  identificador): nunca millones de carpetas en un mismo sitio.
- **La página** pinta solo un trozo (*Sistema → Apariencia → Explorador*, *Elementos que se muestran de una vez*, `tables.folder_page_size`) y carga el siguiente al
  bajar (*Mostrar más*); se ordena y se busca en la base de datos. Lo de dentro de una carpeta borrada se lista del
  almacenamiento, como en el explorador, y se pinta por trozos igual.
- **Lo que ocupa cada papelera** se lleva al día en la base de datos (tabla `trash_usage`): el límite de tamaño, las
  barras y el aviso del *Resumen* no recorren nada.
- **Una carpeta enorme** se mide al borrarla como mucho 2 segundos; si no da tiempo, su tamaño sale como «≥ …» y la
  tarea `trash_measure` (cada hora, como mucho 2 minutos y siguiendo donde se quedó) termina de medirla; si ni así,
  se queda la mayor medida, todavía «≥».
- **Vaciar** y eliminar para siempre una carpeta son trabajos en segundo plano con su barra (como borrar varios), y vaciar
  deja una sola entrada en la auditoría con cuántos (`trash_emptied`); la limpieza, igual (`trash_cleaned`).
- **La limpieza y la comprobación** van por tandas de como mucho 2 minutos por hora y siguen donde se quedaron: no
  paran las demás tareas de mantenimiento.

El *Resumen* de la administración dice cuánto hay en la papelera (y cuántas carpetas están casi llenas) y tiene la tarea
frecuente *Restaurar algo borrado*; cuando una papelera pasa del 90 % de su límite, lo avisa también ahí. En la página de
la papelera, la barra de cada carpeta frente a su límite se ve en la carpeta personal propia; en las compartidas, solo
los administradores (es lo que borran todos).

En **S3 y Azure** no hay renombrar: mandar a la papelera es copiar cada objeto y borrarlo, así que una carpeta grande
tarda (la confirmación lo avisa, y la ficha de la carpeta y la página de ajustes también; desde la web se hace como
tarea en segundo plano). En el disco, SMB, SFTP, FTP y WebDAV es un renombrado.
