# Base de datos en PostgreSQL

De serie, StorageWeb guarda sus datos en un archivo de SQLite, dentro de la carpeta de datos. No hay que instalar ni mantener nada, y es lo recomendado casi siempre. En su lugar puede usar un servidor **PostgreSQL 16 o posterior**.

| | SQLite | PostgreSQL |
|---|---|---|
| **Cuándo** | La mayoría de instalaciones | Ya tienes un servidor PostgreSQL con sus copias y su vigilancia, o mucha gente escribe a la vez |
| **Escribir** | Uno solo cada vez; los demás esperan su turno | Varios a la vez |
| **Cada consulta** | Va al disco del equipo | Va y vuelve por la red: el servidor tiene que estar cerca |
| **Qué instalar** | Nada | El [extra](index.md#extras-opcionales) `postgresql` |

En la base de datos están las cuentas, los ajustes, los enlaces, la papelera y la auditoría. **Los archivos de los usuarios siguen en sus carpetas**, y el [índice de *Buscar*](../administracion/sistema/buscador.md) sigue en un archivo de la carpeta de datos.

!!! warning "Un StorageWeb por base de datos"
    PostgreSQL no sirve para repartir StorageWeb entre varios equipos: lo que está en marcha en uno (los trabajos, las cuotas, los límites) los demás no lo ven. Para atender a más gente, usa [varios procesos](configuracion.md#varios-procesos) en el mismo equipo.

## Instalarla

1. **Crea la cuenta y la base de datos** en el servidor. Que la cuenta sea su dueña: StorageWeb crea las tablas y activa la extensión `citext`, que viene con PostgreSQL (en RHEL y Fedora, en el paquete `postgresql-contrib`).

    ```bash
    sudo -u postgres createuser --pwprompt storageweb
    sudo -u postgres createdb --owner=storageweb --encoding=UTF8 --template=template0 storageweb
    ```

2. **Añade el extra `postgresql`** al entorno de StorageWeb ([cómo](index.md#extras-opcionales)). La imagen Docker ya lo trae.

3. **Pon la dirección** en `config.json`, sin la contraseña:

    ```json
    {"database": "postgresql://storageweb@bd.ejemplo.com/storageweb"}
    ```

    y la contraseña, en la variable `STORAGEWEB_DATABASE_PASSWORD`. También puede ir en `config.json`, en `database_password`, mejor [cifrada](../administracion/seguridad/secretos.md).

4. **Comprueba y arranca.** `storageweb-admin config-check` lee la configuración. Al arrancar, StorageWeb crea las tablas; si no puede conectar, no arranca y dice por qué.

En *Sistema → Información → Base de datos* se ve el servidor en uso y su versión. Lo que se hace desde *Mantenimiento → Base de datos* cambia un poco: [Mantenimiento](../administracion/sistema/mantenimiento.md#base-de-datos).

### Con Docker Compose

```yaml
services:
  storageweb:
    image: ghcr.io/vsc55/storageweb:latest
    environment:
      STORAGEWEB_DATABASE: postgresql://storageweb@db/storageweb?sslmode=disable
      STORAGEWEB_DATABASE_PASSWORD: ${DB_PASSWORD}
    volumes:
      - storageweb-data:/data
    depends_on:
      db:
        condition: service_healthy

  db:
    image: postgres:17
    environment:
      POSTGRES_USER: storageweb
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    volumes:
      - db-data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U storageweb"]
      interval: 5s

volumes:
  storageweb-data:
  db-data:
```

La contraseña va en un archivo `.env`, al lado: `DB_PASSWORD=…`. Aquí `sslmode=disable` vale porque los dos contenedores hablan por la red privada de Compose y el puerto de la base de datos no se publica.

## La conexión, cifrada

- **A otro equipo se va siempre con TLS**, y se comprueba que el certificado sea de una autoridad que el sistema conoce y esté a nombre de ese servidor. Si algo no cuadra, no se conecta.
- **A `localhost` o por un *socket*** no se pide. Para un *socket*: `postgresql://storageweb@/storageweb?host=/run/postgresql`.

Se cambia al final de la dirección:

| Se añade | Para |
|---|---|
| `?sslrootcert=/ruta/ca.pem` | Una autoridad propia, la de tu empresa. El certificado se sigue comprobando entero |
| `?sslmode=disable` | Ir sin cifrar: quien esté en medio lo ve todo. Solo en una red en la que confíes |

Vale cualquier otro [parámetro de conexión de PostgreSQL](https://www.postgresql.org/docs/current/libpq-connect.html#LIBPQ-PARAMKEYWORDS), menos `password`.

**Cuántas conexiones:** hasta una por cada petición que se atiende a la vez, más las de las tareas y los trabajos en segundo plano. Con los valores predeterminados son unas 20 por proceso. Si el servidor tiene un límite por cuenta, que quepan.

## Pasar de SQLite a PostgreSQL, o al revés

La orden [`db-copy`](../referencia/cli.md#db-copy) copia la base de datos en uso a otra vacía y comprueba, tabla a tabla, que las dos son iguales. La de ahora solo se lee.

1. Crea la cuenta y la base de datos nuevas y añade el extra, como en [Instalarla](#instalarla). No cambies aún la configuración.
2. **Comprueba que se puede,** sin copiar nada. Pregunta la contraseña del servidor:

    ```bash
    sudo storageweb-admin db-copy --dry-run postgresql://storageweb@bd.ejemplo.com/storageweb
    ```

3. **Para StorageWeb** y repite la orden sin `--dry-run`. Lo que alguien cambiara después de copiar se quedaría en la base de antes.
4. Pon la dirección nueva en `database`, y la contraseña, y arranca StorageWeb.

Para ir de PostgreSQL a SQLite, el destino es la ruta de un archivo que no exista: `db-copy /var/lib/storageweb/storageweb.db`. También vale para cambiar de servidor.

- **Si algo falla** (se corta la red, no hay sitio), se dice, y el destino no se usa. Se puede repetir.
- **Hace falta sitio** en la carpeta de datos para una copia de la base mientras dura.
- **Para volver atrás,** deja la configuración como estaba. Lo que se haya hecho desde el cambio se queda en la nueva.
- **Los archivos de los usuarios y las claves** (`encryption.key`, `secret_key`) no se tocan: siguen en su sitio.

También se puede con una [copia de seguridad](../administracion/sistema/copias.md): lleva los datos siempre en el mismo formato, y una hecha con un motor se restaura en el otro.

## Las copias

*Sistema → Copias de seguridad* funciona igual, y en la copia van todos los datos como estaban en un mismo momento, aunque alguien siga trabajando. No necesita `pg_dump`. Si el servidor ya tiene sus propias copias, valen también: guarda además la carpeta de datos, donde está la [clave de cifrado](../administracion/seguridad/secretos.md).
