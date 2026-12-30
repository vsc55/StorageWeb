"""Los campos de arranque: solo en config.json o el entorno (el servidor, la base de datos, la carpeta de datos, la
sesión); no tienen página en la web.
"""
from __future__ import annotations

from .model import Field


FIELDS: dict[str, Field] = {
    "server.host": Field(doc="Dirección en la que escucha el servidor. Con un proxy inverso delante, `127.0.0.1`."),
    "server.port": Field(doc="Puerto TCP de escucha."),
    "server.processes": Field(
        doc=("Procesos que atienden peticiones (1–64). Con uno solo se aprovecha poco más de un procesador; con más, "
             "caben más personas a la vez, y si uno se cae los demás siguen mientras se arranca otro. Cada uno tiene "
             "sus `server.threads`, sus conexiones y su memoria. No más que los procesadores del equipo.")),
    "server.threads": Field(doc="Hilos de Waitress para atender peticiones en paralelo, en cada proceso."),
    "server.slow_threads": Field(
        doc=("Cuántos de esos hilos pueden estar a la vez enviando un ZIP o haciendo algo en una ubicación remota. Los "
             "demás quedan para la web, aunque esas vayan muy despacio o no respondan. Sin sitio, se contesta 503 y se "
             "puede volver a intentar. `0` = la mitad de `server.threads`; como mucho, todos menos uno. Las "
             "descargas del disco del servidor no ocupan un hilo y no cuentan.")),
    "server.listing_threads": Field(
        doc=("Cuántos de esos hilos pueden estar a la vez listando por la unidad de red una carpeta de más de 5.000 "
             "archivos, que es lo que más procesador gasta. Sin sitio, se contesta 503 y se puede volver a intentar. "
             "`0` = uno de cada cuatro; como mucho, todos menos uno.")),
    "server.jobs_at_once": Field(
        doc=("Trabajos en segundo plano a la vez, entre todas las personas: copiar, mover o eliminar varios elementos, "
             "vaciar la papelera y «Ejecutar ahora» de Mantenimiento. Los demás esperan su turno, y pasa antes el de "
             "quien menos tiene en marcha. No cuentan las tareas que hace el programador.")),
    "server.searches_at_once": Field(
        doc=("Búsquedas a la vez, entre todas las personas. Van aparte de los trabajos: una copia larga no las hace "
             "esperar.")),
    "server.behind_proxy": Field(
        doc=("Confiar en las cabeceras `X-Forwarded-*` (IP real, HTTPS, host) de un proxy inverso. Actívalo solo si "
         "hay un proxy delante.")),
    "server.id": Field(
        doc=("Identificador de este servidor, el mismo aunque cambien su dirección o su puerto: la extensión de VS Code "
             "lo usa para saber si una dirección nueva es el mismo servidor (y seguir donde lo dejó) o es otro (y "
             "empezar de cero preguntando antes de tocar nada). Va en cada respuesta de la unidad de red "
             "(`X-StorageWeb-Server`). Vacío = se genera uno al azar la primera vez y se guarda en la base de datos "
             "(viaja con las copias de seguridad). Si se pone: de 8 a 64 letras, números, `.`, `_` o `-`; dos "
             "servidores distintos no pueden compartirlo.")),
    "server.max_request_mb": Field(
        doc=("Tamaño máximo de cada petición HTTP: cada parte de una subida y la subida clásica sin JavaScript. No "
         "limita el tamaño de los archivos (ver `uploads.max_file_size_mb`).")),
    "server.stop_seconds": Field(
        doc=("Al parar o reiniciar el servicio, segundos que se espera a que acabe lo que está en marcha (0–80). Lo "
             "que no acaba se corta: una descarga o una subida larga se reanuda después, y lo que se estaba moviendo "
             "se termina al arrancar. Docker corta a los 10 segundos: para esperar más, sube también su "
             "`stop_grace_period`.")),
    "secret_key": Field(
        doc=("Clave para firmar las cookies de sesión, de al menos 32 caracteres. Vacía = se genera y guarda en "
             "`<data_dir>/secret_key`.")),
    "data_dir": Field(doc="Carpeta de datos del servicio (base de datos, `secret_key`, copias de seguridad)."),
    "database": Field(
        doc=("Dónde está la base de datos. Vacía = SQLite, en `<data_dir>/storageweb.db`; o la ruta de otro archivo. "
             "Para un servidor, su dirección: `postgresql://usuario@servidor:5432/base` (PostgreSQL 16 o posterior) o "
             "`mysql://usuario@servidor:3306/base` (MySQL 8.4 o MariaDB 10.11, o posteriores). A otro equipo "
             "se conecta con TLS y comprobando su certificado; se cambia con `?sslrootcert=/ruta/ca.pem` (una "
             "autoridad propia) o `?sslmode=disable` (sin TLS). El índice de Buscar es siempre un archivo: va junto al "
             "de SQLite, o en `data_dir`, con `-finder` en el nombre.")),
    "database_password": Field(
        doc=("Contraseña del servidor de base de datos. Va aparte de `database`, que se enseña en la web. Mejor en la "
             "variable de entorno.")),
    "durability": Field(
        doc=("Qué se arriesga en un corte de luz. `full`: nada de lo confirmado; con cada archivo y cada cambio de la "
             "base de datos se espera a que esté en el disco. `normal`: no se espera; muchas escrituras pequeñas van "
             "más deprisa, y un corte de luz puede perder o dejar vacío lo guardado en los últimos segundos aunque ya "
             "se dijera que estaba. Que se cierre StorageWeb no pierde nada en ninguno de los dos. Déjalo en `full` "
             "salvo en pruebas o con un equipo que no se quede sin corriente.")),
    "settings_profile": Field(
        doc=("Perfil de ajustes web: nombre del juego de ajustes guardados en la base de datos que usa esta "
         "instancia (letras, números, `_` y `-`). Varias instancias pueden compartir base de datos con ajustes "
         "distintos.")),
    "session.idle_hours": Field(doc="Duración de la sesión iniciada, en horas sin actividad."),
    "session.max_hours": Field(
        doc=("Lo más que dura una sesión desde que se inicia, en horas, aunque se use sin parar (1–8760; `0` = sin "
             "límite). Pasado ese tiempo hay que volver a entrar.")),
    "session.cookie_secure": Field(
        doc=("Enviar la cookie de sesión solo por HTTPS. Tiene que ser `true` en producción; `false` solo para pruebas en"
         " `http://localhost`.")),
}
