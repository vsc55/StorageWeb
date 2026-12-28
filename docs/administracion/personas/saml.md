# SAML 2.0 (AD FS, Okta, Google Workspace…)

StorageWeb deja entrar también con proveedores de identidad **SAML 2.0**: AD FS, Microsoft Entra ID, Okta, Google
Workspace, Keycloak, authentik o cualquiera que dé sus metadatos. Se pueden tener **varios a la vez**, y cada uno es
un método de inicio de sesión más: su botón en la página de inicio de sesión, su fila en *Métodos de inicio de sesión*, su pestaña en
[Seguridad → Inicio de sesión](../seguridad/inicio-sesion.md#saml-20), sus cuentas (origen `saml-<uid>`) y sus grupos.

!!! tip "¿SAML u OpenID Connect?"
    Casi todos esos proveedores también hablan [OpenID Connect](oidc.md), que es más sencillo: sin certificados ni
    metadatos que mantener al día. SAML compensa con **AD FS** o con quien solo da SAML.

Necesita el extra opcional `saml` (la biblioteca `signxml`, con `lxml`), que comprueba la firma XML de las respuestas:
va en la imagen Docker y en el entorno de desarrollo; en una instalación con pip, `pip install "storageweb[saml]"`. Sin
él, cada proveedor SAML sale como *No disponible aquí*.

## Dar de alta un proveedor

*Seguridad → Inicio de sesión → Métodos de inicio de sesión → **Añadir SSO***: la misma pestaña que los OpenID Connect.

1. **Elige una plantilla.** Cada tarjeta dice cómo se puede conectar (OIDC, SAML). AD FS solo con SAML; Entra ID,
   Okta, Google, Keycloak, authentik y *Otro proveedor*, con los dos: entonces elige **SAML 2.0** en *Cómo se
   conecta*. La plantilla pone de qué atributos salen el correo, el nombre y los grupos, y dice dónde se registra
   StorageWeb en ese proveedor.
2. **Registra StorageWeb en el proveedor** con lo que enseña la pestaña (sale de la [dirección
   pública](../../instalacion/https.md) y del nombre que escribas):
    - su **identificador (Entity ID)**: `https://<tu servidor>/auth/saml-<uid>/metadata`, que es también la dirección
      de **sus metadatos** (para importarlos en el proveedor: AD FS, *Import data about the relying party published
      online*);
    - su **dirección de vuelta** (ACS, enlace HTTP-POST): `https://<tu servidor>/auth/saml-<uid>/callback`.
3. **Los metadatos del proveedor**: su dirección (AD FS:
   `https://<servidor>/FederationMetadata/2007-06/FederationMetadata.xml`) o el archivo XML. Al añadirlo se leen y se
   comprueban: su Entity ID, su dirección de inicio de sesión (enlace HTTP-Redirect) y sus certificados de firma.
4. **Añadir.** Se añade **apagado**: revisa su pestaña y enciéndelo.

![Añadir SSO con la plantilla AD FS: sus metadatos y lo que hay que registrar de StorageWeb](../../img/admin/inicio-sesion-saml-nuevo.webp)

Al darlo de alta, StorageWeb crea **su propia clave y su certificado** para ese proveedor (diez años), que solo usa si
se piden las peticiones firmadas (*Avanzado*). Queda en la auditoría como `provider_created`.

### Con Entra ID: que StorageWeb registre la aplicación

Con la plantilla **Microsoft Entra ID** y **SAML 2.0**, el paso 3 pregunta por **su aplicación en Entra ID**, como con
[OpenID Connect](oidc.md):

- **Ya la tengo** (en Entra, *Aplicaciones empresariales → Nueva aplicación → Crear la suya propia*, con el Entity ID
  y la dirección de vuelta de la pestaña): solo su **ID del tenant** y su **ID de cliente**. Sus metadatos salen de
  ahí (`https://login.microsoftonline.com/<tenant>/federationmetadata/2007-06/federationmetadata.xml?appid=<aplicación>`):
  ni su dirección ni el archivo hacen falta.
![Añadir SSO: Microsoft Entra ID con SAML 2.0 y «Regístrala por mí»](../../img/admin/inicio-sesion-saml-entra-nuevo.webp)

- **Regístrala por mí** (la predeterminada): solo pide el nombre. **Añadir y registrar en Entra ID** lo da de alta sin
  metadatos y lleva a su asistente: el nombre de la aplicación, si crear los App Roles `StorageWeb.Admin`,
  `StorageWeb.User` y `StorageWeb.None`, si mandar los grupos y si solo entran los asignados. **Iniciar sesión con
  Microsoft y registrar** (el mismo código de dispositivo que el registro OIDC; una cuenta que pueda registrar
  aplicaciones) y StorageWeb, con Microsoft Graph:
    1. crea la aplicación empresarial desde la plantilla «no de la galería», con el inicio de sesión único en modo
       SAML;
    2. le pone su identificador (el Entity ID de StorageWeb) y su dirección de vuelta, los App Roles (los de la
       plantilla se quedan) y, si se pide, los grupos;
    3. crea su **certificado de firma** (tres años, lo más que deja Entra ID) y lo activa;
    4. te da el rol `StorageWeb.Admin`;
    5. lee los metadatos de la aplicación (su dirección, guardada para releerlos) y guarda la aplicación del
       proveedor (`entraid_app_registered`). Si Microsoft aún no los da (tarda unos segundos), el paso sale en ámbar:
       *Releer los metadatos* un minuto después.

![El asistente: el nombre de la aplicación, su Entity ID y su dirección de vuelta, y qué se va a crear](../../img/admin/inicio-sesion-saml-entra.webp)

Los App Roles llegan en su propio atributo (`…/claims/role`, el **atributo de roles** de *Usuarios y roles*): sus
valores cuentan como grupos, así que ya salen en la tabla de grupos y roles (`StorageWeb.Admin` → Administrador…) y
sirven como grupos permitidos. Con los grupos, Entra manda su *Object ID*. El nombre visible
(`…/identity/claims/displayname`) no va entre los atributos predeterminados de Entra: añádelo en *Atributos y
notificaciones* de la aplicación si lo quieres.

Su pestaña se parece a la de un Entra ID con [OpenID Connect](entra-id.md):

- **Estado → La aplicación en Entra ID**: el ID del tenant y el ID de cliente (la dirección de sus metadatos se
  calcula de ellos al guardar; lo que dicen, las direcciones de Microsoft, no hace falta verlo), y el Entity ID y la
  dirección de vuelta de StorageWeb, lo único que se registra en Entra. Sus botones:
    - **Registrar en Entra ID** (sin aplicación todavía): el asistente de arriba;
    - **Probar conexión**, sin iniciar sesión: pide los metadatos de la aplicación (solo los da si el tenant y la
      aplicación existen y es SAML), mira que sean de ese tenant, que su certificado valga y que sea el guardado (si
      Entra lo cambió, nadie podría entrar); el resultado, en una línea con *Ver detalles* (`entraid_tested`);
    - **Reparar la aplicación**, iniciando sesión con Microsoft: pone lo que falte (el modo SAML, el Entity ID y la
      dirección de vuelta, que se añaden a los que tenga, los App Roles y un certificado vigente) sin tocar lo que ya
      está bien, y relee los metadatos (`entraid_app_repaired`);
    - **Abrir en Entra ID**, **Releer los metadatos** y **Descargar sus metadatos**. Para dejar de usar la aplicación
      (o empezar con otra), vacía el ID del tenant y el ID de cliente y guarda: vuelve a salir *Registrar en Entra
      ID*, y sus cuentas, grupos y roles se quedan.
- **Estado → Su certificado de firma**: el que **está en uso** y lo que le queda. Los metadatos de Entra ID traen
  todos los certificados de la aplicación, también los que ya no usa: StorageWeb anota cuál firma
  (`entraid_cert_thumbprint`) al registrarla, renovarlo o repararla, y los demás salen aparte, plegados, *sin usar*
  (bórralos en Entra ID, *Inicio de sesión único → Certificados SAML*, si ya no los quieres). En una aplicación de
  antes, sin anotar, salen todos hasta que *Reparar la aplicación* lo anota (sin crear otro si el que firma vale).
  **Renovar el certificado en Entra ID** (uno nuevo, activo al momento, y se releen los metadatos:
  `entraid_cert_rotated`) sale destacado cuando al que firma le quedan los días del aviso o menos; antes, también,
  para cuando hace falta (un certificado comprometido). Entra ID no deja alargar un certificado: cada renovación crea
  otro.
- **Solo vale el certificado en uso.** Sabiendo cuál firma, StorageWeb **solo acepta ese**: los demás de la aplicación
  siguen en sus metadatos hasta que se borran en Entra ID (que tarda un rato en quitarlos) y no valen para entrar, así
  que al renovar uno comprometido el viejo deja de valer al momento. Una respuesta firmada con otro de ellos se
  rechaza (`login_failed` con `reason=other_certificate`): si cambiaste el certificado activo en el portal de
  Entra ID, pulsa *Reparar la aplicación* para que StorageWeb anote el nuevo. Sin saber cuál firma (una aplicación de
  antes, sin anotar) o si el anotado ya no está en sus metadatos (se borró allí), vale cualquiera de los publicados. Y cuántos días antes avisa (30 de forma predeterminada) y **cuánto dura uno
  nuevo** (registrar, renovar y reparar; de 1 a 36 meses, lo más que deja Entra ID; 36 de forma predeterminada, también en el
  asistente).
- **Usuarios y roles**: crear la cuenta al entrar y la tabla de grupos y roles. Los atributos (el nombre de usuario,
  el correo, el nombre, los grupos y los roles) **no salen**: son los nombres fijos de Microsoft, los de su plantilla.
  Si alguien cambiara *Atributos y notificaciones* en la aplicación, se fijan en `config.json` o el entorno, [campo a
  campo](../../instalacion/configuracion.md#proveedores-de-inicio-de-sesion-oidc-entra-id-saml)
  (`…__SAML__PROVIDERS__<UID>__GROUPS_ATTRIBUTE=…`).
- **VS Code**: entrar con la cuenta de Windows (`desktop_login`), como con OpenID Connect: el registro y *Reparar la aplicación*
  exponen la API de su aplicación a VS Code. Es la misma cuenta que en la web (la reconoce su NameID, el UPN), así que
  el atributo del nombre de usuario tiene que quedar vacío.
- **Avanzado**, en el mismo orden que el de OpenID Connect: el nombre y el texto del botón; entrar directamente, pedir
  siempre la contraseña y *Quitar el dominio*. Sin el formato del NameID ni firmar las peticiones, que los decide (o no
  los usa) Entra.
- **Diagnóstico**: lo que mandó en el último inicio de sesión, como en otro proveedor SAML.

Lo que tiene un Entra ID con OpenID Connect y uno con SAML no: los nombres de los grupos de Entra y buscarlos, revisar e
importar personas del directorio (necesitan que StorageWeb hable con Microsoft Graph con un secreto de la aplicación,
y una aplicación SAML no tiene) y cerrar también la sesión de Microsoft.

!!! warning "Por probar contra un tenant real"
    Lo hace como la guía de Microsoft (*Configure SAML-based single sign-on using Microsoft Graph*), pero Entra pone
    reglas a los identificadores `https://` de algunas aplicaciones (un dominio verificado del tenant): si rechaza el
    Entity ID, el registro lo dice y la aplicación se borra a mano en el centro de administración.

## La pestaña de cada proveedor

- **Estado**:
    - **el proveedor**: su nombre, la dirección de sus metadatos, cuándo se leyeron y lo que dicen (Entity ID,
      direcciones de entrar y salir), con **Releer los metadatos** y **Subir los metadatos** (sin recargar la página;
      `saml_metadata_read`);
    - **su certificado de firma**, con lo que le queda. 30 días antes de que caduque avisa (el Resumen y la fila de
      *Métodos de inicio de sesión*): cuando el proveedor publique el nuevo, relee sus metadatos;
    - **StorageWeb en el proveedor**: el Entity ID y la dirección de vuelta para copiar, y sus metadatos para
      descargar;
    - **quién entra**, como un camino: una cuenta del proveedor → si puede entrar → su cuenta en StorageWeb y con
      qué rol → las cifras de hoy.
- **Usuarios y roles**:
    - de qué atributo salen **el nombre de usuario** (vacío = el *NameID* de la respuesta; en minúsculas), el correo,
      el nombre, **los grupos** y **los roles** (sus valores cuentan como grupos: los App Roles de Entra ID); quitar el dominio del nombre; crear la cuenta al entrar o no;
    - la **tabla común de grupos y roles**: un grupo por fila, tal como llega, con *Puede entrar* y *Rol*.
- **Avanzado**: el nombre, el texto del botón, el **formato del NameID** que se pide, **firmar las peticiones** (con la
  clave de StorageWeb; su certificado va en sus metadatos), **pedir siempre la contraseña** (`ForceAuthn`) y entrar
  directamente con él.
- **Diagnóstico**: con *Guardar lo que manda en cada inicio de sesión* (apagado de forma predeterminada: no se guarda nada de nadie), **lo que
  mandó en el último inicio de sesión**: los atributos (con sus nombres largos, como `http://schemas.xmlsoap.org/claims/Group`),
  primero los que se usan y para qué. Así se ve de cuál tiene que salir cada cosa sin adivinarlo. *Eliminar lo guardado*
  lo quita (`login_diagnostics_cleared`); lo guardado antes de apagarlo se sigue viendo hasta que se borra. Igual en
  los de OpenID Connect, con sus claims.

**Eliminar el proveedor**, al final de *Avanzado*, solo se puede sin cuentas ni grupos suyos (`provider_deleted`); si no, apágalo.

## Cómo comprueba el inicio de sesión

StorageWeb manda la petición (`AuthnRequest`) por HTTP-Redirect y el proveedor vuelve por **HTTP-POST** a su dirección
de vuelta con la respuesta firmada. Se acepta solo si:

- **la firma XML** (XML-DSig) es de uno de los certificados de sus metadatos (RSA o ECDSA con SHA-2; nunca SHA-1 ni
  HMAC), en la respuesta entera o en la aserción, y lo que se lee es **lo firmado** (contra el *signature wrapping*);
- su estado es correcto; va a esta dirección (`Destination`, `Recipient`); es para StorageWeb (`Audience`); es del
  emisor de sus metadatos (`Issuer`); está en su plazo (`NotBefore`, `NotOnOrAfter`, con cinco minutos de margen);
- **responde a la petición** de ese inicio de sesión (`InResponseTo`): no se aceptan respuestas que nadie pidió
  (*IdP-initiated*);
- **no se ha usado antes** (el ID de la aserción);
- con HTTPS, **vuelve al mismo navegador** que empezó (una cookie propia, `SameSite=None`): nadie puede hacer que otro
  entre con su cuenta mandándole su respuesta.

La vuelta llega de otro sitio y no trae la cookie de la sesión: lo que se espera se guarda en el servidor diez minutos,
y esa ruta no pide el token CSRF (la respuesta va firmada y tiene que responder a su petición). El XML de fuera nunca
puede traer DTD.

Las cuentas se reconocen por el proveedor y su *NameID* (si es transitorio, que cambia en cada inicio de sesión, por el nombre
de usuario); un nombre nuevo renombra la cuenta al entrar. Si el contexto de autenticación dice que pidió más que la
contraseña (`multipleauthn` de AD FS, los de dos factores), la auditoría pone `method=saml-<uid> mfa=yes`.

**No se admiten** las aserciones cifradas (deja el cifrado apagado en el proveedor) ni el cierre de sesión en el
proveedor (*single logout*): al salir de StorageWeb se sale solo de StorageWeb. Los metadatos no se releen solos:
*Releer los metadatos* cuando el proveedor cambie de certificado (el aviso lo recuerda).

## En config.json

Los proveedores SAML son una lista en `auth.saml.providers` (todos sus campos, en la [referencia de
configuración](../../referencia/configuracion.md)). En `config.json` o en el entorno se fija
[campo a campo](../../instalacion/configuracion.md#proveedores-de-inicio-de-sesion-oidc-entra-id-saml), por su `uid` (`STORAGEWEB_AUTH__SAML__PROVIDERS__<UID>__METADATA_URL=…`): lo fijado sale bloqueado en su pestaña y
lo demás se sigue editando en la web; uno con algo fijado no se puede quitar desde la web.

```json
{
  "auth": {
    "saml": {
      "providers": [
        {"uid": "5a3c7e1b-9d2f-4b6a-8c4e-2f7a1d9b3e56", "label": "AD FS", "preset": "adfs", "enabled": true,
         "metadata_url": "https://adfs.contoso.com/FederationMetadata/2007-06/FederationMetadata.xml",
         "metadata_xml": "<md:EntityDescriptor …>",
         "groups_attribute": "http://schemas.xmlsoap.org/claims/Group",
         "role_mappings": {"Sistemas": "admin"}}
      ]
    }
  }
}
```

`metadata_xml` (los metadatos del proveedor) es lo que se usa; `metadata_url`, de dónde releerlos desde la web.
