# Carpetas compartidas

*Acceso → Carpetas compartidas* tiene arriba una **banda** que dice cómo están todas en una línea: cuántas hay, la
que no existe en el servidor (en rojo, con *Ver la que falla*) o la que se está llenando (en naranja), cuántas están en
el disco del servidor y cuántas en ubicaciones, lo que ocupan y cuántas personas entran en alguna. Debajo, dos vistas,
que se eligen arriba y se recuerdan:

- **Lista**: una fila por carpeta con su punto (verde, naranja si pasa del aviso de su cuota, rojo si no existe), dónde
  está (el disco del servidor o la ubicación, con su icono, y la ruta), quién entra y con qué nivel, lo que ocupa frente
  a su cuota (lo último medido: la página no recorre las carpetas) y lo último que pasó dentro, con quién. Encima, los
  filtros *Todas*, *Con problemas*, *Casi llenas*, *Solo lectura* y *Abiertas a todos* (salen los que tienen alguna;
  el elegido se recuerda) y una búsqueda por nombre, dirección, ruta o quién entra.
- **Matriz**: la misma información vista por grupos: una fila por grupo y una columna por carpeta (con su punto y dónde
  está). Cada celda es un botón que pasa por *—*, *Lectura* y *Escritura* (en una carpeta de solo lectura, sin
  *Escritura*); lo cambiado queda marcado hasta guardar con la barra de siempre. Arriba, filtrar grupos o carpetas y
  *Solo grupos con algún acceso*. Ver también [Grupos](../personas/grupos.md).

Al pulsar una carpeta se abre su **ficha**, como la de una [ubicación](../sistema/ubicaciones.md): todas las carpetas a
la izquierda, con su punto, y la ficha a lo ancho, con su cabecera (*Abrir* en el explorador y *Clonar* —la misma
carpeta con otro nombre y otra dirección, para cambiar la ruta—) y cinco pestañas:

- **Resumen**: el espacio frente a su cuota, cuántas personas entran (con escritura y solo lectura), lo último que pasó
  dentro, y en una tarjeta dónde está, si es de solo lectura, si está abierta a todos, si tiene papelera y quién entra.
- **Quién entra**: abajo.
- **Dónde está**: la etiqueta, el nombre de la dirección (`/f/<nombre>`), dónde viven sus archivos (el disco del
  servidor o una ubicación) y la ruta; en rojo si no existe.
- **Ajustes**: *Escritura y papelera* (*Solo lectura para todos* y la papelera de esta carpeta) y *Cuota* (con lo que
  ocupa ahora). Al final, **Eliminar la carpeta compartida**: nadie la vuelve a ver y sus enlaces dejan de funcionar, pero
  sus archivos se quedan en el servidor.
- **Lo que ha pasado**: lo último de la [auditoría](../seguridad/auditoria.md) dentro de la carpeta y en la carpeta
  misma (crearla, cambiar quién entra), por días.

Una carpeta nueva tiene solo *Quién entra*, *Dónde está* y *Ajustes*, y se crea al guardar. Guardar deja en su ficha.

![Acceso → Carpetas compartidas: cada carpeta con quién entra y con qué permiso](../../img/admin/carpetas.webp)

![La ficha de una carpeta: ruta, cuota y quién entra](../../img/admin/carpeta.webp)

## Quién entra y con qué permiso

En la ficha de la carpeta, la pestaña **Quién entra**:

- **Un solo buscador** para grupos y personas, por nombre, usuario, descripción o correo, sin tildes ni mayúsculas: no hay que elegir antes si es un grupo o un usuario. Cada resultado lleva su avatar, cuántos miembros tiene o su correo, y si ya entra (sale marcado y no se puede elegir otra vez) o está desactivado (un grupo o una cuenta desactivados no dan acceso). Con un proveedor con directorio (Entra ID), también salen los grupos del directorio que aún no están en StorageWeb, y un Object ID escrito tal cual se puede añadir como grupo.
- Lo elegido entra en la tabla **al momento**, marcado *nuevo · sin guardar*, con el permiso que se haya elegido al lado del buscador; se aplica al guardar (*Descartar* lo quita).
- **La tabla** dice, por cada vía (todos, un grupo, una persona), **quiénes entran por ella** (despliega sus nombres) y arriba cuántas personas entran en total y cuántas con escritura.
- **Comprobar a una persona**: con qué permiso entraría y por qué vías, con lo que hay ahora en la tabla (también lo que aún no se ha guardado).


- **Personal:** sale de `storage.home_template` en el disco del servidor o, si están en una ubicación de almacenamiento (`storage.home_location`), de `storage.home_location_template` dentro de ella; o de la ruta personalizada del usuario (campo *Carpeta personal*). Se crea en el primer acceso si `create_home` está activo.
- **Compartidas:** se asignan por usuario o por [grupo](../personas/grupos.md). El acceso de un grupo puede ser de lectura y escritura o de solo lectura (`read_only_groups`); un usuario puede escribir si entra por su nombre o por algún grupo que no sea de solo lectura. Si la carpeta es `read_only`, nadie escribe.

```mermaid
flowchart TD
    U[Usuario] --> H["Mi carpeta: siempre,<br/>con los permisos de su rol"]
    U --> Q{"Cada carpeta compartida:<br/>¿por qué vías entra?"}
    Q --> A["Abierta a todos (*)"]
    Q --> N[Por su nombre]
    Q --> G["Por un grupo<br/>(local, Entra ID o sistema)"]
    Q --> AD["Grupo Administradores,<br/>si es admin"]
    A & N & G & AD --> W{"¿Alguna vía permite escribir<br/>y la carpeta no es de solo lectura?"}
    W -- Sí --> E["Escritura: subir, renombrar, borrar…<br/>según los permisos del rol"]
    W -- No --> L[Solo lectura: descargar]
```
