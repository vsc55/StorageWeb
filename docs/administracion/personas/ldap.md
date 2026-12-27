# LDAP y Active Directory

StorageWeb deja entrar con las cuentas de un **directorio LDAP**: Active Directory, OpenLDAP, FreeIPA o cualquiera
que hable LDAP v3. La persona escribe su usuario y su contraseña en la página de inicio de sesión, como una cuenta local, y
StorageWeb los comprueba contra el directorio. Se pueden tener **varios a la vez** (dos dominios, por ejemplo), y cada
uno es un método de inicio de sesión más: su fila en *Métodos de inicio de sesión*, su pestaña en
[Seguridad → Inicio de sesión](../seguridad/inicio-sesion.md#ldap), sus cuentas (origen `ldap-<uid>`) y sus grupos.

Necesita el extra opcional `ldap` (la biblioteca `ldap3`): va en la imagen Docker y en el entorno de desarrollo; en
una instalación con pip, `pip install "storageweb[ldap]"`. Sin él, cada directorio sale como *No disponible aquí*.

!!! info "Beta"
    LDAP es nuevo: sus plantillas llevan la marca **Beta**. Si algo no funciona con tu directorio, cuéntanoslo.

## Dar de alta un directorio

*Seguridad → Inicio de sesión → Métodos de inicio de sesión → **LDAP / AD***.

![Seguridad → Inicio de sesión, LDAP / AD: las plantillas y lo justo para conectar](../../img/admin/inicio-sesion-ldap-nuevo.webp)

1. **Elige una plantilla**: *Active Directory*, *OpenLDAP*, *FreeIPA* u *Otro directorio*. Pone cómo se encuentra a
   las personas y sus grupos (el filtro, de qué atributo sale cada cosa, de dónde salen los grupos); todo se puede
   cambiar después en su pestaña.
2. **Cómo llegar a él**: el **servidor** (uno o varios, separados por espacios: se usa el primero que responda, como
   los controladores de dominio), su **cifrado**, el **DN base** donde están las personas y la **cuenta de servicio**
   con su contraseña.
3. **Probar conexión** lo prueba con lo escrito, sin guardar nada: que llega al servidor, que la cuenta de servicio
   vale y que encuentra personas y grupos.
4. **Añadir.** Se añade **apagado**: en su pestaña, revisa quién entra y con qué rol, pruébalo con
   [Probar](../seguridad/inicio-sesion.md#probar-una-cuenta) y enciéndelo.

Queda en la auditoría como `provider_created`. Su **clave** (`ldap-<uid>`, con un `uid` al azar) está en el origen
de sus cuentas y no cambia aunque cambies su nombre.

### El cifrado

- **LDAPS** (puerto 636): TLS desde el principio. Lo recomendado.
- **StartTLS** (puerto 389): empieza sin cifrar y pasa a TLS antes de enviar nada.
- **Ninguno**: las contraseñas viajan a la vista. Solo en una red de confianza; su fila lo avisa (*sin cifrar*).

Con LDAPS y StartTLS se **comprueba el certificado** del servidor (que sea de una CA de confianza y para ese nombre).
Si lo firma la CA de la empresa, pega su certificado en *Avanzado → Certificado de la CA*. Apagar la comprobación
(*Comprobar el certificado del servidor*) es solo para probar: su fila lo avisa.

### La cuenta de servicio

StorageWeb busca con ella a quien entra y sus grupos, y también a las personas y los grupos al importarlos y en la
revisión periódica: basta una cuenta **de solo lectura** (en Active Directory, un usuario del dominio sin permisos
especiales). Su contraseña se guarda cifrada y nunca sale en la página.

Sin cuenta de servicio, StorageWeb puede **enlazar como la propia persona** (*Avanzado → Enlazar como la persona*:
`{username}@contoso.com`, o `uid={username},ou=people,dc=example,dc=com`) y buscarse a sí misma; entonces no se
pueden importar personas ni grupos ni revisar las cuentas, porque no hay con qué buscar.

## Su pestaña

![Seguridad → Inicio de sesión, pestaña de un directorio LDAP: el servidor, la cuenta de servicio y quién entra](../../img/admin/inicio-sesion-ldap.webp)

La cabecera, como la de cualquier método de inicio de sesión: **Probar** (abre [Probar → Una
cuenta](../seguridad/inicio-sesion.md#probar-una-cuenta) con este directorio elegido) y el interruptor.
**Eliminar el directorio** está al final de *Avanzado* (solo se puede sin cuentas ni grupos suyos). Dentro:

- **Conexión**: el servidor, el cifrado, el puerto, la cuenta de servicio y **Probar conexión** (con lo guardado; su
  resultado queda en la pestaña y en la auditoría, `ldap_tested`). Abrir la página nunca conecta con el directorio. Al
  lado, **Quién entra**.
- **Personas**: el **DN base**, el **filtro** con el que se encuentra a quien entra (`{username}` es lo que escribe, ya
  escapado) y de qué atributo sale cada cosa: el **nombre de usuario** (en minúsculas), el **identificador**
  (`objectGUID`, `entryUUID`, `ipaUniqueID`: une la cuenta con su persona para siempre), el nombre y el correo.
- **Grupos y roles**: de dónde salen sus grupos (el atributo `memberOf` de la persona, o **buscando** los grupos que la
  tienen como miembro: `member`, `uniqueMember` o `memberUid`), su DN base y su filtro, y **Grupos dentro de grupos**.
  Debajo, la tabla común de grupos y roles: qué grupos pueden entrar y qué rol da cada uno, **por su nombre** (`cn`).
- **Avanzado**: el nombre, el tiempo de espera, enlazar como la persona y el certificado de la CA.
- **Diagnóstico**: con *Guardar lo que manda en cada inicio de sesión*, lo que dijo el directorio en la última (sus atributos y
  para qué se usa cada uno).

### Las plantillas

| Plantilla | Quien entra con | Su identificador | Sus grupos |
|---|---|---|---|
| Active Directory | su nombre de inicio de sesión (`sAMAccountName`) o su UPN (`juan@contoso.com`) | `objectGUID` | `memberOf`, con los anidados (el directorio los resuelve de una vez) |
| OpenLDAP | `uid` | `entryUUID` | buscando los grupos (`groupOfNames`, `groupOfUniqueNames`, `posixGroup`) |
| FreeIPA | `uid` | `ipaUniqueID` | `memberOf` (ya trae los anidados) |
| Otro directorio | `uid` | `entryUUID` | buscando los grupos |

## Al entrar

1. Se busca a la persona con el filtro y la cuenta de servicio, se **enlaza como ella con su contraseña** (una
   contraseña vacía nunca se envía: en LDAP valdría como anónima) y se leen sus grupos.
2. Si está en algún **grupo permitido** (o no hay ninguno), entra. Su cuenta se **crea** en el primer inicio de sesión
   (salvo con *Crear el usuario automáticamente en su primer inicio de sesión* apagado), con su nombre, su correo y el rol de su grupo.
3. Su cuenta queda **unida a su persona** por el identificador del directorio: aunque cambie de nombre o de sitio en el
   directorio, sigue siendo la misma; y otra persona que pase a tener su nombre de antes no entra en ella.
4. En cada inicio de sesión se ponen al día su nombre, su correo, sus grupos y, con *Recalcular el rol en cada inicio de
   sesión*, su rol.

En Active Directory se puede entrar escribiendo el nombre de inicio de sesión o el UPN: la cuenta es siempre la del
nombre de inicio de sesión. Lo que dice el directorio cuando no deja entrar (cuenta desactivada, contraseña caducada,
bloqueada, fuera de horario) sale en [Probar → Una cuenta](../seguridad/inicio-sesion.md#probar-una-cuenta). En la
página de inicio de sesión, como con cualquier método de inicio de sesión, solo «usuario o contraseña incorrectos».

## Importar y revisar

- **Importar personas** (con el directorio encendido): *Personas → Usuarios → Importar de…* el directorio (buscarlas o listarlas todas), como con
  Entra ID: su cuenta queda creada con su rol y sus grupos antes de que entre.
- **Importar grupos**: *Personas → Grupos → Importar*, para darles un nombre y una descripción, un rol o una carpeta.
- **Revisión periódica** (la tarea *Revisar las cuentas*, en *Mantenimiento*): las cuentas que ya no
  están en el directorio, están desactivadas o bloqueadas en él, o salen de los grupos permitidos, se desactivan solas
  (y se reactivan si vuelven); sus grupos y su rol se ponen al día.

## En config.json o el entorno

Los directorios son una lista en `auth.ldap.providers` (todos sus campos, en la [referencia de
configuración](../../referencia/configuracion.md)). En `config.json` o en el entorno se fija
[campo a campo](../../instalacion/configuracion.md#proveedores-de-inicio-de-sesion-oidc-entra-id-saml), por su `uid`
(`STORAGEWEB_AUTH__LDAP__PROVIDERS__<UID>__BIND_PASSWORD=…`): lo fijado sale bloqueado en su pestaña y lo demás se
sigue editando en la web; uno con algo fijado no se puede quitar desde la web.

```json
{
  "auth": {
    "ldap": {
      "providers": [
        {"uid": "6e4e836f-340e-4c66-b29f-c55f007bcc41", "label": "Contoso", "preset": "ad", "enabled": true,
         "server": "dc1.contoso.local dc2.contoso.local", "security": "tls",
         "base_dn": "DC=contoso,DC=local",
         "bind_dn": "CN=storageweb,OU=Servicios,DC=contoso,DC=local", "bind_password": "enc:v1:…",
         "allowed_groups": ["storageweb"], "role_mappings": {"domain admins": "admin"}}
      ]
    }
  }
}
```

La contraseña de la cuenta de servicio se puede escribir cifrada (`storageweb secret-encrypt`); guardada desde la web,
siempre lo está.
