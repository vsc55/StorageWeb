# Las palabras de StorageWeb

Cada cosa tiene **una palabra** en la interfaz y en la documentación, y cada palabra dice **una cosa**. Esta página es para quien escribe un texto: un botón, un aviso, un error, la ayuda de un campo o una página de esta documentación. Qué es cada cosa, explicado para quien usa StorageWeb, está en [Conceptos](../empezar/conceptos.md); cómo se llaman en el código, en [Normas de código](CODING_STANDARDS.md#nombres).

Los textos se escriben en inglés y se traducen al español ([Textos y traducciones](extender.md#textos-y-traducciones)): las dos columnas van juntas. *No se escribe* son las palabras que se usaron para lo mismo y se descartaron; `tests/unit/test_words.py` falla si vuelven las más fáciles de escribir sin pensar.

## Personas y acceso

| Inglés | Español | Qué es | No se escribe | Salvo |
|---|---|---|---|---|
| user | usuario | Cuenta con la que se entra en StorageWeb | | «Persona» al hablar de quien usa la aplicación; «cuenta», al hablar de su estado o de su inicio de sesión |
| administrator | administrador | Quien tiene el rol Administrador | | |
| group | grupo | Conjunto de usuarios que da carpetas, rol y cuota | | |
| role | rol | Conjunto de permisos sobre los archivos | | |
| permission | permiso | Cada acción que un rol permite | scope | «Alcance» es el de un token; los scopes de OAuth, literales |
| folder (of StorageWeb) | carpeta (de StorageWeb) | La personal o una compartida: donde se entra a trabajar | raíz | `root` en el código y la API; «raíz», la carpeta de arriba de una ubicación |
| personal folder | carpeta personal | La de cada usuario | home | «Inicio» (*Home*) es la página de cada persona, no la carpeta |
| shared folder | carpeta compartida | Carpeta a la que entran varios, con su dirección y su nombre visible | | |
| address | dirección | Lo que identifica la carpeta en la URL, en WebDAV y en la API | nombre | |
| share link | enlace para compartir (corto: enlace) | Enlace público a un archivo o carpeta, para gente sin cuenta | enlace compartido, enlace público | |
| drop box | buzón | Enlace por el que alguien de fuera sube archivos sin ver lo que hay | enlace de subida | El buzón de correo de Microsoft 365 |
| visit | visita | Cada vez que se abre un enlace para compartir | acceso | |
| API token | token de API (corto: token) | Clave de un programa para actuar como un usuario | | El de las métricas y el del bot de Telegram son otros: se dice de qué |
| service account | cuenta de servicio | Cuenta de un programa: sin contraseña ni inicio de sesión, solo con tokens | cuenta de sistema, usuario técnico | |
| token waiting to be picked up | token por recoger | El que un administrador ha preparado para una persona y aún no tiene secreto | token pendiente, oferta | `offer` en el código y la API |
| credential | credencial | Usuario y secreto guardados una vez y usados en varios sitios | | |
| read only | solo lectura | Se ve y se descarga, no se cambia | solo leer | |

## Almacenamiento y archivos

| Inglés | Español | Qué es | No se escribe | Salvo |
|---|---|---|---|---|
| storage location | ubicación de almacenamiento (corto: ubicación) | Conexión con un almacenamiento distinto del disco del servidor | sitio remoto, almacenamiento externo | La página se llama *Almacenamiento* |
| remote location | ubicación remota | Ubicación que no es el disco del servidor | ubicación externa | |
| file | archivo | Cualquier archivo, también los del servidor | fichero | |
| trash | papelera | Donde va lo eliminado hasta que pasan sus días | | |
| fingerprint | huella | SHA-256 del contenido de un archivo | *hash* | |
| in quarantine | en cuarentena | Archivo que nadie puede abrir hasta que se revise | en revisión | |
| to review | por revisar | Caso de integridad abierto | en revisión | |

## Iniciar sesión y conectarse

| Inglés | Español | Qué es | No se escribe | Salvo |
|---|---|---|---|---|
| sign in | iniciar sesión | Identificarse para entrar | | «Entrar» vale en las frases y en los botones |
| sign-in | inicio de sesión | Cada vez que alguien se identifica, fallido = no lo consiguió | entrada, acceso, Log-in | «Entrada» es cada fila de la auditoría |
| sign-in page | página de inicio de sesión | La página donde se escriben usuario y contraseña | página de entrada, pantalla de entrada | |
| sign-in method | método de inicio de sesión | Local, PAM, LDAP o un proveedor | forma de entrar | |
| provider | proveedor | Servicio externo que identifica a la persona (OIDC, SAML, LDAP) | | |
| client ID | ID de cliente | Identificador de la aplicación registrada en el proveedor | | El texto literal del portal de cada proveedor |
| tenant ID | ID del tenant | Identificador de la organización en Entra ID | | El texto literal del portal de Entra ID |
| return address | dirección de vuelta | Adonde el proveedor devuelve a la persona tras identificarse | redirect URI | Entre paréntesis, donde haya que buscarla en el portal del proveedor |
| public address | dirección pública | La dirección con la que se llega a StorageWeb desde fuera (`network.public_url`) | nombre público, URL pública | |
| two-step verification | verificación en dos pasos | Un código o una passkey además de la contraseña | 2FA, MFA | `mfa` en el código y en los comandos |
| authenticator app | aplicación de autenticación | La que da los códigos de 6 dígitos | app de verificación | |
| passkey | passkey | Clave del dispositivo que sustituye o completa la contraseña | llave de acceso | |
| connection | conexión | Servidor, usuario y token guardados en VS Code | | No es el servidor: un servidor puede tener varias |

## Estados

| Inglés | Español | Qué es | No se escribe | Salvo |
|---|---|---|---|---|
| disabled | desactivado (desactivar, activar) | Cuenta, grupo, token, método de inicio de sesión o servidor de VS Code que se conserva pero no da acceso | deshabilitado / habilitado | Las directivas de Windows dicen *Habilitada* y *Deshabilitada* |
| off | apagado (apagar, encender) | Función, ajuste, tarea o canal que no se usa | desactivado | La verificación en dos pasos se activa y se desactiva |
| blocked | bloqueado | Dirección o cuenta que no puede entrar durante un tiempo | baneado | `banned` en el código y la API, para las direcciones |
| in use | en uso | Archivo o carpeta que un programa tiene abierto por la unidad de red: nadie más lo cambia hasta que lo suelta o caduca | bloqueado | `lock` en el código, y «bloqueo de WebDAV» en la documentación técnica |
| locked | fijado | Ajuste puesto en config.json o en el entorno: no se cambia en la web | bloqueado | |
| allow list | lista de permitidas | Direcciones que nunca se bloquean | lista blanca | |
| offense | infracción | Cada fallo de una dirección que cuenta para bloquearla | falta | |
| expire | caducar | Dejar de valer por la fecha | expirar | |
| default | predeterminado | Valor que se usa si nadie lo cambia | de serie, por defecto | |
| built-in | de serie | Viene con StorageWeb y no se elimina (rol, grupo, ilustración, lista) | predeterminado | |

## Lo que se hace

| Inglés | Español | Qué es | No se escribe | Salvo |
|---|---|---|---|---|
| create | crear | Hacer algo que no existía (usuario, grupo, rol, token, enlace) | nuevo | El título y el botón cortos: *Nuevo usuario* |
| add | añadir | Meter en una lista algo que ya existe o es una línea de ajustes | | |
| register | registrar | Dar de alta una aplicación en Entra ID | | |
| edit | editar | Abrir para cambiar | | «Cambiar» vale para una sola cosa (la contraseña) |
| delete | eliminar | Hacer que algo deje de existir: un archivo, un usuario, un grupo, un rol, una carpeta compartida, una ubicación, una credencial, un proveedor. Si algo se queda (los archivos de la carpeta), lo dice la pregunta | borrar (en botones, preguntas y resultados), quitar | «Borrar» vale en explicaciones |
| delete for good | eliminar para siempre | Sin papelera ni vuelta atrás | borrar del todo | |
| remove | quitar | Sacar de una lista o dejar de usar: un favorito, un miembro de un grupo, una fila, un filtro, el logo, una passkey de la cuenta | | |
| discard | descartar | Tirar cambios sin guardar o una subida a medias | | |
| empty | vaciar | Eliminar para siempre todo lo de la papelera | | |
| clear | vaciar | Dejar una lista o una caja vacía (el historial, *Recientes*) | limpiar, borrar | Los filtros de una lista se quitan (*Quitar filtros*). La «limpieza» es la tarea que elimina sola lo antiguo |
| revoke | revocar | Dejar sin efecto un token (también el de las métricas) o un enlace, conservando su historial | quitar, dejar de compartir | |
| pick up | recoger | Quedarse un token que preparó un administrador: ahí se genera su secreto | aceptar, reclamar | |
| withdraw | retirar | Quitar un token por recoger antes de que lo recojan | revocar, cancelar | |
| cancel | cancelar | No seguir con lo que se iba a hacer | | |
| close | cerrar | Quitar de la vista una ventana | | |
| test | probar | Conectar de verdad, o usar una contraseña, para ver si funciona | | |
| check | comprobar | Mirar que algo está como tiene que estar, sin conectar | revisar | *Verificar la integridad* es el nombre de la tarea sobre los archivos |
| search | buscar | Encontrar archivos o personas | look for, find | *Buscador* es la página de administración que configura el motor |
| reload | recargar | Volver a pedir lo que se ve | actualizar (*refresh*) | |
| update | actualizar | Pasar a una versión o a unos datos nuevos | | |
| link (to) | vincular, desvincular | Unir una cuenta, un grupo o una carpeta con otra cosa | enlazar | En LDAP, «enlazar» es el *bind* |
| download | descargar | Traer al equipo | bajar | |

## Administración

| Inglés | Español | Qué es | No se escribe | Salvo |
|---|---|---|---|---|
| Home | Inicio | La página de cada persona | | No es el Resumen |
| Overview | Resumen | La portada de la administración | | |
| setting | ajuste | Cada opción que se cambia en la administración | configuración, opción | «Configuración» es el archivo; las de cada persona son «preferencias» |
| switch | interruptor | Control de encender y apagar | casilla | |
| record | ficha | Página de una persona, grupo, carpeta o ubicación | perfil | *Mi perfil* es la propia de cada persona |
| alert | aviso | Lo que necesita atención, en el Resumen | advertencia, notificación | |
| notification | notificación | Lo que se envía por correo, Teams, Telegram o webhook | aviso | |
| warning | advertencia | Nivel de un suceso de la auditoría | aviso | |
| audit log | auditoría | Registro de lo que hacen las personas y el sistema | | «Mi actividad» es la parte propia de cada persona |
| event | suceso | Cada hecho que se registra | evento | El Visor de eventos de Windows |
| history | historial | Lo pasado de una cosa concreta | historia | |
| job | trabajo en segundo plano | Operación larga que sigue mientras se hace otra cosa | tarea, operación | |
| task | tarea | Trabajo que se repite solo (Sistema → Mantenimiento) | | |
| run | ejecución | Cada vez que se hace una tarea | round / vuelta | |
| round | vuelta | Recorrido completo de una comprobación, que puede llevar varias ejecuciones | pasada | |
| email | correo | Mensaje o dirección de correo | email, *mail* | Los claims y los ajustes se llaman `email` |
| computer | equipo | El de la persona | máquina, ordenador | |
| server | servidor | Donde corre StorageWeb | máquina | |
| command line | línea de comandos | La orden storageweb | línea de órdenes | |
| library | biblioteca | Dependencia instalada | librería | |

## Cómo se escribe

- **Porcentajes:** «90 %» en español, con espacio; «90%» en inglés.
- **Obligación:** «tiene que», no «debe»: «Tiene que ser un número entero». En inglés, *must*.
- **Rechazar:** en inglés, el servidor *refuses* una petición y una regla *rejects* una contraseña; en español, «rechazar» las dos.
- **Teclas, ajustes y comandos:** como código (`network.public_url`). **Botones, pestañas y páginas:** en cursiva y con el nombre exacto que se ve, con su camino: *Sistema → Almacenamiento → Ubicaciones*. `tests/unit/test_cited_pages.py` comprueba que ese camino existe.
- **Lo que es de otros** (los portales de Entra ID, Google u Okta, Windows, VS Code) se escribe como sale en su pantalla, para que se encuentre.
- **La misma palabra inglesa con dos traducciones** lleva contexto: `pgettext("mfa", "On")` es «Activada» y `_("On")`, «Encendido».
- **Las claves de la búsqueda** (`tamaño:`, `size:`) se escriben en el idioma de quien mira (`written` en `core/finder/query.py`); al leer valen las dos.
