# Cuotas

Las cuotas **impiden escribir lo que no quepa** (`quotas.enforce`, encendido de forma predeterminada): no se puede subir, copiar ni mover a una carpeta lo que la deje por encima de su cuota. La web lo explica en cada archivo rechazado, la unidad de red y la API responden `507 Insufficient Storage` con el motivo, y la extensión de VS Code para y lo avisa. Apagado, las cuotas solo avisan. En los dos casos se ven en el explorador (barra en el panel de la carpeta y un aviso encima de la lista a partir del 90 %, `quotas.warn_percent`, y al superarla), en *Mi perfil* y en la administración.

*Acceso → Cuotas* tiene arriba una **banda** (la cuota de todos, si se rechaza lo que no cabe y cuántas pasan del
aviso; ámbar si alguna pasa del aviso y roja si pasa de su cuota, que además sale en el [Resumen](../index.md) y en los
puntos del menú) y cuatro pestañas. Con las [carpetas personales apagadas](carpetas-personales.md#apagarlas) solo cuentan
las de las carpetas compartidas; las de las personas se guardan para cuando se enciendan.


- **Ahora** (solo datos, de lo último medido): **cómo de llenas están** las carpetas personales con cuota, por tramos; las
  que **pasan del aviso**, personales y compartidas; **de dónde sale la cuota de cada persona** —la suya, si tiene una
  puesta a mano; si no, la mayor de sus grupos (`0` en un grupo = sin límite); si no, la de todos—, con cuántas personas
  tienen cada una; y **Probar con una persona**: qué cuota tiene alguien y por qué.
- **Ajustes**: *Carpetas personales* (la cuota de todos) y *Cuando una cuota se llena* (desde cuándo avisar y si se
  bloquea lo que no cabe); al pie, cuándo se vuelve a medir.
- **Grupos y personas**: las cuotas puestas a mano, con cuántas personas usan la de cada grupo; se cambian en el grupo o en
  la persona.
- **Carpetas compartidas**: la cuota de cada una; se cambia en su ficha (pestaña *Ajustes*).

![Acceso → Cuotas, pestaña Ahora: cómo de llenas están y de dónde sale la cuota de cada persona](../../img/admin/cuotas.webp)

```mermaid
flowchart TD
    W["Subir, copiar o mover a una carpeta<br/>(web, API o unidad de red)"] --> Q{"¿Tiene cuota y<br/>quotas.enforce está activo?"}
    Q -- No --> OK[Se escribe]
    Q -- Sí --> C{"¿Usado + lo que otros están guardando<br/>+ lo que entra − lo que se libera<br/>cabe en la cuota?"}
    C -- Sí --> A[Se aparta el sitio] --> OK
    C -- No --> X["Se rechaza: aviso en la web,<br/>507 en la unidad de red y la API"]
    OK --> R["Se suma al uso guardado.<br/>Si falla, se devuelve el sitio"]
```

- **Carpetas personales:** cuota predeterminada en *Acceso → Cuotas* (`quotas.home_quota_mb`, en MB; `0` = sin cuota).
    - **Por grupo:** en la ficha de cada grupo (*Personas → Grupos*), la cuota de la carpeta personal de sus miembros (`quotas.group_quotas`). Si alguien está en varios grupos con cuota se aplica la mayor (`0` = sin cuota gana).
    - **Por usuario:** en su ficha (*Personas → Usuarios*), y manda sobre la de sus grupos: vacío = la de sus grupos o la predeterminada, `0` = sin cuota. La ficha muestra también cuánto ocupa su carpeta.
- **Carpetas compartidas:** cuota de cada una en su ficha (*Acceso → Carpetas compartidas*; `storage.shares[].quota_mb`). La ficha muestra cuánto ocupa.

Qué cuenta en cada operación:

- **Subir** (web, por partes y unidad de red): el tamaño del archivo. Con la subida por partes se comprueba al empezar (contando lo que ya se está subiendo a la carpeta) y otra vez al acabar; cada persona puede tener como mucho 20 subidas a medias. Por WebDAV se comprueba también al acabar de recibir, y sobrescribir un archivo descuenta lo que ocupaba el anterior.
- **Copiar** y **mover a otra carpeta**: lo que ocupa lo copiado en la carpeta de destino. Mover dentro de la misma carpeta no ocupa más y nunca se rechaza.
- **Varias cosas a la vez**: el sitio se reserva mientras se guarda o se copia, así que entre todas tampoco pasan de la cuota. Si algo falla, su sitio vuelve a quedar libre.
- Lo que no ocupa más que antes (guardar encima algo más pequeño) se acepta aunque la carpeta pase de su cuota.
- Borrar nunca se rechaza, aunque la carpeta esté por encima de la cuota.

La unidad de red publica la cuota (propiedades `quota-used-bytes` y `quota-available-bytes` de WebDAV, RFC 4331), así que el Explorador de Windows muestra el espacio usado y libre de la unidad: lo que deja la cuota o, sin cuota, el espacio libre del disco del servidor.

## Cómo se mide el uso

Recorrer una carpeta remota grande (S3, SMB, SFTP…) es caro, y otro programa puede estar cambiando los mismos archivos sin pasar por StorageWeb. Por eso, como Nextcloud u ownCloud:

1. **Se lleva la cuenta** de lo que hace StorageWeb: lo que se sube, copia, mueve o edita desde la web, la API o la unidad de red suma o resta al momento.
2. **Se reconcilia en segundo plano** con lo que hay de verdad: la tarea de mantenimiento *Uso de las cuotas* (cada hora de forma predeterminada, en [*Sistema → Mantenimiento → Programación*](../sistema/mantenimiento.md)) vuelve a medir todas las carpetas con cuota, primero las que llevan más sin medirse, aunque nadie entre; y si al pedirla la medida es más vieja que ese intervalo, o algo la deja dudosa (borrar una carpeta, cuyo tamaño no se sabe), se vuelve a recorrer la carpeta en un hilo aparte (hasta 10 minutos o 10 millones de elementos, dos carpetas a la vez como mucho) mientras se sigue usando la medida anterior. Así aparece lo que otros cambien directamente en el disco o el bucket.
3. **Nunca se recorre una carpeta mientras alguien espera**, salvo la primera vez desde que arranca el servicio (sin una medida no se podría aplicar la cuota; acotada a 10 segundos o 500.000 elementos). Las carpetas compartidas ya se miden al arrancar, en la tarea de monitorización.

Junto a la barra de la cuota pone **«Medido hace X»** (o «Midiendo el uso otra vez…»). Si una carpeta es tan grande que no da tiempo a recorrerla, se muestra como «≥» lo contado.

Si una ubicación no responde, se sigue usando la última medida y se vuelve a probar al cabo de un minuto: no se da por vacía.

Si una ubicación ya tiene sus propios límites (un bucket con cuota del proveedor, un NAS con cuotas), márcala como **No cuenta para la cuota** (`quota_exempt` en `storage.locations`): sus carpetas no tienen cuota y su uso no se mide.

El **espacio libre** del almacenamiento se muestra junto a la cuota cuando se sabe: en el disco del servidor (total y libre); S3 y Azure no tienen un tamaño fijo y se indican así; en SMB, SFTP, FTP y WebDAV remotos no se muestra.
