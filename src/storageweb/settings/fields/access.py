"""Los campos de la zona *Acceso* de la administración (carpetas personales, cuotas, permisos, enlaces, papelera…).
"""
from __future__ import annotations

from ...i18n import _l
from .model import Field


FIELDS: dict[str, Field] = {
    "storage.home_location_template": Field(
        doc=("Ruta de la carpeta personal dentro de la ubicación de `storage.home_location` (relativa a ella). Tiene que "
             "contener `{username}`. Solo se usa con una ubicación; en el disco del servidor manda `home_template`."),
        label=_l("Template inside the location"),
        page="homes",
        words="home carpeta personal plantilla ubicación almacenamiento s3 smb"),
    "storage.home_enabled": Field(
        doc=("Carpetas personales: cada persona tiene la suya (*Mi carpeta*), además de las compartidas en las que "
             "entra. Apagado, nadie la ve (ni en la web, ni en la unidad de red, ni en la API, ni en VS Code) y los "
             "enlaces a sus archivos no funcionan; no se borra nada y todo vuelve al encenderlo."),
        label=_l("Personal folders"),
        page="homes",
        words="home carpeta personal activar desactivar encender apagar mi carpeta"),
    "storage.home_template": Field(
        doc=("Ruta de la carpeta personal en el disco del servidor (sin `storage.home_location`). Tiene que contener "
             "`{username}`, que se sustituye por el nombre de usuario saneado."),
        label=_l("Personal folder template"),
        page="homes",
        words="home carpeta personal plantilla"),
    "storage.create_home": Field(
        doc="Crear la carpeta personal en el primer acceso del usuario.",
        label=_l("Create the personal folder on first access"),
        page="homes",
        words="home crear"),
    "quotas.warn_percent": Field(
        doc="Desde qué porcentaje de la cuota se avisa: la barra pasa a ámbar y el Resumen lo dice (de 50 a 99).",
        label=_l("Warn from (percent of the quota)"),
        page="quotas",
        words="cuota aviso porcentaje llena casi warn percent full"),
    "quotas.home_quota_mb": Field(
        doc="Cuota predeterminada de las **carpetas personales**, en MB; `0` = sin cuota. Cada usuario puede tener otra "
            "en su ficha, y cada grupo una para sus miembros (`quotas.group_quotas`).",
        label=_l("Quota of personal folders (MB)"),
        page="quotas",
        words="cuota espacio limite quota personal"),
    "quotas.group_quotas": Field(
        doc="Cuota de la carpeta personal de los miembros de cada grupo, en MB, por el **identificador del grupo** (su "
            "uid, el que se copia en su ficha): `{\"3f2c9a8e-…\": 5120}`. Si alguien está en varios, la mayor (`0` = sin cuota gana). La del propio usuario manda sobre la de sus grupos. Se edita en la "
            "ficha de cada grupo (se guarda en el grupo); la de un grupo puesta aquí en config.json no se puede "
            "cambiar desde la web.",
        label=_l("Personal folder quota of the members (MB)"),
        page="quotas",
        words="cuota grupo miembros quota group"),
    "quotas.enforce": Field(
        doc="Si las cuotas **impiden escribir**: lo que no quepa no se puede subir, copiar ni mover (web, API y "
            "unidad de red responden 507). `false` = solo avisan (a partir del 90 % y al superarla).",
        label=_l("Block uploads that do not fit in the quota"),
        page="quotas",
        words="cuota bloquear impedir subir quota enforce block"),
    "storage.home_location": Field(
        doc=("Ubicación de `storage.locations` (su `uid`) donde están las carpetas personales. Vacía = el disco "
             "del servidor (con `home_template`); con una ubicación, la ruta dentro de ella es "
             "`home_location_template`."),
        label=_l("Where personal folders live"),
        page="homes",
        words="ubicación almacenamiento s3 smb nas carpetas personales home"),
    "storage.shares": Field(
        doc="Lista de carpetas compartidas (ver los campos de cada elemento abajo). Las de config.json o del "
            "entorno se ven en la web de solo lectura, junto a las creadas desde la web (que se guardan en su propia "
            "tabla); si un `uid` o una `address` está en los dos sitios, manda config.json.",
        label=_l("Shared folders"),
        page="shares"),
    "storage.shares[].uid": Field(
        doc=("Su identidad: un UUID (por ejemplo `3f2b6c1e-8a4d-4c2b-9e1f-0a7d5c3b2e19`), único. Es lo que guarda todo "
             "lo que la nombra (favoritos, recientes, enlaces, papelera…), así que nunca cambia; la web le da uno "
             "aleatorio al crearla."),
        page="shares"),
    "storage.shares[].address": Field(
        doc=("Su dirección (`/f/<address>/`, la unidad de red, la API): letras, números, `_` y `-`, única; ni "
             "`home` ni algo con forma de uid. Obligatoria en config.json; la web la saca del "
             "`label` al crearla («RR. HH.» → `rr-hh`). Cambiarla no rompe nada guardado, pero sí las direcciones "
             "apuntadas fuera (marcadores, unidades de red). La extensión de VS Code se vincula por el `uid`: no "
             "le afecta."),
        page="shares"),
    "storage.shares[].label": Field(doc="Nombre visible. Predeterminado: `address`.", page="shares"),
    "storage.shares[].location_uid": Field(
        doc=("Ubicación de `storage.locations` (su `uid`) donde está la carpeta (S3, SMB). Vacía = el disco del "
             "servidor (también lo montado en él: NFS, SMB/CIFS…)."),
        page="shares"),
    "storage.shares[].path": Field(
        doc=("En el disco: ruta en el servidor (relativa = respecto a la carpeta del `config.json`). En una "
             "ubicación: ruta dentro de ella (vacía = su raíz)."),
        page="shares"),
    "storage.shares[].quota_mb": Field(
        doc="Cuota de la carpeta compartida en MB; `0` o ausente = sin cuota. Solo avisa.", page="shares"),
    "storage.shares[].trash_enabled": Field(
        doc=("Papelera en esta carpeta (con `trash.enabled`): lo borrado se puede restaurar. `false` = lo que se "
             "borra aquí se elimina para siempre al momento. Predeterminado: `true`."),
        page="shares"),
    "storage.shares[].read_only": Field(
        doc="Solo lectura: únicamente se permite descargar, también a los administradores.",
        page="shares"),
    "storage.shares[].users": Field(
        doc=('Personas con acceso: el uid de cada una (el de su ficha en *Personas → Usuarios*), nunca su nombre; '
             '`["*"]` = todas.'),
        page="shares"),
    "storage.shares[].read_only_users": Field(
        doc=("Personas de `users` (su uid) que solo pueden leer; `\"*\"` = todas las que entran por `[\"*\"]`. Quien entra "
         "también por un grupo con escritura puede escribir."),
        page="shares"),
    "storage.shares[].groups": Field(
        doc=("Grupos con acceso: identificador (uid) de un grupo de *Personas → Grupos* —el de su ficha; el de "
         "*Administradores* es siempre `00000000-0000-5000-8000-000000000001`—, o el identificador externo de uno "
         "que llega de un proveedor aunque no esté dado de alta (grupo del sistema con PAM, Object ID o App Role de "
         "Entra ID). Un uid del rango reservado `00000000-0000-…` que no sea de serie es un error."),
        page="shares"),
    "storage.shares[].read_only_groups": Field(
        doc=("Grupos de `groups` que solo pueden leer (los edita la matriz de accesos). Quien entra también por otro"
         " grupo o por `users` con escritura puede escribir."),
        page="shares"),
    "permissions.user.upload": Field(doc="El rol `user` puede subir archivos.", page="roles"),
    "permissions.user.download": Field(doc="El rol `user` puede descargar archivos.", page="roles"),
    "permissions.user.mkdir": Field(doc="El rol `user` puede crear carpetas.", page="roles"),
    "permissions.user.rename": Field(doc="El rol `user` puede renombrar archivos y carpetas.", page="roles"),
    "permissions.user.delete": Field(doc="El rol `user` puede eliminar archivos y carpetas.", page="roles"),
    "permissions.user.edit": Field(doc="El rol `user` puede editar archivos de texto en el navegador (desde el visor).",
                                   page="roles"),
    "permissions.user.view_trash": Field(
        doc=("El rol `user` puede ver la **papelera**: lo borrado en su carpeta personal y lo que borró él mismo en "
             "las compartidas, con restaurar y eliminar para siempre. Apagado de forma predeterminada: sin él, solo los "
             "administradores ven y restauran (la papelera funciona igual: todo borrado se puede recuperar)."),
        page="roles"),
    "permissions.user.download_quarantined": Field(
        doc=("Descargar lo que *Seguridad → Integridad* tiene **en cuarentena**, para analizarlo. Solo cuenta para "
             "administradores, y un administrador no lo tiene por serlo: se le da con un rol que lo lleve (el de serie "
             "*Analista de cuarentena*) en uno de sus grupos. En el rol `user` no sirve de nada."),
        page="roles"),
    "permissions.default_role": Field(
        doc=("El rol de las **cuentas nuevas**: las que se dan de alta desde la web o con `storageweb-admin "
             "user-create` sin `--role`, las importadas y las que crea un método de inicio de sesión al entrar si el suyo "
             "(*Rol de quien no está en ninguna fila con rol*) está vacío. `user`, `admin` o la clave de un rol propio "
             "(*Acceso → Roles*). Las cuentas que ya existen no cambian."),
        label=_l("Role of new accounts"),
        page="roles",
        words="rol predeterminado cuentas nuevas alta usuarios nuevos default role"),
    "permissions.user.share_links": Field(doc=("El rol `user` puede crear **enlaces para compartir** con gente de fuera "
                                         "(ver `links.*`). Apagado de forma predeterminada."), page="roles"),
    "links.enabled": Field(
        doc=("Enlaces para compartir un archivo o una carpeta con gente sin cuenta (`/s/<token>`): con caducidad, "
             "contraseña opcional y límite de descargas, o un **buzón** para que suban archivos. Los crea quien tenga "
             "el permiso *Compartir con enlaces* (los administradores siempre). Apagado, ninguno funciona (ni los ya "
             "creados) y no se pueden crear."),
        label=_l("Share links"),
        page="links",
        words="enlaces compartir fuera público externo link share anonymous"),
    "links.default_days": Field(
        doc="Cuántos días dura un enlace si quien lo crea no elige otra cosa (de `1` a `3650`).",
        label=_l("Days a link lasts by default"),
        page="links",
        words="enlaces caducidad días"),
    "links.max_days": Field(
        doc=("Lo máximo que puede durar un enlace, en días (de `0` a `3650`); `0` = sin máximo, y entonces se pueden "
             "crear enlaces que no caducan."),
        label=_l("Days a link can last at most"),
        page="links",
        words="enlaces caducidad máximo días"),
    "links.require_password": Field(
        doc="Exigir contraseña a todos los enlaces nuevos (los ya creados no cambian).",
        label=_l("Require a password for every link"),
        page="links",
        words="enlaces contraseña obligatoria"),
    "links.keep_days": Field(
        doc=("Días que se conservan los enlaces **revocados o caducados** (siguen en la lista, con los filtros "
             "*Revocados* y *Caducados*) antes de que la limpieza diaria borre su fila; `0` = nunca se borran. Su "
             "historial no se borra con ellos: sigue `links.history_keep_days` y se ve en el filtro *Eliminados*."),
        label=_l("Keep revoked or expired links (days)"),
        page="maintenance",
        words="enlaces conservar revocados quitados caducados borrar limpieza días retención"),
    "links.history_keep_days": Field(
        doc=("Días que se conserva el **historial** de los enlaces (cada visita, descarga, subida, contraseña "
             "equivocada… con su IP y navegador); `0` = siempre. "
             "Con un número, no puede ser menor que `links.keep_days`: un enlace no se queda sin su historial."),
        label=_l("Keep the history of the links (days)"),
        page="maintenance",
        words="enlaces historial actividad trazabilidad conservar retención días ip navegador"),
    "links.drop_boxes_enabled": Field(
        doc=("Permitir **buzones**: enlaces a una carpeta para que alguien de fuera suba archivos sin ver lo que hay "
             "(necesitan además poder subir a esa carpeta)."),
        label=_l("Allow drop boxes"),
        page="links",
        words="buzón subir enlace recibir archivos upload drop box"),
}
