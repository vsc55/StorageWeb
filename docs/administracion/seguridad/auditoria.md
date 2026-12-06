# Auditoría y SIEM

La auditoría se guarda en la base de datos (*Seguridad → Auditoría*, exportable (el desplegable *Exportar*: CSV o JSON) con los filtros que tenga puestos; *Limpiar la auditoría ahora* borra ya lo que pasa de la retención, sin esperar a la tarea de cada día). Al pulsar una línea (o Enter sobre ella) se abre con todos sus datos: la fecha exacta, el detalle entero (separado en campos si es del tipo `stage=passkey error=…`), enlaces para filtrar por ese usuario o esa acción y *Copiar como JSON*. En el filtro de acción, una que acaba en `*` filtra por cómo empieza: `integrity_*` enseña todo lo de *Integridad*. La página abierta **se pone al día sola** con lo que se va guardando (cada `storage.live_seconds`, sin recargar; si estás escribiendo en un filtro o tienes una línea abierta, avisa con *Actualizar* en vez de cambiarla). Para tenerla además en el SIEM de la empresa, o fuera del servidor donde nadie que entre en él pueda borrarla, en *Seguridad → Registro de auditoría*:

- **Syslog** (`audit.syslog`): `udp://host:514`, `tcp://host:514` (un mensaje por línea) o `tls://host:6514` (RFC 5425, con la longitud delante). Con TLS se comprueba el certificado del colector (`audit.tls_verify`); si lo firma una CA propia, indica su fichero PEM en `audit.syslog_ca`.
- **Formato** (`audit.syslog_format`), siempre con cabecera RFC 5424 (facilidad `audit.syslog_facility`, `local0` por defecto; severidad *warning* para fallos, bloqueos y rechazos —`login_failed`, `login_blocked`, `ip_banned`…— e *informational* para lo demás; `MSGID` = la acción):
    - `rfc5424`: datos estructurados `[storageweb@32473 user="ana" user_uid="…" ip="…" target="home:/informe.pdf" detail="…"]`.
    - `json`: el evento en JSON (`ts`, `user`, `user_uid`, `action`, `target`, `target_uid`, `ip`, `detail`): Graylog, Logstash, Wazuh.
    - `cef`: Common Event Format (`suser`, `suid`, `src`, `fname`, `duid`, `msg`): ArcSight, QRadar, Microsoft Sentinel.

    `user` es el nombre de quien lo hizo en ese momento (en Entra ID, su UPN); `user_uid`, su cuenta, que no cambia aunque se renombre; `target_uid`, la cuenta a la que le pasa la acción (la que cambió un administrador, la que se añadió a un grupo, la dueña de un enlace). Ver [Registro de auditoría](../../referencia/auditoria.md).
- **Fichero JSON** (`audit.file`): un evento por línea para un agente (Filebeat, Fluent Bit, Wazuh); se abre en cada escritura, así que se puede rotar con logrotate.

Se envía desde una cola en segundo plano: un colector lento o caído nunca frena el servicio. Si la cola (10 000 eventos) se llena, los que no caben se pierden **solo para el SIEM** (en la base de datos están todos) y se cuentan en `storageweb_audit_forward_dropped_total`. Si los envíos fallan, la página lo dice, el *Resumen* avisa y se cuenta en `storageweb_audit_forward_errors_total`. **Enviar un evento de prueba** manda `audit_forward_test` con los ajustes guardados y muestra el error si no llega. La auditoría de la CLI (`storageweb-admin …`) también se reenvía.

![Seguridad → Auditoría: cada acción con su nivel, quién, cuándo y desde dónde](../../img/admin/auditoria.webp)

![Seguridad → Registro de auditoría: la retención, los niveles y el envío a un SIEM](../../img/admin/registro-auditoria.webp)
