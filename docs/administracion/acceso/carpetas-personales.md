# Carpetas personales

Cada persona tiene su carpeta personal (*Mi carpeta* en el explorador). *Acceso → Carpetas personales* dice dónde viven,
cómo se crean y lo que ocupan. Arriba, una **banda** con cuántas hay, dónde viven, lo que ocupan las medidas, las que pasan
del aviso de su cuota y las que aún no se han creado (naranja si alguna pasa del aviso o, sin crearlas al entrar, alguna no
existe; roja si alguna pasa de su cuota; gris si están apagadas). Debajo, cuatro pestañas:

- **Ahora** (solo datos; la página no recorre ninguna carpeta): cuántas hay, lo que ocupan (lo último medido: el uso de una
  carpeta personal se mide cuando tiene [cuota](cuotas.md)), cuántas están cerca de su cuota y lo libre donde viven; **las
  que más ocupan**, cada una frente a su cuota y de dónde sale esa cuota (la suya, la de un grupo o la de todos) con su
  último acceso; las que **aún no se han creado** (solo en el disco del servidor: en una ubicación no se mira) y las
  **propias**, con su carpeta fuera de la plantilla.
- **Dónde viven**: en el disco del servidor (`storage.home_template`, una ruta con `{username}`, que se sustituye por el
  nombre de la cuenta) o en una [ubicación de almacenamiento](../sistema/ubicaciones.md) (`storage.home_location`, con su
  propia plantilla dentro de ella, `storage.home_location_template`). Se guardan las dos: cambiar de sitio no pierde la
  otra. Debajo, un ejemplo con la plantilla resuelta para una cuenta.
- **Cómo se crean**: *Crear la carpeta personal en el primer acceso* (`storage.create_home`). Apagado, tiene que
  existir ya: quien no la tenga verá un error en vez de su carpeta.
- **Propias**: las personas con una ruta propia (el campo *Carpeta personal* de su ficha, en *Personas → Usuarios*): para
  ellas la plantilla no cuenta.

## Apagarlas

El interruptor de la cabecera (`storage.home_enabled`, encendido de forma predeterminada) quita las carpetas personales a
todo el mundo, para quien solo quiera carpetas compartidas:

- Nadie ve la suya: ni en la web, ni en la unidad de red, ni en la API, ni en VS Code. Los enlaces a sus archivos dejan de
  funcionar y sus cuotas no cuentan.
- **No se borra ningún archivo.** Al encenderlas, todo vuelve como estaba, también los enlaces que no hayan caducado.
- *Archivos* abre la primera carpeta compartida de cada persona. Quien no entra en ninguna se queda sin carpetas: antes de
  guardar, la página avisa de cuántas personas son.
- La limpieza de la papelera sigue con lo que ya había en ella, y los administradores siguen viendo lo que ocupan.

## Dónde pueden estar

En el disco del servidor, la carpeta tiene que estar dentro de las [carpetas permitidas](../sistema/ubicaciones.md#carpetas-permitidas),
si hay lista. La cuota de cada una, en [Cuotas](cuotas.md).

![Acceso → Carpetas personales, pestaña Ahora: las que más ocupan frente a su cuota](../../img/admin/personales.webp)
