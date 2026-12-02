# Carpetas del servidor permitidas

![Sistema → Carpetas del servidor: la lista de carpetas permitidas, cada una con cuántas carpetas en uso tiene dentro](../../img/admin/carpetas-servidor.webp)

En *Sistema → Carpetas del servidor* (`storage.allowed_folders`) se dice en qué carpetas del disco del servidor puede
haber carpetas compartidas y personales (rutas absolutas, por ejemplo `/srv/storageweb`). Vacío, como viene de serie,
vale cualquiera. Con una lista:

- No se puede guardar una carpeta compartida en el disco, la plantilla de las carpetas personales ni la carpeta
  personal propia de una persona (web y `storageweb-admin user-add/user-set --home`) fuera de ellas.
- Una que ya estaba fuera deja de abrirse («no disponible») hasta que se mueva o se añada su carpeta. La página
  enseña antes de guardar cuáles quedarían fuera.
- El botón *Examinar* solo lista lo que hay dentro de ellas.
- Se compara la ruta real: `..` y los enlaces simbólicos que salen de ellas cuentan como fuera.
- El fichero de la auditoría (`audit.file`, *Seguridad → Auditoría*) también tiene que estar dentro de ellas: el
  servidor añade líneas a ese fichero. Aunque no haya lista, nunca puede estar en la carpeta de datos ni ser el
  `config.json`, y una ruta de red (`\\equipo\recurso`) solo vale si está dentro de una carpeta permitida.

**Rutas de red**: una carpeta compartida o personal en el disco con una ruta de red (`\\nas\datos`, `//nas/datos`)
solo se acepta si está dentro de una carpeta permitida, **aunque no haya lista**: usarla es que el servidor se
conecte a ese equipo con la cuenta del servicio (en Windows, entregándole su hash NTLM). Para un NAS, mejor una
[ubicación SMB](ubicaciones.md#smb); si de verdad hay que usar la ruta, añádela a la lista.

Las ubicaciones (S3, SMB…) no son el disco del servidor y no se miran. Para que la lista no se pueda ampliar desde
la web, ponla en el `config.json` o en la variable `STORAGEWEB_STORAGE__ALLOWED_FOLDERS` (en JSON si alguna ruta tiene espacios:
`["/srv/storageweb", "/mnt/nas datos"]`): la página la muestra bloqueada.

## La página

Cada pestaña dice cómo está con un punto y una línea: *Permitidas* en naranja con «Sin restricción» si no hay lista;
*En uso* en rojo si alguna carpeta se queda fuera o tiene problemas.

- **Permitidas**: la lista, con cuántas carpetas en uso tiene dentro cada una («En uso: 2», «sin usar» —se puede
  quitar si no hace falta—), si no existe y su espacio libre. Se añade escribiendo la ruta o con *Examinar* (aquí
  recorre todo el disco, no solo las permitidas: es para ampliar la lista; solo mientras la lista se pueda cambiar
  desde la web) y se quita con la ×; como cualquier ajuste, se aplica al guardar.
  - **Sin lista**, un aviso propone las carpetas que ya están en uso: **Permitir solo las que están en uso** las pone
    en la lista (falta guardar). Es la forma rápida de cerrar el resto del disco.
  - Si alguna carpeta en uso **se queda fuera** de la lista guardada (por ejemplo, la carpeta personal propia de
    alguien puesta antes de la lista), un aviso la nombra con **Permitir …** para añadir su carpeta.
- **En uso**: una placa con cuántas hay, cuántas quedan dentro y fuera, cuántas tienen problemas (no existen o son
  de solo lectura) y el espacio libre de cada disco; debajo, un bloque por carpeta permitida con las que tiene dentro
  (qué es, la ruta real —y cómo se escribió, si se ve distinta— y si existe y se puede escribir) y, en rojo, las de
  fuera. Sin lista, se agrupan bajo la carpeta común de las que están en el mismo disco, con **Permitir esta
  carpeta** (la añade a *Permitidas*; falta guardar). La carpeta de las personales que aún no existe sale como «se crea
  al hacer falta». Las rutas de red no se
  comprueban (sería conectarse a ese equipo).
