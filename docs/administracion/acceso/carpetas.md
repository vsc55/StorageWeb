# Carpetas compartidas

*Acceso → Carpetas compartidas* muestra cada carpeta con quién entra y con qué permiso, y avisa si la ruta no existe en el servidor. En la ficha de cada carpeta se cambian el nombre, la etiqueta, la ruta y *Solo lectura para todos*, y se da o se quita el acceso a **todos los usuarios**, a un **usuario** o a un **grupo**, cada uno con *Lectura y escritura* o *Solo lectura*. Quitar una carpeta no borra sus archivos. La *Matriz de accesos* es la misma información vista por grupos.

![Acceso → Carpetas compartidas: cada carpeta con quién entra y con qué permiso](../../img/admin/carpetas.webp)

![La ficha de una carpeta: ruta, cuota y quién entra](../../img/admin/carpeta.webp)

## Quién entra y con qué permiso

- **Personal:** sale de `storage.home_template`, o de la ruta personalizada del usuario (campo *Carpeta personal*). Se crea en el primer acceso si `create_home` está activo.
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
