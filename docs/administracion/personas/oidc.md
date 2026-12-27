# OAuth2 / OpenID Connect (Google, Keycloak, Okta…)

StorageWeb deja entrar con **cualquier proveedor de identidad con OpenID Connect**: Microsoft Entra ID, Google, Keycloak,
authentik, Okta, Auth0, GitLab u otro; y con **GitHub**, que solo es OAuth2 (abajo). Se pueden tener **varios a la vez**, y cada
uno es un método de inicio de sesión más: su botón en la página de inicio de sesión, su fila en *Métodos de inicio de sesión*, su pestaña en
[Seguridad → Inicio de sesión](../seguridad/inicio-sesion.md#oauth2-openid-connect), sus cuentas y sus grupos.

## Dar de alta un proveedor

*Seguridad → Inicio de sesión → Métodos de inicio de sesión → **Añadir SSO*** (o *Añadir SSO* debajo de los de
SSO en *Todos*):

1. **Elige una plantilla** (cada una con el logotipo de su servicio). Rellena lo que se sabe del proveedor: el emisor si siempre es el mismo (Google, GitLab), de
   qué claim sale el nombre de usuario y los grupos, y qué permisos pedir. Debajo dice dónde se registra la aplicación
   en ese proveedor. *Otro proveedor* no rellena nada. Todas menos **Microsoft Entra ID** llevan la marca
   **Beta** (también en la pestaña de sus proveedores): aún se están probando con cada servicio; si algo falla, cuéntanoslo.

    | Plantilla | Emisor | Nombre de usuario | Grupos |
    |---|---|---|---|
    | Google | `https://accounts.google.com` | `email` | no manda |
    | Keycloak | `https://<servidor>/realms/<realm>` | `preferred_username` | `groups` (con un mapper *Group Membership*) |
    | authentik | `https://<servidor>/application/o/<aplicación>/` | `preferred_username` | `groups` |
    | Okta | `https://<organización>.okta.com` | `preferred_username` | `groups` (pide el permiso `groups`) |
    | Auth0 | `https://<tenant>.auth0.com/` | `email` | no manda (salvo una *Action*) |
    | GitLab | `https://gitlab.com` o el tuyo | `nickname` | `groups_direct` |
    | GitHub | (solo OAuth2: direcciones fijas) | `login` | no manda |

2. **Registra la aplicación en el proveedor** como aplicación web confidencial, con la **dirección de vuelta** que
   enseña la pestaña (`https://<tu servidor>/auth/oidc-<clave>/callback`; sale de la [dirección
   pública](../../instalacion/https.md) y sigue al nombre que escribas).
3. **Escribe** el nombre (el del botón y el origen de las cuentas), el emisor, el *ID de cliente* y el *Client secret* (vacío
   = un cliente público, solo con PKCE). **Probar el descubrimiento** lee su `.well-known/openid-configuration` antes de
   añadirlo, sin guardar nada.
4. **Añadir.** Se añade **apagado**: en su pestaña, prueba la conexión, revisa quién entra y enciéndelo.

La **clave** de cada proveedor (`oidc-<uid>`, con un `uid` al azar que recibe al añadirlo: un UUID) está en su
dirección de vuelta y en el origen de sus cuentas: no cambia aunque cambies el nombre ni se repite aunque haya dos con
el mismo. Queda en la auditoría como `provider_created`.

## GitHub (solo OAuth2)

GitHub no es OpenID Connect: no tiene descubrimiento ni manda id_token. Su plantilla lo da de alta con `openid` apagado
y sus direcciones fijas (`https://github.com/login/oauth/authorize`, `…/access_token` y `https://api.github.com/user`);
StorageWeb pide solo `read:user user:email` y lee la persona de su API: el nombre de usuario es su `login` (en
minúsculas) y la identidad, su `id`. El correo, solo si lo tiene público. No manda grupos: quién entra se decide al
crear la cuenta (o con *Crear el usuario automáticamente en su primer inicio de sesión* apagado, solo las dadas de alta antes). La aplicación se registra en
*Settings → Developer settings → OAuth Apps → New OAuth App*, con la dirección de vuelta como *Authorization callback
URL*. Para un GitHub Enterprise Server, usa *Otro proveedor* con `openid` apagado (en `config.json`) y sus direcciones.

## Microsoft Entra ID como proveedor

La plantilla **Microsoft Entra ID** da de alta un Entra ID: puede haber **varios a la vez** (uno por tenant: el de la
empresa y el de una filial, por ejemplo). Con OpenID Connect, el paso 3 pregunta por **su aplicación en Entra ID**:

- **Regístrala por mí** (la predeterminada): solo pide el nombre. **Añadir y registrar en Entra ID** lo da de alta y te lleva
  a su asistente de registro: inicias sesión con Microsoft y StorageWeb crea la aplicación y rellena el tenant, el
  cliente y el secreto (ver [Microsoft Entra ID](entra-id.md#registro-automatico-recomendado)).
- **Ya la tengo**: escribe su *ID del tenant* (no su emisor: sale del tenant), su *ID de cliente* y su secreto, registra en
  ella la dirección de vuelta que se enseña, y **Añadir**.

![Añadir SSO con la plantilla Microsoft Entra ID y «Regístrala por mí»: el nombre y lo que va a pasar](../../img/admin/inicio-sesion-entra-nuevo.webp)

![Seguridad → Inicio de sesión, pestaña de un Entra ID dado de alta como proveedor: el mismo diseño que la de Entra ID](../../img/admin/inicio-sesion-oidc-entra.webp)

Su pestaña es **la de Entra ID**, con todo lo suyo: Estado (la aplicación, la última prueba, el secreto y sus plazos,
quién entra y los asistentes: *Registrar en Entra ID*, *Probar conexión*, *Reparar la aplicación*, *Abrir en Entra ID*,
*Renovar secreto*), Usuarios y roles (la tabla de grupos y App Roles), VS Code, Avanzado
(con su nombre) y Diagnóstico. Su inicio de sesión, su directorio (nombres de grupos, importar personas, la revisión de cuentas),
entrar desde VS Code con la cuenta de Windows y el aviso del secreto que caduca, cada uno con sus ajustes. Su clave es `oidc-<uid>`, como la de cualquier proveedor de la lista: su dirección de vuelta es
`/auth/oidc-<uid>/callback` (el registro y *Reparar la aplicación* la ponen en Entra ID).

Más, en [Microsoft Entra ID](entra-id.md). En `config.json` o en el entorno, un Entra ID es un elemento de la lista con
su `uid` (la ⓘ de cada campo de su pestaña da el nombre de su variable):
`STORAGEWEB_AUTH__OIDC__PROVIDERS__<UID>__CLIENT_ID=…`.

## La pestaña de cada proveedor

Como la de Entra ID: la cabecera, con su inicial y el interruptor, y cuatro pestañas:

- **Estado**: la aplicación en el proveedor (nombre, emisor, ID de cliente y secreto —vacío lo conserva—, la dirección de
  vuelta para copiar, *Probar conexión* y *Abrir el proveedor*), **lo que dice el proveedor** (lo último que se supo de
  su descubrimiento: las direcciones de entrar, token, datos de la persona y cierre de sesión, los algoritmos de firma y
  los claims que manda; avisa si el claim de grupos no está entre ellos o falta algún permiso; la página nunca conecta
  al abrirse) y **quién entra**, como un camino: su cuenta en el proveedor → si puede entrar → su cuenta en StorageWeb
  y con qué rol → las cifras de hoy.
- **Usuarios y roles**: de qué claims salen el **nombre de usuario** (en minúsculas; si no llega, el correo), el
  correo, el nombre y los **grupos**; quitar el dominio del nombre; crear la cuenta al entrar o solo dejar entrar a las
  dadas de alta antes; y la **tabla común de grupos y roles** (como la de PAM): un grupo por fila, tal como lo manda el
  proveedor (en Keycloak, con su ruta: `/admins`), con *Puede entrar* y *Rol*; el rol de quien no está en ningún grupo
  con rol y si se vuelve a mirar en cada inicio de sesión.
- **Avanzado**: el texto del botón, qué pedir en cada inicio de sesión (`prompt`: elegir la cuenta, pedir siempre la contraseña,
  el consentimiento), permisos adicionales, el tiempo de espera, **entrar directamente** con él (sin la página de
  entrada; `/login?show_page=1` la sigue enseñando), **cerrar también la sesión en el proveedor** al salir, la dirección
  de **cierre de sesión de canal frontal** para registrarla en el proveedor y, para un proveedor sin descubrimiento
  (OAuth2 sin OpenID Connect) o para cambiar una dirección, las direcciones de autorización, token, userinfo, claves y
  cierre de sesión.
- **Diagnóstico**: con *Guardar lo que manda en cada inicio de sesión* (apagado de forma predeterminada: no se guarda nada de
  nadie), los claims que mandó en el último, para ver de cuál sale cada cosa.

**Eliminar el proveedor**, al final de *Avanzado*, solo se puede si no tiene cuentas ni grupos (se quedarían sin forma de entrar): bórralos antes o, mejor,
apágalo. Queda en la auditoría como `provider_deleted`.

## Cómo comprueba el inicio de sesión

El flujo es *Authorization Code* con PKCE (S256), `state` y `nonce`. A diferencia de Entra ID ([ADR
0004](../../arquitectura/decisiones/0004-firma-id-token.md)), aquí **se comprueba la firma del id_token** con las
claves que publica el proveedor (JWKS; RS256/384/512, PS256/384/512, ES256/384 o, firmado con el secreto del cliente,
HS256/384/512; nunca `none`), además del emisor, el destinatario, `azp`, la caducidad (5 minutos de margen) y el
`nonce`: el emisor lo escribe quien administra y puede ser cualquiera. Si en el id_token falta alguno de los claims de
nombre, correo o grupos, se piden al endpoint *userinfo* (que tiene que ser de la misma persona: el mismo `sub`); sin
id_token (OAuth2 sin OpenID Connect), la persona sale de *userinfo* (su `sub` o, si no tiene, su `id`). El secreto se
manda en el cuerpo (`client_secret_post`) salvo que el proveedor solo admita `client_secret_basic`.

El descubrimiento se guarda una hora y las claves un día; un proveedor que no contesta no se vuelve a preguntar hasta
pasado un minuto, y su fila dice *El proveedor no responde*. La CSP de la web permite ir a su emisor y a sus
direcciones de entrar y salir, y solo a esas.

Las cuentas se reconocen por su proveedor y su `sub`: si cambia su nombre de usuario en el proveedor, la cuenta se
renombra al entrar. Una cuenta dada de alta a mano con su mismo nombre y su mismo origen se vincula en su primera
entrada. Si el proveedor manda `amr` (cómo se autenticó), la auditoría dice si pasó la verificación en dos pasos
(`method=oidc-<uid> mfa=yes` o `mfa=no`).

## En config.json

Los proveedores son una lista en `auth.oidc.providers` (todos sus campos, en la [referencia de
configuración](../../referencia/configuracion.md)). Uno con `"preset": "entraid"` es un Entra ID y lleva los suyos
(`tenant_id`, `sso_library`, `secret_expires_at`, `secret_months`, `secret_warn_days`, `desktop_login`…; los que falten, los
predeterminados de Entra ID): ver [Microsoft Entra ID](entra-id.md#2-configurar-storageweb). En `config.json` o en el entorno se fija
[campo a campo](../../instalacion/configuracion.md#proveedores-de-inicio-de-sesion-oidc-entra-id-saml), por su `uid` (`STORAGEWEB_AUTH__OIDC__PROVIDERS__<UID>__CLIENT_SECRET=…`): lo fijado sale bloqueado en su
pestaña y lo demás se sigue editando en la web; uno con algo fijado no se puede quitar desde la web.

```json
{
  "auth": {
    "oidc": {
      "providers": [
        {"uid": "7b2e9d4a-1c6f-4a3b-8e5d-0f9c2a7b6e13", "label": "Keycloak", "preset": "keycloak", "enabled": true,
         "issuer": "https://sso.example.com/realms/empresa", "client_id": "storageweb",
         "client_secret": "enc:v1:…", "groups_claim": "groups",
         "role_mappings": {"/admins": "admin"}}
      ]
    }
  }
}
```

El `client_secret` se puede escribir cifrado (`storageweb secret-encrypt`); guardado desde la web, siempre lo está.
