# Monitorización (Prometheus)

StorageWeb publica métricas en el formato de Prometheus en `/metrics`, para verlas en Grafana o avisar con Alertmanager. Están **apagadas** de forma predeterminada: se publican con el interruptor de la cabecera de *Sistema → Monitorización* (`metrics.enabled`).

La página tiene una banda arriba (si están publicadas y la última lectura: desde dónde, cómo entró y cuántas
lecturas en el periodo; naranja si hace más de media hora que nadie las lee aunque antes sí; *Copiar la dirección* y
*Ver lo que se publica*, el texto entero tal cual, también sin publicar) y cinco pestañas: *Ahora*, *Acceso*, *Qué se publica*, *Direcciones* y *Conectar*.

## Ahora

Sin publicar, en vez de cifras a cero enseña qué dan y los tres pasos para empezar: encender el
interruptor de la cabecera y *Guardar* (de momento, solo se podrán leer desde el propio servidor), decidir quién las lee y
conectar lo que las lee.

Publicadas, solo datos, del periodo elegido (24 horas, 7 días, 30 días o todo; se recuerda):

* **Cuatro cifras**: las lecturas (y lo que pesa cada una), la última (desde dónde, cómo entró, lo que tardó), las
  rechazadas (la última: por qué y desde dónde) y lo que se publica (series y métricas, lo que tarda de media).
* **Lecturas** por hora o por día, según cómo entraron: con el token, desde una red permitida, desde el propio
  servidor o rechazadas. Un hueco es un rato en que nadie las leyó (un reinicio, Prometheus parado).
* **Lo que verá Prometheus ahora**: las peticiones respondidas desde que arrancó (y cuántas con error 5xx), las
  sesiones y los tokens, las ubicaciones que responden, la última copia, los avisos del Resumen y las direcciones
  bloqueadas; cada una lleva a su página.
* **Quién las lee**: cada dirección, cómo entró, cuántas veces, su programa (`User-Agent`) y cuándo, la más reciente
  primero; las rechazadas, con el motivo (token equivocado o no permitida desde ahí).

Cada lectura se apunta sumada por hora, dirección y forma de entrar (tabla `metrics_reads`): cuándo, desde dónde, cómo
entró, lo que tardó y lo que se envió; nunca el token. Se guarda `metrics.reads_keep_days` días (30 de forma predeterminada; en
*Mantenimiento → Cuánto se guarda*); lo anterior se borra al empezar cada hora.

## Acceso

| Ajuste | Para qué |
|---|---|
| `metrics.enabled` | Publicar `/metrics`. Apagadas, la dirección responde 404, como si no existiera. |
| `metrics.token` | Token que envía Prometheus (`Authorization: Bearer <token>`), de al menos 16 caracteres. |
| `metrics.allowed_networks` | IPs o redes (CIDR) desde las que se puede leer **sin** token. |

**Quién puede leerlas** enseña las tres formas (solo este servidor, con un token, desde unas redes) y marca la que
vale ahora: no se elige, sale del token y las redes. Basta con una de las dos; sin token ni redes, solo se pueden leer
desde el propio servidor (`127.0.0.1`). Con token, también el servidor tiene que enviarlo. Un token equivocado
responde 403 y cuenta para el [bloqueo de IPs](../../operacion/produccion.md), como un token de API equivocado.
Detrás de un proxy inverso, la IP es la del cliente que da el proxy (`server.behind_proxy`).

* **El token**: se ve su principio y su final, y quién y cuándo lo guardó. *Generar un token* (o *Generar otro*)
  crea uno al azar (`swm_…`) y lo enseña **una sola vez** para copiarlo; el de antes deja de valer. También se puede
  *escribir uno a mano* (vacío al guardar = se conserva) o *quitarlo*. Debajo, quién lo usa: la última dirección que
  entró con él.
* **Las redes**: una dirección o una red e Intro; *Añadir* pone la dirección desde la que entras tú.
* **Probar desde…**: una dirección, con o sin el token, dice si entraría con lo que está guardado; no lee nada.

También en `config.json` o con variables de entorno (`STORAGEWEB_METRICS__TOKEN`…), y entonces quedan bloqueados en la
web (generar y revocar el token, también).

## Direcciones

Las URL de `/metrics` para cada cosa que las lee, por grupos: **Prometheus y compatibles** (`prometheus`,
`openmetrics`), **Grafana, sin Prometheus** (`rows`), **bases de datos de series temporales** (`influx`), **programas y
scripts** (`json`, `xml`, `yaml`) y **hojas de cálculo** (`csv`). Cada dirección, para copiar, con su tipo de
contenido, con qué se usa y *Ver* (cómo sale ahora, también sin publicar); un `curl` de ejemplo por grupo (con el
token, si lo hay). Debajo, los parámetros (`?format=`, `?metric=`) y el acceso. Los formatos, abajo:
[En otros formatos](#en-otros-formatos).

## Conectar

Según dónde esté Prometheus (en otra máquina, en este servidor, en el mismo Docker Compose o con Grafana Alloy), lo
que hay que escribirle con la dirección de este servidor, para copiarlo o descargarlo. El token va solo en un archivo
(`credentials_file`, `bearer_token_file`), nunca escrito en la configuración:

```yaml
scrape_configs:
  - job_name: storageweb
    scheme: https
    metrics_path: /metrics
    authorization:
      credentials_file: /etc/prometheus/storageweb.token   # solo el token, nada más
    static_configs:
      - targets: ["files.midominio.com"]
```

Después, unas reglas de alerta con lo mismo que avisa el Resumen (abajo) y si ya llegan lecturas.

**Grafana, sin Prometheus** (la última tarjeta): Grafana lee `/metrics?format=rows` con el plugin
[Infinity](https://grafana.com/docs/plugins/yesoreyeram-infinity-datasource/latest/). La tarjeta da el comando para
instalarlo, la fuente de datos lista para la carpeta `provisioning/datasources` de Grafana (con token, lo envía en la
cabecera `Authorization`, sacado de la variable de entorno `STORAGEWEB_METRICS_TOKEN` de Grafana) y las direcciones de
unos paneles, cada una con solo sus métricas (`&metric=`): en cada panel, Infinity, tipo *JSON*, origen *URL*, formato
*Table*. Grafana solo ve **los valores de ahora** (cifras, tablas, semáforos): para gráficas en el tiempo hace falta
que alguien guarde el historial, Prometheus o Grafana Alloy.

## Qué se publica

La pestaña lo enseña por grupos, con su tipo, cuántas series y lo que vale cada una ahora; *Otro formato* abre lo mismo
en los demás formatos.

| Métrica | Tipo | Qué es |
|---|---|---|
| `storageweb_info{version}` | gauge | Versión de StorageWeb (siempre 1). |
| `storageweb_start_time_seconds` | gauge | Cuándo arrancó StorageWeb. |
| `storageweb_http_requests_total{endpoint,method,code}` | counter | Peticiones por ruta, método y código de respuesta (los errores son los `code` 4xx y 5xx). |
| `storageweb_http_request_duration_seconds{endpoint}` | summary | Tiempo de respuesta por ruta (`_sum` / `_count` = media). |
| `storageweb_events_total{action}` | counter | Sucesos de la [auditoría](../../referencia/auditoria.md): `login`, `login_failed`, `upload`, `download`, `delete`… |
| `storageweb_upload_bytes_total{via}` | counter | Bytes subidos, por vía: la web, la unidad de red, la extensión de VS Code o la API (`web`, `webdav`, `vscode`, `api`). |
| `storageweb_download_bytes_total{via}` | counter | Bytes descargados, por vía (las mismas). |
| `storageweb_quota_rejections_total` | counter | Escrituras rechazadas porque no cabían en la cuota. |
| `storageweb_in_use{kind}`, `storageweb_in_use_limit{kind}` | gauge | Lo ocupado ahora y su tope: conexiones abiertas (`connections`), peticiones que se atienden (`threads`), descargas del disco (`downloads`, sin tope), ZIP y todo lo que va a una ubicación remota (`slow`), carpetas grandes que lista la unidad de red (`listings`), trabajos en segundo plano (`jobs`) y búsquedas (`searches`). |
| `storageweb_waiting{kind}` | gauge | Lo que espera su turno: peticiones sin un hilo libre (`threads`), trabajos y búsquedas. |
| `storageweb_receiving_bytes` | gauge | Sitio del disco apartado para lo que se está recibiendo. |
| `storageweb_no_room_total{kind}` | counter | Peticiones contestadas con 503 porque ya había demasiado en marcha: `slow`, `locations` (en una ubicación), `listings`, `receiving`, `jobs`, `searches`, o porque no se pudo escribir a tiempo en la base de datos (`database`). |
| `storageweb_location_cuts_total` | counter | Veces que se ha dejado de preguntar a una ubicación porque [no respondía](ubicaciones.md#si-una-no-responde). |
| `storageweb_audit_forward_errors_total` | counter | Sucesos de auditoría que no se pudieron reenviar al syslog o al archivo ([reenvío a un SIEM](../seguridad/auditoria.md)). |
| `storageweb_audit_forward_dropped_total` | counter | Sucesos de auditoría no reenviados porque la cola estaba llena (en la base de datos sí están). |
| `storageweb_users{source,state}` | gauge | Cuentas por origen y estado (`enabled`, `disabled`). |
| `storageweb_sessions` | gauge | Sesiones web abiertas. |
| `storageweb_api_tokens` | gauge | Tokens de API vigentes. |
| `storageweb_ip_bans` | gauge | IPs o redes bloqueadas en vigor. |
| `storageweb_share_used_bytes{address}` | gauge | Lo que ocupa cada carpeta compartida. |
| `storageweb_share_quota_bytes{address}` | gauge | Su cuota (`0` = sin cuota). |
| `storageweb_share_free_bytes{address}` | gauge | Espacio libre donde está, si se sabe (disco del servidor). |
| `storageweb_location_in_use{location}`, `storageweb_location_in_use_limit{location}` | gauge | Lo que se le está pidiendo ahora a cada ubicación y su tope. |
| `storageweb_location_cut{location}` | gauge | 1 si se ha dejado de preguntar a esa ubicación porque [no responde](ubicaciones.md#si-una-no-responde). |
| `storageweb_location_up{location,label,type}` | gauge | Si cada ubicación remota respondió en su última comprobación (1/0); `location` es su uid y `label`, su nombre. |
| `storageweb_location_last_check_timestamp_seconds{location}` | gauge | Cuándo se comprobó. |
| `storageweb_trash_items{address}`, `storageweb_trash_bytes{address}` | gauge | Lo que hay en la papelera de cada carpeta compartida; `home` = todas las carpetas personales juntas (nunca por persona). |
| `storageweb_maintenance_task_last_run_timestamp_seconds{task}` | gauge | Cuándo corrió cada tarea de mantenimiento. |
| `storageweb_maintenance_task_status{task}` | gauge | Cómo fue la última vez de cada tarea con resultado: `0` bien, `1` con advertencias, `2` con problemas. |
| `storageweb_maintenance_task_failed{task}` | gauge | `1` si su última ejecución falló (no llegó a terminar). |
| `storageweb_backups`, `storageweb_backup_last_success_timestamp_seconds` | gauge | Copias guardadas y fecha de la más reciente. |
| `storageweb_backup_offsite_ok`, `storageweb_backup_offsite_last_timestamp_seconds` | gauge | Si llegó la última copia enviada [fuera del servidor](copias.md) y cuándo se envió (solo con el envío configurado y tras el primero). |
| `storageweb_database_size_bytes` | gauge | Tamaño de la base de datos. |
| `storageweb_db_wait_seconds{file}` | summary | Lo que espera cada cambio para escribirse (`_sum` / `_count` = media): en la base de datos (`main`) o en el índice de *Buscar* (`finder`). |
| `storageweb_alerts{tone}` | gauge | Avisos del Resumen de la administración, por tono (`bad`, `warn`, `info`). |
| `storageweb_notifications{channel,state}` | gauge | [Notificaciones](notificaciones.md) en espera (`pending`) o fallidas del todo (`failed`), por canal. |
| `storageweb_notification_channel_ok{channel}` | gauge | `1` si llegó el último envío de cada canal. |
| `storageweb_integrity_open_cases{kind}` | gauge | Casos abiertos de [Integridad](../seguridad/integridad.md), por tipo (`modified`, `created`, `mismatch`, `mass`). |
| `storageweb_vulnerabilities{severity}` | gauge | Vulnerabilidades distintas de la última [comprobación](../seguridad/vulnerabilidades.md), por gravedad (solo tras la primera). |
| `storageweb_dependencies_behind`, `storageweb_vulnerabilities_last_check_timestamp_seconds` | gauge | Bibliotecas con una versión más nueva que instalar, y cuándo respondió por última vez la base de vulnerabilidades. |
| `process_cpu_seconds_total` | counter | CPU gastada por el proceso. |
| `process_resident_memory_bytes` | gauge | Memoria que ocupa ahora. |
| `process_start_time_seconds` | gauge | Cuándo arrancó (el nombre de siempre de Prometheus). |
| `process_open_fds` | gauge | Archivos y conexiones abiertos (solo Linux). |
| `storageweb_threads` | gauge | Hilos del proceso. |

Con [varios procesos](../../instalacion/configuracion.md#varios-procesos), las cinco últimas salen una vez por cada uno, con su número (`process="1"`…). Las demás son de todos juntos, conteste el que conteste.

Leer `/metrics` nunca recorre carpetas ni se conecta a nada, para responder al momento. Lo caro lo hace una tarea de mantenimiento cada 10 minutos mientras las métricas estén activas: mide lo que ocupa cada carpeta compartida y prueba cada ubicación remota. Por eso esas métricas aparecen unos minutos después de activarlas.

Los contadores (`_total`) son del proceso: empiezan en 0 al arrancar el servicio, como espera Prometheus (`rate()` lo tiene en cuenta).

## En otros formatos

`/metrics` responde en el formato de texto de Prometheus, el único que él entiende. Para otras herramientas (un
script, un panel propio, Zabbix…), lo mismo con `?format=`:

| Formato | Tipo de contenido | Forma |
|---|---|---|
| `prometheus` (o sin `format`) | `text/plain; version=0.0.4` | El de Prometheus: `nombre{etiqueta="valor"} número`. |
| `openmetrics` | `application/openmetrics-text; version=1.0.0` | La versión estándar del mismo texto ([OpenMetrics 1.0](https://prometheus.io/docs/specs/om/open_metrics_spec/)): el `TYPE` de un contador va sin `_total` (sus muestras, con él) y termina en `# EOF`. La prefieren Prometheus y los agentes nuevos (Alloy, Datadog, Elastic). Se pide solo con `?format=` (StorageWeb no mira la cabecera `Accept`): en Prometheus, `params: {format: [openmetrics]}` en su `scrape_config`. |
| `json` | `application/json` | `{"families": [{"name", "type", "help", "samples": [{"name", "labels", "value"}]}]}`; `NaN` e infinitos, como texto. |
| `xml` | `application/xml` | `<metrics><metric name type help><sample name value><label name value/></sample></metric></metrics>`. |
| `yaml` | `application/yaml` | Lo mismo que `json`, en YAML. |
| `rows` | `application/json` | Una fila por muestra, plana: `[{"metric", "value", <una columna por etiqueta>}]` (una etiqueta que se llame `metric` o `value` va como `label_<nombre>`). La que lee el plugin Infinity de Grafana. |
| `influx` | `text/plain` | El *line protocol* de InfluxDB: `nombre,etiqueta=valor value=número marca`, una línea por muestra, todas con la misma marca de tiempo (en nanosegundos). Lo leen InfluxDB, Telegraf (`inputs.http` con `data_format = "influx"`) y VictoriaMetrics. Sin las etiquetas vacías ni las muestras `NaN`. |
| `csv` | `text/csv` | Las mismas filas en una tabla: `metric`, `value` y una columna por cada etiqueta que aparezca (vacía donde no va). Con BOM, para que Excel lea bien los acentos. |

Con `?metric=` solo salen esas métricas, en cualquier formato: varias separadas por comas, el nombre de un resumen
trae sus dos mitades y `nombre*` todas las que empiezan así (`?format=rows&metric=storageweb_trash_*`).

Con el mismo acceso (token o redes) y cada una cuenta como una lectura. Las dos mitades de un resumen (`_sum` y
`_count`) van en una sola métrica de tipo `summary`, cada muestra con su nombre. Otro formato responde 400. En la
página, *Qué se publica* tiene *Otro formato* junto a *Ver /metrics tal cual*.

```bash
curl -H "Authorization: Bearer $TOKEN" "https://files.midominio.com/metrics?format=json"
```

## Alertas de ejemplo

Las de *Conectar* (`storageweb-rules.yml`, para su `rule_files`):

```yaml
groups:
  - name: storageweb
    rules:
      - alert: StorageWebDown
        expr: up{job="storageweb"} == 0
        for: 5m
      - alert: StorageWebLocationDown
        expr: storageweb_location_up == 0
        for: 15m
        annotations: {summary: "La ubicación {{ $labels.label }} no responde"}
      - alert: StorageWebBackupOld
        expr: time() - storageweb_backup_last_success_timestamp_seconds > 2 * 86400
        for: 1h
      - alert: StorageWebSevereAlert
        expr: storageweb_alerts{tone="bad"} > 0
        for: 15m
      - alert: StorageWebTaskFailed
        expr: storageweb_maintenance_task_failed == 1
        for: 0m
      - alert: StorageWebOffsiteFailed
        expr: storageweb_backup_offsite_ok == 0
        for: 0m
      - alert: StorageWebNotificationsFailing
        expr: storageweb_notification_channel_ok == 0
        for: 30m
      - alert: StorageWebServerErrors
        expr: sum(rate(storageweb_http_requests_total{code=~"5.."}[5m])) > 0.1
        for: 10m
      - alert: StorageWebBusy
        expr: storageweb_waiting{kind="threads"} > 0
        for: 5m
      - alert: StorageWebFolderAlmostFull
        expr: storageweb_share_used_bytes / (storageweb_share_quota_bytes > 0) > 0.9
        for: 1h
```

![Sistema → Monitorización: la banda y sus cinco pestañas](../../img/admin/monitorizacion.webp)
