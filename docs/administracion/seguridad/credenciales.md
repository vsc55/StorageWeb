# Credenciales

*Seguridad → Credenciales* guarda una vez los usuarios, contraseñas, claves y secretos con los que StorageWeb entra en
otros sistemas, para usarlos en varios sitios. Una ubicación remota (SMB, SFTP, S3…), la cuenta de servicio de un
directorio LDAP, el correo SMTP, un proveedor OAuth2 / OIDC o Microsoft Entra ID y el correo por Microsoft 365 pueden
usar una credencial guardada en vez de llevar escritos su usuario y su contraseña, o su secreto: **cambiarla aquí la
cambia en todos los que la usan**.

El caso típico es la cuenta de servicio del dominio (`DOMINIO\storageweb`) con la que entran varias ubicaciones SMB:
y con la que el directorio LDAP busca a las personas (y, a veces, el relé SMTP): cuando caduca su contraseña, se cambia
en un solo sitio, se prueba en todos y se guarda.

![Seguridad → Credenciales → Ahora](../../img/admin/credenciales.webp)

## Qué tipos hay

| Tipo | Lo que lleva | La pueden usar |
|---|---|---|
| **Usuario y contraseña** (`password`) | Usuario (con su dominio si hace falta) y contraseña | Ubicaciones SMB, FTP, WebDAV y SFTP; la cuenta de servicio de un directorio LDAP; el correo SMTP |
| **Usuario y clave SSH** (`ssh_key`) | Usuario, clave privada (OpenSSH o PEM) y su frase, si la tiene | Ubicaciones SFTP |
| **Clave de acceso** (`access_key`) | El id de la clave y su secreto | Ubicaciones S3 (y compatibles) |
| **Cuenta de Azure** (`storage_key`) | La clave de la cuenta o un token SAS | Ubicaciones Azure Blob Storage |
| **Secreto de aplicación** (`app_secret`) | El ID de cliente de una aplicación y su secreto | Un proveedor OAuth2 / OIDC o Microsoft Entra ID; el correo por Microsoft 365 (con su aplicación) |

Con un secreto de aplicación, quien lo usa toma **solo el secreto**: el ID de cliente es el suyo y tiene que ser el de
la credencial (la lista solo ofrece las de su misma aplicación). Así, una misma aplicación de Entra ID para iniciar
sesión y para el correo comparte un solo secreto.

Los secretos se guardan **cifrados** como el resto ([Secretos guardados](secretos.md)) y no vuelven a enseñarse nunca:
en la ficha se ven como puntos, y dejarlos vacíos al cambiar otra cosa conserva el guardado.

## La página

En la cabecera, *Nueva credencial*. Debajo, una **franja** con cuántas hay, si alguna no entra donde se usa y cuál toca
cambiar antes; con *Probar todas*. A la izquierda, *Ahora* y todas las credenciales colgando de *Credenciales*, cada una con un punto:
verde si entra en todos los sitios que la usan (según la última prueba de cada uno), rojo si en alguno no, naranja si
toca cambiarla y gris si no la usa nada.

**Ahora** reúne lo que hay que mirar: cuántas entran, cuándo toca cambiar cada una (la que antes toca, primero),
**lo escrito a mano que se repite** —un sitio con el mismo usuario y contraseña que una credencial guardada (*Vincular
con la credencial*; en LDAP también vale el DN de esa cuenta, `CN=storageweb,…` para `DOMINIO\storageweb`) o los
mismos datos escritos en varios sitios sin credencial (*Guardarla como credencial*)—, las
que nadie usa, dónde vive cada una (en la web, en config.json o en el entorno) y lo que ha pasado.

La **ficha** de una credencial tiene en la cabecera su nombre con el lápiz (nombre y descripción, en una ventana),
*Probar en todas* y *Clonar* (una nueva igual, sin sus secretos), y cuatro pestañas (*Eliminar* está al final de
*Cambiar*, apagado mientras algo la use o si está fijada en config.json o el entorno: al lado dice por qué):

| Pestaña | Lo que tiene |
|---|---|
| **Resumen** | Si entra en todos los sitios que la usan, cuándo se cambió su secreto (y quién), antes de cuándo hay que cambiarla, qué es (el usuario o el id de la clave, para copiarlo; los secretos, en puntos) y **cuándo cambiarla**: una fecha y cuántos días antes avisar. |
| **La usan** | Cada sitio que la usa (una ubicación, un directorio LDAP, el correo SMTP), con su última prueba, y los que **podrían usarla** (aceptan su tipo) con *Usar esta credencial*: lo escrito a mano en ellos se borra. |
| **Cambiar** | En tres pasos: la nueva; **Probar con lo escrito**, que entra en cada sitio con lo escrito (sin guardarlo) y con la guardada y enseña los dos resultados (una ubicación conecta; un directorio LDAP enlaza con la cuenta de servicio; el correo entra en el servidor SMTP sin enviar nada; un Entra ID y el correo por Microsoft 365 piden un token de aplicación; un OIDC cualquiera no se puede probar sin que alguien entre, y se dice); y *Guardar*, que se enciende cuando lo escrito entra en todos. Si en alguno no entra, sale *Guardarla aunque no entre en todos*: así una errata no deja sin conexión todas las ubicaciones a la vez. |
| **Historial** | Lo que le ha pasado: creada, cambiada, vinculada a una ubicación, probada. |

![La ficha de una credencial](../../img/admin/credenciales-ficha.webp)

!!! note "StorageWeb no cambia la contraseña por ti"
    *Cambiar* guarda la que ya cambiaste donde vive (el dominio, el servicio). Lo normal es cambiarla allí, escribirla
    aquí, probarla con lo escrito y guardarla enseguida: en cuanto el dominio la cambia, la guardada deja de entrar.

## Dónde se elige

Donde se escribe un usuario y una contraseña, una elección pregunta **con qué entra**: *Una credencial guardada* (una
lista con las que valen allí) o *Escrita aquí*, como siempre. Con una guardada, el sitio no guarda su usuario ni su
contraseña: los toma de la credencial cada vez que los usa. *Nueva credencial…* la crea, el sitio pasa a usarla y se
vuelve a él.

- **Una ubicación**, en su pestaña *Conexión*; allí, además, *Guardarla como credencial* pasa lo que ya tenía a una
  credencial nueva y la vincula. Ver [Almacenamiento y ubicaciones](../sistema/ubicaciones.md).
- **La cuenta de servicio de un directorio LDAP**, en su pestaña *Conexión* de *Seguridad → Inicio de sesión*. La
  *Cuenta de servicio* escrita (su DN) manda sobre el usuario de la credencial, por si el directorio la quiere de otra
  forma; vacía, se usa el de la credencial. Ver [LDAP y Active Directory](inicio-sesion.md).
- **El correo SMTP** de *Sistema → Notificaciones*. Ver [Notificaciones](../sistema/notificaciones.md).
- **El secreto de un proveedor OAuth2 / OIDC o de un Entra ID**, junto a su *ID de cliente* en su pestaña de *Seguridad →
  Inicio de sesión*, y **el del correo por Microsoft 365** (con su aplicación), en *Sistema → Notificaciones*.

!!! tip "Renovar el secreto desde Entra ID"
    *Renovar secreto* y *Reparar la aplicación* (de un Entra ID o del correo por Microsoft 365) crean el secreto nuevo
    en Entra ID. Si ese sitio usa una credencial guardada, el nuevo se escribe **en la credencial**, con su caducidad
    como «Cambiarla antes del»: todos los que la usan pasan a él a la vez. *Registrar* una aplicación nueva crea otra
    con otro ID de cliente: ese sitio deja la credencial y guarda su propio secreto.

## Cuándo cambiarla

Con **Cambiarla antes del** puesta, el [Resumen](../index.md) avisa los días que digas antes (30 de forma predeterminada): en naranja
dentro de ese plazo y en rojo pasada la fecha. Los avisos del Resumen llegan también por las
[notificaciones](../sistema/notificaciones.md). Al guardar una nueva en *Cambiar* se puede poner a la vez la siguiente
fecha.

## En config.json o en el entorno

Son la lista `security.credentials`, una por `uid` (un UUID que no cambia nunca) y **campo a campo**, como los
proveedores de inicio de sesión: la web, config.json y el entorno se combinan por su `uid`, y lo del entorno gana.

```json
{
  "security": {
    "credentials": [
      {"uid": "7c1e4b2a-5d0f-4e3a-9b61-2f8c0d7a1e55", "label": "Cuenta de servicio", "kind": "password",
       "username": "OFICINA\\storageweb", "password": "enc:v1:…", "rotate_by": "2027-01-15"}
    ]
  },
  "storage": {
    "locations": [
      {"uid": "5b1e7c2a-9d34-4f8e-a6b0-3c7d2e9f1a48", "label": "NAS", "type": "smb", "host": "nas", "share": "datos",
       "credential": "7c1e4b2a-5d0f-4e3a-9b61-2f8c0d7a1e55"}
    ]
  }
}
```

Así, **la contraseña puede vivir solo en una variable de entorno** y no llegar nunca a la base de datos, aunque la
credencial se haya creado en la web:

```bash
STORAGEWEB_SECURITY__CREDENTIALS__7C1E4B2A_5D0F_4E3A_9B61_2F8C0D7A1E55__PASSWORD=…
```

(los guiones del `uid`, como `_`). Un campo fijado así se ve con su candado y no se cambia desde la web; una credencial
definida entera fuera (su tipo viene de allí) se ve y se prueba, pero se cambia y se quita donde está escrita: su pestaña
*Cambiar* enseña las variables. Todos los campos, en la [referencia de configuración](../../referencia/configuracion.md).

## Auditoría

`credential_created`, `credential_updated` (`fields=secret` si cambió lo que la hace entrar), `credential_deleted`,
`credential_linked` (un sitio pasa a usarla) y `credential_tested`. Nunca llevan el secreto. Ver
[Auditoría](../../referencia/auditoria.md).
