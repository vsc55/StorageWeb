# Carpetas del servidor permitidas

![Sistema → Carpetas del servidor: la lista y las carpetas del disco en uso, cada una con si queda dentro](../../img/admin/carpetas-servidor.webp)

En *Sistema → Carpetas del servidor* (`storage.allowed_folders`) se dice en qué carpetas del disco del servidor puede
haber carpetas compartidas y personales, una ruta absoluta por línea (por ejemplo `/srv/storageweb`). Vacío, como
viene de serie, vale cualquiera. Con una lista:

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
