# Carpetas compartidas

*Acceso → Carpetas compartidas* muestra cada carpeta con quién entra y con qué permiso, y avisa si la ruta no existe en el servidor. En la ficha de cada carpeta se cambian el nombre, la etiqueta, la ruta y *Solo lectura para todos*, y se da o se quita el acceso a **todos los usuarios**, a un **usuario** o a un **grupo**, cada uno con *Lectura y escritura* o *Solo lectura*. Quitar una carpeta no borra sus archivos. La *Matriz de accesos* es la misma información vista por grupos.

![Acceso → Carpetas compartidas: cada carpeta con quién entra y con qué permiso](../../img/admin/carpetas.webp)

![La ficha de una carpeta: ruta, cuota y quién entra](../../img/admin/carpeta.webp)

## Quién entra y con qué permiso

En la ficha de la carpeta, la tarjeta **Quién entra**:

- **Un solo buscador** para grupos y personas, por nombre, usuario, descripción o correo, sin tildes ni mayúsculas: no hay que elegir antes si es un grupo o un usuario. Cada resultado lleva su avatar, cuántos miembros tiene o su correo, y si ya entra (sale marcado y no se puede elegir otra vez) o está deshabilitado (un grupo o una cuenta deshabilitados no dan acceso). Con un proveedor con directorio (Entra ID), también salen los grupos del directorio que aún no están en StorageWeb, y un Object ID escrito tal cual se puede añadir como grupo.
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
