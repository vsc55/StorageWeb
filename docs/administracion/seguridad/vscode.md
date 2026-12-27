# VS Code

*Seguridad → VS Code* decide desde el servidor cómo sincroniza la [extensión de Visual Studio
Code](../../uso/vscode.md) de quien trabaja con él: cada cuánto, qué no se sincroniza, qué versión gana en un
conflicto, cuándo preguntar antes de borrar… Vale para las carpetas que sincronizan con este servidor (con la extensión
0.8.0 o posterior), a todo el mundo o, por encima, a algunos grupos.

## Proponer u obligar

De cada ajuste, el servidor puede:

- **No decir nada** (*Cada persona, en VS Code*): vale lo que tenga cada una o, si no ha puesto nada, lo predeterminado de
  la extensión.
- **Proponerlo**: es el valor predeterminado que da el servidor. Quien lo cambie en su VS Code usa el suyo.
- **Obligarlo**: vale ese, se ponga lo que se ponga en VS Code.

De más a menos, manda la **directiva de la organización** (directiva de grupo, Intune o el archivo de macOS y Linux:
[Directivas de la organización](../../uso/vscode.md#directivas-de-la-organizacion)), lo que **obliga** el servidor, lo
que pone **la persona**, lo que **propone** el servidor y lo predeterminado de la extensión. Las listas no se sustituyen: lo
que no se sincroniza es lo de la organización y lo obligado, más lo de la persona o, si no tiene, lo propuesto.

## Pestaña Ahora

La primera, solo datos, como el *Ahora* de las demás páginas, del **periodo** elegido arriba (24 horas, 7 días, 30 días
o todo, como en *Bloqueos* e *Inicio de sesión*). A la izquierda, **Actualizar** vuelve a pedir los datos sin recargar la página. Lo que enseña:

- **Cuatro cifras:** cuántos equipos hay conectados (de cuántas personas y cómo se conectaron), cuántos la usaron en el
  periodo, cuántas operaciones hizo (subidas, descargas, borrados) y cuántos caducan en 30 días (pedirán iniciar sesión
  otra vez).
- **Lo que hizo la extensión**, de la auditoría, en columnas apiladas por tipo (subir, descargar, borrar, lo demás): por
  horas, días o semanas según el periodo.
- **Con qué se conectan:** las versiones de la extensión y los editores (lo que dice la extensión de sí misma, desde
  la 0.8.1).
- **Última actividad**, una línea de tiempo por día como *Últimos inicios de sesión* de *Inicio de sesión*: cada persona y
  equipo con lo que hizo seguido en una línea (de cuándo a cuándo, cuántos de cada tipo) y cómo entra (navegador,
  cuenta del equipo o token hecho a mano), cuándo se conectó y cuándo se revocó su token.

La página **se pone al día sola** (cada `storage.live_seconds` mientras está a la vista), como *API y WebDAV*, con
lo que hace la extensión y los tokens que se crean o revocan; cambian solo las cifras, los gráficos y
las listas con algo nuevo, y lo que estés escribiendo se queda como está. Con la ficha de un equipo abierta, avisa con
*Actualizar* en vez de cambiar la lista.

![Seguridad → VS Code, pestaña Ahora: el periodo, las cifras, lo que hizo la extensión, con qué se conectan y la última actividad](../../img/admin/vscode-ahora.webp)

## Pestaña Ajustes

Arriba, quién manda y cuántos ajustes obliga y propone el perfil elegido; debajo, **Ajustes para**: todo el mundo o
uno de los grupos de la pestaña *Grupos*. La tabla tiene cada ajuste con su tema, su valor predeterminado y lo que recibe VS
Code; al elegir uno, a la derecha, qué hace (cada persona, propone u obliga; en un grupo, también *como para todo el
mundo*) y con qué valor, y cómo se decide de más a menos. Se guarda con la barra de siempre.

Son los ajustes **de cada carpeta** de la extensión, y su lista, su forma, sus temas y sus textos vienen de la propia
extensión (su `package.json` y sus textos, de la copia del repositorio o del `.vsix` que trae la instalación): un
ajuste nuevo de la extensión aparece aquí solo. Lo que es de todo VS Code (el registro y su archivo) o decide sobre los
servidores (cuáles se permiten, el HTTPS, cómo se entra) **no lo puede fijar un servidor**: sería mandar sobre los demás
servidores de esa persona; eso son las directivas de la organización.

## Pestaña Grupos

Los grupos con ajustes propios, **por prioridad**: si alguien está en varios, en cada ajuste manda el de más arriba que
diga algo de él; lo que no dice ninguno, lo de todo el mundo (la última fila, *Todos*, siempre al final). Cada fila
dice cuántas personas tiene y lo que dice en cifras (*Obliga 2*, *Propone 1*; al pasar por encima, cuáles);
**Ajustes** lleva a sus ajustes y la papelera lo quita (sus personas vuelven a tener lo de todo el mundo). *Añadir un
grupo* lo pone al final, sin ajustes propios (hace como para todo el mundo hasta que se le den). Añadir y quitar no
recargan la página.

**La prioridad se cambia arrastrando** la fila por su asa (⠿), o con el foco en ella, con ↑ ↓. Como cualquier ajuste,
las filas movidas quedan marcadas como cambiadas y no cuenta hasta **Guardar** (o vuelve con *Descartar*).

**Hereda de Todos** (encendido de forma predeterminada; el interruptor de cada fila, que se guarda igual con *Guardar*, y también
junto a «Ajustes para» en la pestaña *Ajustes*): apagado, lo que el grupo no dice ya no es lo de
todo el mundo sino lo que decida cada persona («Lo demás: cada persona»). Así un grupo, por ejemplo el de quien
administra, queda libre de lo que se impone a todos sin repetir cada ajuste; y, por prioridad, un grupo sin herencia gana
en todo a los de debajo.

## Pestaña Servidores

Si la extensión puede usar este servidor **junto a otros** servidores de StorageWeb: con cualquiera (predeterminado), **solo
este servidor** o **este servidor y los de la lista**. Los de la lista van por su **identificador** (el de
`X-StorageWeb-Server`, el `server.id` de cada uno), nunca por su dirección ni su IP: es el mismo aunque cambien.
Se escribe y Intro lo añade. El de este servidor sale debajo, para copiarlo y dárselo a quien administre los otros.

Lo que hace la extensión:

- No deja añadir este servidor si ya tiene otros que no permite, ni añadir otros después.
- Si llegan de otra forma (los ajustes de un proyecto, la lista guardada), este servidor queda **desactivado** en esa
  extensión (ni su panel ni sus carpetas) hasta que se quede solo o solo con los permitidos.
- Si dos servidores piden estar solos, los dos quedan desactivados hasta que quede uno.
- Una **directiva de la organización** que diga qué servidores se usan (`Servers` o `AllowedServers`) manda: lo que
  pidan los servidores no cuenta.

## Pestaña Conexión

Primero lo que se revisa a diario, los equipos; encima, en una franja, cómo se conectan; al final, plegado, lo de la
organización.

- **Se conectan con:**
    - **El navegador** (`security.app_connect_enabled`, encendido de forma predeterminada): la extensión abre esta web, la persona inicia
      sesión y vuelve con un token. Apagado, `/connect/vscode` da 404 y se conecta con un token hecho a mano. Se
      guarda con su barra, como cualquier ajuste.
    - **La cuenta del equipo** (solo se ve aquí): sin navegador, con la cuenta de Microsoft de Windows. Se enciende en
      *Inicio de sesión*, en la pestaña *VS Code* de cada proveedor Entra ID ([Entra ID](../personas/entra-id.md#entrar-desde-vs-code-con-la-cuenta-de-windows), `desktop_login`); *Cambiar* lleva a ella.
    - **Un token hecho a mano**, siempre: cada persona lo crea en *Mi perfil → Tokens de API* y lo pega en VS Code.
    - Y el botón para **descargar la extensión** (la que trae el servidor).
- **Equipos conectados:** primero su **estado** (*Conectado ahora* —la extensión ha pedido algo en los últimos 5 minutos; también un punto en la pestaña y, junto al título, cuántos—, *hace…*, *Inactivo* si no se usa en `security.api_token_unused_days` días o *Nunca usado*); luego el equipo con su persona y cómo se conectó (navegador, cuenta del equipo o token hecho a mano), la versión de la extensión y el editor, la IP del último uso (y, en *Columnas*, el alcance y cuándo se creó). **Lista** o **Por persona** (cada persona con todos sus equipos debajo), recordado. Al pulsar el nombre de un equipo se abre su **ficha** debajo, de la auditoría de su token: desde qué direcciones ha entrado (cuántas veces y la última: una que no toca es la señal de un token robado), lo que hizo en 30 días (subidas, descargas, borrados y cuánto subió), las carpetas que más usa, el historial del token (cuándo se conectó y cómo, si se renovó, si se revocó) y lo último que hizo, junto («Subió 12 archivos en…»), con el enlace a todo lo que hizo en la auditoría. Al final de cada fila,
  cuándo caduca y **Revocar el token** (✕, en rojo), sin recargar y con un motivo si lo escribes: el token deja de valer para siempre
  (auditoría `api_token_revoked`), así que la extensión de ese equipo pide entrar otra vez; si era uno hecho a mano,
  hay que crear otro. El equipo sale de esta lista y su token pasa al
  [histórico](../personas/sesiones.md#el-historico-de-los-tokens), con lo que hizo. Un token hecho a mano cuenta
  cuando la extensión lo ha usado: se presenta en cada petición (`StorageWeb-Sync/<versión> (<editor>; <equipo>)`, en
  el `User-Agent` y, desde la 0.8.2, también en su cabecera `X-StorageWeb-Agent`, porque otras extensiones del mismo
  VS Code cambian el `User-Agent`) y de ahí sale el nombre del equipo. Lo que hace queda marcado en la auditoría
  (`via=vscode` antes del token). Se busca por equipo o persona (en el servidor, en todos) y va por páginas.
- **Directivas de la organización** (plegado): *Descargar las plantillas* da un `.zip` con la plantilla de Windows
  (`storageweb.admx`), una carpeta por idioma con su `storageweb.adml` (para la directiva de grupo o Intune) y un
  ejemplo del archivo de macOS y Linux (`vscode-policy.example.json`). Son las que trae la extensión, generadas de ella
  misma. Qué fija cada directiva y dónde la lee cada sistema: [Directivas de la extensión de VS Code](../../referencia/vscode-directivas.md);
  cómo se comportan, en la [guía de la extensión](../../uso/vscode.md#directivas-de-la-organizacion).

![Seguridad → VS Code, pestaña Conexión: cómo se conectan, los equipos conectados y las directivas de la organización](../../img/admin/vscode-conexion.webp)

![La ficha de un equipo, abierta bajo su fila: desde qué direcciones entró, lo que hizo en 30 días, las carpetas que más usa, el historial de su token y lo último que hizo](../../img/admin/vscode-equipo.webp)

## Cómo llega a VS Code

La extensión los pide al arrancar cada carpeta y cada 10 minutos (también al volver a la ventana) por la API (`GET
/api/v1/clients/vscode/settings`, con su token), que da a cada persona lo que le toca ya resuelto según sus grupos; si
no puede, usa lo último que recibió. Cuando cambia, vuelve a arrancar solo las carpetas a las que afecta.
*StorageWeb: Ver las directivas de la organización* enseña también lo que propone y obliga cada servidor.

## Los ajustes

`vscode.proposed` (lo que propone a todo el mundo), `vscode.required` (lo que obliga), `vscode.groups` (los grupos, por
prioridad, con su herencia), `vscode.exclusive` y `vscode.allowed_server_ids` (junto a otros servidores): ver la [referencia de ajustes](../../referencia/configuracion.md). Se pueden fijar también en `config.json`
o con variables de entorno (en JSON); entonces quedan bloqueados en la página. Un ajuste que no existe, un valor que no
vale o uno propuesto y obligado a la vez se rechaza al guardar; la extensión vuelve a comprobar lo que recibe y nunca
acepta otra cosa. Una instalación sin la extensión no puede enumerar sus ajustes: lo dice, y se pueden fijar igual en
`config.json`.

## Auditoría

Guardar la página y cambiar la lista de grupos queda como `settings_updated` (`vscode`), como el resto de los ajustes;
desconectar un equipo, como `api_token_revoked`, y descargar las plantillas, como `vscode_policies_downloaded` (`count=`, los archivos del .zip).
Pedirlos desde VS Code no se apunta.
